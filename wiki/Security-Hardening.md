# Security Hardening

Which protections run on every check, and which ones only work if you call them yourself. All of them are in `packages/python/runtime_fence/`.

## On by default

`validate()` runs these each time:

| Module | What it does |
|--------|--------------|
| `core.py` | Block lists, spending limits, risk score, and a limit of 100 checks a second |
| `prompt_guard.py` | Looks for prompt injection and hidden code in the action and target |
| `action_sandbox.py` | Checks paths, URLs and commands without running them |
| `behavioral_thresholds.py` | Counts actions, for example 100 `file_read` a minute, and different targets |
| `sliding_window.py` | Adds up activity over 1, 6 and 24 hours |
| `fail_mode.py` | Decides what happens when the API doesn't answer. Only matters if you use the API. |

## On when you configure them

| Module | How |
|--------|-----|
| `policy_loader.py` | `policy_path` or `FENCE_POLICY_PATH` |
| `rule_packs.py` | `preset` |
| `time_controls.py` | `active_hours`, `active_days`, `cooldown_seconds` |
| `intent_analyzer.py` | `enable_intent_analysis=True`, and pass the code as `context={"code": ...}`. The fence uses its local rules only, no LLM. |
| `llm_judge.py` | `enable_llm_judge=True` and an Anthropic or OpenAI key. Asks a model about text the prompt guard is unsure of. |

## Only if you call them

The fence never starts these for you.

| Module | What it does |
|--------|--------------|
| `hard_kill.py` | Asks a process to stop, waits two seconds, then forces it. Windows console programs are forced right away. [Example](../docs/Troubleshooting-FAQ.md#the-agent-keeps-running-after-a-kill). |
| `network_kill.py` | Cuts the network through iptables, pf or the Windows firewall. Needs root or administrator rights. |
| `bypass_protection.py` | Compares the package's files with frozen hashes (`verify_self()`) and watches for changes |
| `task_adherence.py` | Compares recent actions with the original task |
| `governance_separation.py` | Sends policy changes to a vote. Its `kill()`, `pause()` and `block()` only write a log entry and don't stop anything. |
| `realistic_honeypot.py` | A fake environment that records what an agent tries |

## Limits

- The fence runs in your agent's Python process. Code the agent runs in that process can switch it off, and the hash check can't prevent that. Use a container or a separate user account for an agent that writes and runs code.
- Counters, spending totals, the action log and the killed state are in memory. They start over with the process.
- No outside firm has audited the code.

## Related Pages

- [Architecture](Architecture.md)
- [Configuration](Configuration.md)
- [SPIFFE Integration](SPIFFE-Integration.md)
