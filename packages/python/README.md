# Runtime Fence - Universal AI Agent Kill Switch

Stop **ANY** AI agent from going rogue. Works with coding assistants, autonomous agents, trading bots, data analysts, web scrapers, and more.

**Supports:** LangChain • AutoGPT • Copilot • Cursor • Aider • CrewAI • BabyAGI • Custom Agents

## Installation

```bash
pip install runtime-fence
```

## Quick Start

```python
from runtime_fence import RuntimeFence, FenceConfig

# Create fence with your safety rules
fence = RuntimeFence(FenceConfig(
    agent_id="my-agent",
    blocked_actions=["delete", "exec", "rm"],
    blocked_targets=["production", ".env"],
    spending_limit=100.0
))

# Validate before allowing
result = fence.validate("delete", "user_data.sql")

if result.allowed:
    # Safe to proceed
    delete_file("user_data.sql")
else:
    print(f"Blocked: {result.reasons}")

# Emergency stop
fence.kill("Suspicious behavior detected")
```

## Configuration

### Basic Configuration

```python
from runtime_fence import RuntimeFence, FenceConfig, RiskLevel

config = FenceConfig(
    agent_id="my-agent",           # Unique identifier
    blocked_actions=[              # Actions to block
        "delete", "exec", "rm", "sudo"
    ],
    blocked_targets=[              # Targets to protect
        "production", ".env", "api_keys"
    ],
    spending_limit=100.0,          # Max dollars to spend
    risk_threshold=RiskLevel.MEDIUM,  # Blocking threshold
    auto_kill_on_critical=True     # Auto-kill on critical risk
)

fence = RuntimeFence(config)
```

### Presets for Common Use Cases

**Coding Assistant (Cursor, Copilot, Aider):**
```python
fence = RuntimeFence(FenceConfig(
    agent_id="coding-assistant",
    blocked_actions=["exec", "shell", "rm", "sudo"],
    blocked_targets=["production", ".env", "/etc/"],
    spending_limit=10.0
))
```

**Autonomous Agents (AutoGPT, BabyAGI):**
```python
fence = RuntimeFence(FenceConfig(
    agent_id="autogpt",
    blocked_actions=["spawn_agent", "modify_self", "execute_code"],
    blocked_targets=["system_files", "config"],
    spending_limit=50.0
))
```

**Data Analyst:**
```python
fence = RuntimeFence(FenceConfig(
    agent_id="data-analyst",
    blocked_actions=["delete", "drop_table", "truncate"],
    blocked_targets=["pii", "ssn", "credit_card"],
    spending_limit=50.0
))
```

**Web Automation:**
```python
fence = RuntimeFence(FenceConfig(
    agent_id="web-automator",
    blocked_actions=["login", "purchase", "checkout"],
    spending_limit=0.0  # No spending
))
```

**Trading Bot:**
```python
fence = RuntimeFence(FenceConfig(
    agent_id="trading-bot",
    blocked_actions=["withdraw", "transfer"],
    blocked_targets=["wallet_private_key"],
    spending_limit=1000.0
))
```

**LangChain Integration:**
```python
# pip install runtime-fence[langchain]
from langchain_integration import wrap_tools_with_fence

# A refused tool call raises PermissionError and the tool does not run
tools = wrap_tools_with_fence(tools, fence)
```

## Features

- **Kill Switch** - Refuse every action until you reset it
- **Action Blocking** - Define forbidden actions
- **Ask First** - Have a person approve the actions you list, one call at a time
- **Target Protection** - Block sensitive files/APIs
- **Spending Limits** - Control costs
- **Risk Scoring** - Automatic risk assessment
- **Action Log** - The last 10,000 checks, in memory
- **Offline Mode** - On unless you set `api_key` or `api_url`
- **Policy Files and Presets** - `policy_path="fence_policy.yaml"` or `preset="coding-assistant"`

## Decorator Usage

```python
@fence.wrap_function("api_call", "external_service")
def call_external_api(data):
    return requests.post("https://api.example.com", json=data)

# Automatically validated through fence
call_external_api({"key": "value"})
```

The decorator checks the action name, the target you typed and an argument called `amount`. It doesn't see the other arguments, so for a shell command or a file path, call `fence.validate(action, the_command)` yourself.

## Ask a Person First

```python
from runtime_fence import RuntimeFence, FenceConfig, ask_in_terminal

fence = RuntimeFence(FenceConfig(
    agent_id="mail-agent",
    ask_actions=["send_email", "delete"],
    approver=ask_in_terminal,
))
fence.validate("send_email", "ann@example.com")  # waits for you to type yes
```

A yes covers that one call. "No", an error or five minutes without an answer refuses it. The fence only asks about actions its other checks allow, so a yes can't override a block. To ask in a chat or a web page instead, [pass your own function](https://github.com/RunTimeAdmin/runtime-fence-ai/blob/main/wiki/Configuration.md#asking-a-person).

## Check Claude Code's Tool Calls

`fence hook` checks each command, file path and web address Claude Code is about to use against your policy file. A refused call doesn't run, and one listed in `ask_actions` brings up Claude Code's own permission prompt.

```yaml
# claude-policy.yaml
blocked_targets: [".env", "*.pem", "git push --force"]
ask_actions: [WebFetch]
```

You need Claude Code 2.1.295 or later and `pip install "runtime-fence[policy]"`. The [settings to add and the limits](https://github.com/RunTimeAdmin/runtime-fence-ai/blob/main/wiki/Configuration.md#claude-code) are in the configuration guide.

A policy can also stop a risky order of events. This one has Claude Code ask you before it goes to the web in a session where it touched client files:

```yaml
sequences:
  - name: client files then the web
    first: {targets: ["client-files"]}
    then: {actions: [WebFetch, WebSearch]}
    do: ask
```

It works in Python too. [Rules about order](https://github.com/RunTimeAdmin/runtime-fence-ai/blob/main/wiki/Configuration.md#rules-about-order)

To see what a policy would refuse before you turn it on, add `--log-only FILE`. The hook then lets every call through and writes the ones it would have stopped to that file. In Python, `FenceConfig(log_only=True)` does the same. [How trials work](https://github.com/RunTimeAdmin/runtime-fence-ai/blob/main/wiki/Configuration.md#trying-rules-first).

## CLI Commands

```bash
fence test      # Run validation tests
fence status    # Show fence status
fence version   # Check version
fence hook --policy FILE   # Check a Claude Code tool call
```

## Links

- **GitHub:** https://github.com/RunTimeAdmin/runtime-fence-ai
- **Documentation:** https://github.com/RunTimeAdmin/runtime-fence-ai/tree/main/wiki
- **Issues:** https://github.com/RunTimeAdmin/runtime-fence-ai/issues

## License

MIT License - see LICENSE file for details 
