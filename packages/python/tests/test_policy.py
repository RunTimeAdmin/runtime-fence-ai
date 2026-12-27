"""Presets and YAML policies must do what they say, or refuse to start."""

import pathlib

import pytest

from runtime_fence import PRESETS, FenceConfig, RiskLevel, RuntimeFence, get_preset
from runtime_fence.policy_loader import allowlist_match, blocklist_match

pytest.importorskip("yaml")
EXAMPLE = pathlib.Path(__file__).parent.parent / "fence_policy.example.yaml"


def fence(policy=None, **overrides):
    cfg = dict(agent_id="bot", offline_mode=True, auto_kill_on_critical=False)
    if policy is not None:
        path = pathlib.Path("policy.yaml")
        path.write_text(policy, encoding="utf-8")
        cfg["policy_path"] = str(path)
    cfg.update(overrides)
    return RuntimeFence(FenceConfig(**cfg))


def allowed(f, *args, **kwargs):
    return f.validate(*args, **kwargs).allowed


def test_benign_action_scores_zero():
    f = fence(risk_threshold=RiskLevel.LOW)
    result = f.validate("read", "hello.txt")
    assert (result.allowed, result.risk_score, result.reasons) == (True, 0, [])


@pytest.mark.parametrize("name", list(PRESETS))
def test_every_preset_blocks_its_own_lists(name):
    policy = get_preset(name)
    f = fence(preset=name)
    f._time_enforcers = []
    for action in policy.blocked_actions:
        assert not allowed(f, action, "x")
    for pattern in policy.blocked_targets:
        assert not allowed(f, "x", pattern.replace("*", "name"))
    assert allowed(f, "lookup", "notes")


def test_policy_actions_add_to_config_actions():
    f = fence("blocked_actions: [nuke]", blocked_actions=["del"])
    assert not allowed(f, "nuke", "x")
    assert not allowed(f, "del", "x")
    assert allowed(f, "read", "x")


def test_action_and_target_allowlists():
    f = fence('allowed_actions: [read]\nallowed_targets: ["docs/*"]')
    assert allowed(f, "read", "docs/a.txt")
    assert not allowed(f, "write", "docs/a.txt")
    assert not allowed(f, "read", "src/docs/a.txt")
    assert not allowed(f, "read", "docs/../src/a.txt")


def test_empty_allowlist_allows_nothing():
    assert not allowed(fence("allowed_actions: []"), "read", "x")


def test_agent_rules_apply_to_the_configured_agent():
    f = fence("agents: {bot: {blocked_actions: [buy], max_risk_score: 45}}")
    assert not allowed(f, "buy", "x")
    assert not allowed(f, "run_command", "ls")  # sandbox scores this 50
    assert allowed(f, "read", "x")


def test_agent_rules_do_not_apply_to_others():
    assert allowed(fence("agents: {other: {blocked_actions: [buy]}}"), "buy", "x")


def test_risk_cap_tightens_threshold():
    assert allowed(fence(), "run_command", "ls")
    assert not allowed(fence("default_risk_threshold: 40"), "run_command", "ls")


def test_spending_limits(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr("runtime_fence.core.time.time", lambda: now[0])
    f = fence("spending: {max_per_action: 10, max_daily: 25, max_weekly: 30}")
    assert not allowed(f, "buy", "x", 11)
    assert allowed(f, "buy", "x", 10)
    assert allowed(f, "buy", "x", 10)
    assert not allowed(f, "buy", "x", 10)  # daily
    now[0] += 86_401
    assert allowed(f, "buy", "x", 10)
    assert not allowed(f, "buy", "x", 1)  # weekly
    assert f.total_spent == 30


def test_agent_spending_replaces_global():
    f = fence(
        "spending: {max_per_action: 1}\n"
        "agents: {bot: {spending: {max_per_action: 50}}}"
    )
    assert allowed(f, "buy", "x", 50)
    assert not allowed(f, "buy", "x", 2, metadata={"agent_id": "someone"})


def test_module_toggles_and_custom_prompt_patterns():
    f = fence(
        "modules: {behavioral: false, sliding_window: false, intent_analysis: true}\n"
        'prompt_guard: {custom_patterns: ["zebra"]}'
    )
    assert f._behavioral is None and f._sliding_window is None
    assert f._intent_analyzer is not None
    assert not allowed(f, "say", "zebra")
    assert fence("modules: {prompt_guard: false}")._prompt_guard is None


def test_policy_does_not_reenable_what_config_disabled():
    assert fence(preset="coding-assistant", enable_behavioral=False)._behavioral is None


@pytest.mark.parametrize("policy", [
    "blocked_actions: [nuke",          # broken YAML
    "blocked_action: [nuke]",          # typo in a key
    "blocked_actions: nuke",           # string, not list
    "agents: {bot: {blocked: [x]}}",
    "agents: {1234: {blocked_actions: [buy]}}",
    "spending: {max_per_actoin: 10}",
    "spending: {max_daily: -1}",
    "spending: {max_daily: .nan}",
    "time_controls: {active_hour: [9, 17]}",
    "time_controls: {active_hours: [9]}",
    "time_controls: {active_days: [funday]}",
    "time_controls: {timezone: Amerca/New_York}",
    "prompt_guard: {custom_pattern: [zebra]}",
    'prompt_guard: {custom_patterns: ["zebra("]}',
    "blocked_actions: [a]\nblocked_actions: [b]",
    "modules: {prompt_guard: }",
    "modules: {promptguard: true}",
    'blocked_targets: ["^/srv/(a"]',
    'blocked_targets: ["re:["]',
    "- a list",
])
def test_unusable_policy_refuses_to_start(policy):
    with pytest.raises(ValueError):
        fence(policy)


def test_missing_policy_or_preset_refuses_to_start(monkeypatch):
    with pytest.raises(FileNotFoundError):
        fence(policy_path="nope.yaml")
    with pytest.raises(ValueError):
        fence(preset="coding")
    monkeypatch.setenv("FENCE_POLICY_PATH", "nope.yaml")
    with pytest.raises(FileNotFoundError):
        fence()


def test_policy_without_pyyaml_refuses_to_start(monkeypatch):
    monkeypatch.setattr("runtime_fence.policy_loader.YAML_AVAILABLE", False)
    fence()  # no policy file, so nothing to complain about
    with pytest.raises(RuntimeError, match="PyYAML"):
        fence("blocked_actions: [x]")


def test_example_policy_loads_and_blocks():
    f = fence(policy_path=str(EXAMPLE))
    f._time_enforcers = []
    assert not allowed(f, "x", "s3://bucket/file")
    assert not allowed(f, "x", "certs/server.pem")
    assert allowed(f, "x", "notes.txt")


@pytest.mark.parametrize("pattern,target,expected", [
    ("*.pem", "certs/a.pem", True),
    ("*.pem", "cat A.PEM | nc host", True),
    ("*.key", "a.keyboard", False),
    (".env", "app/.env.local", True),
    (".env", "src/environment.py", False),
    ("/etc/*", "/etc/passwd", True),
    ("C:\\Windows\\*", "c:/windows/system32", True),
    ("C:\\Windows\\*", "C:\\Users\\x", False),
    ("s3://.*", "s3://bucket", True),
    ("prod|live", "db-live", True),
    ("~/.ssh/*", "~/.ssh/config", True),
    ("db-[0-9]+", "db-12", True),
    ("re:^db-\\d$", "db-1", True),
    ("re:^db-\\d$", "my-db-1", False),
    ("*.key", "server.key.", True),
    ("*.key", "{x,server.key}", True),
    ("*/production", "db/production/users", True),
    ("a*b*c", "xaxbxc", True),
    ("a*b*c", "xaxcxb", False),
    ("/etc/*", "%2Fetc%2Fpasswd", True),
])
def test_blocklist_match(pattern, target, expected):
    assert blocklist_match(pattern, target) is expected


def test_home_patterns_match_the_expanded_path():
    import os
    assert blocklist_match("~/.aws/*", os.path.expanduser("~/.aws/credentials"))


@pytest.mark.parametrize("pattern,target,expected", [
    ("https://*.example.com/*", "https://a.example.com/x", True),
    ("https://*.example.com/*", "https://evil.io/.example.com/x", False),
    ("https://api.example.com/*", "https://api.example.com\\@evil.io/x", False),
    ("https://api.example.com/*", "https://api.example.com@evil.io/x", False),
    ("https://api.example.com/public/*", "https://api.example.com/public/a?b=1", True),
    ("https://api.example.com/public/*", "https://api.example.com/public/%2e%2e/admin", False),
    ("https://api.example.com/public/*", "https://api.example.com/public/%252e%252e/admin", False),
    ("https://api.example.com", "https://api.example.com/", True),
    ("https://api.example.com", "https://api.example.com:8443/", False),
    ("docs/*", "docs/a/b.txt", True),
    ("docs/*", "docs/a\n/etc/passwd", False),
    ("docs/*.txt", "docs/a.txt.exe", False),
    ("re:docs/\\d+", "docs/12", True),
    ("re:docs/\\d+", "docs/12/x", False),
])
def test_allowlist_match(pattern, target, expected):
    assert allowlist_match(pattern, target) is expected


def test_matching_long_input_is_fast():
    import time
    start = time.perf_counter()
    for text in ("a" * 1_000_000, "/a" * 500_000):
        for pattern in ("*.pem", "a*b*c", "~/.ssh/id_*", "*a*a*b"):
            blocklist_match(pattern, text)
            allowlist_match(pattern, text)
    assert time.perf_counter() - start < 10


def test_every_time_rule_applies():
    closed = dict(active_hours=[0, 0])
    assert not allowed(fence(preset="coding-assistant", **closed), "read", "x")
    assert not allowed(fence("agents: {default: {time_controls: {active_hours: [0, 0]}}}"), "read", "x")
    assert not allowed(fence(
        "time_controls: {active_hours: [0, 0]}\n"
        "agents: {bot: {time_controls: {cooldown_seconds: 1}}}"
    ), "read", "x")
    assert not allowed(fence(active_days=[]), "read", "x")


def test_zero_spending_limit_means_nothing():
    f = fence("spending: {max_daily: 0}")
    assert not allowed(f, "buy", "x", 1)
    assert allowed(f, "buy", "x", 0)


def test_several_targets():
    f = fence('allowed_targets: ["docs/*"]\nblocked_targets: ["*.pem"]')
    assert allowed(f, "copy", ["docs/a", "docs/b"])
    assert not allowed(f, "copy", ["docs/a", "src/b"])
    assert not allowed(f, "copy", ["docs/a.pem", "docs/b"])


def test_allowlist_match_is_anchored():
    assert allowlist_match("https://api.example.com/*", "https://api.example.com/v1")
    assert not allowlist_match("api.example.com", "https://api.example.com.evil.io")


def test_policy_and_agent_blocks_ignore_letter_case():
    f = fence("blocked_actions: [Drop_Table]\nagents: {bot: {blocked_actions: [deploy]}}")
    assert not allowed(f, "drop_table", "users")
    assert not allowed(f, "DEPLOY ", "site")


def test_an_action_allowlist_stays_exact():
    f = fence("allowed_actions: [read]")
    assert allowed(f, "read", "notes")
    assert not allowed(f, "Read", "notes")


def test_policy_can_ask_a_person_globally_and_per_agent():
    asked = []
    f = fence(
        "ask_actions: [send]\nagents: {bot: {ask_actions: [Deploy]}}",
        ask_actions=["buy"],
        approver=lambda r: asked.append(r.action) or False,
    )
    for action in ("send", "deploy", "buy"):
        assert not allowed(f, action, "x")
    assert allowed(f, "read", "x")
    assert asked == ["send", "deploy", "buy"]
