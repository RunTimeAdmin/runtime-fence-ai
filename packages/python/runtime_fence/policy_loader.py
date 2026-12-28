"""
Policy-as-Code Configuration Engine for Runtime Fence.

Loads security policies from YAML files, enabling declarative
configuration of agent safety rules without code changes.
"""

import os
import re
import logging
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote

logger = logging.getLogger(__name__)

# PyYAML is optional
try:
    import yaml
    YAML_AVAILABLE = True
except ImportError:
    YAML_AVAILABLE = False


@dataclass
class SpendingPolicy:
    """Spending limit configuration."""
    # None means no limit, 0 means spend nothing
    max_per_action: Optional[float] = None
    max_daily: Optional[float] = None
    max_weekly: Optional[float] = None
    currency: str = "USD"


@dataclass
class TimePolicy:
    """Time-bound access controls."""
    active_hours: Optional[List[int]] = None  # [9, 17] = 9am-5pm
    active_days: Optional[List[str]] = None   # ["mon","tue","wed","thu","fri"]
    timezone: str = "UTC"
    cooldown_seconds: float = 0.0  # Min seconds between actions


@dataclass
class SequenceStep:
    """What a step matches. With both lists, both have to match."""
    actions: Optional[List[str]] = None  # None = any
    targets: Optional[List[str]] = None


@dataclass
class SequenceRule:
    """Once an action has matched first, what matches then is stopped."""
    name: str
    first: SequenceStep
    then: SequenceStep
    ask: bool = False  # ask a person instead of refusing


@dataclass
class AgentPolicy:
    """Per-agent policy overrides."""
    agent_id: str = ""
    allowed_actions: Optional[List[str]] = None
    blocked_actions: Optional[List[str]] = None
    allowed_targets: Optional[List[str]] = None
    blocked_targets: Optional[List[str]] = None
    ask_actions: Optional[List[str]] = None
    max_risk_score: int = 100
    spending: Optional[SpendingPolicy] = None
    time_controls: Optional[TimePolicy] = None


@dataclass
class FencePolicy:
    """Complete security policy loaded from YAML."""
    version: str = "1.0"

    # Global defaults
    default_risk_threshold: int = 70
    blocked_actions: List[str] = field(default_factory=list)
    allowed_actions: Optional[List[str]] = None  # None = allow all not blocked
    blocked_targets: List[str] = field(default_factory=list)
    allowed_targets: Optional[List[str]] = None
    ask_actions: List[str] = field(default_factory=list)  # a person decides
    sequences: List[SequenceRule] = field(default_factory=list)

    # Spending limits
    spending: Optional[SpendingPolicy] = None

    # Time controls
    time_controls: Optional[TimePolicy] = None

    # Per-agent overrides
    agents: Dict[str, AgentPolicy] = field(default_factory=dict)

    # Prompt injection rules
    prompt_rules_enabled: bool = True
    custom_prompt_patterns: List[str] = field(default_factory=list)

    # Module toggles
    enable_behavioral: bool = True
    enable_intent_analysis: bool = False
    enable_sliding_window: bool = True
    enable_prompt_guard: bool = True


def _parse_spending(data: dict) -> SpendingPolicy:
    """Parse spending policy from YAML dict."""
    names = ("max_per_action", "max_daily", "max_weekly")
    _check_keys(data, {*names, "currency"}, "spending")
    limits = {}
    for name in names:
        if name in data:
            limits[name] = float(data[name])
            if not 0 <= limits[name] < math.inf:
                raise ValueError(f"spending.{name} must be 0 or more")
    return SpendingPolicy(
        **limits,
        currency=data.get("currency", "USD"),
    )


def _parse_time_policy(data: dict) -> TimePolicy:
    """Parse time-bound policy from YAML dict."""
    _check_keys(data, {
        "active_hours", "active_days", "timezone", "cooldown_seconds",
    }, "time_controls")
    return TimePolicy(
        active_hours=data.get("active_hours"),
        active_days=data.get("active_days"),
        timezone=data.get("timezone", "UTC"),
        cooldown_seconds=float(data.get("cooldown_seconds", 0)),
    )


def _parse_step(data: dict, where: str) -> SequenceStep:
    _check_keys(data, {"actions", "targets"}, where)
    step = SequenceStep(_str_list(data, "actions"), _str_list(data, "targets"))
    if [] in (step.actions, step.targets) or step == SequenceStep():
        raise ValueError(f"{where} needs actions or targets")
    for action in step.actions or []:
        if not action.strip() or "*" in action:
            raise ValueError(f"{where}.actions takes whole names, no *")
    return step


def _parse_sequences(data: Optional[list]) -> List[SequenceRule]:
    """Parse the sequence rules. A name is what the fence remembers."""
    if data is None:
        return []
    if not isinstance(data, list):
        raise ValueError("sequences must be a list")
    rules = {}
    for item in data:
        _check_keys(item, {"name", "first", "then", "do"}, "sequences")
        name = item.get("name")
        if not (isinstance(name, str) and name) or name in rules:
            raise ValueError("sequences: each one needs a name of its own")
        if item.get("do", "block") not in ("block", "ask"):
            raise ValueError(f"sequences.{name}.do must be block or ask")
        rules[name] = SequenceRule(
            name=name,
            first=_parse_step(item.get("first"), f"sequences.{name}.first"),
            then=_parse_step(item.get("then"), f"sequences.{name}.then"),
            ask=item.get("do") == "ask",
        )
    return list(rules.values())


def _parse_agent_policy(agent_id: str, data: dict) -> AgentPolicy:
    """Parse per-agent policy overrides."""
    _check_keys(data, {
        "allowed_actions", "blocked_actions", "allowed_targets",
        "blocked_targets", "ask_actions", "max_risk_score", "spending",
        "time_controls",
    }, f"agents.{agent_id}")
    policy = AgentPolicy(agent_id=agent_id)
    policy.allowed_actions = _str_list(data, "allowed_actions")
    policy.blocked_actions = _str_list(data, "blocked_actions")
    policy.allowed_targets = _str_list(data, "allowed_targets")
    policy.blocked_targets = _str_list(data, "blocked_targets")
    policy.ask_actions = _str_list(data, "ask_actions")
    policy.max_risk_score = int(data.get("max_risk_score", 100))

    if "spending" in data:
        policy.spending = _parse_spending(data["spending"])
    if "time_controls" in data:
        policy.time_controls = _parse_time_policy(data["time_controls"])

    return policy


# Marks a pattern that was written as a regex rather than a glob
_REGEX_HINT = re.compile(r"\.[*+]|[\^$|(\[]|\{\d|\\[.dwsb]")

# What may follow the last word of a glob, so "*.key" does not hit
# "a.keyboard"
_END = r"""(?=\.*$|[\s"'`;:,?#&|<>)\]}]%s)"""


@lru_cache(maxsize=1024)
def _as_regex(pattern: str) -> Optional[re.Pattern]:
    """The pattern as a regex, or None if it was not written as one."""
    flags = re.IGNORECASE | re.DOTALL
    if pattern.startswith("re:"):
        return re.compile(pattern[3:], flags)
    if not _REGEX_HINT.search(pattern):
        return None
    try:
        return re.compile(pattern, flags)
    except re.error:
        if "*" in pattern:
            return None  # A glob such as "*.pem|", handled as one
        raise


def check_pattern(pattern: str) -> None:
    """Raise ValueError if a pattern is a regex that does not compile."""
    try:
        _as_regex(pattern)
    except re.error as e:
        raise ValueError(f"Invalid pattern {pattern!r}: {e}") from e


@lru_cache(maxsize=1024)
def _glob_parts(pattern: str, whole: bool, flags: int) -> tuple:
    """Compile the text between the *s of a glob, in order."""
    parts = [re.escape(x).replace(r"\?", ".") for x in pattern.split("*")]
    if whole:
        parts[-1] += r"\Z"
    elif parts[-1] and ("*" in pattern or "?" in pattern):
        parts[-1] += _END % ("" if "." in pattern else "|/")
    return tuple(re.compile(x, flags) for x in parts)


def _glob(pattern: str, text: str, whole: bool, flags: int = 0) -> bool:
    """Match a glob, anywhere in the text or against the whole of it.

    Finds each piece in turn instead of using ".*", which takes quadratic
    time on long input and would hold up a kill.
    """
    first, *rest = _glob_parts(pattern, whole, flags | re.DOTALL)
    found = first.match(text) if whole else first.search(text)
    for part in rest:
        if not found:
            return False
        found = part.search(text, found.end())
    return bool(found)


def _forms(pattern: str) -> List[str]:
    """The pattern, plus its home-expanded form if it starts with ~."""
    forms = [pattern]
    if pattern.startswith("~"):
        forms.append(os.path.expanduser(pattern))
    return [f.replace("\\", "/") for f in forms]


def blocklist_match(pattern: str, target: str) -> bool:
    """Match a blocked_targets entry anywhere in the target, ignoring case.

    Plain text matches as a substring and * or ? make it a glob. A pattern
    that starts with "re:" or looks like a regex ("s3://.*") is tried as one.
    """
    texts = {target, unquote(target)}
    regex = _as_regex(pattern)
    if regex and any(regex.search(t) for t in texts):
        return True
    return not pattern.startswith("re:") and any(
        _glob(form, t.replace("\\", "/"), False, re.IGNORECASE)
        for form in _forms(pattern) for t in texts
    )


_URL = re.compile(r"([a-z][a-z0-9+.-]*)://([^/?#]*)(.*)", re.IGNORECASE)


def allowlist_match(pattern: str, target: str) -> bool:
    """Match an allowed_targets entry against the whole target.

    Stricter than blocklist_match on purpose: a partial match must not allow
    anything, and neither must a path that climbs out with "..". The host of
    a URL is matched on its own, so a * in it cannot reach into the path.
    """
    if any(ord(c) < 32 or ord(c) == 127 for c in target):
        return False
    decoded = target
    while decoded != (decoded := unquote(decoded)):
        pass
    if ".." in re.split(r"[/\\?#]", decoded):
        return False

    if "://" in target:
        url = _URL.fullmatch(target)
        # No user:password@, no backslash: parsers disagree on where the
        # host ends
        if (
            not url
            or "\\" in decoded
            or not re.fullmatch(r"[a-z0-9.-]+(:\d+)?", url[2], re.IGNORECASE)
        ):
            return False
        allowed = _URL.fullmatch(pattern)
        if allowed:
            return (
                allowed[1].lower() == url[1].lower()
                and _glob(allowed[2], url[2], True, re.IGNORECASE)
                and _glob(allowed[3] or "/", url[3] or "/", True)
            )

    if pattern.startswith("re:"):
        return bool(re.fullmatch(pattern[3:], target))
    path = target.replace("\\", "/")
    return any(_glob(form, path, True) for form in _forms(pattern))


def load_policy(path: str = None) -> Optional[FencePolicy]:
    """
    Load security policy from YAML file.

    Search order:
    1. Explicit path argument
    2. FENCE_POLICY_PATH environment variable
    3. ./fence_policy.yaml
    4. ~/.runtime_fence/policy.yaml

    Returns None if no policy file exists. Raises if a file was asked for or
    found but cannot be used: running with no rules when the user wrote some
    is worse than not starting.
    """
    requested = path or os.environ.get("FENCE_POLICY_PATH")
    if requested:
        if not os.path.isfile(requested):
            raise FileNotFoundError(f"Policy file not found: {requested}")
        policy_path = requested
    else:
        policy_path = next((p for p in (
            os.path.join(os.getcwd(), "fence_policy.yaml"),
            os.path.join(os.getcwd(), "fence_policy.yml"),
            os.path.join(Path.home(), ".runtime_fence", "policy.yaml"),
        ) if os.path.isfile(p)), None)
        if policy_path is None:
            return None

    if not YAML_AVAILABLE:
        raise RuntimeError(
            f"Found policy {policy_path} but PyYAML is not installed. "
            "Install with: pip install runtime-fence[policy]"
        )

    try:
        with open(policy_path, "r", encoding="utf-8") as f:
            policy = _parse_policy(_load_yaml(f) or {})
    except Exception as e:
        raise ValueError(f"Invalid policy file {policy_path}: {e}") from e

    logger.info(f"Loaded security policy from {policy_path}")
    return policy


def _load_yaml(stream) -> dict:
    """safe_load, but a key written twice is an error: YAML keeps the last."""
    class Loader(yaml.SafeLoader):
        pass

    def mapping(loader, node):
        keys = [loader.construct_object(k) for k, _ in node.value]
        twice = {str(k) for k in keys if keys.count(k) > 1}
        if twice:
            raise ValueError(f"key written twice: {', '.join(twice)}")
        return yaml.SafeLoader.construct_mapping(loader, node, deep=True)

    Loader.add_constructor("tag:yaml.org,2002:map", mapping)
    return yaml.load(stream, Loader)  # nosec: Loader is a SafeLoader


def _str_list(data: dict, key: str, default=None) -> Optional[List[str]]:
    """Read a list of strings. A bare string would match by character."""
    value = data.get(key)
    if value is None:
        return default
    if not isinstance(value, list) or not all(
        isinstance(v, str) for v in value
    ):
        raise ValueError(f"{key} must be a list of strings")
    if key.endswith("targets"):
        for pattern in value:
            check_pattern(pattern)
    return value


def _check_keys(data: dict, known: set, where: str) -> None:
    """Reject unknown keys, so a typo cannot silently drop a rule."""
    if not isinstance(data, dict):
        raise ValueError(f"{where} must be a mapping")
    unknown = set(data) - known
    if unknown:
        raise ValueError(
            f"unknown key in {where}: {', '.join(map(str, unknown))}"
        )


def _parse_policy(data: dict) -> FencePolicy:
    """Parse complete policy from YAML data."""
    _check_keys(data, {
        "version", "default_risk_threshold", "blocked_actions",
        "allowed_actions", "blocked_targets", "allowed_targets", "ask_actions",
        "sequences", "modules", "prompt_guard", "spending", "time_controls",
        "agents",
    }, "policy")
    policy = FencePolicy()

    policy.version = str(data.get("version", "1.0"))
    policy.default_risk_threshold = int(data.get("default_risk_threshold", 70))
    policy.blocked_actions = _str_list(data, "blocked_actions", [])
    policy.allowed_actions = _str_list(data, "allowed_actions")
    policy.blocked_targets = _str_list(data, "blocked_targets", [])
    policy.allowed_targets = _str_list(data, "allowed_targets")
    policy.ask_actions = _str_list(data, "ask_actions", [])
    policy.sequences = _parse_sequences(data.get("sequences"))

    # Module toggles
    modules = data.get("modules") or {}
    toggles = ("behavioral", "intent_analysis", "sliding_window", "prompt_guard")
    _check_keys(modules, set(toggles), "modules")
    for name in modules:
        if not isinstance(modules[name], bool):
            raise ValueError(f"modules.{name} must be true or false")
        setattr(policy, f"enable_{name}", modules[name])

    # Prompt rules
    prompt = data.get("prompt_guard") or {}
    _check_keys(prompt, {"enabled", "custom_patterns"}, "prompt_guard")
    policy.prompt_rules_enabled = prompt.get("enabled", True)
    if not isinstance(policy.prompt_rules_enabled, bool):
        raise ValueError("prompt_guard.enabled must be true or false")
    policy.custom_prompt_patterns = _str_list(prompt, "custom_patterns", [])
    for pattern in policy.custom_prompt_patterns:
        re.compile(pattern)

    # Spending
    if "spending" in data:
        policy.spending = _parse_spending(data["spending"])

    # Time controls
    if "time_controls" in data:
        policy.time_controls = _parse_time_policy(data["time_controls"])

    # Per-agent overrides
    agents_data = data.get("agents") or {}
    for agent_id, agent_data in agents_data.items():
        if not isinstance(agent_id, str):
            raise ValueError(f"agent id {agent_id!r} must be in quotes")
        policy.agents[agent_id] = _parse_agent_policy(agent_id, agent_data)

    return policy
