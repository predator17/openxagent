"""pred17ator.models — Pydantic v2 contracts and type aliases.

Re-exports all public names from sub-modules per Doc #7 Appendix A.
"""

from .analyst import AnalyticsReport, EngagementMetrics
from .base import (
    Citation,
    ContentId,
    CostBreakdown,
    IterationKey,
    LangCode,
    ModelId,
    NextNode,
    Platform,
    QualityBand,
    SafetyAction,
    Severity,
    StrictModel,
    ThreadId,
    TraceMetadata,
    UTCDatetime,
    VersionedModel,
    evolve,
)
from .critic import CriticOutput, RubricScore
from .errors import ErrorEnvelope
from .publisher import PublisherOutput, PublishReceipt, PublishRequest
from .research import ResearchBrief, ResearchClaim
from .routing import RoutingDecision
from .safety import SafetyFlag, SafetyOutput
from .scout import ScoutOutput, TopicProposal, TrendSignal
from .user import HumanCheckpointDecision, UserFeedback
from .visual import VisualAsset, VisualOutput
from .writer import (
    MediumAdaptation,
    WeChatAdaptation,
    WriterOutput,
    XThreadAdaptation,
)

__all__ = [
    "AnalyticsReport",
    "Citation",
    "ContentId",
    "CostBreakdown",
    "CriticOutput",
    "EngagementMetrics",
    "ErrorEnvelope",
    "HumanCheckpointDecision",
    "IterationKey",
    "LangCode",
    "MediumAdaptation",
    "ModelId",
    "NextNode",
    "Platform",
    "PublishReceipt",
    "PublishRequest",
    "PublisherOutput",
    "QualityBand",
    "ResearchBrief",
    "ResearchClaim",
    "RoutingDecision",
    "RubricScore",
    "SafetyAction",
    "SafetyFlag",
    "SafetyOutput",
    "ScoutOutput",
    "Severity",
    "StrictModel",
    "ThreadId",
    "TopicProposal",
    "TraceMetadata",
    "TrendSignal",
    "UTCDatetime",
    "UserFeedback",
    "VersionedModel",
    "VisualAsset",
    "VisualOutput",
    "WeChatAdaptation",
    "WriterOutput",
    "XThreadAdaptation",
    "evolve",
]
