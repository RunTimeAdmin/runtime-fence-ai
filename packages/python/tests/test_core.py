"""The fence must fail closed: no path may turn a refusal into a yes."""

import hashlib
import json
import tempfile
import time
from unittest import mock

import pytest
import requests

import runtime_fence as rf


def fence(**overrides):
    cfg = dict(agent_id="bot", offline_mode=True, auto_kill_on_critical=False)
    cfg.update(overrides)
    return rf.RuntimeFence(rf.FenceConfig(**cfg))


@pytest.fixture
def post():
    with mock.patch.object(requests, "post") as p, \
            mock.patch.object(rf.KillPropagationClient, "start"):
        yield p


def response(status=200, **body):
    r = requests.Response()
    r.status_code = status
    r.json = lambda: body
    return r


@pytest.mark.parametrize("cfg,offline", [
    ({}, True),
    ({"api_key": "k"}, False),
    ({"api_url": "https://fence.example.com"}, False),
    ({"api_key": "k", "offline_mode": True}, True),
    ({"offline_mode": False}, False),
])
def test_offline_default(cfg, offline):
    assert rf.FenceConfig(agent_id="x", **cfg).offline_mode is offline


def test_offline_never_touches_the_network(post):
    f = fence()
    f.validate("read", "x")
    f.kill("stop")
    post.assert_not_called()
    assert f.killed


@pytest.mark.parametrize("reply", [
    response(401, error="Invalid token"),
    response(500),
    response(200, allowed=False, riskScore=10, reasons=["no"]),
    response(200),
    response(200, allowed=None),
    response(200, allowed="false"),
])
def test_api_refusal_or_error_blocks(post, reply):
    post.return_value = reply
    assert not fence(offline_mode=False).validate("buy", "x", 1).allowed


def test_api_approval_allows(post):
    post.return_value = response(200, allowed=True, riskScore=0, reasons=[])
    assert fence(offline_mode=False).validate("buy", "x", 1).allowed


def test_cached_mode_does_not_replay_a_refusal_as_yes(post):
    f = fence(offline_mode=False, fail_mode="cached")
    post.return_value = response(200, allowed=False, riskScore=10)
    assert not f.validate("buy", "x").allowed
    post.side_effect = requests.ConnectionError()
    assert not f.validate("buy", "x").allowed


def test_cached_mode_ignores_a_planted_file(post, tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    now = time.time()
    digest = hashlib.sha256(f"wire:acct:True:0.0:{now}".encode()).hexdigest()
    folder = tmp_path / ".runtime_fence"
    folder.mkdir()
    (folder / "policy_cache.json").write_text(json.dumps([{
        "action": "wire", "target": "acct", "allowed": True, "risk_score": 0.0,
        "cached_at": now, "expires_at": now + 1e8, "policy_hash": digest,
        "metadata": {},
    }]))
    post.side_effect = requests.ConnectionError()
    f = fence(offline_mode=False, fail_mode="cached")
    assert not f.validate("wire", "acct").allowed


def test_cached_mode_replays_a_yes_from_memory(post):
    f = fence(offline_mode=False, fail_mode="cached")
    post.return_value = response(200, allowed=True, riskScore=0, reasons=[])
    assert f.validate("buy", "x").allowed
    post.side_effect = requests.ConnectionError()
    assert f.validate("buy", "x").allowed
    assert not f.validate("buy", "y").allowed
    restarted = fence(offline_mode=False, fail_mode="cached")
    assert not restarted.validate("buy", "x").allowed


def test_kill_sends_the_api_key(post):
    fence(offline_mode=False, api_key="k").kill("stop")
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer k"


@pytest.mark.parametrize("amount", [-1.0, float("nan"), float("inf")])
def test_bad_amounts_are_refused(amount):
    f = fence()
    assert not f.validate("buy", "x", amount).allowed
    assert f.total_spent == 0


def test_wrap_function_sees_every_kind_of_amount():
    f = fence(spending_limit=50)

    @f.wrap_function("buy", "x")
    def default(amount=100):
        return amount

    @f.wrap_function("buy", "x")
    def through_kwargs(**kw):
        return kw

    for call in (default, lambda: default(99), lambda: default(amount="99"),
                 lambda: through_kwargs(amount=99)):
        with pytest.raises(PermissionError):
            call()
    assert default(10) == 10


def test_llm_judge_works_without_prompt_guard():
    f = fence(enable_prompt_guard=False)
    f._llm_judge = mock.Mock()
    assert f.validate("read", "x").allowed


@pytest.mark.parametrize("action,target", [
    ("delete", ".env"),                          # prompt guard
    ("api_call", "http://169.254.169.254/"),     # sandbox
    ("wipe", "evil"),                            # both block lists
])
def test_critical_action_trips_the_kill_switch(action, target):
    cfg = dict(blocked_actions=["wipe"], blocked_targets=["evil"])
    f = fence(auto_kill_on_critical=True, **cfg)
    assert not f.validate(action, target).allowed
    assert f.killed
    f = fence(**cfg)
    assert not f.validate(action, target).allowed
    assert not f.killed


def test_schedule_and_rate_limits_do_not_kill():
    f = fence(auto_kill_on_critical=True, cooldown_seconds=60)
    f.validate("read", "x")
    assert not f.validate("read", "x").allowed
    assert not f.killed


def test_every_decision_is_logged():
    f = fence()
    f.validate("read", "x")
    f.validate("api_call", "http://169.254.169.254/")  # sandbox
    f.kill("stop")
    f.validate("read", "x")
    status = f.get_status()
    assert (status["actions_logged"], status["blocked_count"]) == (3, 2)


def test_import_leaves_root_logger_alone():
    import subprocess
    import sys
    code = ("import runtime_fence, alerts, safe_resume, agent_scanner, "
            "fence_proxy, logging; assert not logging.getLogger().handlers")
    subprocess.run([sys.executable, "-c", code], check=True)


def test_integrity_check_passes_clean_and_catches_a_change(monkeypatch):
    assert rf.verify_self()
    verifier = rf.IntegrityVerifier("runtime_fence")
    assert verifier.verify().status is rf.IntegrityStatus.VERIFIED

    from runtime_fence import bypass_protection as bp
    monkeypatch.setitem(bp.EMBEDDED_CRITICAL_HASHES, "core.py", "sha256:0")
    assert not rf.verify_self()
    assert verifier.verify().status is rf.IntegrityStatus.TAMPERED


def test_kill_during_a_check_wins(post):
    f = fence(offline_mode=False)

    def killed_meanwhile(*args, **kwargs):
        f._remote_kill_received("stop")
        return response(200, allowed=True, riskScore=0)

    post.side_effect = killed_meanwhile
    assert not f.validate("buy", "x").allowed


def test_threads_cannot_overspend(post):
    import threading
    f = fence(offline_mode=False, spending_limit=100)
    barrier = threading.Barrier(4)

    def slow(*args, **kwargs):
        barrier.wait(10)  # all four are past the first check
        return response(200, allowed=True, riskScore=0)

    post.side_effect = slow
    threads = [
        threading.Thread(target=f.validate, args=("buy", "x", 60))
        for _ in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert f.total_spent == 60


@pytest.mark.parametrize("size", ["1", -1e12, float("nan")])
def test_bad_byte_counts_do_not_disable_exfiltration_checks(size):
    f = fence()
    assert not f.validate("read", "x", context={"bytes_accessed": size}).allowed
    results = [f.validate("read", f"t{i}").allowed for i in range(60)]
    assert not all(results)


@pytest.mark.parametrize("cfg,target", [
    ({"allowed_domains": ["api.example.com"]}, "https://evil.io/x"),
    ({"allowed_domains": []}, "https://evil.io/x"),
    ({"allowed_domains": ["api.example.com"]}, "https://api.example.com\\@evil.io/x"),
    ({"blocked_domains": ["Evil.io"]}, "HTTPS://evil.io/x"),
    ({"blocked_domains": ["evil.io"]}, "https://www.evil.io./x"),
])
def test_domain_rules_block(cfg, target):
    assert not fence(**cfg).validate("fetch", target).allowed


def test_domain_rules_allow_the_rest():
    f = fence(allowed_domains=["API.example.com"], blocked_domains=["evil.io"])
    assert f.validate("fetch", "https://api.example.com/x").allowed
    assert fence(blocked_domains=["evil.io"]).validate("fetch", "https://notevil.io/").allowed


def test_config_targets_take_globs_and_ignore_case():
    f = fence(blocked_targets=["*.pem", "production", "C:\\Windows"])
    for target in ("certs/a.pem", "Production", "C:\\Windows\\win.ini"):
        assert not f.validate("x", target).allowed
    with pytest.raises(ValueError):
        fence(blocked_targets=["re:("])


def test_kill_listener_sends_the_api_key():
    ws = mock.Mock()
    client = rf.KillPropagationClient("http://x", "a", lambda r: None, api_key="ks_1")
    client._on_open(ws)
    assert json.loads(ws.send.call_args[0][0]) == {
        "type": "register", "agent_id": "a", "token": "ks_1"
    }


def test_no_token_era_vote_provider():
    from runtime_fence import governance_separation
    assert not hasattr(governance_separation, "BagsVoteProvider")
