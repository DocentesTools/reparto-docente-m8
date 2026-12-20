"""ProcessTeacher controller (teacher-per-process binding)."""

from __future__ import annotations

import uuid
from decimal import Decimal
from datetime import datetime, timezone

from fastapi import status
from fastapi_m8 import UserModel
from sqlmodel import Session, select

from reparto_service.core.errors import DomainHTTPException
from reparto_service.controllers.base import DomainController
from reparto_service.core.decimals import quantize_hours
from reparto_service.db_models.assignment_processes import AssignmentProcess
from reparto_service.db_models.process_teachers import (
    ProcessTeacher,
    ProcessTeacherCreate,
    ProcessTeacherExtraHoursUpdate,
    ProcessTeacherPublic,
    ProcessTeachersPublic,
    ProcessTeacherUpdate,
)
from reparto_service.db_models.teacher_profiles import TeacherProfile
from reparto_service.enums import AuditEventType, SseEventType
from reparto_service.services.calculations import AssignmentCalculationService
from reparto_service.services.feasibility_witnesses import (
    FeasibilityWitnessService,
    participant_change_affects_feasibility,
)
from reparto_service.services.sse import hours_string


class ProcessTeacherController(DomainController):
    """CRUD logic for teachers bound to one assignment process."""

    @staticmethod
    def list_process_teachers(
        session: Session, process_id: uuid.UUID
    ) -> ProcessTeachersPublic:
        DomainController.get_process_or_404(session, process_id)
        statement = select(ProcessTeacher).where(
            ProcessTeacher.assignment_process_id == process_id
        )
        items = list(session.exec(statement).all())
        return ProcessTeachersPublic(
            data=[ProcessTeacherPublic.model_validate(item) for item in items],
            count=len(items),
        )

    @staticmethod
    def get_process_teacher(
        session: Session, process_id: uuid.UUID, process_teacher_id: uuid.UUID
    ) -> ProcessTeacherPublic:
        process_teacher = ProcessTeacherController._get_or_404(
            session, process_id, process_teacher_id
        )
        return ProcessTeacherPublic.model_validate(process_teacher)

    @staticmethod
    def create_process_teacher(
        session: Session,
        process_id: uuid.UUID,
        current_user: UserModel,
        process_teacher_in: ProcessTeacherCreate,
    ) -> ProcessTeacherPublic:
        DomainController.ensure_process_mutable(
            DomainController.get_process_or_404(session, process_id)
        )
        DomainController.get_or_404(
            session, TeacherProfile, process_teacher_in.teacher_profile_id
        )
        if process_teacher_in.assignment_process_id != process_id:
            raise DomainHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="process_teachers.assignment_process_id_payload_does_not_match_url",
                message="assignment_process_id in the payload does not match the URL process_id.",
                params={},
            )
        process_teacher = ProcessTeacher.model_validate(process_teacher_in.model_dump())
        session.add(process_teacher)
        ProcessTeacherController.record_audit_event(
            session,
            process_id=process_id,
            current_user=current_user,
            event_type=AuditEventType.PROCESS_TEACHER_CREATED,
            entity_type="process_teacher",
            entity_id=process_teacher.id,
            before=None,
            after=process_teacher,
        )
        invalidated = FeasibilityWitnessService.invalidate(session, process_id)
        try:
            session.commit()
        except Exception as exc:
            session.rollback()
            raise DomainHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="process_teachers.could_not_create_process_teacher_binding_teacher_profile",
                message="Could not create process teacher: a binding for this teacher profile already exists in the process.",
                params={},
            ) from exc
        session.refresh(process_teacher)
        if invalidated:
            ProcessTeacherController.publish_feasibility_invalidated(
                session, process_id
            )
        return ProcessTeacherPublic.model_validate(process_teacher)

    @staticmethod
    def update_process_teacher(
        session: Session,
        process_id: uuid.UUID,
        process_teacher_id: uuid.UUID,
        process_teacher_in: ProcessTeacherUpdate,
        current_user: UserModel,
    ) -> ProcessTeacherPublic:
        process, process_teacher = ProcessTeacherController._get_for_update_or_404(
            session, process_id, process_teacher_id
        )
        DomainController.ensure_process_mutable(process)
        before = ProcessTeacher.model_validate(process_teacher.model_dump())
        process_teacher.sqlmodel_update(
            process_teacher_in.model_dump(exclude_unset=True)
        )
        session.add(process_teacher)
        ProcessTeacherController.record_audit_event(
            session,
            process_id=process_id,
            current_user=current_user,
            event_type=AuditEventType.PROCESS_TEACHER_UPDATED,
            entity_type="process_teacher",
            entity_id=process_teacher.id,
            before=before,
            after=process_teacher,
        )
        # The only participant path that can leave every solver input alone
        # (plan §20.25): this PATCH also carries the selection order and the
        # display metadata, and dropping a stored evaluation for those raised a
        # false *Not evaluated* in the middle of a meeting. Creation, removal
        # and the extra-hours action move an input by construction and stay
        # unconditional.
        invalidated = False
        if participant_change_affects_feasibility(before, process_teacher):
            invalidated = FeasibilityWitnessService.invalidate(session, process_id)
        session.commit()
        session.refresh(process_teacher)
        if invalidated:
            ProcessTeacherController.publish_feasibility_invalidated(
                session, process_id
            )
        return ProcessTeacherPublic.model_validate(process_teacher)

    @staticmethod
    def update_extra_hours(
        session: Session,
        process_id: uuid.UUID,
        process_teacher_id: uuid.UUID,
        payload: ProcessTeacherExtraHoursUpdate,
        current_user: UserModel,
    ) -> ProcessTeacherPublic:
        """Set authorized extra hours through the audited dedicated action.

        Enforces plan §3.8: the change carries a mandatory reason and an
        audit event, and a reduction is blocked when the new target would
        fall below the hours already assigned to the participant.
        """
        process, process_teacher = ProcessTeacherController._get_for_update_or_404(
            session, process_id, process_teacher_id
        )
        DomainController.ensure_process_mutable(process)
        ProcessTeacherController._ensure_target_covers_assigned(
            session, process_teacher, payload.extra_weekly_hours
        )
        before = ProcessTeacher.model_validate(process_teacher.model_dump())
        process_teacher.extra_weekly_hours = payload.extra_weekly_hours
        process_teacher.extra_hours_reason = payload.reason
        process_teacher.extra_hours_updated_by_user_id = uuid.UUID(str(current_user.id))
        process_teacher.extra_hours_updated_at = datetime.now(tz=timezone.utc)
        session.add(process_teacher)
        ProcessTeacherController.record_audit_event(
            session,
            process_id=process_id,
            current_user=current_user,
            event_type=AuditEventType.PROCESS_TEACHER_EXTRA_HOURS_UPDATED,
            entity_type="process_teacher",
            entity_id=process_teacher.id,
            before=before,
            after=process_teacher,
            reason=payload.reason,
        )
        invalidated = FeasibilityWitnessService.invalidate(session, process_id)
        session.commit()
        session.refresh(process_teacher)
        if invalidated:
            ProcessTeacherController.publish_feasibility_invalidated(
                session, process_id
            )
        ProcessTeacherController._publish_extra_hours(
            session, process_id, process_teacher
        )
        return ProcessTeacherPublic.model_validate(process_teacher)

    @staticmethod
    def _ensure_target_covers_assigned(
        session: Session,
        process_teacher: ProcessTeacher,
        extra_weekly_hours: Decimal,
    ) -> None:
        """Refuse extra hours whose target falls below the assigned hours (§3.8)."""
        new_target = quantize_hours(
            process_teacher.base_weekly_hours + extra_weekly_hours
        )
        assigned = AssignmentCalculationService.compute_participant_assigned_hours(
            session, process_teacher
        )
        if new_target < assigned:
            raise DomainHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="process_teachers.cannot_reduce_extra_hours_below_hours_already_assigned",
                message=f"Cannot reduce extra hours below the hours already assigned: new target {new_target} h < assigned {assigned} h.",
                params={"new_target": new_target, "assigned": assigned},
            )

    @staticmethod
    def _publish_extra_hours(
        session: Session, process_id: uuid.UUID, process_teacher: ProcessTeacher
    ) -> None:
        """Publish a participant's new extra hours on the process stream."""
        # Participant-scoped: only this teacher (and the head) ever sees the
        # figures — another teacher's target is never published (plan §20.25).
        # ``reason`` is carried for the head's tier alone; the projection strips
        # it from the teacher's own frame (plan §17), so it is safe to publish
        # once here rather than building two payloads at the emit site.
        ProcessTeacherController.publish_event(
            session,
            process_id=process_id,
            event_type=SseEventType.PARTICIPANT_EXTRA_HOURS_UPDATED,
            subject_process_teacher_id=process_teacher.id,
            payload={
                "process_teacher_id": str(process_teacher.id),
                "base_weekly_hours": hours_string(process_teacher.base_weekly_hours),
                "extra_weekly_hours": hours_string(process_teacher.extra_weekly_hours),
                "target_weekly_hours": hours_string(
                    process_teacher.target_weekly_hours
                ),
                "is_overloaded": process_teacher.extra_weekly_hours > 0,
                "reason": process_teacher.extra_hours_reason,
            },
        )

    @staticmethod
    def delete_process_teacher(
        session: Session,
        process_id: uuid.UUID,
        process_teacher_id: uuid.UUID,
        current_user: UserModel,
    ) -> ProcessTeacherPublic:
        process, process_teacher = ProcessTeacherController._get_for_update_or_404(
            session, process_id, process_teacher_id
        )
        DomainController.ensure_process_mutable(process)
        before = ProcessTeacher.model_validate(process_teacher.model_dump())
        session.delete(process_teacher)
        ProcessTeacherController.record_audit_event(
            session,
            process_id=process_id,
            current_user=current_user,
            event_type=AuditEventType.PROCESS_TEACHER_DELETED,
            entity_type="process_teacher",
            entity_id=process_teacher.id,
            before=before,
            after=None,
        )
        invalidated = FeasibilityWitnessService.invalidate(session, process_id)
        session.commit()
        if invalidated:
            ProcessTeacherController.publish_feasibility_invalidated(
                session, process_id
            )
        return ProcessTeacherPublic.model_validate(process_teacher)

    # ── Internal helpers ─────────────────────────────────────────────────────

    @staticmethod
    def _get_or_404(
        session: Session, process_id: uuid.UUID, process_teacher_id: uuid.UUID
    ) -> ProcessTeacher:
        DomainController.get_process_or_404(session, process_id)
        statement = select(ProcessTeacher).where(
            ProcessTeacher.id == process_teacher_id
        )
        process_teacher = session.exec(statement).first()
        if (
            process_teacher is None
            or process_teacher.assignment_process_id != process_id
        ):
            raise DomainHTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                code="process_teachers.processteacher_not_found_process",
                message=f"ProcessTeacher {process_teacher_id} not found in process {process_id}.",
                params={
                    "process_teacher_id": process_teacher_id,
                    "process_id": process_id,
                },
            )
        return process_teacher

    @staticmethod
    def _get_for_update_or_404(
        session: Session, process_id: uuid.UUID, process_teacher_id: uuid.UUID
    ) -> tuple[AssignmentProcess, ProcessTeacher]:
        """Return both the process and the process teacher in one shot.

        Update / delete paths need the process for the immutability
        check; this helper avoids two round-trips to the database.
        """
        process = DomainController.get_process_or_404(session, process_id)
        process_teacher = ProcessTeacherController._get_or_404(
            session, process_id, process_teacher_id
        )
        return process, process_teacher


__all__ = ["ProcessTeacherController"]
