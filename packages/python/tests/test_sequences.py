"""sequences: two actions that are fine alone and not in that order."""

import threading

import pytest

pytest.importorskip("yaml")
import runtime_fence as rf

RULES = """
sequences:
  - name: private then web
    first: {targets: ["private/*"]}
    then: {actions: [fetch, send_email]}
"""


def _fence(tmp_path, rules=RULES, **overrides):
    path = tmp_path / "rules.yaml"
    path.write_text(rules, encoding="utf-8")
    cfg = dict(agent_id="bot", offline_mode=True, policy_path=str(path),
               auto_kill_on_critical=False)
    cfg.update(overrides)
    return rf.RuntimeFence(rf.FenceConfig(**cfg))


def test_the_second_step_is_refused_only_after_the_first(tmp_path):
    fence = _fence(tmp_path)
    assert fence.validate("fetch", "https://example.com").allowed
    assert fence.validate("read", "private/a.txt").allowed

    result = fence.validate(" Fetch", "https://example.com")
    assert not result.allowed and "private then web" in result.reasons[0]
    # It stays that way, and the rest still works
    assert not fence.validate("send_email", "ann").allowed
    assert fence.validate("read", "private/b.txt").allowed
    assert fence.validate("write", "notes").allowed


def test_one_call_that_does_both_is_refused(tmp_path):
    fence = _fence(tmp_path)
    assert not fence.validate("fetch", ["private/a", "example.com"]).allowed
    # It never ran, so it doesn't count as the first step
    assert fence.validate("fetch", "example.com").allowed


def test_a_refused_first_step_does_not_count(tmp_path):
    fence = _fence(tmp_path, RULES + "blocked_actions: [delete]")
    assert not fence.validate("delete", "private/a").allowed
    assert fence.validate("fetch", "example.com").allowed


def test_a_step_needs_both_its_action_and_its_target(tmp_path):
    fence = _fence(tmp_path, """
sequences:
  - name: s
    first: {actions: [read], targets: [private]}
    then: {actions: [run], targets: [curl]}
""")
    for action, target in (("list", "private"), ("read", "notes")):
        assert fence.validate(action, target).allowed
        assert fence.validate("run", "curl x").allowed
    assert fence.validate("read", "private").allowed
    assert fence.validate("run", "ls").allowed
    assert not fence.validate("run", "curl x").allowed


def test_it_counts_every_agent_behind_the_fence(tmp_path):
    fence = _fence(tmp_path)
    fence.validate("read", "private/a", metadata={"agent_id": "one"})
    result = fence.validate("fetch", "x", metadata={"agent_id": "two"})
    assert not result.allowed


def test_targets_can_come_from_an_iterator(tmp_path):
    fence = _fence(tmp_path)
    assert fence.validate("read", iter(["a", "private/a"])).allowed
    assert not fence.validate("fetch", iter(["x"])).allowed


@pytest.mark.parametrize("answer", [True, False])
def test_ask_puts_it_to_a_person_every_time(tmp_path, answer):
    asked = []
    fence = _fence(
        tmp_path, RULES + "    do: ask\n",
        approver=lambda request: asked.append(request.reason) or answer,
    )
    assert fence.validate("fetch", "x").allowed and not asked
    fence.validate("read", "private/a")
    for _ in range(2):
        assert fence.validate("fetch", "x").allowed is answer
    assert len(asked) == 2 and "private then web" in asked[0]


@pytest.mark.parametrize("do", ["block", "ask"])
def test_a_rule_that_starts_during_a_question_counts(tmp_path, do):
    def read_then_yes(request):
        assert fence.validate("read", "private/a").allowed
        return True

    fence = _fence(tmp_path, RULES + f"    do: {do}\nask_actions: [fetch]",
                   approver=read_then_yes)
    result = fence.validate("fetch", "x")
    assert not result.allowed and "private then web" in result.reasons[-1]


def test_two_rules_at_once_refuse_without_a_kill(tmp_path):
    fence = _fence(tmp_path, RULES + """
  - name: other
    first: {actions: [read]}
    then: {actions: [fetch]}
""", auto_kill_on_critical=True)
    fence.validate("read", "private/a")
    result = fence.validate("fetch", "x")
    assert not result.allowed and len(result.reasons) == 2
    assert fence.validate("read", "notes").allowed


def test_ask_without_an_approver_refuses(tmp_path):
    fence = _fence(tmp_path, RULES + "    do: ask\n")
    fence.validate("read", "private/a")
    assert not fence.validate("fetch", "x").allowed


def test_a_first_step_a_person_approved_counts(tmp_path):
    fence = _fence(tmp_path, RULES + "ask_actions: [read]",
                   approver=lambda request: True)
    assert fence.validate("read", "private/a").allowed
    assert not fence.validate("fetch", "x").allowed


def test_log_only_marks_it_and_counts_what_it_let_through(tmp_path):
    fence = _fence(tmp_path, RULES + "blocked_actions: [read]", log_only=True)
    assert fence.validate("read", "private/a").would_block
    result = fence.validate("fetch", "x")
    assert result.allowed and result.would_block
    assert "private then web" in result.reasons[0]


def test_a_reset_does_not_forget(tmp_path):
    fence = _fence(tmp_path)
    fence.validate("read", "private/a")
    fence.kill("x")
    fence.reset(reason="checked")
    assert not fence.validate("fetch", "x").allowed


def test_first_steps_from_many_threads_all_count(tmp_path):
    rules = "sequences:\n" + "".join(
        f"  - {{name: r{i}, first: {{actions: [a{i}]}}, "
        f"then: {{actions: [b{i}]}}}}\n" for i in range(20)
    )
    fence = _fence(tmp_path, rules, enable_behavioral=False)
    threads = [threading.Thread(target=fence.validate, args=(f"a{i}", "x"))
               for i in range(20)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert not any(fence.validate(f"b{i}", "x").allowed for i in range(20))


@pytest.mark.parametrize("rules", [
    "sequences: {name: a}",
    "sequences: {}",
    "sequences: ''",
    "sequences: false",
    "sequences: [x]",
    "sequences: [{name: a, first: {actions: [x]}}]",
    "sequences: [{first: {actions: [x]}, then: {actions: [y]}}]",
    "sequences: [{name: '', first: {actions: [x]}, then: {actions: [y]}}]",
    "sequences: [{name: a, first: {}, then: {actions: [y]}}]",
    "sequences: [{name: a, first: {actions: []}, then: {actions: [y]}}]",
    "sequences: [{name: a, first: {actions: x}, then: {actions: [y]}}]",
    "sequences: [{name: a, first: {actions: [' ']}, then: {actions: [y]}}]",
    "sequences: [{name: a, first: {actions: ['mcp__*']}, "
    "then: {actions: [y]}}]",
    "sequences: [{name: a, first: {action: [x]}, then: {actions: [y]}}]",
    "sequences: [{name: a, first: {targets: ['re:(']}, then: {actions: [y]}}]",
    "sequences: [{name: a, first: {actions: [x]}, then: {actions: [y]}, "
    "do: allow}]",
    "sequences: [{name: a, first: {actions: [x]}, then: {actions: [y]}}, "
    "{name: a, first: {actions: [p]}, then: {actions: [q]}}]",
])
def test_a_rule_that_could_not_work_is_an_error(tmp_path, rules):
    with pytest.raises(ValueError) as error:
        _fence(tmp_path, rules)
    assert "unknown key in policy" not in str(error.value)
