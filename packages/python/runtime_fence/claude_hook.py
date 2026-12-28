"""Check Claude Code tool calls against a policy file, as a PreToolUse hook.

Claude Code starts `fence hook` before each tool call and sends the call as
JSON on stdin. Exit code 2 refuses it. An allowed call prints nothing, so
Claude Code's own permission rules still apply to it.
"""

import hashlib
import json
import os
import pathlib
import posixpath
import re
import sys
import time
from typing import Any, List, Optional, Tuple

# The field that says what a call touches. File contents and descriptions are
# left out: a README that mentions .env is not a read of .env.
_COMMANDS = {"bash", "powershell", "monitor"}
_PATHS = {
    "read": "file_path",
    "write": "file_path",
    "edit": "file_path",
    "notebookedit": "notebook_path",
}
# Text for a person or another agent, whose own tool calls are checked too
_NO_TARGET = {
    "agent", "task", "askuserquestion", "exitplanmode", "todowrite",
    "taskcreate", "taskupdate", "sendmessage", "subagenthandback",
}
_READ_ONLY = {"read", "glob", "grep", "webfetch", "websearch"}


def _tidy(path: str) -> str:
    """The path with forward slashes and without //, /./ and /../."""
    return posixpath.normpath(path.replace("\\", "/"))


def _strings(value: Any) -> List[str]:
    """Every value in a tool's input, however deep."""
    if isinstance(value, dict):
        # shortcut: a key that looks like a field name is not checked, or
        # allowed_targets would refuse every call. Look the names up in the
        # tool's schema if one ever maps bare file names to contents.
        keys = [k for k in value if not re.fullmatch(r"[\w-]*", k)]
        return _strings(keys) + _strings(list(value.values()))
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    text = str(value)
    tidy = _tidy(text)
    if "://" in text or tidy in (".", text.replace("\\", "/")):
        return [text]
    return [text, tidy]


def _targets(tool: str, tool_input: dict, cwd: str) -> List[str]:
    """What this call touches. Every value, if we can't tell which matter."""
    def full(path: str) -> str:
        return _tidy(os.path.join(cwd, os.path.expanduser(path)))

    def field(name: str) -> str:
        value = tool_input.get(name) or ""
        if not isinstance(value, str):
            raise ValueError(f"{name} is not text")
        return value

    if tool in _NO_TARGET:
        return []
    if tool in _COMMANDS and field("command"):
        return [field("command")]
    if tool in _PATHS and field(_PATHS[tool]):
        return [full(field(_PATHS[tool]))]
    if tool in ("glob", "grep"):
        folder = full(field("path"))
        pattern = field("pattern" if tool == "glob" else "glob")
        return [folder, full(os.path.join(folder, pattern))]
    if tool == "webfetch" and field("url"):
        url = field("url")
        # Parsers drop tabs and turn look-alike letters into plain ones
        host = re.match(r"(?:\w+:)?[/\\]*([^/\\?#]*)", url)[1]
        if not host.isascii() or re.search(r"[\t\r\n]", url):
            raise ValueError("the host has to be in plain ASCII (xn--)")
        return [url]
    if tool == "websearch" and field("query"):
        return _strings([tool_input["query"], tool_input.get("allowed_domains")
                         or []])
    return _strings(tool_input)


def _touches_rules(targets: List[str], policy_path: str) -> bool:
    """Whether a call names the policy, Claude Code's settings or our folder.

    shortcut: this looks for the names in the text, so a shell command can
    hide them. Keep the policy where the agent's user can't write if that
    matters.
    """
    names = [os.path.basename(policy_path), ".claude/settings",
             ".runtime_fence"]
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        names.append(_tidy(os.environ["CLAUDE_CONFIG_DIR"]) + "/settings")
    policy = os.path.normcase(os.path.realpath(policy_path))
    for target in targets:
        text = target.replace("\\", "/")
        if any(name.lower() in text.lower() for name in names):
            return True
        if text.startswith("//"):
            continue  # Windows would log in to that host just to look
        try:
            if os.path.normcase(os.path.realpath(target)) == policy:
                return True
        except (OSError, ValueError):
            pass  # a command or a URL, not a path
    return False


def _mark(session: Any, rule: str) -> pathlib.Path:
    """The empty file that says a sequence rule's first step has happened.

    shortcut: nothing deletes these, since a session can be resumed months
    later. Clear out old ones if anybody ends up with thousands.
    """
    if not (isinstance(session, str) and session):
        raise ValueError("sequence rules need a session_id")
    name = hashlib.sha256(json.dumps([session, rule]).encode()).hexdigest()
    folder = pathlib.Path.home() / ".runtime_fence" / "claude-code"
    # Now, so a home we can't reach is an error and not "nothing happened"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder / name


def _exists(path: pathlib.Path) -> bool:
    """Unlike path.exists(), raises if we're not allowed to look."""
    try:
        path.stat()
        return True
    except FileNotFoundError:
        return False


def check(
    call: dict, policy_path: str, log_only: bool = False
) -> Tuple[Optional[str], str]:
    """Return ("deny" or "ask", why), or (None, "") if nothing objects.

    With log_only the call runs whatever this returns, so it can be the
    first step of a sequence even if it's refused.

    Raises on input or a policy it can't use. The caller must refuse then.
    """
    from . import FenceConfig, RuntimeFence
    from .policy_loader import FencePolicy, load_policy

    if not policy_path:
        raise ValueError("--policy is empty")
    policy = load_policy(policy_path)
    if policy == FencePolicy():
        raise ValueError(f"{policy_path} has no rules in it")
    name, tool_input = call["tool_name"], call["tool_input"]
    if not (isinstance(name, str) and name and isinstance(tool_input, dict)):
        raise ValueError("this is not a tool call")
    tool = name.lower()
    targets = _targets(tool, tool_input, str(call.get("cwd", "")))

    asked = []
    fence = RuntimeFence(FenceConfig(
        agent_id="claude-code",
        offline_mode=True,
        policy_path=policy_path,
        # Claude Code does the asking. Note that we should, and say no here.
        approver=lambda request: bool(asked.append(request)),
        # These count over time, and every call is a new process
        enable_behavioral=False,
        enable_sliding_window=False,
        # Its patterns are for text sent to the agent. They refuse about one
        # in 130 ordinary commands.
        enable_prompt_guard=False,
        # Made for single commands. It refuses $(...) and any path in /dev/
        enable_sandbox=False,
    ))
    marks = {r.name: _mark(call.get("session_id"), r.name)
             for r in policy.sequences}
    fence._sequences_started.update(r for r in marks if _exists(marks[r]))
    starts = fence._first_steps(name, targets)
    result = fence.validate(name, targets)

    if tool not in _READ_ONLY and _touches_rules(targets, policy_path):
        answer = "deny", (
            "the fence's files and Claude Code's settings can only be "
            "changed by hand"
        )
    elif result.allowed:
        answer = None, ""
    elif asked:
        answer = "ask", asked[0].reason or f"your policy asks before {name}"
    else:
        answer = "deny", "; ".join(result.reasons)

    # We don't hear what the person says, so a question counts as a yes
    if log_only or answer[0] != "deny":
        for rule in starts:
            marks[rule].touch()
    return answer


def _open_log(path: str):
    try:
        # Commands can hold passwords, so other users don't get to read it
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    except OSError as e:
        raise OSError(f"cannot write the log: {e}") from e
    return open(fd, "ab", buffering=0)


def _record(log, call: Any, decision: str, reason: str) -> None:
    """Write what would have happened to this call as one line of JSON."""
    try:
        tool = call["tool_name"]
        targets = _targets(
            tool.lower(), call["tool_input"], str(call.get("cwd", ""))
        )
    except Exception:  # the reason says what is wrong with it
        tool, targets = None, [repr(call)]
    if os.name == "nt":
        # Unlike elsewhere, two calls at once could overwrite each other's
        # line. This locks one byte far past the end until the file closes.
        import msvcrt
        log.seek(2**30)
        msvcrt.locking(log.fileno(), msvcrt.LK_LOCK, 1)
    line = json.dumps({
        "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "decision": decision,
        "tool": tool,
        "targets": [t[:500] for t in targets[:20]],
        "reason": reason[:500],
    }).encode() + b"\n"
    if log.write(line) != len(line):
        raise OSError("cannot write the log: is the disk full?")


def main(policy_path: str, log_path: Optional[str] = None) -> int:
    """Read one call from stdin, answer it and return the exit code.

    With a log_path nothing is refused. What would have been goes in that
    file, and only a file that can't be written refuses the call.
    """
    log = None if log_path is None else _open_log(log_path)
    call = None
    try:
        call = json.loads(sys.stdin.buffer.read())
        decision, reason = check(call, policy_path, bool(log))
    except BaseException as e:  # Claude Code lets the call run on other codes
        decision, reason = "deny", f"could not check this call: {e!r}"

    if log:
        if decision:
            _record(log, call, decision, reason)
            would = "ask about" if decision == "ask" else "refuse"
            print(json.dumps({"systemMessage": (
                f"Runtime Fence (log-only) would {would} this call: "
                f"{reason[:500]}"
            )}))
    elif decision == "ask":
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": f"Runtime Fence: {reason}",
        }}))
    elif decision == "deny":
        message = f"Blocked by Runtime Fence: {reason}\n"
        sys.stderr.buffer.write(message.encode("utf-8", "replace"))
        return 2
    return 0
