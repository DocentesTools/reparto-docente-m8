"""TeachingActivity controller (per process).

CRUD logic for department teaching-plan activities and their group links
(plan §5.6, §5.7, §7.4). The API is process-scoped; the owning
:class:`~reparto_service.db_models.teaching_plans.TeachingPlan` is resolved
server-side, and every mutation enforces the structural invariants §5/§20 fix:

* the process must own a teaching plan and that plan must be mutable — a
  ``LOCKED``/``REQUIREMENTS_GENERATED``/stale plan blocks normal activity
  mutation (plan §5.6 "LOCKED prevents normal activity mutation", §5.5, §20.14);
* only ``SECONDARY_MANUAL`` activities are created here — ``MAIN_GENERATED``
  activities are one-to-one with a ``GroupSubject`` and come from the
  materialisation flow (plan §20.10, its own later task);
* every linked ``GroupSubject`` cell must live in the same process and match the
  activity subject (plan §5.7, §20.10);
* link count is policy-checked: zero links need the subject's
  ``allows_zero_groups`` flag, more than one needs ``allows_multiple_groups``
  (plan §5.6, §5.3); a multi-group activity uses one uniform
  ``group_weekly_hours_per_group`` for every group (plan §20.11).

Guarded retirement (plan §20.12) preserves the activity and its links, routes
unassigned generated slots to regeneration and assigned slots to explicit
reconciliation, and invalidates the deterministic feasibility witness.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import status
from fastapi_m8 import UserModel
from sqlmodel import Session, col, select

from reparto_service.core.errors import DomainHTTPException
from reparto_service.controllers.base import DomainController
from reparto_service.controllers.teaching_plans import TeachingPlanController
from reparto_service.db_models.assignments import Assignment
from reparto_service.db_models.group_subjects import GroupSubject
from reparto_service.db_models.hour_requirements import HourRequirement
from reparto_service.db_models.subjects import Subject
from reparto_service.db_models.teaching_activities import (
    MainMaterializationResult,
    TeachingActivitiesPublic,
    TeachingActivity,
    TeachingActivityCreate,
    TeachingActivityGroup,
    TeachingActivityPublic,
    TeachingActivityUpdate,
)
from reparto_service.db_models.teaching_plans import TeachingPlan
from reparto_service.enums import (
    AssignmentStatus,
    AuditEventType,
    HourRequirementStatus,
    SubjectAllocationCategory,
    TeachingActivitySource,
    TeachingPlanStatus,
)
from reparto_service.services.calculations import PlanningCalculationService
from reparto_service.services.feasibility_witnesses import FeasibilityWitnessService
from reparto_service.services.stale_reasons import TEACHING_ACTIVITY_RETIRED

# Plan statuses in which normal activity mutation is allowed (plan §5.6, §20.14):
# still-planning states. LOCKED / REQUIREMENTS_GENERATED / STALE /
# RECONCILIATION_REQUIRED all require an explicit unlock/reconcile first.
#: The canonical two-place zero an unset override/default materialises as.
_ZERO_HOURS = Decimal("0.00")

_MUTABLE_PLAN_STATUSES: frozenset[TeachingPlanStatus] = frozenset(
    {
        TeachingPlanStatus.DRAFT,
        TeachingPlanStatus.UNBALANCED,
        TeachingPlanStatus.BALANCED,
    }
)


def _first_hours(override: Decimal | None, default: Decimal | None) -> Decimal:
    """Resolve an effective hour value for a materialised activity (plan §5.5).

    A cell override wins; otherwise the subject default is inherited; when both
    are unset the value materialises as the canonical two-place zero so a main
    cell always yields a concrete activity (the resulting group imbalance is
    surfaced by the planning validations, never silently blocked).
    """
    if override is not None:
        return override
    if default is not None:
        return default
    return _ZERO_HOURS


class TeachingActivityController(DomainController):
    """CRUD logic for teaching activities inside one assignment process."""

    @staticmethod
    def list_teaching_activities(
        session: Session, process_id: uuid.UUID
    ) -> TeachingActivitiesPublic:
        DomainController.get_process_or_404(session, process_id)
        plan = TeachingActivityController._plan_row(session, process_id)
        if plan is None:
            return TeachingActivitiesPublic(data=[], count=0)
        activities = list(
            session.exec(
                select(TeachingActivity)
                .where(TeachingActivity.teaching_plan_id == plan.id)
                .order_by(col(TeachingActivity.created_at))
            ).all()
        )
        return TeachingActivitiesPublic(
            data=[
                TeachingActivityController._to_public(session, activity)
                for activity in activities
            ],
            count=len(activities),
        )

    @staticmethod
    def get_teaching_activity(
        session: Session, process_id: uuid.UUID, activity_id: uuid.UUID
    ) -> TeachingActivityPublic:
        activity = TeachingActivityController._get_or_404(
            session, process_id, activity_id
        )
        return TeachingActivityController._to_public(session, activity)

    @staticmethod
    def create_teaching_activity(
        session: Session,
        process_id: uuid.UUID,
        activity_in: TeachingActivityCreate,
        current_user: UserModel,
    ) -> TeachingActivityPublic:
        DomainController.ensure_process_mutable(
            DomainController.get_process_or_404(session, process_id)
        )
        plan = TeachingActivityController._require_mutable_plan(session, process_id)

        if activity_in.source is not TeachingActivitySource.SECONDARY_MANUAL:
            raise DomainHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="teaching_activities.only_secondary_manual_activities_can_be_created_here",
                message="Only SECONDARY_MANUAL activities can be created here; MAIN_GENERATED activities are materialised from group subjects (plan §20.10).",
                params={},
            )
        subject = TeachingActivityController._get_subject_or_404(
            session, process_id, activity_in.subject_id
        )
        link_ids = TeachingActivityController._validate_links(
            session, process_id, subject, activity_in.group_subject_ids
        )

        activity = TeachingActivityController._add_secondary_activity(
            session, plan, subject, activity_in, link_ids
        )
        TeachingActivityController.record_audit_event(
            session,
            process_id=process_id,
            current_user=current_user,
            event_type=AuditEventType.TEACHING_ACTIVITY_CREATED,
            entity_type="teaching_activity",
            entity_id=activity.id,
            before=None,
            after=activity,
        )
        TeachingActivityController._recompute_unlocked_plan_balance(session, plan)
        invalidated = FeasibilityWitnessService.invalidate(session, process_id)
        session.commit()
        session.refresh(activity)
        if invalidated:
            TeachingActivityController.publish_feasibility_invalidated(
                session, process_id
            )
        return TeachingActivityController._to_public(session, activity)

    @staticmethod
    def update_teaching_activity(
        session: Session,
        process_id: uuid.UUID,
        activity_id: uuid.UUID,
        activity_in: TeachingActivityUpdate,
        current_user: UserModel,
    ) -> TeachingActivityPublic:
        activity = TeachingActivityController._get_or_404(
            session, process_id, activity_id
        )
        DomainController.ensure_process_mutable(
            DomainController.get_process_or_404(session, process_id)
        )
        plan = TeachingActivityController._require_mutable_plan(session, process_id)

        before = TeachingActivity.model_validate(activity.model_dump())
        patch = activity_in.model_dump(exclude_unset=True)
        new_links = patch.pop("group_subject_ids", None)
        activity.sqlmodel_update(patch)
        session.add(activity)

        if new_links is not None:
            subject = TeachingActivityController._get_subject_or_404(
                session, process_id, activity.subject_id
            )
            link_ids = TeachingActivityController._validate_links(
                session, process_id, subject, new_links
            )
            TeachingActivityController._replace_links(session, activity.id, link_ids)

        TeachingActivityController.record_audit_event(
            session,
            process_id=process_id,
            current_user=current_user,
            event_type=AuditEventType.TEACHING_ACTIVITY_UPDATED,
            entity_type="teaching_activity",
            entity_id=activity.id,
            before=before,
            after=activity,
        )
        TeachingActivityController._recompute_unlocked_plan_balance(session, plan)
        invalidated = FeasibilityWitnessService.invalidate(session, process_id)
        session.commit()
        session.refresh(activity)
        if invalidated:
            TeachingActivityController.publish_feasibility_invalidated(
                session, process_id
            )
        return TeachingActivityController._to_public(session, activity)

    @staticmethod
    def retire_teaching_activity(
        session: Session,
        process_id: uuid.UUID,
        activity_id: uuid.UUID,
        current_user: UserModel,
    ) -> TeachingActivityPublic:
        """Retire an activity and route its live slots through regeneration.

        No row is hard-deleted.  Unassigned live requirements force a stale
        regeneration; assigned live requirements force explicit reconciliation.
        Links and historical requirements remain intact for audit/version reads.
        """

        activity, plan = TeachingActivityController._lock_retirable(
            session, process_id, activity_id
        )

        before = TeachingActivity.model_validate(activity.model_dump())
        requirements = TeachingActivityController._live_requirements(
            session, activity.id
        )
        TeachingActivityController._ensure_unlocked_without_slots(plan, requirements)
        assigned_ids = TeachingActivityController._assigned_requirement_ids(
            session, process_id, requirements
        )
        activity.retired_at = datetime.now(tz=timezone.utc)
        session.add(activity)
        TeachingActivityController._flag_assigned_requirements(
            session, requirements, assigned_ids
        )
        TeachingActivityController._advance_plan_after_retirement(
            session,
            plan,
            has_requirements=bool(requirements),
            has_assignments=bool(assigned_ids),
        )
        TeachingActivityController.record_audit_event(
            session,
            process_id=process_id,
            current_user=current_user,
            event_type=AuditEventType.TEACHING_ACTIVITY_RETIRED,
            entity_type="teaching_activity",
            entity_id=activity.id,
            before=before,
            after=activity,
        )
        invalidated = FeasibilityWitnessService.invalidate(session, process_id)
        session.commit()
        session.refresh(activity)
        if invalidated:
            TeachingActivityController.publish_feasibility_invalidated(
                session, process_id
            )
        return TeachingActivityController._to_public(session, activity)

    @staticmethod
    def _lock_retirable(
        session: Session, process_id: uuid.UUID, activity_id: uuid.UUID
    ) -> tuple[TeachingActivity, TeachingPlan]:
        """Lock a live activity and its plan for retirement, or refuse (409)."""
        activity = TeachingActivityController._get_or_404(
            session, process_id, activity_id, lock=True
        )
        DomainController.ensure_process_mutable(
            DomainController.get_process_or_404(session, process_id)
        )
        plan = TeachingActivityController._plan_row(session, process_id, lock=True)
        if plan is None:
            raise DomainHTTPException(
                status_code=status.HTTP_409_CONFLICT,
                code="teaching_activities.activity_has_no_owning_teaching_plan",
                message="The activity has no owning teaching plan.",
                params={},
            )
        if activity.retired_at is not None:
            raise DomainHTTPException(
                status_code=status.HTTP_409_CONFLICT,
                code="teaching_activities.teaching_activity_is_already_retired",
                message="The teaching activity is already retired.",
                params={},
            )
        return activity, plan

    @staticmethod
    def _ensure_unlocked_without_slots(
        plan: TeachingPlan, requirements: list[HourRequirement]
    ) -> None:
        """Refuse retiring an activity with no slots while its plan is locked."""
        if not requirements and plan.status not in _MUTABLE_PLAN_STATUSES:
            raise DomainHTTPException(
                status_code=status.HTTP_409_CONFLICT,
                code="teaching_activities.activity_without_generated_requirements_can_be_retired_only",
                message="An activity without generated requirements can be retired only while its teaching plan is unlocked.",
                params={},
            )

    @staticmethod
    def _flag_assigned_requirements(
        session: Session,
        requirements: list[HourRequirement],
        assigned_ids: set[uuid.UUID],
    ) -> None:
        """Mark the retired activity's assigned slots for reconciliation."""
        for requirement in requirements:
            if requirement.id in assigned_ids:
                requirement.status = HourRequirementStatus.RECONCILIATION_REQUIRED
                session.add(requirement)

    # ── Main-activity materialization (plan §7.3, §20.10) ────────────────────

    @staticmethod
    def materialize_main(
        session: Session,
        process_id: uuid.UUID,
        current_user: UserModel,
    ) -> MainMaterializationResult:
        """Generate one MAIN_GENERATED activity per active main group-subject cell.

        For every active MAIN ``GroupSubject`` cell that has no live
        ``MAIN_GENERATED`` activity, materialise a single-group activity whose
        planning values come from the cell (falling back to the subject default,
        then ``0``) — one link, ``source_group_subject_id`` set (plan §5.6,
        §20.10). The run is **idempotent and deterministic** (plan §19): cells
        processed in ``id`` order, already-materialised cells skipped (never
        duplicated — the active partial-unique index is the DB backstop), so
        re-running yields no new rows.

        Requires a mutable process and a mutable (unlocked) plan: a
        ``LOCKED``/``REQUIREMENTS_GENERATED``/stale plan blocks materialisation
        just like any other activity mutation (plan §5.6, §20.14).
        """
        DomainController.ensure_process_mutable(
            DomainController.get_process_or_404(session, process_id)
        )
        plan = TeachingActivityController._require_mutable_plan(session, process_id)
        # Lock the deterministic source rows before checking existing activities.
        # Concurrent materializers therefore serialize on PostgreSQL, while the
        # partial unique index remains the final DB barrier (plan §20.10).
        main_cells = TeachingActivityController._active_main_cells(session, process_id)
        already = TeachingActivityController._materialized_main_source_ids(
            session, plan
        )

        created: list[TeachingActivityPublic] = []
        skipped: list[uuid.UUID] = []
        for cell, subject in main_cells:
            if cell.id in already:
                skipped.append(cell.id)
                continue
            activity = TeachingActivityController._add_main_activity(
                session, plan, cell, subject
            )
            TeachingActivityController.record_audit_event(
                session,
                process_id=process_id,
                current_user=current_user,
                event_type=AuditEventType.TEACHING_ACTIVITY_MATERIALIZED,
                entity_type="teaching_activity",
                entity_id=activity.id,
                before=None,
                after=activity,
            )
            created.append(TeachingActivityController._to_public(session, activity))

        invalidated = False
        if created:
            TeachingActivityController._recompute_unlocked_plan_balance(session, plan)
            invalidated = FeasibilityWitnessService.invalidate(session, process_id)
        session.commit()
        if invalidated:
            TeachingActivityController.publish_feasibility_invalidated(
                session, process_id
            )
        return MainMaterializationResult(
            created=created,
            created_count=len(created),
            skipped_source_ids=skipped,
            skipped_count=len(skipped),
        )

    # ── Internal helpers ─────────────────────────────────────────────────────

    @staticmethod
    def _add_secondary_activity(
        session: Session,
        plan: TeachingPlan,
        subject: Subject,
        activity_in: TeachingActivityCreate,
        link_ids: list[uuid.UUID],
    ) -> TeachingActivity:
        """Add a SECONDARY_MANUAL activity and its validated group links."""
        activity = TeachingActivity(
            teaching_plan_id=plan.id,
            subject_id=subject.id,
            allocation_category=activity_in.allocation_category,
            activity_type=activity_in.activity_type,
            group_weekly_hours_per_group=activity_in.group_weekly_hours_per_group,
            teacher_weekly_hours_per_position=(
                activity_in.teacher_weekly_hours_per_position
            ),
            required_teacher_count=activity_in.required_teacher_count,
            source=TeachingActivitySource.SECONDARY_MANUAL,
            notes=activity_in.notes,
        )
        session.add(activity)
        for cell_id in link_ids:
            session.add(
                TeachingActivityGroup(
                    teaching_activity_id=activity.id, group_subject_id=cell_id
                )
            )
        return activity

    @staticmethod
    def _add_main_activity(
        session: Session,
        plan: TeachingPlan,
        cell: GroupSubject,
        subject: Subject,
    ) -> TeachingActivity:
        """Add the MAIN_GENERATED activity of one main cell and its one link."""
        activity = TeachingActivity(
            teaching_plan_id=plan.id,
            subject_id=cell.subject_id,
            allocation_category=SubjectAllocationCategory.MAIN,
            activity_type=subject.activity_type,
            group_weekly_hours_per_group=_first_hours(
                cell.group_weekly_hours, subject.default_group_weekly_hours
            ),
            teacher_weekly_hours_per_position=_first_hours(
                cell.teacher_weekly_hours_per_position,
                subject.default_teacher_weekly_hours_per_position,
            ),
            required_teacher_count=cell.required_teacher_count,
            source=TeachingActivitySource.MAIN_GENERATED,
            source_group_subject_id=cell.id,
        )
        session.add(activity)
        session.add(
            TeachingActivityGroup(
                teaching_activity_id=activity.id, group_subject_id=cell.id
            )
        )
        return activity

    @staticmethod
    def _plan_row(
        session: Session, process_id: uuid.UUID, *, lock: bool = False
    ) -> TeachingPlan | None:
        statement = select(TeachingPlan).where(
            TeachingPlan.assignment_process_id == process_id
        )
        if lock:
            statement = statement.with_for_update()
        return session.exec(statement).first()

    @staticmethod
    def _require_mutable_plan(session: Session, process_id: uuid.UUID) -> TeachingPlan:
        """Return the process's plan, or 400 when it is missing or locked."""
        plan = TeachingActivityController._plan_row(session, process_id)
        if plan is None:
            raise DomainHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="teaching_activities.process_has_no_teaching_plan_create_one_before",
                message=f"Process {process_id} has no teaching plan; create one before adding activities.",
                params={"process_id": process_id},
            )
        if plan.status not in _MUTABLE_PLAN_STATUSES:
            raise DomainHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="teaching_activities.teaching_plan_is_unlock_it_before_mutating_activities",
                message=f"Teaching plan is {plan.status.value}; unlock it before mutating activities (plan §5.6, §20.14).",
                params={"plan_status": plan.status.value},
            )
        return plan

    @staticmethod
    def _get_or_404(
        session: Session,
        process_id: uuid.UUID,
        activity_id: uuid.UUID,
        *,
        lock: bool = False,
    ) -> TeachingActivity:
        DomainController.get_process_or_404(session, process_id)
        plan = TeachingActivityController._plan_row(session, process_id)
        statement = select(TeachingActivity).where(TeachingActivity.id == activity_id)
        if lock:
            statement = statement.with_for_update()
        activity = session.exec(statement).first()
        if activity is None or plan is None or activity.teaching_plan_id != plan.id:
            raise DomainHTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                code="teaching_activities.teachingactivity_not_found_process",
                message=f"TeachingActivity {activity_id} not found in process {process_id}.",
                params={"activity_id": activity_id, "process_id": process_id},
            )
        return activity

    @staticmethod
    def _live_requirements(
        session: Session, activity_id: uuid.UUID
    ) -> list[HourRequirement]:
        return list(
            session.exec(
                select(HourRequirement)
                .where(HourRequirement.teaching_activity_id == activity_id)
                .where(col(HourRequirement.retired_generation).is_(None))
                .order_by(col(HourRequirement.position_index), col(HourRequirement.id))
                .with_for_update()
            ).all()
        )

    @staticmethod
    def _assigned_requirement_ids(
        session: Session,
        process_id: uuid.UUID,
        requirements: list[HourRequirement],
    ) -> set[uuid.UUID]:
        requirement_ids = [requirement.id for requirement in requirements]
        if not requirement_ids:
            return set()
        return set(
            session.exec(
                select(Assignment.hour_requirement_id)
                .where(Assignment.assignment_process_id == process_id)
                .where(Assignment.status == AssignmentStatus.ACTIVE)
                .where(col(Assignment.hour_requirement_id).in_(requirement_ids))
                .with_for_update()
            ).all()
        )

    @staticmethod
    def _recompute_unlocked_plan_balance(session: Session, plan: TeachingPlan) -> None:
        """Move an unlocked plan onto whichever of the two balance states it is in.

        Plan §20.14: an unlocked plan recalculates in place. Every activity
        mutation moves the planned totals, so every one of them has to land the
        plan on `BALANCED` or `UNBALANCED` — a plan that reaches both exact
        targets by *adding* activities must become lockable, and one that leaves
        them by adding activities must stop being lockable.
        """
        exact = PlanningCalculationService.compute_plan_balance(session, plan).is_exact
        target = TeachingPlanStatus.BALANCED if exact else TeachingPlanStatus.UNBALANCED
        if plan.status != target:
            TeachingPlanController.apply_status_transition(plan, target)
        session.add(plan)

    @staticmethod
    def _advance_plan_after_retirement(
        session: Session,
        plan: TeachingPlan,
        *,
        has_requirements: bool,
        has_assignments: bool,
    ) -> None:
        reason = TEACHING_ACTIVITY_RETIRED
        if plan.status in _MUTABLE_PLAN_STATUSES:
            TeachingActivityController._recompute_unlocked_plan_balance(session, plan)
        elif plan.status == TeachingPlanStatus.LOCKED:
            TeachingPlanController.apply_status_transition(
                plan, TeachingPlanStatus.STALE, stale_reason=reason
            )
        elif plan.status == TeachingPlanStatus.REQUIREMENTS_GENERATED:
            target = (
                TeachingPlanStatus.RECONCILIATION_REQUIRED
                if has_assignments
                else TeachingPlanStatus.STALE
            )
            TeachingPlanController.apply_status_transition(
                plan,
                target,
                stale_reason=reason if target == TeachingPlanStatus.STALE else None,
            )
            if target == TeachingPlanStatus.RECONCILIATION_REQUIRED:
                TeachingPlanController.set_stale_reason(plan, reason)
        elif has_requirements and plan.stale_reason is None:
            TeachingPlanController.set_stale_reason(plan, reason)
        session.add(plan)

    @staticmethod
    def _materialized_main_source_ids(
        session: Session, plan: TeachingPlan
    ) -> set[uuid.UUID]:
        """Source cell IDs of the plan's live MAIN_GENERATED activities (§20.10)."""
        rows = session.exec(
            select(TeachingActivity.source_group_subject_id)
            .where(TeachingActivity.teaching_plan_id == plan.id)
            .where(col(TeachingActivity.retired_at).is_(None))
            .where(TeachingActivity.source == TeachingActivitySource.MAIN_GENERATED)
            .where(col(TeachingActivity.source_group_subject_id).is_not(None))
        ).all()
        return {source_id for source_id in rows if source_id is not None}

    @staticmethod
    def _active_main_cells(
        session: Session, process_id: uuid.UUID
    ) -> list[tuple[GroupSubject, Subject]]:
        """Active MAIN group-subject cells with their subjects, ordered by cell id.

        A cell is a main planning candidate when its subject's
        ``allocation_category`` is ``MAIN`` (plan §5.5); the ``id`` ordering makes
        materialisation deterministic (plan §19).
        """
        statement = (
            select(GroupSubject, Subject)
            .where(GroupSubject.assignment_process_id == process_id)
            .where(col(GroupSubject.active).is_(True))
            .where(GroupSubject.subject_id == Subject.id)
            .where(Subject.allocation_category == SubjectAllocationCategory.MAIN)
            .order_by(col(GroupSubject.id))
        )
        return list(session.exec(statement.with_for_update()).all())

    @staticmethod
    def _get_subject_or_404(
        session: Session, process_id: uuid.UUID, subject_id: uuid.UUID
    ) -> Subject:
        subject = session.get(Subject, subject_id)
        if subject is None or subject.assignment_process_id != process_id:
            raise DomainHTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                code="teaching_activities.subject_not_found_process",
                message=f"Subject {subject_id} not found in process {process_id}.",
                params={"subject_id": subject_id, "process_id": process_id},
            )
        return subject

    @staticmethod
    def _unique_link_ids(group_subject_ids: list[uuid.UUID]) -> list[uuid.UUID]:
        """Return the requested cell IDs in order, refusing a duplicate (400)."""
        seen: list[uuid.UUID] = []
        for cell_id in group_subject_ids:
            if cell_id in seen:
                raise DomainHTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    code="teaching_activities.duplicate_linked_group_subject",
                    message=f"Duplicate linked group-subject {cell_id}.",
                    params={"cell_id": cell_id},
                )
            seen.append(cell_id)
        return seen

    @staticmethod
    def _check_link_count(subject: Subject, cell_count: int) -> None:
        """Enforce the subject's zero/multiple-group link policy (plan §5.6)."""
        if cell_count == 0 and not subject.allows_zero_groups:
            raise DomainHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="teaching_activities.zero_group_activity_requires_subject_allows_zero_groups",
                message="A zero-group activity requires a subject that allows zero groups (plan §5.6).",
                params={},
            )
        if cell_count > 1 and not subject.allows_multiple_groups:
            raise DomainHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="teaching_activities.multi_group_activity_requires_subject_allows_multiple_groups",
                message="A multi-group activity requires a subject that allows multiple groups (plan §5.6, §20.10).",
                params={},
            )

    @staticmethod
    def _check_link_cell(
        session: Session, process_id: uuid.UUID, subject: Subject, cell_id: uuid.UUID
    ) -> None:
        """Refuse a cell outside the process (404) or of another subject (400)."""
        cell = session.get(GroupSubject, cell_id)
        if cell is None or cell.assignment_process_id != process_id:
            raise DomainHTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                code="teaching_activities.groupsubject_not_found_process",
                message=f"GroupSubject {cell_id} not found in process {process_id}.",
                params={"cell_id": cell_id, "process_id": process_id},
            )
        if cell.subject_id != subject.id:
            raise DomainHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="teaching_activities.linked_group_subject_teaches_different_subject_than_activity",
                message=f"Linked group-subject {cell_id} teaches a different subject than the activity (plan §5.7).",
                params={"cell_id": cell_id},
            )

    @staticmethod
    def _validate_links(
        session: Session,
        process_id: uuid.UUID,
        subject: Subject,
        group_subject_ids: list[uuid.UUID],
    ) -> list[uuid.UUID]:
        """Validate the requested links and return the de-duplicated cell IDs.

        Enforces plan §5.7 / §20.10 (cells in-process and same subject), the
        no-duplicate rule and the §5.6/§5.3 link-count policy.
        """
        seen = TeachingActivityController._unique_link_ids(group_subject_ids)
        TeachingActivityController._check_link_count(subject, len(seen))
        for cell_id in seen:
            TeachingActivityController._check_link_cell(
                session, process_id, subject, cell_id
            )
        return seen

    @staticmethod
    def _replace_links(
        session: Session, activity_id: uuid.UUID, cell_ids: list[uuid.UUID]
    ) -> None:
        """Replace an activity's link set with ``cell_ids`` (delete then insert).

        The deletes are flushed before the inserts so re-linking a cell that was
        already linked does not collide with the stale row on the
        ``(teaching_activity_id, group_subject_id)`` unique constraint.
        """
        existing_links = session.exec(
            select(TeachingActivityGroup).where(
                TeachingActivityGroup.teaching_activity_id == activity_id
            )
        ).all()
        for existing in existing_links:
            session.delete(existing)
        if existing_links:
            session.flush()
        for cell_id in cell_ids:
            session.add(
                TeachingActivityGroup(
                    teaching_activity_id=activity_id, group_subject_id=cell_id
                )
            )

    @staticmethod
    def _link_ids(session: Session, activity_id: uuid.UUID) -> list[uuid.UUID]:
        """Return the group-subject cell IDs an activity links, creation-ordered."""
        return list(
            session.exec(
                select(TeachingActivityGroup.group_subject_id)
                .where(TeachingActivityGroup.teaching_activity_id == activity_id)
                .order_by(col(TeachingActivityGroup.group_subject_id))
            ).all()
        )

    @staticmethod
    def _to_public(
        session: Session, activity: TeachingActivity
    ) -> TeachingActivityPublic:
        link_ids = TeachingActivityController._link_ids(session, activity.id)
        return TeachingActivityPublic.model_validate(
            {
                **activity.model_dump(),
                "group_subject_ids": link_ids,
                "linked_group_count": len(link_ids),
            }
        )


__all__ = ["TeachingActivityController"]
