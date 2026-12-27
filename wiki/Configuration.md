# Configuration

## FenceConfig Options

| Option | Default | What it does |
|--------|---------|--------------|
| `agent_id` | required | Name of this agent |
| `blocked_actions` | `[]` | Actions to refuse. The whole name has to match; letter case and outer spaces don't matter. |
| `blocked_targets` | `[]` | Targets to refuse: plain text, globs (`*.pem`) or regexes (`re:^db-\d+$`) |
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

handler = logging.FileHandler("fence.log")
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
