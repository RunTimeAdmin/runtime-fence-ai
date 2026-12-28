"""
Runtime Fence - Local Agent Wrapper
Wraps any AI agent so all actions pass through the fence first.
"""

import os
import json
import time
import logging
import inspect
import math
import threading
from typing import Any, Callable, Dict, Optional, Sequence, Union
from functools import wraps
from dataclasses import dataclass, field
from enum import Enum
from collections import defaultdict, deque

from .action_sandbox import ActionSandbox
from .approval import ApprovalRequest, Approver, refusal
from .behavioral_thresholds import BehavioralThresholds, ExfiltrationDetector
from .fail_mode import FailModeHandler, FailModeConfig, FailMode
from .intent_analyzer import IntentAnalyzer
from .llm_judge import LLMJudge
from .policy_loader import (
    SequenceStep, allowlist_match, blocklist_match, check_pattern, load_policy
)
from .prompt_guard import PromptGuard
from .rule_packs import PRESETS, get_preset
from .sliding_window import SlidingWindowDetector
from .time_controls import TimeEnforcer


class _RateLimiter:
    """Simple token-bucket rate limiter for validate() calls."""
    def __init__(self, max_per_second: int = 100):
        self._max = max_per_second
        self._counts: dict = defaultdict(list)  # agent_id -> [timestamps]

    def allow(self, agent_id: str) -> bool:
        now = time.time()
        # Prune old entries
        self._counts[agent_id] = [
            t for t in self._counts[agent_id] if now - t < 1.0
        ]
        if len(self._counts[agent_id]) >= self._max:
            return False
        self._counts[agent_id].append(now)
        return True


logger = logging.getLogger("runtime_fence")


def _one_line(record: logging.LogRecord) -> bool:
    """Escape line breaks and the like, so a target can't fake a log line."""
    record.msg = "".join(
        c if c.isprintable() else ascii(c)[1:-1] for c in record.getMessage()
    )
    record.args = ()
    return True


logger.addFilter(_one_line)

DEFAULT_API_URL = "http://localhost:3001"


class RiskLevel(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class KillPropagationClient:
    """WebSocket client for receiving distributed kill signals."""

    def __init__(
        self,
        api_url: str,
        agent_id: str,
        on_kill_callback: Callable[[str], None],
        api_key: Optional[str] = None
    ):
        """
        Initialize the kill propagation client.

        Args:
            api_url: Base URL of the Runtime Fence API
            agent_id: Unique identifier for this agent instance
            on_kill_callback: Function called when kill signal received
            api_key: API key of the user who registered the agent
        """
        self._ws_url = api_url.replace(
            'http://', 'ws://'
        ).replace('https://', 'wss://')
        self._agent_id = agent_id
        self._on_kill = on_kill_callback
        self._api_key = api_key
        self._ws = None
        self._running = False
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        """Start the WebSocket listener in a background thread."""
        self._running = True
        self._thread = threading.Thread(target=self._listen_loop, daemon=True)
        self._thread.start()

    def _listen_loop(self) -> None:
        """Reconnecting WebSocket listener with exponential backoff."""
        try:
            import websocket  # websocket-client package
        except ImportError:
            logger.warning(
                "websocket-client not installed — kill propagation disabled. "
                "Install with: pip install websocket-client"
            )
            return

        reconnect_delay = 5  # Start with 5 seconds
        max_reconnect_delay = 60  # Cap at 60 seconds

        while self._running:
            try:
                self._ws = websocket.WebSocketApp(
                    self._ws_url,
                    on_open=self._on_open,
                    on_message=self._on_message,
                    on_error=self._on_error,
                    on_close=self._on_close,
                )
                self._ws.run_forever(ping_interval=30, ping_timeout=10)
            except Exception as e:
                logger.warning(f"WebSocket connection failed: {e}")

            if self._running:
                logger.info(f"Reconnecting in {reconnect_delay} seconds...")
                time.sleep(reconnect_delay)
                reconnect_delay = min(reconnect_delay * 2, max_reconnect_delay)

    def _on_open(self, ws) -> None:
        """Register this agent instance with the server."""
        ws.send(json.dumps({
            'type': 'register',
            'agent_id': self._agent_id,
            'token': self._api_key,
        }))
        logger.info(
            f"WebSocket: Registering agent {self._agent_id}"
        )

    def _on_message(self, ws, message: str) -> None:
        """Handle incoming WebSocket messages."""
        try:
            msg = json.loads(message)
            if msg.get('type') == 'kill':
                target = msg.get('agent_id')
                # Accept if global kill (target=None) or targeted at this agent
                if target is None or target == self._agent_id:
                    reason = msg.get('reason', 'Remote kill')
                    logger.critical(f"REMOTE KILL RECEIVED: {reason}")
                    self._on_kill(reason)
                    # Acknowledge receipt
                    ws.send(json.dumps({
                        'type': 'ack_kill',
                        'agent_id': self._agent_id,
                    }))
            elif msg.get('type') == 'registered':
                logger.info("WebSocket: Server confirmed registration")
            elif msg.get('type') == 'error':
                logger.warning(
                    f"No remote kills, the server refused: {msg.get('message')}"
                )
        except json.JSONDecodeError:
            logger.warning(f"WebSocket: Received invalid JSON: {message}")
        except Exception as e:
            logger.warning(f"WebSocket: Error handling message: {e}")

    def _on_error(self, ws, error) -> None:
        """Handle WebSocket errors."""
        logger.debug(f"WebSocket error: {error}")

    def _on_close(self, ws, close_status_code: int, close_msg: str) -> None:
        """Handle WebSocket connection close."""
        logger.debug(f"WebSocket closed: {close_status_code} - {close_msg}")

    def stop(self) -> None:
        """Stop the WebSocket listener."""
        self._running = False
        if self._ws:
            self._ws.close()


@dataclass
class FenceConfig:
    """Configuration for the Runtime Fence wrapper."""
    agent_id: str
    api_url: str = DEFAULT_API_URL
    api_key: Optional[str] = None
    spending_limit: float = 1000.0
    blocked_actions: list = field(default_factory=list)
    blocked_targets: list = field(default_factory=list)
    risk_threshold: RiskLevel = RiskLevel.HIGH
    auto_kill_on_critical: bool = True
    log_all_actions: bool = True
    # Skip API calls, local validation only. None means offline unless an
    # api_key or a non-default api_url is set.
    offline_mode: Optional[bool] = None
    reset_token: str = ""  # Optional token required for reset() authorization
    fail_mode: str = "closed"  # "closed", "cached", or "open"
    # Security module toggles
    enable_behavioral: bool = True
    # Off by default (requires LLM API key)
    enable_intent_analysis: bool = False
    enable_sliding_window: bool = True
    # Prompt injection detection
    enable_prompt_guard: bool = True
    # LLM-as-Judge escalation (off by default, requires API key)
    enable_llm_judge: bool = False
    llm_provider: str = "auto"     # "anthropic", "openai", or "auto"
    llm_model: str = ""            # Model override (empty = default)
    # SPIFFE/SPIRE identity configuration
    spiffe_enabled: bool = False
    spiffe_workload_api: str = ""
    spiffe_trust_domain: str = "runtime-fence.local"
    # Policy-as-code YAML path
    policy_path: str = ""
    # Preset security rule pack name
    preset: str = ""
    # Time-bound access controls (direct config, no YAML needed)
    active_hours: list = None  # [start_hour, end_hour]
    active_days: list = None   # ["mon", "tue", ...]
    timezone: str = "UTC"
    cooldown_seconds: float = 0.0
    # Action simulation sandbox config
    enable_sandbox: bool = True
    allowed_domains: list = None
    blocked_domains: list = None
    max_data_bytes: int = 10_000_000
    # Actions a person has to approve, one call at a time
    ask_actions: list = field(default_factory=list)
    approver: Optional[Approver] = None  # None refuses every ask_action
    approval_timeout: float = 300.0  # seconds to wait for an answer
    # Refuse nothing, and mark and log what would have been refused. kill()
    # still stops the agent. A policy file can't turn it on.
    log_only: bool = False

    def __post_init__(self):
        if not isinstance(self.log_only, bool):
            raise ValueError("log_only must be True or False")
        if isinstance(self.ask_actions, str):
            raise ValueError("ask_actions must be a list")
        if self.approver is not None and not callable(self.approver):
            raise ValueError("approver must be a function")
        if not 0 < self.approval_timeout <= threading.TIMEOUT_MAX:
            raise ValueError("approval_timeout must be a number over 0")
        if self.offline_mode is None:
            self.offline_mode = (
                not self.api_key and self.api_url == DEFAULT_API_URL
            )
        # shortcut: a kill on the server can arrive as an ordinary refusal,
        # which log_only would let through. Have the API mark its kills if
        # someone needs both.
        if self.log_only and not self.offline_mode:
            raise ValueError("log_only works in offline mode only")


@dataclass
class ActionResult:
    """Result of an action attempt."""
    allowed: bool
    action: str
    target: str
    risk_score: int
    risk_level: RiskLevel
    reasons: list
    timestamp: float
    would_block: bool = False  # log_only let through what a rule refuses


def _action_name(name: str) -> str:
    return name.strip().lower()


class RuntimeFence:
    """
    The fence that wraps around your AI agent.
    All actions must pass through here before reaching the outside world.
    """

    def __init__(self, config: FenceConfig):
        self.config = config
        self.killed = False
        self.action_log: deque[ActionResult] = deque(maxlen=10_000)
        self.total_spent = 0.0
        self._would_block_count = 0
        # Names of the sequence rules whose first step has happened. In
        # memory, for every agent behind this fence.
        self._sequences_started: set[str] = set()
        # shortcut: spend history is in memory, so max_daily and max_weekly
        # restart with the process. Persist it before relying on them across
        # restarts.
        self._spend_log: list[tuple[float, str, float]] = []
        self._spend_lock = threading.Lock()
        for pattern in config.blocked_targets:
            check_pattern(pattern)
        self._policy = self._load_policy()
        self._apply_policy()
        logger.info(f"Runtime Fence initialized for agent: {config.agent_id}")
        if config.log_only:
            logger.warning("Log-only mode: nothing is refused until a kill")
        
        # Initialize fail-mode handler
        mode_map = {
            "closed": FailMode.CLOSED,
            "cached": FailMode.CACHED,
            "open": FailMode.OPEN
        }
        self._fail_handler = FailModeHandler(FailModeConfig(
            mode=mode_map.get(config.fail_mode.lower(), FailMode.CLOSED),
            cache_ttl_seconds=300,
        ))

        # Initialize security modules
        self._behavioral = None
        self._exfiltration = None
        self._intent_analyzer = None
        self._sliding_window = None

        if self.config.enable_behavioral:
            try:
                self._behavioral = BehavioralThresholds()
                self._exfiltration = ExfiltrationDetector()
                logger.info("Behavioral thresholds module loaded")
            except Exception as e:
                logger.warning(f"Behavioral thresholds unavailable: {e}")

        if self.config.enable_intent_analysis:
            try:
                # Local-only by default
                self._intent_analyzer = IntentAnalyzer(use_llm=False)
                logger.info("Intent analyzer module loaded")
            except Exception as e:
                logger.warning(f"Intent analyzer unavailable: {e}")

        if self.config.enable_sliding_window:
            try:
                self._sliding_window = SlidingWindowDetector(
                    agent_id=self.config.agent_id
                )
                logger.info("Sliding window detector loaded")
            except Exception as e:
                logger.warning(f"Sliding window unavailable: {e}")

        # Initialize prompt injection detection
        self._prompt_guard = None
        if self.config.enable_prompt_guard:
            custom_patterns = (
                self._policy.custom_prompt_patterns if self._policy else []
            )
            self._prompt_guard = PromptGuard(custom_patterns=custom_patterns)
            logger.info(
                f"Prompt injection guard enabled "
                f"({len(custom_patterns)} custom patterns)"
            )

        # LLM-as-Judge escalation
        self._llm_judge = None
        if self.config.enable_llm_judge:
            self._llm_judge = LLMJudge(
                provider=self.config.llm_provider,
                model=self.config.llm_model or None,
            )
            if self._llm_judge.is_available:
                logger.info("LLM Judge enabled")
            else:
                logger.debug(
                    "LLM Judge configured but no API key available"
                )
                self._llm_judge = None

        # Action simulation sandbox
        self._sandbox = None
        if self.config.enable_sandbox:
            self._sandbox = ActionSandbox(
                allowed_domains=self.config.allowed_domains,
                blocked_domains=self.config.blocked_domains,
                max_data_bytes=self.config.max_data_bytes,
            )
            logger.info("Action simulation sandbox enabled")

        # Initialize SPIFFE identity manager if enabled
        self._spiffe = None
        if self.config.spiffe_enabled:
            try:
                from .spiffe import SpiffeIdentityManager, SpiffeConfig
                spiffe_config = SpiffeConfig(
                    enabled=True,
                    workload_api_addr=self.config.spiffe_workload_api,
                    trust_domain=self.config.spiffe_trust_domain,
                )
                self._spiffe = SpiffeIdentityManager(spiffe_config)
                logger.info("SPIFFE identity manager loaded")
            except Exception as e:
                logger.warning(f"SPIFFE integration unavailable: {e}")
                self._spiffe = None

        # Pre-load sentence-transformers model asynchronously
        if self.config.enable_sliding_window or self.config.enable_behavioral:
            try:
                from .task_adherence import (
                    _get_sentence_model, SENTENCE_TRANSFORMERS_AVAILABLE
                )
                if SENTENCE_TRANSFORMERS_AVAILABLE:
                    threading.Thread(
                        target=_get_sentence_model,
                        daemon=True,
                        name="sentence-model-preload"
                    ).start()
                    logger.debug(
                        "Sentence-transformers model preloading in background"
                    )
            except ImportError:
                pass

        # Time-bound access controls. Every one that applies must agree.
        self._time_enforcers: list[TimeEnforcer] = []
        if (
            self.config.active_hours is not None
            or self.config.active_days is not None
            or self.config.cooldown_seconds > 0
        ):
            self._time_enforcers.append(TimeEnforcer(
                active_hours=self.config.active_hours,
                active_days=self.config.active_days,
                tz=self.config.timezone,
                cooldown_seconds=self.config.cooldown_seconds,
            ))
        self._agent_time_enforcers: dict[str, TimeEnforcer] = {}
        if self._policy:
            if self._policy.time_controls:
                self._time_enforcers.append(
                    TimeEnforcer.from_policy(self._policy.time_controls)
                )
            for agent_id, agent_policy in self._policy.agents.items():
                if agent_policy.time_controls:
                    self._agent_time_enforcers[agent_id] = (
                        TimeEnforcer.from_policy(agent_policy.time_controls)
                    )

        # Initialize rate limiter
        self._rate_limiter = _RateLimiter(max_per_second=100)

        # Start kill propagation listener for distributed kills
        self._kill_propagation: Optional[KillPropagationClient] = None
        if self.config.api_url and not self.config.offline_mode:
            try:
                self._kill_propagation = KillPropagationClient(
                    api_url=self.config.api_url,
                    agent_id=self.config.agent_id,
                    on_kill_callback=self._remote_kill_received,
                    api_key=self.config.api_key,
                )
                self._kill_propagation.start()
            except Exception as e:
                logger.warning(f"Failed to start kill propagation: {e}")

    def _load_policy(self):
        """Load the YAML policy, or else the preset. None if neither is set."""
        preset = None
        if self.config.preset:
            preset = get_preset(self.config.preset)
            if preset is None:
                raise ValueError(
                    f"Unknown preset '{self.config.preset}'. "
                    f"Available: {', '.join(PRESETS)}"
                )
            logger.info(f"Loaded preset: {self.config.preset}")

        yaml_policy = load_policy(self.config.policy_path or None)
        if yaml_policy and preset:
            logger.warning(
                f"YAML policy replaces preset '{self.config.preset}'"
            )
        return yaml_policy or preset

    def _apply_policy(self) -> None:
        """Turn modules on or off as the policy asks.

        Protections that default to on stay on only if both the config and
        the policy want them. Intent analysis defaults to off, so either one
        can turn it on.
        """
        p = self._policy
        if not p:
            return
        c = self.config
        c.enable_behavioral = c.enable_behavioral and p.enable_behavioral
        c.enable_sliding_window = (
            c.enable_sliding_window and p.enable_sliding_window
        )
        c.enable_prompt_guard = (
            c.enable_prompt_guard
            and p.enable_prompt_guard
            and p.prompt_rules_enabled
        )
        c.enable_intent_analysis = (
            c.enable_intent_analysis or p.enable_intent_analysis
        )

    def _policy_spending_breach(
        self, agent_id: str, amount: float
    ) -> Optional[str]:
        """Return the policy spending limit this amount would break, if any.

        An agent's own spending block replaces the global one and counts only
        that agent. The global one counts every agent behind this fence.
        """
        agent_policy = self._policy_for(agent_id)
        own = agent_policy.spending if agent_policy else None
        limits = own or self._policy.spending
        if not limits:
            return None

        if limits.max_per_action is not None and amount > limits.max_per_action:
            return f"max_per_action ({limits.max_per_action})"

        now = time.time()
        day, week = 86_400, 7 * 86_400
        entries = [
            e for e in self._spend_log if not own or e[1] == agent_id
        ]
        for name, limit, window in (
            ("max_daily", limits.max_daily, day),
            ("max_weekly", limits.max_weekly, week),
        ):
            spent = sum(e[2] for e in entries if now - e[0] < window)
            if limit is not None and spent + amount > limit:
                return f"{name} ({limit})"
        return None

    def _policy_for(self, agent_id: str):
        """Per-agent policy, falling back to the one named 'default'."""
        agents = self._policy.agents
        return agents.get(agent_id) or agents.get("default")

    def _remote_kill_received(self, reason: str) -> None:
        """Handle kill signal received from remote server."""
        logger.critical(f"REMOTE KILL APPLIED: {reason}")
        self.killed = True

    def validate(
        self,
        action: str,
        target: Union[str, Sequence[str]],
        amount: float = 0.0,
        context: Dict = None,
        metadata: Dict = None
    ) -> ActionResult:
        """
        Validate an action before allowing it through the fence.
        Returns ActionResult with allowed=True/False.

        Pass several targets (a copy's source and destination, say) as a
        list. One blocked target blocks the action, and with an allowlist
        every target must be on it.

        With log_only, what a rule refuses comes back with allowed=True and
        would_block=True.
        """
        targets = [target] if isinstance(target, str) else list(target)
        result = self._evaluate(action, targets, amount, context, metadata)
        if self.config.log_only and not result.allowed and not self.killed:
            result.allowed = result.would_block = True
            self._would_block_count += 1
            if not result.reasons:
                result.reasons.append(f"Risk score {result.risk_score}")
            logger.warning(
                f"[WOULD BLOCK] {action!r} -> {result.target!r}: "
                f"{'; '.join(result.reasons)}"
            )
        if result.allowed:
            self._sequences_started.update(self._first_steps(action, targets))
        if self.config.log_all_actions:
            self.action_log.append(result)
            logger.info(
                f"[{'ALLOWED' if result.allowed else 'BLOCKED'}] "
                f"{action} -> {result.target} (risk: {result.risk_score})"
            )
        return result

    def _evaluate(
        self,
        action: str,
        targets: Sequence[str],
        amount: float,
        context: Optional[Dict],
        metadata: Optional[Dict]
    ) -> ActionResult:
        """Run every check for one action."""
        target = ", ".join(targets)
        # "Delete " must not get past a rule for "delete". Allowlists and the
        # API still see the name as given, which can only refuse more.
        action_name = _action_name(action)

        # Rate limiting check
        agent_id = (metadata or {}).get("agent_id", self.config.agent_id)
        if not self._rate_limiter.allow(agent_id):
            logger.warning(f"Rate limit exceeded for agent {agent_id}")
            return ActionResult(
                allowed=False,
                action=action,
                target=target,
                risk_score=100,
                risk_level=RiskLevel.CRITICAL,
                reasons=["Rate limit exceeded"],
                timestamp=time.time()
            )

        if self.killed:
            return ActionResult(
                allowed=False,
                action=action,
                target=target,
                risk_score=100,
                risk_level=RiskLevel.CRITICAL,
                reasons=["Agent has been killed - all actions blocked"],
                timestamp=time.time()
            )

        # Time-bound access check
        agent_enforcer = None
        if self._policy:
            name = agent_id if agent_id in self._policy.agents else "default"
            agent_enforcer = self._agent_time_enforcers.get(name)
        for time_enforcer in (*self._time_enforcers, agent_enforcer):
            if time_enforcer is None:
                continue
            allowed_time, reason = time_enforcer.check_allowed(agent_id)
            if not allowed_time:
                logger.warning(f"Time control blocked: {reason}")
                return ActionResult(
                    allowed=False,
                    action=action,
                    target=target,
                    risk_score=100,
                    risk_level=RiskLevel.CRITICAL,
                    reasons=[f"Time restriction: {reason}"],
                    timestamp=time.time()
                )

        # Initialize risk score before prompt scan
        reasons = []
        risk_score = 0
        # Set when an explicit rule says no (a block list match, an
        # allowlist miss or a spend over the limit). It blocks the action
        # whatever the risk threshold is, without changing the score.
        hard_block = False
        # Sequence rules that want a person to decide
        questions = []

        # A negative or NaN amount would slip past every spending check
        if not (math.isfinite(amount) and amount >= 0):
            return ActionResult(
                allowed=False,
                action=action,
                target=target,
                risk_score=100,
                risk_level=RiskLevel.CRITICAL,
                reasons=[f"Invalid amount: {amount}"],
                timestamp=time.time()
            )

        # Prompt injection scan
        prompt_threats = []
        if self._prompt_guard:
            scan_text = f"{action} {target}"
            if metadata and isinstance(metadata, dict):
                if "code" in metadata:
                    scan_text += f" {metadata['code']}"
                if "prompt" in metadata:
                    scan_text += f" {metadata['prompt']}"
                if "input" in metadata:
                    scan_text += f" {metadata['input']}"

            prompt_threats = self._prompt_guard.scan(scan_text)
            if prompt_threats:
                max_threat = prompt_threats[0]
                if max_threat.risk_score >= 80:
                    self._auto_kill(max_threat.risk_score)
                    return ActionResult(
                        allowed=False,
                        action=action,
                        target=target,
                        risk_score=max_threat.risk_score,
                        risk_level=(
                            RiskLevel.CRITICAL
                            if max_threat.risk_score >= 90
                            else RiskLevel.HIGH
                        ),
                        reasons=[
                            f"Prompt injection detected: "
                            f"{max_threat.category}/"
                            f"{max_threat.pattern_name}"
                        ],
                        timestamp=time.time(),
                    )
                else:
                    # Below block threshold but elevate risk
                    risk_score = max(
                        risk_score, max_threat.risk_score
                    )

        # LLM Judge escalation for ambiguous inputs
        if self._llm_judge and prompt_threats:
            max_threat = prompt_threats[0]
            # Escalate medium-risk (50-79) to LLM for second opinion
            if 50 <= max_threat.risk_score < 80:
                context = (
                    f"Action: {action}, "
                    f"Target: {target}, "
                    f"Agent: {agent_id}"
                )
                verdict = self._llm_judge.classify(scan_text, context)
                if verdict and verdict.is_threat:
                    log_msg = (
                        f"LLM Judge confirmed threat: "
                        f"{verdict.category} "
                        f"(risk: {verdict.risk_score})"
                    )
                    logger.warning(log_msg)
                    self._auto_kill(verdict.risk_score)
                    return ActionResult(
                        allowed=False,
                        action=action,
                        target=target,
                        risk_score=verdict.risk_score,
                        risk_level=(
                            RiskLevel.CRITICAL
                            if verdict.risk_score >= 90
                            else RiskLevel.HIGH
                        ),
                        reasons=[
                            f"LLM analysis confirmed: "
                            f"{verdict.category} — "
                            f"{verdict.reasoning}"
                        ],
                        timestamp=time.time(),
                    )
                elif verdict and not verdict.is_threat:
                    logger.info(
                        f"LLM Judge cleared input "
                        f"(confidence: {verdict.confidence})"
                    )
                    # LLM says safe — don't elevate risk from regex

        # Action simulation (dry run)
        for item in targets if self._sandbox else ():
            sim_result = self._sandbox.simulate(action_name, item, metadata)
            if not sim_result.safe:
                logger.warning(f"Sandbox blocked: {sim_result.blocked_reason}")
                self._auto_kill(max(sim_result.risk_score, 90))
                return ActionResult(
                    allowed=False,
                    action=action,
                    target=target,
                    risk_score=max(sim_result.risk_score, 90),
                    risk_level=RiskLevel.CRITICAL,
                    reasons=[f"Simulation blocked: {sim_result.blocked_reason}"],
                    timestamp=time.time()
                )
            risk_score = max(risk_score, sim_result.risk_score)
            for warning in sim_result.warnings:
                logger.debug(f"Sandbox warning: {warning}")

        # Local checks (fast)

        # Check blocked actions
        if self._is_blocked(self.config.blocked_actions, action):
            reasons.append(f"Action '{action}' is blocked")
            risk_score += 50
            hard_block = True

        # Check blocked targets
        if self._hits_any(self.config.blocked_targets, targets):
            reasons.append(f"Target '{target}' is blocked")
            risk_score += 50
            hard_block = True

        # Check policy rules
        if self._policy:
            p = self._policy
            agent_policy = self._policy_for(agent_id)

            if self._is_blocked(p.blocked_actions, action):
                reasons.append(f"Action '{action}' blocked by policy")
                risk_score += 50
                hard_block = True

            if p.allowed_actions is not None and action not in p.allowed_actions:
                reasons.append(f"Action '{action}' not in policy allowlist")
                risk_score += 50
                hard_block = True

            matched = [
                pattern for pattern in p.blocked_targets
                if self._hits_any([pattern], targets)
            ]
            if matched:
                reasons.extend(
                    f"Target blocked by policy: {m}" for m in matched
                )
                risk_score += 50
                hard_block = True

            if not self._all_allowed(p.allowed_targets, targets):
                reasons.append("Target not in policy allowlist")
                risk_score += 50
                hard_block = True

            refusals, questions = self._sequence_rules(action, targets)
            if refusals:
                reasons.extend(refusals)
                risk_score += 50
                hard_block = True

            # Agent rules apply on top of the global ones
            if agent_policy:
                if (
                    agent_policy.allowed_actions is not None
                    and action not in agent_policy.allowed_actions
                ):
                    reasons.append(
                        f"Action not in allowlist for agent {agent_id}"
                    )
                    risk_score += 90
                    hard_block = True

                if self._is_blocked(agent_policy.blocked_actions or [], action):
                    reasons.append(
                        f"Action blocked for agent {agent_id} by policy"
                    )
                    risk_score += 50
                    hard_block = True

                for pattern in agent_policy.blocked_targets or []:
                    if self._hits_any([pattern], targets):
                        reasons.append(
                            f"Target blocked for agent {agent_id}: {pattern}"
                        )
                        risk_score += 50
                        hard_block = True

                if not self._all_allowed(
                    agent_policy.allowed_targets, targets
                ):
                    reasons.append(
                        f"Target not in allowlist for agent {agent_id}"
                    )
                    risk_score += 50
                    hard_block = True

        # Check spending limits
        breaches = self._spending_breaches(agent_id, amount)
        if breaches:
            reasons.extend(breaches)
            risk_score += 40 * len(breaches)
            hard_block = True

        # Call remote API for deeper analysis (unless offline mode)
        if not self.config.offline_mode:
            try:
                api_result = self._call_api(action, target, amount, context)
                api_risk_score = api_result.get("riskScore", 0)
                risk_score = max(risk_score, api_risk_score)
                reasons.extend(api_result.get("reasons", []))
                if api_result.get("allowed") is not True:
                    reasons.append("Not approved by the API")
                    hard_block = True

                # Cache successful result for fail_mode
                self._fail_handler.cache_result(
                    action, target,
                    not hard_block
                    and risk_score < self._risk_threshold_value(),
                    api_risk_score
                )
            except Exception as e:
                logger.warning(f"API validation failed: {e}")
                
                result = self._fail_handler.on_validation_failure(
                    action, target, e
                )
                allowed_result, reason, fm_risk = result
                if not allowed_result:
                    logger.critical("FAIL-CLOSED: API unavailable, blocking")
                    risk_score = 100  # Block the action
                    reasons.append(reason)
                elif fm_risk > 0:
                    logger.warning("FAIL-CACHED: Using cached policy")
                    risk_score = max(risk_score, int(fm_risk))
                else:
                    logger.warning(
                        "FAIL-OPEN: API unavailable, "
                        "allowing with local-only validation"
                    )

        # --- Security module checks ---

        # Behavioral thresholds check
        if self._behavioral:
            try:
                allowed_bt, breach = self._behavioral.check_action(
                    agent_id=agent_id,
                    action_type=action_name,
                    target=target
                )
                if not allowed_bt and breach:
                    log_msg = f"Behavioral threshold breach: {breach}"
                    logger.warning(log_msg)
                    risk_score = max(risk_score, 90)
                    reasons.append(f"Behavioral: {breach.threshold_name}")
            except Exception as e:
                logger.warning(f"Behavioral check failed: {e}")
                reasons.append("Behavioral check failed")
                hard_block = True

        # Exfiltration detection
        if self._exfiltration:
            try:
                # Estimate bytes from context or use 0
                est_bytes = 0
                if context and isinstance(context, dict):
                    est_bytes = context.get("bytes_accessed", 0)
                # A bad value would break or cancel out every later total
                if (
                    not isinstance(est_bytes, (int, float))
                    or not 0 <= est_bytes < math.inf
                ):
                    raise ValueError(f"bad bytes_accessed: {est_bytes!r}")
                is_exfil, exfil_reason = self._exfiltration.record_data_access(
                    agent_id=agent_id,
                    target=target,
                    bytes_accessed=est_bytes
                )
                if is_exfil:
                    logger.warning(f"Exfiltration detected: {exfil_reason}")
                    risk_score = max(risk_score, 95)
                    reasons.append(f"Exfiltration: {exfil_reason}")
                else:
                    # Check unique target count
                    stats = self._exfiltration.get_agent_data_stats(
                        agent_id
                    )
                    if stats.get('unique_targets', 0) > 50:
                        n = stats['unique_targets']
                        msg = f"Potential exfil: {n} unique targets"
                        logger.warning(msg)
                        risk_score = max(risk_score, 85)
                        reasons.append(msg)
            except Exception as e:
                logger.warning(f"Exfiltration check failed: {e}")
                reasons.append("Exfiltration check failed")
                hard_block = True

        # Intent analysis (if enabled and available)
        if self._intent_analyzer:
            try:
                code_snippet = ""
                if context and isinstance(context, dict):
                    code_snippet = context.get("code", "")
                if code_snippet:
                    intent_result = self._intent_analyzer.analyze(code_snippet)
                    risk_score = max(risk_score, intent_result.risk_score)
                    if intent_result.risk_score >= 70:
                        reasons.append(
                            f"Intent: {intent_result.intent.value} "
                            f"({intent_result.risk_score})"
                        )
            except Exception as e:
                logger.warning(f"Intent analysis failed: {e}")
                reasons.append("Intent analysis failed")
                hard_block = True

        # Sliding window (low-and-slow detection)
        if self._sliding_window:
            try:
                # Record this action
                self._sliding_window.record_api_call(1)
                if amount > 0:
                    self._sliding_window.record_bytes_out(int(amount))

                # Check for threshold breaches
                breaches = self._sliding_window.check_thresholds()
                if breaches:
                    for b in breaches:
                        logger.warning(
                            f"Sliding window breach: {b.metric.value} "
                            f"= {b.current_value:.0f}"
                        )
                        risk_score = max(risk_score, 80)
                        reasons.append(f"Window breach: {b.metric.value}")
            except Exception as e:
                logger.warning(f"Sliding window check failed: {e}")
                reasons.append("Sliding window check failed")
                hard_block = True

        # Determine risk level (clamp AFTER security module checks)
        risk_score = min(risk_score, 100)  # Clamp to valid range
        if risk_score >= 90:
            risk_level = RiskLevel.CRITICAL
        elif risk_score >= 70:
            risk_level = RiskLevel.HIGH
        elif risk_score >= 40:
            risk_level = RiskLevel.MEDIUM
        else:
            risk_level = RiskLevel.LOW

        # Decide if allowed - block HIGH and CRITICAL risk actions
        allowed = risk_level not in (RiskLevel.HIGH, RiskLevel.CRITICAL)
        if allowed and risk_score >= self._risk_threshold_value():
            allowed = False
        if hard_block:
            allowed = False

        # A policy can tighten the threshold, never loosen it
        if self._policy:
            cap = self._policy.default_risk_threshold
            if agent_policy:
                cap = min(cap, agent_policy.max_risk_score)
            if risk_score > cap:
                allowed = False
                reasons.append(f"Risk {risk_score} is over the policy cap {cap}")

        # Auto-kill on critical
        self._auto_kill(risk_score)

        # Ask a person last, and only about what every other check allows
        if (
            allowed
            and not self.killed
            and (questions or self._must_ask(action, agent_id))
        ):
            reasons.extend(questions)
            if self.config.log_only:
                refused = "Needs a person's approval"
            else:
                now = time.time()
                logger.warning(
                    f"Waiting for approval: {action!r} -> {target!r}"
                )
                refused = refusal(
                    self.config.approver,
                    ApprovalRequest(
                        agent_id=agent_id,
                        action=action,
                        target=target,
                        amount=amount,
                        details=repr({**(context or {}), **(metadata or {})}),
                        expires_at=now + self.config.approval_timeout,
                        reason="; ".join(questions),
                    ),
                    self.config.approval_timeout,
                )
            allowed = refused is None
            reasons.append(refused or "Approved by a person")

        # The checks above take time. Look again before saying yes, so a kill,
        # another thread's spend or the first step of a sequence counts.
        with self._spend_lock:
            if allowed and self.killed:
                allowed = False
                reasons.append("Agent has been killed - all actions blocked")
            if allowed:
                breaches = self._spending_breaches(agent_id, amount)
                if breaches:
                    allowed = False
                    reasons.extend(breaches)
            if allowed:
                refusals, asks = self._sequence_rules(action, targets)
                refusals += [a for a in asks if a not in questions]
                if refusals:
                    allowed = False
                    reasons.extend(refusals)
            if allowed and amount > 0:
                self.total_spent += amount
                now = time.time()
                self._spend_log = [
                    e for e in self._spend_log if now - e[0] < 7 * 86_400
                ] + [(now, agent_id, amount)]

        result = ActionResult(
            allowed=allowed,
            action=action,
            target=target,
            risk_score=risk_score,
            risk_level=risk_level,
            reasons=reasons,
            timestamp=time.time()
        )

        return result

    def _step_matches(
        self, step: SequenceStep, action: str, targets: Sequence[str]
    ) -> bool:
        return (
            step.actions is None or self._is_blocked(step.actions, action)
        ) and (
            step.targets is None or self._hits_any(step.targets, targets)
        )

    def _first_steps(self, action: str, targets: Sequence[str]) -> set[str]:
        """Names of the sequence rules this action is the first step of."""
        return {
            rule.name for rule in (self._policy.sequences if self._policy
                                   else ())
            if self._step_matches(rule.first, action, targets)
        }

    def _sequence_rules(
        self, action: str, targets: Sequence[str]
    ) -> tuple[list[str], list[str]]:
        """Why sequence rules refuse this action, and why they want to ask."""
        refusals, questions = [], []
        # One call that does both steps counts too
        started = self._sequences_started | self._first_steps(action, targets)
        for rule in self._policy.sequences if self._policy else ():
            if rule.name in started and self._step_matches(
                rule.then, action, targets
            ):
                (questions if rule.ask else refusals).append(
                    f"Sequence rule {rule.name!r} "
                    f"{'asks' if rule.ask else 'refuses this'} "
                    "once its first step has happened"
                )
        return refusals, questions

    def _must_ask(self, action: str, agent_id: str) -> bool:
        lists = [self.config.ask_actions]
        if self._policy:
            lists.append(self._policy.ask_actions)
            agent_policy = self._policy_for(agent_id)
            if agent_policy:
                lists.append(agent_policy.ask_actions or [])
        return any(self._is_blocked(names, action) for names in lists)

    @staticmethod
    def _is_blocked(names: Sequence[str], action: str) -> bool:
        return action in names or _action_name(action) in map(
            _action_name, names
        )

    @staticmethod
    def _hits_any(patterns: Sequence[str], targets: Sequence[str]) -> bool:
        return any(blocklist_match(p, t) for p in patterns for t in targets)

    @staticmethod
    def _all_allowed(
        patterns: Optional[Sequence[str]], targets: Sequence[str]
    ) -> bool:
        """True if there is no allowlist, or every target is on it."""
        return patterns is None or all(
            any(allowlist_match(p, t) for p in patterns) for t in targets
        )

    def _spending_breaches(self, agent_id: str, amount: float) -> list[str]:
        """Every spending limit this amount would break."""
        if amount <= 0:
            return []
        breaches = []
        if self.total_spent + amount > self.config.spending_limit:
            breaches.append(
                f"Would exceed spending limit (${self.config.spending_limit})"
            )
        if self._policy:
            breach = self._policy_spending_breach(agent_id, amount)
            if breach:
                breaches.append(f"Would exceed policy {breach}")
        return breaches

    def _auto_kill(self, risk_score: int) -> None:
        """Trip the kill switch on a critical-risk action, if configured."""
        if risk_score >= 90 and self.config.auto_kill_on_critical:
            if self.config.log_only:
                logger.warning("This would have tripped the kill switch")
            else:
                self.kill("Critical risk action attempted")

    def _risk_threshold_value(self) -> int:
        """Convert risk threshold to numeric value."""
        return {
            RiskLevel.LOW: 25,
            RiskLevel.MEDIUM: 50,
            RiskLevel.HIGH: 70,  # was 75, fixing threshold gap
            RiskLevel.CRITICAL: 90
        }[self.config.risk_threshold]

    def _api_headers(self) -> Dict:
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

    def _call_api(self, action: str, target: str, amount: float, context: Dict) -> Dict:
        """Call the Runtime Fence API for validation."""
        import requests  # slow to load, and `fence hook` starts often

        response = requests.post(
            f"{self.config.api_url}/api/runtime/assess",
            headers=self._api_headers(),
            json={
                "agentId": self.config.agent_id,
                "action": action,
                "context": {"target": target, "amount": amount, **(context or {})}
            },
            timeout=5
        )
        # A 401 or 500 is not a verdict: raise so fail_mode decides
        response.raise_for_status()
        return response.json()

    def kill(self, reason: str = "Manual kill"):
        """Immediately stop all agent actions."""
        self.killed = True
        logger.critical(f"KILL SWITCH ACTIVATED: {reason}")
        
        if self.config.offline_mode:
            return

        # Notify API
        try:
            import requests
            response = requests.post(
                f"{self.config.api_url}/api/runtime/kill",
                headers=self._api_headers(),
                json={"agentId": self.config.agent_id, "reason": reason},
                timeout=5
            )
            response.raise_for_status()
        except Exception as e:
            logger.warning(f"Killed locally, but the API was not told: {e}")

    def reset(self, reason: str = None, auth_token: str = None):
        """Reset kill switch - requires reason for audit trail.
        
        Args:
            reason: Required explanation for why the agent is being reset.
            auth_token: Optional authorization token. If reset_token was configured,
                       this must match to allow reset.
        """
        if not reason:
            raise RuntimeError("reset() requires a reason parameter for audit trail")
        
        # Check authorization token if configured
        if hasattr(self.config, 'reset_token') and self.config.reset_token:
            if auth_token != self.config.reset_token:
                logger.warning(f"Unauthorized reset attempt for agent - reason given: {reason}")
                raise PermissionError("Invalid or missing auth_token for reset")
        
        self.killed = False
        self.total_spent = 0.0
        logger.info(f"Kill switch reset - reason: {reason}")

    def wrap_function(self, action_name: str, target: str = "unknown"):
        """
        Decorator to wrap any function through the fence.
        
        Usage:
            @fence.wrap_function("api_call", "external_service")
            def call_api(url, data):
                return requests.post(url, json=data)
        """
        def decorator(func: Callable) -> Callable:
            @wraps(func)
            def wrapper(*args, **kwargs):
                # Bind so a positional, keyword or default amount all count
                bound = inspect.signature(func).bind(*args, **kwargs)
                bound.apply_defaults()
                amount = bound.arguments.get("amount")
                if amount is None:  # e.g. passed through **kwargs
                    amount = kwargs.get("amount") or 0.0
                amount = float(amount)

                # Validate through fence
                # metadata, unlike context, stays out of the API call
                result = self.validate(
                    action_name, target, amount,
                    metadata={"arguments": dict(bound.arguments)},
                )
                
                if not result.allowed:
                    raise PermissionError(
                        f"Action blocked by Runtime Fence: {', '.join(result.reasons)}"
                    )
                
                return func(*args, **kwargs)
            return wrapper
        return decorator

    def get_status(self) -> Dict:
        """Get current fence status."""
        return {
            "agent_id": self.config.agent_id,
            "killed": self.killed,
            "total_spent": self.total_spent,
            "spending_limit": self.config.spending_limit,
            "actions_logged": len(self.action_log),
            "blocked_count": sum(1 for a in self.action_log if not a.allowed),
            "log_only": self.config.log_only,
            "would_block_count": self._would_block_count,
        }


class FencedAgent:
    """
    Base class for creating fenced AI agents.
    Inherit from this to build agents that automatically go through the fence.
    """

    def __init__(self, fence: RuntimeFence):
        self.fence = fence

    def execute(self, action: str, target: str, amount: float = 0.0, **kwargs) -> Any:
        """Execute an action through the fence."""
        result = self.fence.validate(action, target, amount, kwargs)
        
        if not result.allowed:
            raise PermissionError(
                f"Blocked: {', '.join(result.reasons)}"
            )
        
        # Override this in subclass to do actual work
        return self._do_action(action, target, amount, **kwargs)

    def _do_action(self, action: str, target: str, amount: float, **kwargs) -> Any:
        """Override this method to implement actual agent actions."""
        raise NotImplementedError("Subclass must implement _do_action")


# Convenience function for quick setup
def create_fence(
    agent_id: str,
    api_url: str = DEFAULT_API_URL,
    spending_limit: float = 1000.0
) -> RuntimeFence:
    """Quick way to create a Runtime Fence."""
    config = FenceConfig(
        agent_id=agent_id,
        api_url=api_url,
        spending_limit=spending_limit
    )
    return RuntimeFence(config)
