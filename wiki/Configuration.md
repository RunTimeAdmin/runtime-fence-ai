# Configuration

## FenceConfig Options

| Option | Default | What it does |
|--------|---------|--------------|
| `agent_id` | required | Name of this agent |
| `blocked_actions` | `[]` | Actions to refuse. The whole name has to match; letter case and outer spaces don't matter. |
| `blocked_targets` | `[]` | Targets to refuse: plain text, globs (`*.pem`) or regexes (`re:^db-\d+$`) |
| `ask_actions` | `[]` | Actions a person has to approve each time. See [Asking a Person](#asking-a-person). |
| `approver` | none | The function that asks. Without one, every action in `ask_actions` is refused. |
| `approval_timeout` | `300.0` | Seconds to wait for an answer before refusing |
| `log_only` | `False` | Refuse nothing and log what would have been refused. See [Trying Rules First](#trying-rules-first). |
| `spending_limit` | `1000.0` | Most this fence may spend in total |
| `risk_threshold` | `RiskLevel.HIGH` | See [Risk Thresholds](#risk-thresholds) |
| `auto_kill_on_critical` | `True` | Trip the kill switch at a score of 90 |
| `preset` | `""` | One of the [presets](Agent-Presets.md) |
| `policy_path` | `""` | A YAML policy file. Replaces the preset. |
| `active_hours`, `active_days`, `timezone` | always, UTC | When the agent may act, such as `[9, 17]` and `["mon", "tue"]` |
| `cooldown_seconds` | `0.0` | Shortest time between two actions |
| `log_all_actions` | `True` | Keep the last 10,000 results in `fence.action_log` |
| `reset_token` | `""` | If set, `reset()` needs it as `auth_token` |
| `api_url`, `api_key` | local, none | Ask an API you run as well. Setting either one turns this on. |
| `offline_mode` | on without an API | Set `True` to never call the API |
| `fail_mode` | `"closed"` | `"closed"`, `"cached"` or `"open"`, for when the API doesn't answer |

The module switches (`enable_behavioral`, `enable_prompt_guard` and so on) are in [Security Hardening](Security-Hardening.md).

## Example Configuration

```python
from runtime_fence import RuntimeFence, FenceConfig, RiskLevel

config = FenceConfig(
    agent_id="billing-agent",
    blocked_actions=["delete", "exec", "sudo", "drop_table"],
    blocked_targets=[".env", "production", "wallet", "credentials"],
    spending_limit=100.0,
    risk_threshold=RiskLevel.MEDIUM,
)

fence = RuntimeFence(config)
```

## Risk Thresholds

An action is refused when its score reaches the threshold.

| `risk_threshold` | Refuses from |
|------------------|--------------|
| `RiskLevel.LOW` | 25 |
| `RiskLevel.MEDIUM` | 50 |
| `RiskLevel.HIGH` | 70 |
| `RiskLevel.CRITICAL` | 70, the same as `HIGH` |

Block lists and spending limits apply whatever the score.

## Asking a Person

List the actions in `ask_actions` and set an `approver`. `ask_in_terminal` asks in the terminal, and only a typed "yes" approves. Policy files can hold `ask_actions` too, for everyone or for one agent, and the lists add up. The approver is always set in code.

To ask somewhere else, write a function that takes the request and returns `True` or `False`:

```python
from runtime_fence import RuntimeFence, FenceConfig

def ask_on_chat(request):
    text = (f"{request.agent_id!r} wants {request.action!r} on {request.target!r}: "
            f"{request.details} {request.reason}")
    return post_and_wait_for_button(text)  # your code, True or False

fence = RuntimeFence(FenceConfig(
    agent_id="mail-agent",
    ask_actions=["send_email"],
    approver=ask_on_chat,
))
```

How it behaves:

- The agent waits while the question is open. After `approval_timeout` seconds the action is refused, and a late yes does nothing.
- Only `True` is a yes. An error or any other value refuses, and so does an `async` function, because the fence doesn't await it.
- Every call is asked about again, even an identical one.
- The fence asks last. Something a block list, a spending limit or the kill switch refuses is never asked about, and a kill during the wait beats a yes.
- `validate()` blocks its thread. In async code, call it with `await asyncio.to_thread(fence.validate, ...)`. Tools from `wrap_tools_with_fence()` already do that for async calls.

`request` has `agent_id`, `action`, `target`, `amount`, `details`, `expires_at` and `reason`. The reason is empty unless a [rule about order](#rules-about-order) wants to ask. The agent picks the action and target, so show them with `!r`, as above, or a crafted target could fake part of the message. `details` is escaped already. It holds the `context` and `metadata` given to `validate()`, or every argument of a function under `wrap_function()`, so a password passed as an argument shows up there.

The question is asked inside the agent's own process. Code running there can replace the approver, the same as it can switch off the fence.

## Rules About Order

Some actions are fine until something else has happened. Reading a private file is normal work and so is fetching a web page, but a fetch after the read can carry the file out. List pairs like that under `sequences` in a policy file:

```yaml
sequences:
  - name: private files then the web
    first:
      targets: ["client-files"]  # a folder name that nothing else uses
    then:
      actions: [fetch, send_email]

  - name: web page then push
    first:
      actions: [fetch]
    then:
      targets: ["git push"]
    do: ask
```

Once an action has matched `first`, the fence refuses every later one that matches `then`. With `do: ask`, your [approver](#asking-a-person) is asked each time, and `request.reason` names the rule. A step takes `actions`, `targets` or both, and with both they both have to match. They're matched like `blocked_actions` and `blocked_targets`, so an action is a whole name with no `*`.

Use the folder's own name as the target if you can. A pattern such as `~/client-files` misses other spellings of the same path, and one that ends in `/` or `/*` misses a search of the folder itself. A missed first step gives no warning.

- It never expires, because an agent could wait. `reset()` doesn't clear it either. A new `RuntimeFence` starts clean.
- All agents behind one fence count together, so one can't read the file and have another send it. Two fences don't know about each other.
- One call that matches both steps is stopped too, even as the very first call. That catches a command that names the private folder and does the upload. It also means that steps which overlap refuse more than you may expect.
- A refused action isn't a first step, since it didn't happen.
- The fence goes by actions and targets and never sees what's in them. After the first step it stops everything that matches `then`, including calls that have nothing to do with the private file.

These rules only go in a policy file, so they need `pip install "runtime-fence[policy]"`.

## Trying Rules First

With `log_only=True` the fence refuses nothing, so you can see what a set of rules would do before you turn it on. **Nothing is protected while it's on**, apart from the kill switch.

```python
fence = RuntimeFence(FenceConfig(
    agent_id="billing-agent",
    policy_path="policy.yaml",
    log_only=True,
))

result = fence.validate("delete", "users")
print(result.allowed, result.would_block, result.reasons)
```

This prints `True True` and the reasons if the policy blocks `delete`. The fence also logs a `[WOULD BLOCK]` warning, and `fence.get_status()` has a `would_block_count`.

- `fence.kill()` still stops the agent. A critical action doesn't trip the kill switch. It logs that it would have.
- Nobody is asked about `ask_actions`. They count as refused.
- Each action is judged by itself. With the rules on, a critical action would have killed the agent and everything after it would be refused too.
- A spend over the limit isn't added to `total_spent`, the same as when it's refused, even though the agent did spend it.
- It works in offline mode only. A policy file can't turn it on, but [your own JSON](#json-settings) can if you pass all of it to `FenceConfig`.

For Claude Code, use [`--log-only`](#trying-it-first) instead.

## Claude Code

`fence hook` is a [PreToolUse hook](https://code.claude.com/docs/en/hooks#pretooluse). Claude Code starts it before each tool call, and it checks the call against a policy file. Install it with `pip install "runtime-fence[policy]"`, then add this to `~/.claude/settings.json`, or to `.claude/settings.json` in one project:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "fence",
            "args": ["hook", "--policy", "/home/me/claude-policy.yaml"],
            "timeout": 30,
            "onFailure": "block"
          }
        ]
      }
    ]
  }
}
```

Use the full path to your policy. If `fence` lives in a virtual environment, give the full path to that as well. Start a new session and ask Claude to read a file you blocked, to see it refuse.

Keep `"onFailure": "block"`. Without it, Claude Code runs the call when the hook is missing, crashes or takes too long. It needs Claude Code 2.1.295 or later.

The action is Claude Code's name for the tool: `Bash`, `PowerShell`, `Read`, `Write`, `Edit`, `WebFetch`, or `mcp__server__tool` for an MCP tool. Block lists and `ask_actions` ignore letter case, but `allowed_actions` needs the exact name. The target is the command, file path, search folder, search query or web address, and paths are made absolute first. For a tool the hook doesn't know, every value in the call is a target. Rules for one agent go under `claude-code`.

What you get back:

- **Refused**: the call doesn't run, and Claude is told why.
- **In `ask_actions`**: Claude Code asks you. In a `-p` run with nobody to ask, the call is refused. Claude Code never asks about `SubagentHandback`, the tool a subagent reports with.
- **Allowed**: the hook says nothing, so Claude Code's own permission rules still decide.
- **Something went wrong**: refused. That covers a missing, broken or empty policy and input the hook can't read.

### Order within a session

[`sequences`](#rules-about-order) work here too, with Claude Code's tool names. A shell command can reach the web as well, so give it a rule of its own:

```yaml
sequences:
  - name: client files then the web
    first:
      targets: ["client-files"]
    then:
      actions: [WebFetch, WebSearch]
    do: ask

  - name: client files then a shell upload
    first:
      targets: ["client-files"]
    then:
      actions: [Bash, PowerShell, Monitor]
      targets: ["curl", "wget", "Invoke-WebRequest", "git push"]
    do: ask
```

The hook remembers first steps for the whole session, subagents included, and still knows them when you resume it. `/clear` starts a new session. It keeps an empty file for each one in `~/.runtime_fence/claude-code`, and refuses every call if it can't reach that folder. Calls that name `.runtime_fence` are refused, shell commands like `ls` included. Only the `Read`, `Glob` and `Grep` tools may look.

A first step counts when the hook lets it through or asks about it. It isn't told what happens next, so a call that you or Claude Code then turn down still counts. `Agent`, `SendMessage` and the other tools that only pass text along have no targets here, so a step for those can only use `actions`.

### Trying it first

Add `"--log-only", "/home/me/fence-trial.jsonl"` to the end of `args`, with a full path of your own. The hook then refuses nothing and doesn't ask. For each call it would have refused or asked about, Claude Code shows you a message and the file gets a line:

```json
{"time": "2026-12-27T18:04:11Z", "decision": "deny", "tool": "Bash", "targets": ["cat .env"], "reason": "Target blocked by policy: .env"}
```

`decision` is `deny` or `ask`. Take the two arguments out again to turn the rules on.

**Nothing is protected during a trial**, your policy file and Claude Code's settings included. A policy that's missing or broken shows up in the file too, as a call the hook could not check. That call runs too, but it isn't a first step for [`sequences`](#order-within-a-session). The exception is the file itself: if the hook can't write to it, the call is refused.

The file holds commands as they were typed, up to 500 characters each, so it can contain passwords. Keep it out of your repository and delete it when you're done.

### What it doesn't do

- It reads the text of a command and doesn't run it. `cat .e*v` or a small script gets past a block on `.env`. Use Claude Code's [sandbox](https://code.claude.com/docs/en/sandboxing) for a real boundary.
- A search is checked by its folder and file pattern, not by what it finds. `Grep` over a whole project can show lines from a `.pem` file you blocked. Add a [`Read` deny rule](https://code.claude.com/docs/en/permissions#read-and-edit) in Claude Code for those files too. It tries to apply those to searches.
- Links aren't followed, so a link with another name reaches a blocked file.
- It refuses calls that name the policy file or a path with `.claude/settings` in it, except to read them. `cd .claude && rm settings.json` gets past that, so keep the policy somewhere Claude's user can't write if you need to be sure. It also means a harmless command that mentions one of those names is refused.
- Files you mention with `@` in a prompt are added without a tool call, so no hook sees them.
- A [`sequences`](#order-within-a-session) rule sees the text of a call too, so a search over a parent folder, a script that opens the file or a file you add with `@` isn't a first step. `/branch` and `--fork-session` copy the conversation into a new session, which starts with no first steps. A command that was already running keeps running.
- Each call is a new process. Rate limits, spending limits, cooldowns and the kill switch don't carry over from one call to the next. The injection patterns, behavior checks and action sandbox are off, because they refuse too many ordinary commands or need that history.
- It adds about half a second to each tool call on the Windows PC we measured, most of it Python starting.

## Environment Variables

The fence reads one variable. `FENCE_POLICY_PATH` names the policy file to load when `policy_path` isn't set. Without either, the fence loads `fence_policy.yaml` from the current folder, or `~/.runtime_fence/policy.yaml`, if one exists. The alert helpers and the LLM judge read their own, listed below.

## JSON Settings

There is no settings file to load, but you can fill in `FenceConfig` from your own JSON:

```json
{
  "agent_id": "my-agent",
  "blocked_actions": ["delete", "exec"],
  "blocked_targets": [".env", "production"],
  "spending_limit": 100,
  "risk_threshold": "medium"
}
```

```python
import json
from runtime_fence import RuntimeFence, FenceConfig, RiskLevel

with open("fence_config.json") as f:
    data = json.load(f)

data["risk_threshold"] = RiskLevel(data["risk_threshold"])
fence = RuntimeFence(FenceConfig(**data))
```

A policy file does more, including limits for each agent. Start from [`fence_policy.example.yaml`](../packages/python/fence_policy.example.yaml).

## Logging

Results are kept in memory, in `fence.action_log`. Nothing is written to disk. To save them, send Python's `runtime_fence` logger to a file:

```python
import logging

handler = logging.FileHandler("fence.log", encoding="utf-8")
handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
logger = logging.getLogger("runtime_fence")
logger.addHandler(handler)
logger.setLevel(logging.INFO)
```

## Alerts

`alerts.py` sends email, and SMS through Twilio. The fence doesn't call it, so you do:

```python
from alerts import AlertConfig, AlertManager

alerts = AlertManager(AlertConfig(to_emails=["admin@example.com"]))

result = fence.validate("delete", "users")
if not result.allowed:
    alerts.alert_blocked_action(
        "my-agent", result.action, result.target, result.risk_score, result.reasons
    )
```

It takes the mail and SMS settings from these variables:

```bash
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=you@example.com
SMTP_PASSWORD=your_app_password
ALERT_TO_EMAILS=admin@example.com,security@example.com
TWILIO_SID=your_account_sid
TWILIO_TOKEN=your_auth_token
TWILIO_FROM=+15555550100
ALERT_SMS_NUMBERS=+15555550101
```

SMS also needs `sms_enabled=True` in `AlertConfig` and `pip install "runtime-fence[alerts]"`.

The LLM judge reads `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`.

## Resuming After a Kill

`fence.reset(reason="...")` resumes at once. For a waiting period or an approval step, `safe_resume.py` keeps track of who may resume and when. It isn't connected to the fence, so you call `reset()` when it agrees:

```python
from safe_resume import ResumeManager, ResumeMode, ResumePolicy

manager = ResumeManager(ResumePolicy(mode=ResumeMode.COOLDOWN, cooldown_seconds=300))

fence.kill("odd behavior")
manager.record_kill("my-agent", "odd behavior")

answer = manager.request_resume("my-agent", user_id="alice", reason="checked the log")
if answer["status"] == "resumed":  # "blocked" until the 5 minutes are up
    fence.reset(reason="checked the log")
```
