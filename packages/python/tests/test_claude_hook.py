"""`fence hook`: check a Claude Code tool call before it runs."""

import json
import os
import pathlib
import subprocess
import sys

import pytest

pytest.importorskip("yaml")
from runtime_fence.claude_hook import check

ROOT = pathlib.Path(__file__).parent.parent
POLICY = """
blocked_actions: [WebSearch, mcp__github__delete_repo]
ask_actions: [WebFetch]
blocked_targets: [".env", "*.pem", "git push --force", "evil.example",
  "secrets/prod"]
"""


@pytest.fixture
def policy(tmp_path):
    path = tmp_path / "rules.yaml"
    path.write_text(POLICY, encoding="utf-8")
    return str(path)


def call(tool, **tool_input):
    return {"hook_event_name": "PreToolUse", "tool_name": tool,
            "tool_input": tool_input, "cwd": "/work"}


@pytest.mark.parametrize("payload, decision", [
    (call("Bash", command="npm test"), None),
    (call("Bash", command='git commit -m "$(cat <<EOF\nfix\nEOF\n)"'), None),
    (call("Bash", command="ls", description="not .env"), None),
    (call("Bash", command="python -c \"eval('1')\"; rm -r build"), None),
    (call("Bash", command="cd a && git push --force origin main"), "deny"),
    (call("PowerShell", command="Get-Content .ENV"), "deny"),
    (call("Monitor", command="tail -f .env"), "deny"),
    (call("Read", file_path="C:\\work\\.env"), "deny"),
    (call("Read", file_path="/home/me/dev/token_utils.py"), None),
    (call("Edit", file_path="/work/a.pem", old_string="a", new_string="b"),
     "deny"),
    # What a file says is not where it goes
    (call("Write", file_path="/work/README.md", content="copy .env"), None),
    (call("Edit", file_path="/w/a.md", old_string=".env", new_string="x"),
     None),
    (call("NotebookEdit", notebook_path="/w/.env", new_source=""), "deny"),
    (call("Glob", pattern="**/*.pem"), "deny"),
    (call("Glob", pattern="*", path="/work/.env"), "deny"),
    (call("Grep", pattern="process.env", path="/work"), None),
    (call("Grep", pattern="KEY", glob=".env*"), "deny"),
    (call("WebFetch", url="https://example.com/a"), "ask"),
    (call("WebFetch", url="https://evil.example/a"), "deny"),
    (call("websearch", query="cats"), "deny"),
    (call("mcp__github__delete_repo", repo="x"), "deny"),
    # A tool we don't know: every value is checked, however deep
    (call("mcp__files__copy", items=[{"from": "/work/.env"}]), "deny"),
    (call("mcp__files__copy", items=[{"from": "/work/a"}]), None),
    # A map of path to content
    (call("mcp__files__write", files={"/work/.env": "x"}), "deny"),
    (call("mcp__files__write", files={"/work/a": "x"}), None),
    # Other ways to write the same path
    (call("Grep", pattern="x", path="secrets/prod"), "deny"),
    (call("Grep", pattern="x", path="secrets/x/../prod"), "deny"),
    (call("Read", file_path="/work/secrets/./prod/k"), "deny"),
    (call("Read", file_path="/work/secrets//prod/k"), "deny"),
    (call("mcp__files__read", path="/work/secrets/x/../prod/k"), "deny"),
    (call("WebSearch2", allowed_domains=["evil.example"]), "deny"),
    (call("SubagentHandback", message="I found .env in .claude/settings.json"),
     None),
    # Its own tool calls come through the hook as well
    (call("Agent", prompt="look at .env.example", description="d"), None),
])
def test_decisions(policy, payload, decision):
    assert check(payload, policy)[0] == decision


@pytest.mark.parametrize("payload", [
    call("Write", file_path="{policy}", content=""),
    call("Edit", file_path="/work/.claude/settings.json"),
    call("Write", file_path="C:\\work\\.claude\\settings.local.json"),
    call("Bash", command="echo > {policy}"),
    call("Bash", command="rm rules.yaml"),
    call("PowerShell", command="ri ~\\.Claude\\Settings.json"),
    call("mcp__files__write", path="/work/.claude/settings.json"),
    call("mcp__files__write", path="/work/.claude/x/..//settings.json"),
    call("mcp__files__write", files={"/work/.claude/settings.json": "{}"}),
    call("Write", file_path="/work/.claude/./settings.json", content=""),
])
def test_the_agent_cannot_edit_its_own_rules(policy, payload):
    text = json.dumps(payload).replace("{policy}", json.dumps(policy)[1:-1])
    decision, reason = check(json.loads(text), policy)
    assert decision == "deny" and "by hand" in reason


def test_a_moved_settings_folder_is_covered(policy, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/home/me/cc")
    payload = call("Write", file_path="/home/me/cc/settings.json", content="")
    assert check(payload, policy)[0] == "deny"


def test_a_network_path_is_not_opened(policy, monkeypatch):
    seen = []
    real = os.path.realpath
    monkeypatch.setattr(os.path, "realpath", lambda p, **k: (
        seen.append(str(p)), real(policy))[1])
    check(call("Write", file_path="//host/share/x", content=""), policy)
    assert not [p for p in seen if "host" in p]


@pytest.mark.parametrize("url", [
    "https://ev\til.example/", "https://\uff45vil.example/",
    "https://evil\u3002example/", "https:/\\\uff45vil.example",
    "\uff45vil.example/a",
])
def test_a_disguised_host_is_refused(policy, url):
    with pytest.raises(ValueError):
        check(call("WebFetch", url=url), policy)


def test_a_search_result_domain_is_a_target(tmp_path):
    path = tmp_path / "p.yaml"
    path.write_text("blocked_targets: [evil.example]", encoding="utf-8")
    payload = call("WebSearch", query="x", allowed_domains=["evil.example"])
    assert check(payload, str(path))[0] == "deny"


@pytest.mark.parametrize("payload, decision", [
    (call("Glob", pattern="*.py"), None),
    (call("Glob", pattern="*.py", path="src"), None),
    (call("Glob", pattern="/etc/*"), "deny"),
    (call("Glob", pattern="../etc/*"), "deny"),
    (call("mcp__files__read", path="/work/a"), None),
])
def test_allowed_targets(tmp_path, payload, decision):
    path = tmp_path / "p.yaml"
    path.write_text('allowed_targets: ["*/work", "*/work/*"]', encoding="utf-8")
    assert check(payload, str(path))[0] == decision


@pytest.mark.parametrize("text", ["", "# rules", "[]", "false", "{}"])
def test_a_policy_without_rules_is_refused(tmp_path, text):
    path = tmp_path / "p.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        check(call("Read", file_path="/w/a"), str(path))


def test_reading_the_rules_is_fine(policy):
    assert check(call("Read", file_path=policy), policy)[0] is None


@pytest.mark.parametrize("payload", [
    [], {}, {"tool_name": "Bash"}, {"tool_name": "", "tool_input": {}},
    {"tool_name": "Bash", "tool_input": "ls"},
    {"tool_name": ["Bash"], "tool_input": {}},
])
def test_input_it_does_not_understand_raises(policy, payload):
    with pytest.raises(Exception):
        check(payload, policy)


def test_a_known_tool_with_unknown_fields_is_checked_in_full(policy):
    assert check(call("Read", path="/work/.env"), policy)[0] == "deny"


def run(stdin, *args, first="", **env):
    path = [first, str(ROOT), os.environ.get("PYTHONPATH", "")]
    return subprocess.run(
        [sys.executable, str(ROOT / "cli.py"), "hook", *args],
        input=stdin, capture_output=True, timeout=60,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, path)),
             **env},
    )


def test_exit_codes_and_output(policy, tmp_path):
    def go(payload):
        return run(json.dumps(payload).encode(), "--policy", policy)

    allowed = go(call("Bash", command="ls"))
    # Nothing at all, so Claude Code's own permission rules still decide
    assert (allowed.returncode, allowed.stdout) == (0, b"")

    denied = go(call("Bash", command="cat .env # \ud83d\ude00 \u202e"))
    assert denied.returncode == 2 and b".env" in denied.stderr

    asked = go(call("WebFetch", url="https://example.com"))
    output = json.loads(asked.stdout)["hookSpecificOutput"]
    assert asked.returncode == 0
    assert output["hookEventName"] == "PreToolUse"
    assert output["permissionDecision"] == "ask"
    assert "WebFetch" in output["permissionDecisionReason"]


def test_every_failure_blocks(policy, tmp_path):
    good = json.dumps(call("Bash", command="ls")).encode()
    broken = tmp_path / "broken.yaml"
    broken.write_text("blocked_action: [x]", encoding="utf-8")
    shadow = tmp_path / "shadow"
    shadow.mkdir()
    (shadow / "yaml.py").write_text("raise ImportError('gone')")
    for why, result in (
        (b"JSONDecodeError", run(b"not json", "--policy", policy)),
        (b"JSONDecodeError", run(b"", "--policy", policy)),
        (b"--policy", run(good)),
        (b"--policy", run(good, "--policy", "")),
        (b"missing.yaml", run(good, "--policy", str(tmp_path / "missing.yaml"))),
        (b"blocked_action", run(good, "--policy", str(broken))),
        (b"PyYAML", run(good, "--policy", policy, first=str(shadow))),
    ):
        assert result.returncode == 2 and why in result.stderr


def test_a_policy_in_the_current_folder_is_not_picked_up(policy, tmp_path):
    (tmp_path / "fence_policy.yaml").write_text("{}", encoding="utf-8")
    payload = json.dumps(call("Read", file_path="/w/.env")).encode()
    result = run(payload, "--policy", policy, FENCE_POLICY_PATH=str(
        tmp_path / "fence_policy.yaml"
    ))
    assert result.returncode == 2


def test_log_only_lets_calls_run_and_records_them(policy, tmp_path):
    log = tmp_path / "trial.jsonl"

    def go(payload):
        return run(json.dumps(payload).encode(), "--policy", policy,
                   "--log-only", str(log))

    allowed = go(call("Bash", command="ls"))
    assert (allowed.returncode, allowed.stdout) == (0, b"")
    assert log.read_text(encoding="utf-8") == ""

    for payload, decision, target in (
        (call("Bash", command="cat .env # \ud83d\ude00"), "deny", "cat .env"),
        (call("WebFetch", url="https://example.com"), "ask", "example.com"),
        (call("Write", file_path=policy, content="x"), "deny", "rules.yaml"),
        (call("mcp__a__b", x=".env" + "a" * 9000), "deny", ".env"),
    ):
        before = len(log.read_text(encoding="utf-8").splitlines())
        result = go(payload)
        # A message for the user, and no decision about the call
        assert result.returncode == 0
        output = json.loads(result.stdout)
        assert list(output) == ["systemMessage"]
        assert "log-only" in output["systemMessage"]
        lines = log.read_text(encoding="utf-8").splitlines()
        assert len(lines) == before + 1 and len(lines[-1]) < 2000
        entry = json.loads(lines[-1])
        assert (entry["decision"], entry["tool"]) == (
            decision, payload["tool_name"])
        assert target in entry["targets"][0] and entry["reason"]


def test_log_only_records_a_call_it_cannot_check(policy, tmp_path):
    log = tmp_path / "trial.jsonl"
    for stdin, rules in (
        (b"not json", policy),
        (json.dumps(call("Bash", command="ls")).encode(), "missing.yaml"),
    ):
        result = run(stdin, "--policy", rules, "--log-only", str(log))
        assert result.returncode == 0
    entries = [json.loads(x) for x in log.read_text("utf-8").splitlines()]
    assert ["could not check" in e["reason"] for e in entries] == [True, True]


def test_a_line_cut_short_is_an_error():
    class Full:
        def fileno(self):
            return self.file.fileno()

        def seek(self, *args):
            return 0

        def write(self, line):
            return len(line) - 1

    from runtime_fence.claude_hook import _record
    with open(os.devnull, "wb") as Full.file, pytest.raises(OSError):
        _record(Full(), None, "deny", "x")


def test_log_only_shows_a_call_with_a_disguised_host(policy, tmp_path):
    log = tmp_path / "trial.jsonl"
    payload = call("WebFetch", url="https://evil\u3002example/")
    result = run(json.dumps(payload).encode(), "--policy", policy,
                 "--log-only", str(log))
    assert result.returncode == 0
    entry = json.loads(log.read_text(encoding="utf-8"))
    assert "WebFetch" in entry["targets"][0]


def test_log_only_refuses_when_it_cannot_write(policy, tmp_path):
    for command in ("ls", "cat .env"):
        payload = json.dumps(call("Bash", command=command)).encode()
        for log in ("", str(tmp_path), str(tmp_path / "gone" / "x.jsonl")):
            result = run(payload, "--policy", policy, "--log-only", log)
            assert result.returncode == 2 and b"log" in result.stderr


def test_calls_at_the_same_time_each_get_a_line(tmp_path):
    log = tmp_path / "trial.jsonl"
    code = (
        "import sys; from runtime_fence.claude_hook import _open_log, _record\n"
        "for i in range(100):\n"
        "    with _open_log(sys.argv[1]) as log:\n"
        "        _record(log, None, 'deny', 'x' * 300)\n"
    )
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        [str(ROOT), os.environ.get("PYTHONPATH", "")])}
    writers = [subprocess.Popen([sys.executable, "-c", code, str(log)], env=env)
               for _ in range(4)]
    assert [w.wait(60) for w in writers] == [0] * 4
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 400 and all(json.loads(x)["reason"] for x in lines)
