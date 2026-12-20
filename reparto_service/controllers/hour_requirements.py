"""HourRequirement controller (per process).

Redesigned for the three-stage adaptation (plan §5.9, §20.8, §20.12):
``HourRequirement`` rows are **generated** teacher-position slots, never manually
created, updated or deleted. This controller therefore exposes read access plus
the plan §7.5 *generation* flow (``generation-preview`` / ``generate``) that
produces and retires those rows.

Generation (plan §7.5, §20.8) is a deterministic diff of the plan's live
activities against its current live requirement slots. For every live activity
it wants one slot per teacher position — logical identity
``(teaching_activity_id, position_index)`` — with the indivisible hours taken
from the activity's ``teacher_weekly_hours_per_position``. Each existing live
slot is then classified by the §20.8 identity model:

* **unchanged** (same value fingerprint) → preserved: keeps its id and any
  assignment, only its ``last_validated_generation`` advances;
* **new** logical position → created with a deterministic id at the new generation;
* **removed / value-changed but unassigned** → retired (``retired_generation``
  set, status ``STALE``); a value change also creates a replacement slot;
* **removed / value-changed but assigned** → a *conflict*: it must go through the
  reconciliation flow (plan §7.5, §9) — ``generate`` refuses (409) rather than
  ever silently overwriting or deleting an assignment.

``generation-preview`` never mutates requirement rows; it also evaluates and
persists feasibility for the exact intended generation. ``generate`` re-runs
that identical diff and requires the same deterministic witness before apply, so
the solver input and created row identities cannot diverge.

The ``reconciliation-preview`` / ``reconcile`` flow (plan §7.5, §9) resolves the
conflicts ``generate`` refuses. Reconciliation runs the same deterministic diff
but, instead of refusing, resolves each assigned conflict **explicitly**: it
releases (soft-cancels) the active assignment, retires the old slot, and — for a
value change — creates a fresh replacement slot linked from the old one via
``superseded_by_requirement_id`` (plan §20.8). It requires a reason and a
confirm-the-preview conflict count (plan §7.5), so an assignment is never
silently dropped (plan §3.11), and advances the plan to
``REQUIREMENTS_GENERATED`` at the new generation number (plan §9).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import status
from fastapi_m8 import UserModel
from sqlmodel import Session, col, select

from reparto_service.core.errors import DomainHTTPException
from reparto_service.controllers.base import DomainController
from reparto_service.controllers.teaching_plans import TeachingPlanController
from reparto_service.core.decimals import quantize_hours
from reparto_service.db_models.assignments import Assignment
from reparto_service.db_models.hour_requirements import (
    HourRequirement,
    HourRequirementPublic,
    HourRequirementsPublic,
    RequirementConflictDetail,
    RequirementGenerationPreview,
    RequirementGenerationResult,
    RequirementReconcileRequest,
    RequirementReconciliationPreview,
    RequirementReconciliationResult,
    RequirementSlotPlan,
)
from reparto_service.db_models.teaching_activities import TeachingActivity
from reparto_service.db_models.teaching_plans import TeachingPlan
from reparto_service.enums import (
    AssignmentStatus,
    AuditEventType,
    HourRequirementStatus,
    SseEventType,
    TeachingPlanStatus,
)
from reparto_service.services.feasibility_witnesses import FeasibilityWitnessService
from reparto_service.services.feasibility_witnesses import prospective_requirement_id
from reparto_service.services.lifecycle_gates import PlanReadinessGate

# Plan statuses from which a generation may run (plan §20.8, §20.14): the plan is
# LOCKED (first generation of the just-locked plan) or STALE (regeneration of an
# invalidated plan with no assignment conflicts). A plan carrying assignments to
# reconcile is RECONCILIATION_REQUIRED and routes through the reconcile flow.
_GENERATABLE_PLAN_STATUSES: frozenset[TeachingPlanStatus] = frozenset(
    {
        TeachingPlanStatus.LOCKED,
        TeachingPlanStatus.STALE,
    }
)

# Plan statuses a reconciliation may run from (plan §7.5, §9, §20.14): a plan
# invalidated after requirements were generated with assignments. ``generate``
# leaves such a plan STALE (it refuses on the conflicts), and the allocation /
# activity-change wiring may additionally mark it RECONCILIATION_REQUIRED; both
# resolve here and return to REQUIREMENTS_GENERATED.
_RECONCILABLE_PLAN_STATUSES: frozenset[TeachingPlanStatus] = frozenset(
    {
        TeachingPlanStatus.STALE,
        TeachingPlanStatus.RECONCILIATION_REQUIRED,
    }
)

# Conflict resolution kinds surfaced in the reconciliation preview/result.
_RESOLUTION_VALUE_CHANGED = "value_changed"
_RESOLUTION_REMOVED = "removed"


@dataclass
class _Conflict:
    """An assigned live slot a regeneration would disturb (plan §7.5, §9, §20.8).

    ``new_hours`` is the activity's target hours for a value change, or ``None``
    when the teacher position was removed; ``assignment`` is the single ACTIVE
    assignment the reconciliation releases.
    """

    requirement: HourRequirement
    assignment: Assignment
    new_hours: Decimal | None

    @property
    def resolution(self) -> str:
        return (
            _RESOLUTION_REMOVED if self.new_hours is None else _RESOLUTION_VALUE_CHANGED
        )


@dataclass
class _GenerationPlan:
    """Pure, executable diff produced by :meth:`_plan_generation`."""

    next_generation_number: int
    to_create: list[tuple[uuid.UUID, uuid.UUID, int, Decimal]] = field(
        default_factory=list
    )
    to_preserve: list[HourRequirement] = field(default_factory=list)
    to_retire: list[HourRequirement] = field(default_factory=list)
    conflicts: list[_Conflict] = field(default_factory=list)

    @property
    def is_noop(self) -> bool:
        return not (self.to_create or self.to_retire or self.conflicts)

    def create(
        self, plan_id: uuid.UUID, slot: tuple[uuid.UUID, int], hours: Decimal
    ) -> None:
        """Plan a fresh slot for a logical position, with its prospective id."""
        self.to_create.append(
            (
                prospective_requirement_id(
                    plan_id, self.next_generation_number, slot[0], slot[1]
                ),
                slot[0],
                slot[1],
                hours,
            )
        )

    def add_target(
        self,
        plan_id: uuid.UUID,
        slot: tuple[uuid.UUID, int],
        hours: Decimal,
        requirement: HourRequirement | None,
        assignments: dict[uuid.UUID, Assignment],
    ) -> None:
        """Classify one target position against its live slot, if any."""
        if requirement is None:
            self.create(plan_id, slot, hours)
        elif _hours_equal(requirement.required_teacher_hours, hours):
            self.to_preserve.append(requirement)
        elif requirement.id in assignments:
            # Value change on an assigned slot: a conflict — never rewritten
            # in place; reconciliation retires it and creates a replacement.
            self.conflicts.append(
                _Conflict(requirement, assignments[requirement.id], hours)
            )
        else:
            # Value change on an unassigned slot: retire the old row and
            # generate a fresh one for the same logical position (plan §20.8).
            self.to_retire.append(requirement)
            self.create(plan_id, slot, hours)

    def add_removed(
        self, requirement: HourRequirement, assignments: dict[uuid.UUID, Assignment]
    ) -> None:
        """Classify a live slot whose position no longer exists."""
        if requirement.id in assignments:
            # Removed position that is still assigned: a conflict (no target
            # slot, so reconciliation retires it without a replacement).
            self.conflicts.append(
                _Conflict(requirement, assignments[requirement.id], None)
            )
        else:
            self.to_retire.append(requirement)


class HourRequirementController(DomainController):
    """Read and generate the requirement slots of one process (plan §5.9, §7.5)."""

    @staticmethod
    def list_requirements(
        session: Session, process_id: uuid.UUID
    ) -> HourRequirementsPublic:
        DomainController.get_process_or_404(session, process_id)
        statement = (
            select(HourRequirement)
            .where(HourRequirement.assignment_process_id == process_id)
            .order_by(
                col(HourRequirement.teaching_activity_id),
                col(HourRequirement.position_index),
            )
        )
        items = list(session.exec(statement).all())
        return HourRequirementsPublic(
            data=[HourRequirementPublic.model_validate(item) for item in items],
            count=len(items),
        )

    @staticmethod
    def get_requirement(
        session: Session, process_id: uuid.UUID, requirement_id: uuid.UUID
    ) -> HourRequirementPublic:
        requirement = HourRequirementController._get_or_404(
            session, process_id, requirement_id
        )
        return HourRequirementPublic.model_validate(requirement)

    # ── Generation (plan §7.5, §20.8) ────────────────────────────────────────

    @staticmethod
    def generation_preview(
        session: Session, process_id: uuid.UUID
    ) -> RequirementGenerationPreview:
        """Dry-run the next generation without mutating any row (plan §7.5).

        Requires a plan in a generatable state (LOCKED/STALE); reports the
        create/preserve/retire diff and any assigned-slot conflicts that would
        force reconciliation.
        """
        DomainController.get_process_or_404(session, process_id)
        plan = HourRequirementController._require_generatable_plan(session, process_id)
        generation = HourRequirementController._plan_generation(session, plan)
        FeasibilityWitnessService.require_intended_feasible(
            session, process_id, operation="preview requirement generation"
        )
        return HourRequirementController._to_preview(generation)

    @staticmethod
    def generate(
        session: Session,
        process_id: uuid.UUID,
        current_user: UserModel,
    ) -> RequirementGenerationResult:
        """Apply the next generation deterministically (plan §7.5, §20.8).

        One slot per teacher position of every live activity; unchanged slots
        keep their id and assignment, removed unassigned slots retire, and the
        plan advances to ``REQUIREMENTS_GENERATED`` at the new generation number.
        Refuses (409) when a change would touch an **assigned** slot — those
        route through reconciliation so an assignment is never silently dropped
        (plan §7.5, §9).
        """
        DomainController.ensure_process_mutable(
            DomainController.get_process_or_404(session, process_id)
        )
        plan = HourRequirementController._require_generatable_plan(session, process_id)
        generation = HourRequirementController._plan_generation(session, plan)

        HourRequirementController._refuse_generation_conflicts(generation)

        FeasibilityWitnessService.require_intended_feasible(
            session, process_id, operation="generate definitive requirements"
        )
        number = generation.next_generation_number
        created = HourRequirementController._apply_generation(
            session, process_id, generation
        )

        HourRequirementController._advance_plan(
            session, process_id, plan, number, "activate generated requirements"
        )
        HourRequirementController.record_audit_event(
            session,
            process_id=process_id,
            current_user=current_user,
            event_type=AuditEventType.REQUIREMENTS_GENERATED,
            entity_type="teaching_plan",
            entity_id=plan.id,
            before=None,
            after=plan,
        )
        session.commit()

        for requirement in created:
            session.refresh(requirement)
        live = HourRequirementController._live_requirements(session, process_id)
        HourRequirementController._publish_generated(
            session, process_id, plan, generation, created, live
        )
        return RequirementGenerationResult(
            generation_number=number,
            created=[HourRequirementPublic.model_validate(r) for r in created],
            created_count=len(created),
            preserved_count=len(generation.to_preserve),
            retired_count=len(generation.to_retire),
            data=[HourRequirementPublic.model_validate(r) for r in live],
            count=len(live),
        )

    @staticmethod
    def _refuse_generation_conflicts(generation: _GenerationPlan) -> None:
        """Refuse (409) a generation that would change an assigned slot."""
        if generation.conflicts:
            raise DomainHTTPException(
                status_code=status.HTTP_409_CONFLICT,
                code="hour_requirements.assigned_requirement_slot_s_would_change_resolve_them",
                message=f"{len(generation.conflicts)} assigned requirement slot(s) would change; resolve them through reconciliation before regenerating (plan §7.5, §9).",
                params={"generation_conflicts_count": len(generation.conflicts)},
            )

    @staticmethod
    def _apply_generation(
        session: Session, process_id: uuid.UUID, generation: _GenerationPlan
    ) -> list[HourRequirement]:
        """Preserve, retire and create the generation's slots; return the new ones."""
        HourRequirementController._preserve_and_retire(session, generation)
        # Flush retirements before the inserts so a re-created position does not
        # collide with the old row on the active-slot partial-unique index
        # (retired rows are excluded by ``retired_generation IS NULL``).
        if generation.to_retire:
            session.flush()
        return HourRequirementController._create_slots(session, process_id, generation)

    @staticmethod
    def _preserve_and_retire(session: Session, generation: _GenerationPlan) -> None:
        """Revalidate the preserved slots and retire the removed unassigned ones."""
        number = generation.next_generation_number
        for requirement in generation.to_preserve:
            requirement.last_validated_generation = number
            session.add(requirement)
        for requirement in generation.to_retire:
            requirement.retired_generation = number
            requirement.status = HourRequirementStatus.STALE
            session.add(requirement)

    @staticmethod
    def _create_slots(
        session: Session, process_id: uuid.UUID, generation: _GenerationPlan
    ) -> list[HourRequirement]:
        """Insert the generation's new slots, in plan order."""
        number = generation.next_generation_number
        return [
            HourRequirementController._insert_slot(
                session,
                process_id,
                requirement_id,
                activity_id,
                position_index,
                hours,
                number,
            )
            for requirement_id, activity_id, position_index, hours in generation.to_create
        ]

    @staticmethod
    def _publish_generated(
        session: Session,
        process_id: uuid.UUID,
        plan: TeachingPlan,
        generation: _GenerationPlan,
        created: list[HourRequirement],
        live: list[HourRequirement],
    ) -> None:
        """Publish a committed generation on the process stream."""
        number = generation.next_generation_number
        HourRequirementController.publish_event(
            session,
            process_id=process_id,
            event_type=SseEventType.REQUIREMENTS_GENERATED,
            payload={
                "teaching_plan_id": str(plan.id),
                "generation_number": number,
                "created_count": len(created),
                "preserved_count": len(generation.to_preserve),
                "retired_count": len(generation.to_retire),
                "live_slot_count": len(live),
            },
        )

    # ── Reconciliation (plan §7.5, §9, §20.8) ────────────────────────────────

    @staticmethod
    def reconciliation_preview(
        session: Session, process_id: uuid.UUID
    ) -> RequirementReconciliationPreview:
        """Dry-run the next reconciliation without mutating any row (plan §7.5).

        Requires a reconcilable plan (STALE/RECONCILIATION_REQUIRED); reports the
        assigned-slot conflicts a subsequent ``reconcile`` would resolve alongside
        the regeneration's create/preserve/retire counts.
        """
        DomainController.get_process_or_404(session, process_id)
        plan = HourRequirementController._require_reconcilable_plan(session, process_id)
        generation = HourRequirementController._plan_generation(session, plan)
        FeasibilityWitnessService.require_intended_feasible(
            session, process_id, operation="preview requirement reconciliation"
        )
        return HourRequirementController._to_reconciliation_preview(generation)

    @staticmethod
    def reconcile(
        session: Session,
        process_id: uuid.UUID,
        current_user: UserModel,
        request: RequirementReconcileRequest,
    ) -> RequirementReconciliationResult:
        """Resolve assigned conflicts explicitly and regenerate (plan §7.5, §9).

        For every conflicting assigned slot the active assignment is released
        (soft-cancelled, so it stays visible and audited — never a silent
        delete, plan §3.11) and the old slot retired; a value change also creates
        a fresh replacement slot linked via ``superseded_by_requirement_id``
        (plan §20.8). The unassigned create/preserve/retire diff is applied as in
        a plain generation, and the plan advances to ``REQUIREMENTS_GENERATED``
        at the new generation number. ``expected_conflict_count`` guards against
        acting on a diverged preview (409).
        """
        DomainController.ensure_process_mutable(
            DomainController.get_process_or_404(session, process_id)
        )
        plan = HourRequirementController._require_reconcilable_plan(session, process_id)
        generation = HourRequirementController._reconcilable_generation(
            session, process_id, plan, request
        )
        number = generation.next_generation_number
        HourRequirementController._preserve_and_retire(session, generation)

        # Resolve each assigned conflict explicitly: release the assignment and
        # retire the old slot (plan §7.5, §9). The cancellation is audited so the
        # removal is never silent.
        released_ids = HourRequirementController._release_conflicts(
            session, process_id, generation, current_user, request.reason
        )

        # Flush retirements (unassigned + conflicts) before any insert so a
        # re-created position never collides with a retired row on the
        # active-slot partial-unique index.
        if generation.to_retire or generation.conflicts:
            session.flush()

        created = HourRequirementController._create_slots(
            session, process_id, generation
        )
        resolved = HourRequirementController._replace_conflicts(
            session, process_id, plan, generation, created
        )
        HourRequirementController._advance_plan(
            session, process_id, plan, number, "activate reconciled requirements"
        )
        HourRequirementController._audit_reconciled(
            session, process_id, current_user, plan, request.reason
        )
        session.commit()

        for requirement in created:
            session.refresh(requirement)
        live = HourRequirementController._live_requirements(session, process_id)
        result = HourRequirementController._reconciliation_result(
            generation, resolved, released_ids, created, live
        )
        HourRequirementController._publish_reconciled(
            session, process_id, plan.id, result, request.reason
        )
        return result

    @staticmethod
    def _reconcilable_generation(
        session: Session,
        process_id: uuid.UUID,
        plan: TeachingPlan,
        request: RequirementReconcileRequest,
    ) -> _GenerationPlan:
        """Plan the reconciliation, confirming the previewed conflict count.

        The count is checked before and again after the feasibility gate, which
        can change the plan's inputs (409 either way).
        """
        generation = HourRequirementController._plan_generation(session, plan)
        if request.expected_conflict_count != len(generation.conflicts):
            raise DomainHTTPException(
                status_code=status.HTTP_409_CONFLICT,
                code="hour_requirements.expected_conflict_s_reconcile_but_plan_now_has",
                message=f"Expected {request.expected_conflict_count} conflict(s) to reconcile but the plan now has {len(generation.conflicts)}; re-run reconciliation-preview and confirm the current count.",
                params={
                    "request_expected_conflict_count": request.expected_conflict_count,
                    "generation_conflicts_count": len(generation.conflicts),
                },
            )

        FeasibilityWitnessService.require_intended_feasible(
            session, process_id, operation="reconcile definitive requirements"
        )
        generation = HourRequirementController._plan_generation(session, plan)
        if request.expected_conflict_count != len(generation.conflicts):
            raise DomainHTTPException(
                status_code=status.HTTP_409_CONFLICT,
                code="hour_requirements.reconciliation_changed_during_feasibility_evaluation_re_run_re",
                message="The reconciliation changed during feasibility evaluation; re-run reconciliation-preview and confirm the current count.",
                params={},
            )
        return generation

    @staticmethod
    def _release_conflicts(
        session: Session,
        process_id: uuid.UUID,
        generation: _GenerationPlan,
        current_user: UserModel,
        reason: str,
    ) -> list[uuid.UUID]:
        """Release each conflict's assignment and retire its slot (audited)."""
        number = generation.next_generation_number
        released_ids: list[uuid.UUID] = []
        for conflict in generation.conflicts:
            assignment = conflict.assignment
            before = Assignment.model_validate(assignment.model_dump())
            assignment.status = AssignmentStatus.CANCELLED
            session.add(assignment)
            released_ids.append(assignment.id)
            requirement = conflict.requirement
            requirement.retired_generation = number
            requirement.status = HourRequirementStatus.STALE
            session.add(requirement)
            HourRequirementController.record_audit_event(
                session,
                process_id=process_id,
                current_user=current_user,
                event_type=AuditEventType.ASSIGNMENT_CANCELLED,
                entity_type="assignment",
                entity_id=assignment.id,
                before=before,
                after=assignment,
                reason=reason,
            )
        return released_ids

    @staticmethod
    def _replace_conflicts(
        session: Session,
        process_id: uuid.UUID,
        plan: TeachingPlan,
        generation: _GenerationPlan,
        created: list[HourRequirement],
    ) -> list[RequirementConflictDetail]:
        """Create the replacement slot of every value change; describe each conflict.

        Each replacement is appended to *created*.
        """
        number = generation.next_generation_number
        resolved: list[RequirementConflictDetail] = []
        for conflict in generation.conflicts:
            superseded_id: uuid.UUID | None = None
            if conflict.new_hours is not None:
                # Value change: the logical position lives on with new hours.
                replacement = HourRequirementController._insert_slot(
                    session,
                    process_id,
                    prospective_requirement_id(
                        plan.id,
                        number,
                        conflict.requirement.teaching_activity_id,
                        conflict.requirement.position_index,
                    ),
                    conflict.requirement.teaching_activity_id,
                    conflict.requirement.position_index,
                    conflict.new_hours,
                    number,
                )
                created.append(replacement)
                conflict.requirement.superseded_by_requirement_id = replacement.id
                session.add(conflict.requirement)
                superseded_id = replacement.id
            resolved.append(
                HourRequirementController._conflict_detail(conflict, superseded_id)
            )
        return resolved

    @staticmethod
    def _advance_plan(
        session: Session,
        process_id: uuid.UUID,
        plan: TeachingPlan,
        number: int,
        operation: str,
    ) -> None:
        """Advance the plan to the new generation and confirm it is feasible."""
        plan.current_generation_number = number
        plan.requirements_generated_at = datetime.now(tz=timezone.utc)
        TeachingPlanController.apply_status_transition(
            plan, TeachingPlanStatus.REQUIREMENTS_GENERATED
        )
        session.add(plan)
        session.flush()
        PlanReadinessGate.ensure_current_feasible(
            session, process_id, operation=operation
        )

    @staticmethod
    def _audit_reconciled(
        session: Session,
        process_id: uuid.UUID,
        current_user: UserModel,
        plan: TeachingPlan,
        reason: str,
    ) -> None:
        """Record the reconciliation's audit event on the plan."""
        HourRequirementController.record_audit_event(
            session,
            process_id=process_id,
            current_user=current_user,
            event_type=AuditEventType.REQUIREMENTS_RECONCILED,
            entity_type="teaching_plan",
            entity_id=plan.id,
            before=None,
            after=plan,
            reason=reason,
        )

    @staticmethod
    def _reconciliation_result(
        generation: _GenerationPlan,
        resolved: list[RequirementConflictDetail],
        released_ids: list[uuid.UUID],
        created: list[HourRequirement],
        live: list[HourRequirement],
    ) -> RequirementReconciliationResult:
        """Describe a committed reconciliation and the live slots after it."""
        return RequirementReconciliationResult(
            generation_number=generation.next_generation_number,
            resolved=resolved,
            resolved_count=len(resolved),
            released_assignment_ids=released_ids,
            created=[HourRequirementPublic.model_validate(r) for r in created],
            created_count=len(created),
            preserved_count=len(generation.to_preserve),
            retired_count=len(generation.to_retire),
            data=[HourRequirementPublic.model_validate(r) for r in live],
            count=len(live),
        )

    @staticmethod
    def _publish_reconciled(
        session: Session,
        process_id: uuid.UUID,
        plan_id: uuid.UUID,
        result: RequirementReconciliationResult,
        reason: str,
    ) -> None:
        """Publish a committed reconciliation on the process stream.

        A reconciliation released active assignments, so it is announced as its
        own event rather than a plain generation: the affected teachers' clients
        must refetch a selection they had already been granted (plan §9).
        """
        HourRequirementController.publish_event(
            session,
            process_id=process_id,
            event_type=SseEventType.REQUIREMENTS_RECONCILED,
            payload={
                "teaching_plan_id": str(plan_id),
                "generation_number": result.generation_number,
                "resolved_count": result.resolved_count,
                "released_assignment_ids": [
                    str(i) for i in result.released_assignment_ids
                ],
                "created_count": result.created_count,
                "preserved_count": result.preserved_count,
                "retired_count": result.retired_count,
                "live_slot_count": result.count,
                "reason": reason,
            },
        )

    # ── Internal helpers ─────────────────────────────────────────────────────

    @staticmethod
    def _plan_generation(session: Session, plan: TeachingPlan) -> _GenerationPlan:
        """Compute the deterministic generation diff (pure — no mutation).

        Shared by ``generation-preview`` and ``generate`` so the dry-run and the
        applied run can never diverge.
        """
        process_id = plan.assignment_process_id
        result = _GenerationPlan(
            next_generation_number=plan.current_generation_number + 1
        )

        target = HourRequirementController._target_slots(session, plan)

        # Current live slots (retired rows are already free), one per logical slot
        # (guaranteed by the active-slot partial-unique index).
        live = HourRequirementController._live_requirements(session, process_id)
        live_by_slot = {(r.teaching_activity_id, r.position_index): r for r in live}
        assignments = HourRequirementController._active_assignments_by_requirement(
            session, process_id
        )

        for slot in sorted(target, key=lambda s: (str(s[0]), s[1])):
            result.add_target(
                plan.id, slot, target[slot], live_by_slot.get(slot), assignments
            )

        for slot in sorted(live_by_slot, key=lambda s: (str(s[0]), s[1])):
            if slot in target:
                continue
            result.add_removed(live_by_slot[slot], assignments)

        return result

    @staticmethod
    def _target_slots(
        session: Session, plan: TeachingPlan
    ) -> dict[tuple[uuid.UUID, int], Decimal]:
        """Return the target hours of every teacher position of every live activity.

        Keyed by logical identity (activity, position), ordered by
        (activity id, index).
        """
        activities = session.exec(
            select(TeachingActivity)
            .where(TeachingActivity.teaching_plan_id == plan.id)
            .where(col(TeachingActivity.retired_at).is_(None))
            .order_by(col(TeachingActivity.id))
        ).all()
        target: dict[tuple[uuid.UUID, int], Decimal] = {}
        for activity in activities:
            for position in range(activity.required_teacher_count):
                target[(activity.id, position)] = (
                    activity.teacher_weekly_hours_per_position
                )
        return target

    @staticmethod
    def _to_preview(generation: _GenerationPlan) -> RequirementGenerationPreview:
        """Render a computed diff as the public preview schema."""
        return RequirementGenerationPreview(
            next_generation_number=generation.next_generation_number,
            to_create=[
                RequirementSlotPlan(
                    teaching_activity_id=activity_id,
                    position_index=position_index,
                    required_teacher_hours=hours,
                )
                for _, activity_id, position_index, hours in generation.to_create
            ],
            create_count=len(generation.to_create),
            preserve_ids=[r.id for r in generation.to_preserve],
            preserve_count=len(generation.to_preserve),
            retire_ids=[r.id for r in generation.to_retire],
            retire_count=len(generation.to_retire),
            conflict_ids=[c.requirement.id for c in generation.conflicts],
            conflict_count=len(generation.conflicts),
            requires_reconciliation=bool(generation.conflicts),
            is_noop=generation.is_noop,
        )

    @staticmethod
    def _to_reconciliation_preview(
        generation: _GenerationPlan,
    ) -> RequirementReconciliationPreview:
        """Render a computed diff as the public reconciliation preview schema."""
        return RequirementReconciliationPreview(
            next_generation_number=generation.next_generation_number,
            conflicts=[
                HourRequirementController._conflict_detail(conflict)
                for conflict in generation.conflicts
            ],
            conflict_count=len(generation.conflicts),
            create_count=len(generation.to_create),
            preserve_count=len(generation.to_preserve),
            retire_count=len(generation.to_retire),
            requires_reconciliation=bool(generation.conflicts),
            is_noop=generation.is_noop,
        )

    @staticmethod
    def _conflict_detail(
        conflict: _Conflict, superseded_id: uuid.UUID | None = None
    ) -> RequirementConflictDetail:
        """Render one conflict for a preview (no supersede) or a result."""
        return RequirementConflictDetail(
            requirement_id=conflict.requirement.id,
            teaching_activity_id=conflict.requirement.teaching_activity_id,
            position_index=conflict.requirement.position_index,
            resolution=conflict.resolution,
            current_required_teacher_hours=conflict.requirement.required_teacher_hours,
            new_required_teacher_hours=conflict.new_hours,
            assignment_id=conflict.assignment.id,
            process_teacher_id=conflict.assignment.process_teacher_id,
            superseded_by_requirement_id=superseded_id,
        )

    @staticmethod
    def _insert_slot(
        session: Session,
        process_id: uuid.UUID,
        requirement_id: uuid.UUID,
        activity_id: uuid.UUID,
        position_index: int,
        hours: Decimal,
        generation: int,
    ) -> HourRequirement:
        """Add one fresh AVAILABLE slot for a logical position (plan §20.8)."""
        requirement = HourRequirement(
            id=requirement_id,
            assignment_process_id=process_id,
            teaching_activity_id=activity_id,
            position_index=position_index,
            required_teacher_hours=hours,
            created_generation=generation,
            last_validated_generation=generation,
            status=HourRequirementStatus.AVAILABLE,
        )
        session.add(requirement)
        return requirement

    @staticmethod
    def _require_generatable_plan(
        session: Session, process_id: uuid.UUID
    ) -> TeachingPlan:
        """Return the process's plan, or 400 when it is missing or not generatable."""
        plan = session.exec(
            select(TeachingPlan).where(TeachingPlan.assignment_process_id == process_id)
        ).first()
        if plan is None:
            raise DomainHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="hour_requirements.process_has_no_teaching_plan_create_and_lock",
                message=f"Process {process_id} has no teaching plan; create and lock one before generating requirements.",
                params={"process_id": process_id},
            )
        if plan.status not in _GENERATABLE_PLAN_STATUSES:
            raise DomainHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="hour_requirements.teaching_plan_is_lock_plan_or_regenerate_stale",
                message=f"Teaching plan is {plan.status.value}; lock the plan (or regenerate a stale plan) before generating requirements (plan §7.5, §20.8).",
                params={"plan_status": plan.status.value},
            )
        return plan

    @staticmethod
    def _require_reconcilable_plan(
        session: Session, process_id: uuid.UUID
    ) -> TeachingPlan:
        """Return the process's plan, or 400 when it cannot be reconciled."""
        plan = session.exec(
            select(TeachingPlan).where(TeachingPlan.assignment_process_id == process_id)
        ).first()
        if plan is None:
            raise DomainHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="hour_requirements.process_has_no_teaching_plan_reconcile",
                message=f"Process {process_id} has no teaching plan to reconcile.",
                params={"process_id": process_id},
            )
        if plan.status not in _RECONCILABLE_PLAN_STATUSES:
            raise DomainHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="hour_requirements.teaching_plan_is_reconciliation_runs_only_on_stale",
                message=f"Teaching plan is {plan.status.value}; reconciliation runs only on a stale or reconciliation-required plan (plan §7.5, §9).",
                params={"plan_status": plan.status.value},
            )
        return plan

    @staticmethod
    def _live_requirements(
        session: Session, process_id: uuid.UUID
    ) -> list[HourRequirement]:
        """Live (non-retired) requirement slots, ordered by (activity, position)."""
        return list(
            session.exec(
                select(HourRequirement)
                .where(HourRequirement.assignment_process_id == process_id)
                .where(col(HourRequirement.retired_generation).is_(None))
                .order_by(
                    col(HourRequirement.teaching_activity_id),
                    col(HourRequirement.position_index),
                )
            ).all()
        )

    @staticmethod
    def _active_assignments_by_requirement(
        session: Session, process_id: uuid.UUID
    ) -> dict[uuid.UUID, Assignment]:
        """ACTIVE assignments of a process keyed by their requirement slot id.

        At most one ACTIVE assignment exists per slot (active partial-unique
        index), so the mapping is unambiguous.
        """
        rows = session.exec(
            select(Assignment)
            .where(Assignment.assignment_process_id == process_id)
            .where(Assignment.status == AssignmentStatus.ACTIVE)
        ).all()
        return {a.hour_requirement_id: a for a in rows}

    @staticmethod
    def _get_or_404(
        session: Session, process_id: uuid.UUID, requirement_id: uuid.UUID
    ) -> HourRequirement:
        DomainController.get_process_or_404(session, process_id)
        statement = select(HourRequirement).where(HourRequirement.id == requirement_id)
        requirement = session.exec(statement).first()
        if requirement is None or requirement.assignment_process_id != process_id:
            raise DomainHTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                code="hour_requirements.hourrequirement_not_found_process",
                message=f"HourRequirement {requirement_id} not found in process {process_id}.",
                params={"requirement_id": requirement_id, "process_id": process_id},
            )
        return requirement


def _hours_equal(left: Decimal, right: Decimal) -> bool:
    """Compare two hour values as canonical two-place decimals (plan §3.9)."""
    return quantize_hours(left) == quantize_hours(right)


__all__ = ["HourRequirementController"]
