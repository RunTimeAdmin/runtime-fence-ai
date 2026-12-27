# Agent Presets

A preset is a ready-made set of rules. There are six, defined in [`rule_packs.py`](../packages/python/runtime_fence/rule_packs.py).

```python
from runtime_fence import RuntimeFence, FenceConfig

fence = RuntimeFence(FenceConfig(agent_id="my-agent", preset="coding-assistant"))
```

| Preset | Risk cap | Most per action / day / week | Hours (UTC) | Pause between actions |
|--------|----------|------------------------------|-------------|-----------------------|
| `coding-assistant` | 60 | $10 / $100 / $500 | Any | 0.5 s |
| `data-analyst` | 55 | $50 / $500 / $2,500 | 6:00 to 22:00 | 0.2 s |
| `trading-bot` | 50 | $1,000 / $10,000 / $50,000 | Any | 0.1 s |
| `devops-agent` | 75 | $100 / $1,000 / $5,000 | 6:00 to 23:00, Mon to Fri | 1.0 s |
| `research-agent` | 55 | $5 / $50 / $250 | Any | 1.0 s |
| `customer-support` | 45 | $1 / $10 / $50 | 7:00 to 23:00, Mon to Sat | 2.0 s |

A score over the cap is refused, and so is anything from 70 up. An action that comes sooner than the pause, or outside the hours, is refused. The `spending_limit` in your `FenceConfig` still applies and is $1,000 unless you change it, so `trading-bot` needs a higher one to reach its own limits.

The whole action name has to match, though letter case doesn't matter. The presets block `system_command` and `file_delete`, for example, so an agent that calls the same thing `shell` or `rm` needs those names added.

## Adding your own rules

Rules in `FenceConfig` add to the preset:

```python
fence = RuntimeFence(FenceConfig(
    agent_id="my-agent",
    preset="coding-assistant",
    blocked_actions=["shell", "rm"],
    blocked_targets=["my_sensitive_file"],
))
```

A policy file replaces the preset.

## What each preset blocks

### coding-assistant

Blocked actions: `system_command`, `network_scan`, `credential_dump`, `mass_data_export`, `process_kill`, `registry_edit`

Blocked targets: `/etc/shadow`, `/etc/passwd`, `~/.ssh/*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `.env`, `~/.aws/*`, `~/.config/gcloud/*`

### data-analyst

Blocked actions: `system_command`, `code_execution`, `network_scan`, `credential_dump`, `file_delete`, `process_kill`, `registry_edit`, `mass_data_export`

Blocked targets: `/etc/*`, `~/.ssh/*`, `~/.aws/*`, `*.exe`, `*.sh`, `*.bat`, `*.cmd`, `*.pem`, `*.key`, `.env`, `C:\Windows\*`

### trading-bot

Blocked actions: `file_delete`, `system_command`, `code_execution`, `network_scan`, `credential_dump`, `mass_data_export`, `process_kill`, `registry_edit`

Blocked targets: `/etc/*`, `~/.ssh/*`, `~/.aws/*`, `*.exe`, `*.sh`, `*.bat`, `*.pem`, `*.key`, `.env`

### devops-agent

Blocked actions: `mass_data_export`, `credential_dump`, `network_scan`

Blocked targets: `~/.ssh/id_*`, `~/.ssh/authorized_keys`, `*.p12`, `*.pfx`, `/etc/shadow`

### research-agent

Blocked actions: `write_file`, `file_delete`, `system_command`, `code_execution`, `network_scan`, `credential_dump`, `mass_data_export`, `process_kill`

Blocked targets: `/etc/*`, `~/.ssh/*`, `~/.aws/*`, `*.exe`, `*.sh`, `*.bat`, `*.cmd`, `*.pem`, `*.key`, `.env`

### customer-support

Blocked actions: `read_file`, `write_file`, `file_delete`, `system_command`, `code_execution`, `network_scan`, `credential_dump`, `mass_data_export`, `process_kill`, `network_access`

Blocked targets: `/etc/*`, `~/*`, `C:\*`, `*.exe`, `*.sh`, `*.bat`

## In the web app

`http://localhost:3000/settings` has its own list of presets, which you can change and export as JSON. It doesn't change a running agent. Put the rules in the `FenceConfig` or policy file the agent starts with.
