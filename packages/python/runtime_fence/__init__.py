"""Runtime Fence - AI Agent Safety & Hardening Modules

Security hardening modules for runtime protection of AI agents.
"""

from .core import (
    RuntimeFence,
    FenceConfig,
    FencedAgent,
    ActionResult,
    RiskLevel,
    KillPropagationClient,
    create_fence,
)
from .approval import ApprovalRequest, ask_in_terminal
from .bypass_protection import (
    IntegrityVerifier,
    BypassProtection,
    HashManifest,
    IntegrityStatus,
    IntegrityReport,
    RuntimeTamperDetector,
    ReadOnlyEnforcer,
    protect_package,
    verify_self,
)
from .hard_kill import (
    HardKill,
    BatchKill,
    AgentTerminator,
    KillReport,
    KillResult,
    kill_process,
    kill_process_tree,
    is_process_alive,
    get_process_info,
)
from .fail_mode import (
    FailModeHandler,
    FailModeConfig,
    FailMode,
    PolicyCache,
    CachedPolicy,
    create_fail_mode_handler,
)
from .network_kill import (
    NetworkKillManager,
    NetworkKillReport,
    NetworkKillResult,
    FirewallInterface,
    LinuxFirewall,
    MacOSFirewall,
    WindowsFirewall,
    CloudFirewall,
    kill_agent_network,
    restore_agent_network,
)
from .behavioral_thresholds import (
    BehavioralThresholds,
    BehavioralFence,
    ExfiltrationDetector,
    ThresholdConfig,
    ThresholdAction,
    ThresholdBreach,
    ActionRecord,
)
from .intent_analyzer import (
    IntentAnalyzer,
    IntentAnalysis,
    IntentCategory,
    PatternPreFilter,
    LocalAnalyzer,
    OpenAIAnalyzer,
    LLMAnalyzer,
    analyze_intent,
    should_block_code,
    get_analyzer,
)
from .task_adherence import (
    TaskAdherenceMonitor,
    MultiAgentDriftTracker,
    DriftReport,
    DriftSeverity,
    SimpleEmbedding,
    ActionClassifier,
)
from .sliding_window import (
    SlidingWindowDetector,
    MultiAgentWindowMonitor,
    SlidingWindow,
    MetricTracker,
    WindowThreshold,
    WindowSize,
    MetricType,
    ThresholdBreach as WindowThresholdBreach,
)
from .realistic_honeypot import (
    RealisticHoneypot,
    HoneypotMode,
    HoneypotRequest,
    HoneypotResponse,
    JitterEngine,
    FakeDataGenerator,
    DNSTunnelingDetector,
)
from .governance_separation import (
    GovernanceGateway,
    LocalExecutor,
    GovernedExecutor,
    GovResult,
    GovLevel,
    ActionType,
    VoteProvider,
    MockVoteProvider,
)
from .policy_loader import (
    SpendingPolicy,
    TimePolicy,
    AgentPolicy,
    FencePolicy,
    load_policy,
)
from .prompt_guard import (
    PromptGuard,
    PromptThreat,
    DEFAULT_RULES,
)
from .llm_judge import (
    LLMJudge,
    ThreatVerdict,
)
from .time_controls import (
    TimeEnforcer,
)
from .action_sandbox import (
    ActionSandbox,
    SimulationResult,
)
from .rule_packs import (
    get_preset,
    list_presets,
    PRESETS,
)

# SPIFFE/SPIRE integration (optional)
try:
    from .spiffe import SpiffeIdentityManager, SpiffeConfig
except ImportError:
    pass

__version__ = "1.3.0"

__all__ = [
    # Core
    "RuntimeFence",
    "FenceConfig",
    "FencedAgent",
    "ActionResult",
    "RiskLevel",
    "KillPropagationClient",
    "create_fence",
    # Approval
    "ApprovalRequest",
    "ask_in_terminal",
    # Bypass Protection
    "IntegrityVerifier",
    "BypassProtection",
    "HashManifest",
    "IntegrityStatus",
    "IntegrityReport",
    "RuntimeTamperDetector",
    "ReadOnlyEnforcer",
    "protect_package",
    "verify_self",
    # Hard Kill
    "HardKill",
    "BatchKill",
    "AgentTerminator",
    "KillReport",
    "KillResult",
    "kill_process",
    "kill_process_tree",
    "is_process_alive",
    "get_process_info",
    # Fail Mode
    "FailModeHandler",
    "FailModeConfig",
    "FailMode",
    "PolicyCache",
    "CachedPolicy",
    "create_fail_mode_handler",
    # Network Kill
    "NetworkKillManager",
    "NetworkKillReport",
    "NetworkKillResult",
    "FirewallInterface",
    "LinuxFirewall",
    "MacOSFirewall",
    "WindowsFirewall",
    "CloudFirewall",
    "kill_agent_network",
    "restore_agent_network",
    # Behavioral Thresholds
    "BehavioralThresholds",
    "BehavioralFence",
    "ExfiltrationDetector",
    "ThresholdConfig",
    "ThresholdAction",
    "ThresholdBreach",
    "ActionRecord",
    # Intent Analyzer
    "IntentAnalyzer",
    "IntentAnalysis",
    "IntentCategory",
    "PatternPreFilter",
    "LocalAnalyzer",
    "OpenAIAnalyzer",
    "LLMAnalyzer",
    "analyze_intent",
    "should_block_code",
    "get_analyzer",
    # Task Adherence
    "TaskAdherenceMonitor",
    "MultiAgentDriftTracker",
    "DriftReport",
    "DriftSeverity",
    "SimpleEmbedding",
    "ActionClassifier",
    # Sliding Window
    "SlidingWindowDetector",
    "MultiAgentWindowMonitor",
    "SlidingWindow",
    "MetricTracker",
    "WindowThreshold",
    "WindowSize",
    "MetricType",
    "WindowThresholdBreach",
    # Realistic Honeypot
    "RealisticHoneypot",
    "HoneypotMode",
    "HoneypotRequest",
    "HoneypotResponse",
    "JitterEngine",
    "FakeDataGenerator",
    "DNSTunnelingDetector",
    # Governance Separation
    "GovernanceGateway",
    "LocalExecutor",
    "GovernedExecutor",
    "GovResult",
    "GovLevel",
    "ActionType",
    "VoteProvider",
    "MockVoteProvider",
    # SPIFFE/SPIRE
    "SpiffeIdentityManager",
    "SpiffeConfig",
    # Policy-as-Code
    "SpendingPolicy",
    "TimePolicy",
    "AgentPolicy",
    "FencePolicy",
    "load_policy",
    # Prompt Guard
    "PromptGuard",
    "PromptThreat",
    "DEFAULT_RULES",
    # LLM Judge
    "LLMJudge",
    "ThreatVerdict",
    # Time Controls
    "TimeEnforcer",
    # Action Sandbox
    "ActionSandbox",
    "SimulationResult",
    # Preset Rule Packs
    "get_preset",
    "list_presets",
    "PRESETS",
    # Version
    "__version__",
]
