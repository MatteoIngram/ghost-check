"""Vocabulary shared across the system: pipeline stages, statuses, event kinds."""

from __future__ import annotations

from enum import Enum


class Stage(str, Enum):
    """Ordered pipeline stages. Order matters: an application only moves forward."""

    APPLIED = "applied"
    ASSESSMENT = "assessment"              # online test, numerical/verbal, coding test, game-based
    VIDEO_INTERVIEW = "video_interview"    # HireVue, Sonru, recorded interviews
    PHONE_SCREEN = "phone_screen"          # recruiter / HR call
    FIRST_ROUND = "first_round"
    SECOND_ROUND = "second_round"
    CASE_STUDY = "case_study"              # take-home, case, modelling test
    ASSESSMENT_CENTRE = "assessment_centre"
    FINAL_ROUND = "final_round"            # incl. Superday, partner / MD round
    OFFER = "offer"


STAGE_ORDER: list[Stage] = list(Stage)

STAGE_LABELS: dict[Stage, str] = {
    Stage.APPLIED: "Applied",
    Stage.ASSESSMENT: "Online assessment",
    Stage.VIDEO_INTERVIEW: "Video interview",
    Stage.PHONE_SCREEN: "Phone screen",
    Stage.FIRST_ROUND: "First round",
    Stage.SECOND_ROUND: "Second round",
    Stage.CASE_STUDY: "Case study",
    Stage.ASSESSMENT_CENTRE: "Assessment centre",
    Stage.FINAL_ROUND: "Final round",
    Stage.OFFER: "Offer",
}


def stage_rank(stage: Stage | str) -> int:
    return STAGE_ORDER.index(Stage(stage))


def furthest(a: Stage | str, b: Stage | str) -> Stage:
    return Stage(a) if stage_rank(a) >= stage_rank(b) else Stage(b)


class Status(str, Enum):
    ACTIVE = "active"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"
    OFFER = "offer"
    PRESUMED_REJECTED = "presumed_rejected"


STATUS_LABELS: dict[Status, str] = {
    Status.ACTIVE: "Active",
    Status.REJECTED: "Rejected",
    Status.WITHDRAWN: "Withdrawn",
    Status.OFFER: "Offer",
    Status.PRESUMED_REJECTED: "Presumed rejected",
}

TERMINAL_STATUSES = {Status.REJECTED, Status.WITHDRAWN, Status.OFFER}


class Kind(str, Enum):
    """What an email means for an application."""

    PROGRESS = "progress"            # application received, or invited to a stage
    STATUS_UPDATE = "status_update"  # "still reviewing", "role on hold": company responded, no move
    REJECTION = "rejection"
    OFFER = "offer"
    WITHDRAWAL = "withdrawal"        # confirmation that the candidate withdrew
    NOISE = "noise"                  # job alerts, marketing, unrelated mail


# Kinds that count as "the company responded" for the silence model.
RESPONSE_KINDS = {Kind.PROGRESS, Kind.STATUS_UPDATE, Kind.REJECTION, Kind.OFFER}
