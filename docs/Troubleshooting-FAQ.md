# Troubleshooting & FAQ

Answers for Runtime Fence 1.3.0, checked against the code.

## Table of Contents

1. [Installation](#installation)
2. [Blocked actions and kills](#blocked-actions-and-kills)
3. [The API](#the-api)
4. [Performance](#performance)
5. [Agent frameworks](#agent-frameworks)
6. [FAQ](#faq)

---

## Installation

### pip can't find runtime-fence

It needs Python 3.10 or later. Check with `python --version`, then:

```bash
python -m pip install --upgrade pip
python -m pip install runtime-fence
```

Avoid 1.0.0, which can allow actions it should block.

### `fence` is not recognized

pip put the command in a scripts folder that isn't on your PATH. The easy way out is to install into a virtual environment and activate it.

### The tray app doesn't start

```bash
pip install "runtime-fence[desktop]"
fence start
```

On Mac and Linux you can run the installer from `packages/python` instead: `chmod +x install_fence.sh`, then `./install_fence.sh`. It asks for your password once, to put `fence` in `/usr/local/bin`. Don't run the whole script with `sudo`.

### npm install fails

The Node.js parts need Node 18 or later. Run `npm ci` in the root of the repo, not inside a package.

---

## Blocked actions and kills

### An action was blocked and I don't know why

`validate()` tells you:

```python
from runtime_fence import RuntimeFence, FenceConfig

fence = RuntimeFence(FenceConfig(agent_id="my-agent", blocked_targets=["payroll"]))

result = fence.validate("read", "payroll.csv")
print(result.allowed)     # False
print(result.risk_score)  # 50
print(result.reasons)     # ["Target 'payroll.csv' is blocked"]
```

`reasons` can be empty when the score alone was too high. The score has to stay under your `risk_threshold`: 25 for `LOW`, 50 for `MEDIUM`, 70 for `HIGH` (the default). `CRITICAL` doesn't loosen that, because 70 and up is always blocked. An absolute path scores 40 and a shell command 50, so `LOW` blocks both and `MEDIUM` blocks the shell command.

There is no exception list. If an entry in `blocked_targets` catches too much, make it narrower. Plain text matches anywhere in the target, so `prod` also blocks `products.csv`. Use a glob (`*.pem`) or a regex (`re:^prod-db$`).

### The agent was killed and I didn't do it

A score of 90 or more kills the agent. These get there:

- a blocked action on a blocked target
- a dangerous command, such as `rm -rf`
- text that looks like prompt injection or hidden code
- too many of the same action, for example more than 100 `file_read` in a minute (the limits are in [`behavioral_thresholds.py`](../packages/python/runtime_fence/behavioral_thresholds.py))

A kill from the API or its dashboard does the same thing. To see what happened, read the log, then reset:

```python
print(fence.get_status())  # killed, total_spent, blocked_count, ...

for entry in list(fence.action_log)[-10:]:
    print(entry.timestamp, entry.action, entry.target, entry.risk_score, entry.reasons)

fence.reset(reason="checked the log")
```

`reset()` needs a reason. It also sets `total_spent` back to zero. If you set `reset_token` in the config, pass it as `auth_token`.

To block critical actions without killing the agent, set `auto_kill_on_critical=False`. To turn off the action counters, set `enable_behavioral=False`.

### Everything is blocked after 50 files

An agent that touches more than 50 different targets looks like it's copying your data out, and scores 85 from then on. If that's its normal job, set `enable_behavioral=False`. Your block lists and spending limits still apply.

### A preset blocks everything at night

Some presets limit working hours, in UTC, and set a pause between actions. The reason starts with "Time restriction". Read [`rule_packs.py`](../packages/python/runtime_fence/rule_packs.py) before you pick one, or write a policy file.

---

## The API

The Python package doesn't need the API. It only calls one if you set `api_key` or `api_url`. See the [API Reference](API-Reference.md) for running it.

### 401 Unauthorized

```json
{"error": "Unauthorized", "message": "Valid API key or JWT token required"}
```

API keys are `ks_` and 48 hex characters. If yours is lost, log in and get a new one from `POST /api/auth/refresh-key`.

Tokens last 24 hours. Log in again, or call `POST /api/auth/refresh` before the old one expires. API keys don't expire.

### 429 Too Many Requests

The API takes 100 requests a minute from each IP address, and every `validate()` call from a connected fence is one of them. `retryAfter` in the answer is the number of seconds to wait. Kills have their own limit, so a busy agent can't stop you from killing it.

If the API is behind a proxy and everyone gets this error at once, set [`TRUST_PROXY`](API-Reference.md#behind-a-proxy).

### The API is down

`fail_mode` decides what the fence does:

| `fail_mode` | Without an answer from the API |
|-------------|--------------------------------|
| `closed` (default) | Blocks every action |
| `cached` | Repeats the last result for the same action and target if it's under five minutes old. Blocks everything else, and forgets its answers on a restart. Use 1.2.2 or later: [older versions](../CHANGELOG.md) trusted a file that others might be able to change. |
| `open` | Relies on the local checks alone. Your block lists and limits still apply. |

```python
fence = RuntimeFence(FenceConfig(
    agent_id="my-agent",
    api_url="http://localhost:3001",
    api_key="ks_...",
    fail_mode="cached",
))
```

The fence waits up to 5 seconds for each answer. You can't change that in the config.

### The dashboard kills an agent but it keeps going

The agent hears about a remote kill over a WebSocket, which needs an extra package:

```bash
pip install "runtime-fence[distributed]"
```

Set `api_key` to the key of the account that registered the agent. With the wrong key the server refuses, and the fence logs "No remote kills".

---

## Performance

### Validation is slow

The local checks take about a millisecond. If yours take longer, the fence is probably calling an API or an LLM. Set `offline_mode=True` to skip the API, and check that `enable_llm_judge` is off.

More than 100 checks in a second from one agent are refused with "Rate limit exceeded".

### Memory use

The fence keeps the last 10,000 results in `action_log`. Set `log_all_actions=False` to keep none.

---

## Agent frameworks

### LangChain

See the LangChain section of the [Python README](../packages/python/README.md).

### OpenAI function calls aren't protected

Wrap the function that does the work, not the API call. Call `fence.validate(action, target)` first and stop if `allowed` is false.

### The decorator let a dangerous command through

`@fence.wrap_function("shell_exec", "terminal")` checks the action name, the fixed target you typed and an argument called `amount`. It never sees the command or path your function was called with. Check those yourself:

```python
import subprocess

def run_command(command):
    result = fence.validate("shell_exec", command)
    if not result.allowed:
        raise PermissionError(result.reasons)
    return subprocess.run(command, shell=True, capture_output=True)
```

### The agent keeps running after a kill

`fence.kill()` makes the fence refuse every later action. It doesn't stop code that is already running, or code that never asks the fence. To end the agent's process, kill it from another one.

```python
import subprocess, sys
from runtime_fence import kill_process_tree

agent = subprocess.Popen([sys.executable, "my_agent.py"])

for report in kill_process_tree(agent.pid):
    print(report.pid, report.result)
```

This ends the agent and every program it started. On Mac and Linux it asks each one to stop, waits two seconds, then forces it. Windows can't ask a console program to stop, so those are forced right away and get no chance to clean up. `kill_process()` does the same for the agent alone. On Mac and Linux, that includes its process group if the agent leads one, as it does with `start_new_session=True`.

Use 1.2.1 or later for this. In 1.2.0, `kill_process()` can't end a console program on Windows, and on Mac and Linux it can also end the program that called it.

`NetworkKillManager` can cut the agent's network through iptables, pf or the Windows firewall. It needs root or administrator rights. Try it on a test machine first.

---

## FAQ

### Can an agent bypass the fence?

Yes, if it can run its own code in the same Python process. That code can switch the fence off or skip it. The fence only stops an agent that calls its tools through the fence. For an agent that writes and runs code, use a container or a separate user account.

The package can check its own files for changes (`verify_self()`), but it doesn't do that unless you call it.

### How fast is the kill switch?

`fence.kill()` takes effect on the next `validate()` call. A kill from the API arrives over the WebSocket, as fast as your network, and only while the agent is connected. Ending the process with `kill_process()` can take a few seconds, because it gives the process time to stop by itself.

### What data is stored?

The Python package keeps its log in memory and sends nothing anywhere, unless you turn on something that does: `api_key` or `api_url`, or the LLM judge, which sends the text it's unsure about to Anthropic or OpenAI. With an API it can also write recent results to a cache file on your machine.

If you run the API, it stores your accounts, agents, request counts, and who killed what and why. That goes into your own Supabase project, or into memory if you don't set one up. Each check sends the action, its target, the amount and any context you pass. The API doesn't save those.

### What if my API key is leaked?

1. Replace the key: log in, then call `POST /api/auth/refresh-key`. The old key stops working.
2. Kill your agents: `POST /api/v1/killswitch/trigger` with each `agentId`. An admin can leave `agentId` out to kill every agent.
3. Give the new key to the agents you trust. Only an admin can reset a killed agent.

### Can I use this in production?

It's beta software and comes with no uptime guarantee or support contract. The Python package has automated tests on Windows and Linux. Before you rely on it, know that:

- spending totals, the action log and the killed state live in memory and start over when the process does
- the API runs as a single process, and version 1.3.0 hasn't been tested against a live Supabase project
- the mobile app hasn't been tested

Use it as one layer. Keep the agent's own permissions small too.

### Is it SOC 2 or ISO 27001 certified?

No.

### Has the code been audited?

Not by an outside firm, and no audit is scheduled. If you find a hole, [report it privately on GitHub](https://github.com/RunTimeAdmin/runtime-fence-ai/security/advisories/new).

### What does it cost?

Nothing. It's MIT licensed, and there are no paid plans on sale. The API allows 100 agents per account.

---

## Still Need Help?

[Create an issue](https://github.com/RunTimeAdmin/runtime-fence-ai/issues) on GitHub.

## Related Documentation

- [API Reference](API-Reference.md)
- [Integration Guide](Integration-Guide.md)
- [Configuration](../wiki/Configuration.md)
- [Security Hardening](../wiki/Security-Hardening.md)
