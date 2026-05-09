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
from .errors import (
    ERROR_CODES,
    BudgetExceededError,
    CheckpointReplayError,
    ContractViolation,
    CycleExhaustedError,
    ErrorEnvelope,
    HumanGateBypassError,
    LLMError,
    Pred17atorError,
    RateLimitError,
    SafetyBlockError,
    ToolError,
)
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
    "ERROR_CODES",
    "AnalyticsReport",
    "BudgetExceededError",
    "CheckpointReplayError",
    "Citation",
    "ContentId",
    "ContractViolation",
    "CostBreakdown",
    "CriticOutput",
    "CycleExhaustedError",
    "EngagementMetrics",
    "ErrorEnvelope",
    "HumanCheckpointDecision",
    "HumanGateBypassError",
    "IterationKey",
    "LLMError",
    "LangCode",
    "MediumAdaptation",
    "ModelId",
    "NextNode",
    "Platform",
    "Pred17atorError",
    "PublishReceipt",
    "PublishRequest",
    "PublisherOutput",
    "QualityBand",
    "RateLimitError",
    "ResearchBrief",
    "ResearchClaim",
    "RoutingDecision",
    "RubricScore",
    "SafetyAction",
    "SafetyBlockError",
    "SafetyFlag",
    "SafetyOutput",
    "ScoutOutput",
    "Severity",
    "StrictModel",
    "ThreadId",
    "ToolError",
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
