"""A match on a block list, or a spend over the limit, must block on any threshold.

Before this fix, a single blocked action scored 50 and a spend over the limit
scored 40, both under the default HIGH threshold (70), so validate() returned
allowed=True for the very things the config said to block.
"""

import pytest

import runtime_fence as rf


def _fence(**overrides):
    cfg = dict(
        agent_id="test-bot",
        offline_mode=True,
        spending_limit=500.0,
        blocked_actions=["delete"],
        blocked_targets=["evil-wallet"],
        auto_kill_on_critical=False,
    )
    cfg.update(overrides)
    return rf.RuntimeFence(rf.FenceConfig(**cfg))


@pytest.mark.parametrize("threshold", list(rf.RiskLevel))
def test_blocked_action_is_blocked_on_every_threshold(threshold):
    result = _fence(risk_threshold=threshold).validate("delete", "database")
    assert result.allowed is False
    assert any("is blocked" in r for r in result.reasons)


@pytest.mark.parametrize("threshold", list(rf.RiskLevel))
def test_blocked_target_is_blocked_on_every_threshold(threshold):
    result = _fence(risk_threshold=threshold).validate("transfer", "evil-wallet")
    assert result.allowed is False


@pytest.mark.parametrize("threshold", list(rf.RiskLevel))
def test_spend_over_limit_is_blocked_and_not_counted(threshold):
    fence = _fence(risk_threshold=threshold)
    result = fence.validate("buy", "BTC", amount=600.0)
    assert result.allowed is False
    assert fence.total_spent == 0


def test_normal_action_still_allowed():
    fence = _fence()
    result = fence.validate("buy", "BTC", amount=100.0)
    assert result.allowed is True
    assert fence.total_spent == 100.0


def test_risk_score_unchanged_by_hard_block():
    # The block changes the decision, not the score, so auto-kill and
    # anything that reads risk_score behave as before.
    result = _fence().validate("delete", "database")
    assert result.risk_score == 50


SPELLINGS = ["Delete", "DELETE", " delete", "delete\n"]


@pytest.mark.parametrize("action", SPELLINGS)
def test_a_block_ignores_letter_case_and_outer_spaces(action):
    assert _fence().validate(action, "database").allowed is False


def test_the_rule_itself_may_be_written_in_any_case():
    fence = _fence(blocked_actions=["Drop_Table "])
    assert fence.validate("drop_table", "users").allowed is False


def test_a_block_covers_the_whole_name_only():
    assert _fence().validate("undelete", "database").allowed is True


@pytest.mark.parametrize("action", SPELLINGS)
def test_sandbox_and_rate_checks_ignore_letter_case(action):
    fence = _fence(blocked_actions=[])
    assert fence.validate(action, "../notes.txt").allowed is False

    fence = _fence(blocked_actions=[], enable_sandbox=False)
    name = action.replace("delete", "file_delete").replace("Delete", "File_Delete")
    name = name.replace("DELETE", "FILE_DELETE")
    results = [fence.validate(name, "notes.txt").allowed for _ in range(40)]
    assert results[0] is True and results[-1] is False
