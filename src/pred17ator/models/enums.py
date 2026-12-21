"""Enumerations — PlatformEnum, PostMode, RouteAction, SafetyActionEnum, CampaignStatus.

References:
    - PRD §Data Models
    - Doc #7 §9
"""

from __future__ import annotations

from enum import StrEnum


class PlatformEnum(StrEnum):
    """Supported publishing platforms (X-only)."""

    X = "x"


class PostMode(StrEnum):
    """X content format mode."""

    THREAD = "thread"
    SINGLE = "single"


class SafetyActionEnum(StrEnum):
    """Recommended content safety verdict."""

    APPROVE = "approve"
    REVISE = "revise"
    BLOCK = "block"


class CampaignStatus(StrEnum):
    """Lifecycle states of a campaign run."""

    RUNNING = "running"
    AWAITING_TOPIC = "awaiting_topic"
    AWAITING_REVIEW = "awaiting_review"
    APPROVED = "approved"
    PUBLISHED = "published"
    FAILED = "failed"
    CAPPED = "capped"
