"""ask_actions: a person must say yes before the action goes ahead."""

import threading
import time

import pytest

import runtime_fence as rf


def _fence(approver=None, **overrides):
    cfg = dict(
        agent_id="bot",
        offline_mode=True,
        ask_actions=["send_email"],
        approver=approver,
        auto_kill_on_critical=False,
    )
    cfg.update(overrides)
    return rf.RuntimeFence(rf.FenceConfig(**cfg))


def test_only_listed_actions_ask_and_each_call_asks_again():
    asked = []
    fence = _fence(lambda request: asked.append(request.target) or True)

    assert fence.validate("read", "notes").allowed
    assert asked == []

    first = fence.validate("Send_Email ", "ann@example.com")
    assert first.allowed and "Approved by a person" in first.reasons
    assert fence.validate("send_email", "ann@example.com").allowed
    assert asked == ["ann@example.com"] * 2


async def _async_yes(request):
    return True


def _broken(request):
    raise RuntimeError("chat is down")


@pytest.mark.filterwarnings("ignore:coroutine")
@pytest.mark.parametrize(
    "approver",
    [None, lambda r: False, lambda r: None, lambda r: "no", lambda r: 1,
     _async_yes, _broken],
)
def test_anything_but_true_refuses(approver):
    result = _fence(approver).validate("send_email", "ann@example.com")
    assert result.allowed is False
    assert result.reasons


def test_no_answer_in_time_refuses_and_a_late_yes_changes_nothing():
    release = threading.Event()

    def slow(request):
        release.wait(10)
        return True

    fence = _fence(slow, approval_timeout=0.2)
    started = time.monotonic()
    result = fence.validate("send_email", "ann@example.com", amount=5)
    assert time.monotonic() - started < 5
    release.set()
    time.sleep(0.1)
    assert result.allowed is False
    assert fence.total_spent == 0


@pytest.mark.parametrize(
    "overrides, amount",
    [
        ({"blocked_actions": ["send_email"]}, 0),
        ({"blocked_targets": ["example.com"]}, 0),
        ({"spending_limit": 1}, 5),
    ],
)
def test_a_person_is_not_asked_about_what_is_blocked_anyway(overrides, amount):
    fence = _fence(lambda r: pytest.fail("asked"), **overrides)
    result = fence.validate("send_email", "ann@example.com", amount=amount)
    assert result.allowed is False


def test_a_kill_while_waiting_wins_over_the_yes():
    def kill_then_yes(request):
        fence.kill("stop")
        return True

    fence = _fence(kill_then_yes)
    assert fence.validate("send_email", "ann@example.com").allowed is False


def test_spending_while_waiting_counts():
    def spend_then_yes(request):
        assert fence.validate("buy", "shop", amount=8).allowed
        return True

    fence = _fence(spend_then_yes, spending_limit=10)
    assert fence.validate("send_email", "x", amount=5).allowed is False
    assert fence.total_spent == 8


def test_the_person_sees_a_wrapped_functions_arguments():
    seen, sent = [], []
    fence = _fence(lambda request: seen.append(request) or True)

    @fence.wrap_function("send_email", "mail")
    def send(to, body="hello"):
        sent.append(to)

    send("ann@example.com")
    assert sent == ["ann@example.com"]
    assert "ann@example.com" in seen[0].details and "hello" in seen[0].details


def test_arguments_shown_to_a_person_are_not_sent_to_the_api(monkeypatch):
    fence = _fence(lambda r: True, offline_mode=False)
    posted = []

    def call_api(action, target, amount, context):
        posted.append(context)
        return {"allowed": True, "riskScore": 0, "reasons": []}

    monkeypatch.setattr(fence, "_call_api", call_api)
    fence.wrap_function("send_email", "mail")(lambda secret: None)("s3cret")
    assert posted and "s3cret" not in str(posted)


def test_an_api_yes_does_not_replace_the_person(monkeypatch):
    fence = _fence(lambda r: False, offline_mode=False)
    monkeypatch.setattr(
        fence, "_call_api", lambda *a: {"allowed": True, "riskScore": 0}
    )
    assert fence.validate("send_email", "x").allowed is False


@pytest.mark.parametrize(
    "bad",
    [{"ask_actions": "send_email"}, {"approver": "yes"},
     {"approval_timeout": 0}, {"approval_timeout": float("nan")},
     {"approval_timeout": float("inf")}],
)
def test_bad_settings_refuse_to_start(bad):
    with pytest.raises(ValueError):
        _fence(**{"approver": lambda r: True, **bad})


@pytest.mark.parametrize(
    "typed, allowed", [("yes", True), ("YES ", True), ("y", False), ("", False)]
)
def test_terminal_prompt(monkeypatch, capsys, typed, allowed):
    monkeypatch.setattr("builtins.input", lambda prompt="": typed)
    fence = _fence(rf.ask_in_terminal)
    # The target tries to clear the screen and draw a harmless one
    result = fence.validate("send_email", "x\x1b[2J\nTarget: 'safe'\u202e")
    assert result.allowed is allowed
    shown = capsys.readouterr().out
    assert "\x1b" not in shown and "\u202e" not in shown
    assert "\nTarget: 'safe'" not in shown


def test_terminal_prompt_that_was_answered_too_late(monkeypatch):
    request = rf.ApprovalRequest("bot", "a", "t", 0.0, "{}", time.time() - 1)
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("asked"))
    assert rf.ask_in_terminal(request) is False
