# Runtime Fence

[![CI](https://github.com/RunTimeAdmin/runtime-fence-ai/actions/workflows/python.yml/badge.svg)](https://github.com/RunTimeAdmin/runtime-fence-ai/actions/workflows/python.yml) [![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE) [![Python](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/) [![PyPI](https://img.shields.io/badge/pypi-runtime--fence-blue)](https://pypi.org/project/runtime-fence/)

Checks each action your AI agent is about to take (the action, its target, any money it spends) against your rules before the action runs, with no model call. A critical-risk action trips the kill switch, and from then on every action is refused until you reset it.

Prompt and output filters decide what a model may say. Runtime Fence sits in front of the agent's tools and decides what the agent may do. It scores each call locally from your block lists, spending limit and policy file, logs it, and answers allowed or blocked with the reasons.

```python
from runtime_fence import RuntimeFence, FenceConfig

fence = RuntimeFence(FenceConfig(
    agent_id="my-agent",
    blocked_actions=["delete"],
    blocked_targets=[".env"],
))

fence.validate("delete", ".env")     # allowed=False, risk_score=90, and the fence kills itself
fence.validate("read", "notes.txt")  # allowed=False: "Agent has been killed - all actions blocked"
fence.reset(reason="checked the logs")
fence.validate("read", "notes.txt")  # allowed=True, risk_score=0
```

A blocked action, a blocked target or an over-limit spend is always refused, whatever `risk_threshold` is set to. The threshold decides how much risk is too much for everything else, such as a shell command or an absolute file path.

**Don't use 1.0.0.** It can allow actions it should block. Version 1.2 adds YAML policy files, presets, prompt-injection checks, a dry-run sandbox for paths, URLs and commands, a process kill that forces a program to end if it won't stop when asked, and a network cut through iptables, pf or the Windows firewall. See the [changelog](CHANGELOG.md).

The fence runs inside your agent's Python process. It stops an agent that calls its tools through the fence. It can't contain one that runs arbitrary code in the same process, because that code can switch the fence off. Use a container or a separate user account for that.

```bash
pip install runtime-fence
fence test
```

---

## 🚀 Features

### Core Capabilities

- **🔴 Kill Switch** - Refuse every action until you reset it
- **🚫 Action Blocking** - Define what actions agents cannot take
- **🙋 Ask First** - Have a person approve the actions you list, one call at a time
- **🛡️ Target Protection** - Block access to sensitive files, APIs, or systems
- **💰 Spending Limits** - Control how much an agent can spend
- **📊 Risk Scoring** - Automatic risk assessment of every action
- **📝 Action Log** - The last 10,000 checks, kept in memory with their scores and reasons
- **📧 Email/SMS Alerts** - Helpers in `alerts.py` that you call from your own code
- **🖥️ Cross-Platform** - Windows, macOS, and Linux support

### Security Modules

- **🔒 Runtime Fence** - Checks each action before it runs
- **☠️ Process Kill** - `kill_process()` asks a program to stop, waits two seconds, then forces it. Windows console programs are forced right away. Use 1.2.1 or later, [older versions don't work on Windows](docs/Troubleshooting-FAQ.md#the-agent-keeps-running-after-a-kill).
- **🔍 Tamper Check** - `verify_self()` compares the package's files with frozen SHA-256 hashes when you call it
- **🛡️ Offline Mode** - Works without external dependencies
- **🎯 Risk Scoring** - Automatic threat assessment (0-100)

### Tamper Detection

The package ships with SHA-256 hashes of its own modules. Freeze them again at build time:

```bash
cd packages/python
python freeze_hashes.py > runtime_fence/_frozen_hashes.py
```

This generates `_frozen_hashes.py` containing SHA-256 hashes of every module in the package. `verify_self()` in `bypass_protection.py` compares the files on disk with those values. The fence doesn't call it for you.

> **Important:** Re-run `freeze_hashes.py` after any change to those modules. A test fails if the hashes are stale.

---

## 📦 Quick Start

### Installation

```bash
pip install runtime-fence
```

Or clone and install:

```bash
git clone https://github.com/RunTimeAdmin/runtime-fence-ai.git
cd runtime-fence-ai/packages/python
pip install -e .
```

### Basic Usage

```python
from runtime_fence import RuntimeFence, FenceConfig

# Create a fence
fence = RuntimeFence(FenceConfig(
    agent_id="my-agent",
    blocked_actions=["delete", "exec", "sudo"],
    blocked_targets=[".env", "production", "wallet"],
    spending_limit=100.0
))

# Validate an action
result = fence.validate("read", "document.txt")
if result.allowed:
    # Proceed with action
    pass
else:
    print(f"Blocked: {result.reasons}")

# Kill switch
fence.kill("Emergency stop")
```

### Wrap Any Function

```python
@fence.wrap_function("api_call", "external_service")
def call_external_api(data):
    return requests.post("https://api.example.com", json=data)

# Now the function goes through the fence automatically
call_external_api({"key": "value"})
```

The decorator checks the action name, the target you typed and an argument called `amount`. It doesn't see your function's other arguments, so for a shell command or a file path, call `fence.validate(action, the_command)` yourself.

### Ask a Person First

```python
from runtime_fence import RuntimeFence, FenceConfig, ask_in_terminal

fence = RuntimeFence(FenceConfig(
    agent_id="mail-agent",
    ask_actions=["send_email", "delete"],
    approver=ask_in_terminal,
))
fence.validate("send_email", "ann@example.com")  # waits for you to type yes
```

A yes covers that one call. "No", an error or five minutes without an answer refuses it. The fence only asks about actions its other checks allow, so a yes can't override a block. To ask in a chat or a web page instead, [pass your own function](wiki/Configuration.md#asking-a-person).

---

### Check Claude Code's Tool Calls

`fence hook` checks each command, file path and web address Claude Code is about to use against your policy file. A refused call doesn't run, and one listed in `ask_actions` brings up Claude Code's own permission prompt.

```yaml
# claude-policy.yaml
blocked_targets: [".env", "*.pem", "git push --force"]
ask_actions: [WebFetch]
```

You need Claude Code 2.1.295 or later and `pip install "runtime-fence[policy]"`. The [settings to add and the limits](wiki/Configuration.md#claude-code) are in the configuration guide.

A policy can also stop a risky order of events. This one has Claude Code ask you before it goes to the web in a session where it touched client files:

```yaml
sequences:
  - name: client files then the web
    first: {targets: ["client-files"]}
    then: {actions: [WebFetch, WebSearch]}
    do: ask
```

It works in Python too. [Rules about order](wiki/Configuration.md#rules-about-order)

To see what a policy would refuse before you turn it on, add `--log-only FILE`. The hook then lets every call through and writes the ones it would have stopped to that file. In Python, `FenceConfig(log_only=True)` does the same. [How trials work](wiki/Configuration.md#trying-rules-first).

## 🖥️ Desktop App (System Tray)

```bash
pip install runtime-fence[desktop]
fence start
```

Or use the installer scripts in `packages/python`.

### Windows

```bash
install_fence.bat
```

### Mac/Linux

```bash
chmod +x install_fence.sh
./install_fence.sh
```

Look for the shield icon in your system tray. Right-click for options.

---

## ⌨️ CLI Commands

```bash
fence version --check    # Check for updates
fence update             # Upgrade to latest version
fence status             # Show fence status
fence scan               # Detect AI agents on your system
fence hook --policy FILE # Check a Claude Code tool call
fence test               # Run quick validation test
fence start              # Launch tray app
```

---

## 🤖 Universal Agent Protection

Runtime Fence works with **ANY** Python-based AI agent. Here are real-world examples:

### Coding Assistants
**Agents:** GitHub Copilot, Cursor, Aider, Cody  
**Risks Blocked:** Executing shell commands, deleting files, modifying system configs  
**Example:**
```python
fence = RuntimeFence(FenceConfig(
    agent_id="cursor-assistant",
    blocked_actions=["exec", "shell", "rm", "sudo"],
    blocked_targets=[".git/", ".env", "~/.ssh/"]
))
```

### Autonomous Agents  
**Agents:** AutoGPT, BabyAGI, AgentGPT, SuperAGI  
**Risks Blocked:** Self-modification, spawning agents, unrestricted API calls  
**Example:**
```python
fence = RuntimeFence(FenceConfig(
    agent_id="autogpt",
    blocked_actions=["spawn_agent", "modify_self", "execute_code"],
    spending_limit=50.0
))
```

### Data Analysts
**Agents:** LangChain data agents, Pandas AI, custom ETL bots  
**Risks Blocked:** Deleting databases, exporting PII, dropping tables  
**Example:**
```python
fence = RuntimeFence(FenceConfig(
    agent_id="data-analyst",
    blocked_actions=["delete", "drop_table", "export_pii"],
    blocked_targets=["production_db", "customer_data"]
))
```

### Web Automation
**Agents:** Selenium bots, Playwright agents, web scrapers  
**Risks Blocked:** Form submissions, purchases, credential theft  
**Example:**
```python
fence = RuntimeFence(FenceConfig(
    agent_id="web-scraper",
    blocked_actions=["login", "purchase", "submit_form"],
    blocked_targets=["payment", "checkout", "admin"]
))
```

### Email Bots
**Agents:** Gmail automation, email marketing bots, support agents  
**Risks Blocked:** Bulk sending, forwarding all emails, exporting contacts  
**Example:**
```python
fence = RuntimeFence(FenceConfig(
    agent_id="email-bot",
    blocked_actions=["send_bulk", "forward_all", "export_contacts"],
    spending_limit=100.0
))
```

### Trading Bots
**Agents:** Crypto trading bots, stock trading agents, DeFi automation  
**Risks Blocked:** High-value transfers, unauthorized withdrawals  
**Example:**
```python
fence = RuntimeFence(FenceConfig(
    agent_id="trading-bot",
    blocked_actions=["withdraw", "transfer"],
    spending_limit=1000.0,
    blocked_targets=["wallet_private_key"]
))
```

### LangChain Agents
**Any LangChain agent with tools**  
**Full integration example:** See [langchain_integration.py](packages/python/langchain_integration.py)  
```python
from langchain_integration import wrap_tools_with_fence

# A refused tool call raises PermissionError and the tool does not run
tools = wrap_tools_with_fence(tools, fence)
```

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────┐
│                     Your AI Agent                        │
└─────────────────────────┬───────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────┐
│                   RUNTIME FENCE                          │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     │
│  │ Validator   │  │ Risk Scorer │  │ Kill Switch │     │
│  └─────────────┘  └─────────────┘  └─────────────┘     │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     │
│  │ Audit Log   │  │ Alerts      │  │ Settings    │     │
│  └─────────────┘  └─────────────┘  └─────────────┘     │
└─────────────────────────┬───────────────────────────────┘
                          │
                          ▼ (if allowed)
┌─────────────────────────────────────────────────────────┐
│                   External World                         │
│         (APIs, Files, Databases, Network)               │
└─────────────────────────────────────────────────────────┘
```

---

## 🔌 API Reference

### Python API

```python
from runtime_fence import RuntimeFence, FenceConfig, RiskLevel

# Initialize
fence = RuntimeFence(FenceConfig(
    agent_id="my-agent",
    blocked_actions=["delete"],
    spending_limit=100.0
))

# Validate actions
result = fence.validate(action="delete", target="report")
print(result.allowed)      # False
print(result.risk_score)   # 50
print(result.reasons)      # ["Action 'delete' is blocked"]

# Kill switch
fence.kill("Emergency stop")

# Resume operations (the reason is required)
fence.reset(reason="checked the logs")

# Get status
status = fence.get_status()
print(status["killed"])         # True/False
print(status["actions_logged"])  # Count
```

### CLI Commands

```bash
fence test               # Run safety tests
fence status             # Show fence status  
fence version            # Display version
```

For the REST API, which you run yourself, see [API-Reference.md](docs/API-Reference.md).

---

## ⚙️ Configuration

### Environment Variables (Optional)

```bash
# Policy file to load when policy_path isn't set
FENCE_POLICY_PATH=fence_policy.yaml
```

Without either, the fence loads `fence_policy.yaml` from the current folder or `~/.runtime_fence/policy.yaml` if one exists.

For logs, configure Python's `logging` for the `runtime_fence` logger.

### Presets and Policy Files

```python
fence = RuntimeFence(FenceConfig(agent_id="my-agent", preset="coding-assistant"))
fence = RuntimeFence(FenceConfig(agent_id="my-agent", policy_path="fence_policy.yaml"))
```

Presets: `coding-assistant`, `data-analyst`, `trading-bot`, `devops-agent`, `research-agent`, `customer-support`. Some of them limit working hours (UTC) and the time between actions, so read [`rule_packs.py`](packages/python/runtime_fence/rule_packs.py) before you pick one.

Policy files need `pip install runtime-fence[policy]`. Start from [`fence_policy.example.yaml`](packages/python/fence_policy.example.yaml). A policy that is missing, broken or has a misspelled key stops the fence from starting. A policy file replaces a preset.

Entries in `blocked_targets` match anywhere in the target and ignore case. They can be plain text (`production`), globs (`*.pem`) or regexes (`re:^db-\d+$`). Entries in `allowed_targets` have to match the whole target, and `*` in a URL's host can't reach into its path.

Daily and weekly spending totals, `total_spent` and the killed state are kept in memory and start again when the process does.

### Remote API

The fence works offline unless you set `api_key` or `api_url`. With either one set, every call also asks that server, and an error or a refusal from it blocks the action. `fail_mode` can change what an error does.

### Configuration via Code

```python
from runtime_fence import RuntimeFence, FenceConfig, RiskLevel

config = FenceConfig(
    agent_id="my-agent",
    blocked_actions=["delete", "exec"],
    blocked_targets=[".env", "production"],
    spending_limit=100.0,
    risk_threshold=RiskLevel.MEDIUM,  # LOW, MEDIUM, HIGH, CRITICAL
    auto_kill_on_critical=True
)

fence = RuntimeFence(config)
```

---

## 🛠️ Development

```bash
# Clone repo
git clone https://github.com/RunTimeAdmin/runtime-fence-ai.git
cd runtime-fence-ai/packages/python

# Install in development mode
pip install -e ".[dev,policy,langchain]"

# Run tests
pytest
```

For detailed integration guides, see:
- [LangChain Integration](docs/Integration-Guide.md#langchain)
- [AutoGPT Integration](docs/Integration-Guide.md#autogpt)
- [Custom Agent Integration](docs/Integration-Guide.md#custom-agents)

---

## 📁 Project Structure

```
runtime-fence-ai/
├── packages/
│   └── python/              # Runtime Fence Python package
│       ├── runtime_fence/   # Core safety engine (core.py) and security modules
│       ├── cli.py           # Command-line interface
│       └── langchain_integration.py  # LangChain helpers
├── docs/                    # Integration guides
│   ├── Integration-Guide.md
│   └── Troubleshooting-FAQ.md
└── wiki/                    # Documentation
    ├── Quick-Start.md
    └── Configuration.md
```

---

## 🌐 About

Built by **RunTimeAdmin** | David Cooper | CCIE #14019

**Why Runtime Fence Matters:**

As AI agents become more autonomous, the risk of unintended actions increases exponentially. Runtime Fence provides the safety layer that:
- Prevents agents from deleting critical files
- Blocks unauthorized API calls
- Limits spending
- Logs every check
- Gives you a kill switch

**Use Cases:**
- Coding assistants that modify your codebase
- Autonomous agents with system access
- Data processing agents handling sensitive information
- Web automation with payment capabilities
- Any AI agent that needs guardrails

---

## 🔗 Links

- **GitHub:** [github.com/RunTimeAdmin/runtime-fence-ai](https://github.com/RunTimeAdmin/runtime-fence-ai)
- **PyPI Package:** [pypi.org/project/runtime-fence](https://pypi.org/project/runtime-fence)
- **Documentation:** [wiki folder](wiki/Home.md)
- **Issues:** [Report bugs or request features](https://github.com/RunTimeAdmin/runtime-fence-ai/issues)
- **Twitter:** [@protocol14019](https://x.com/protocol14019)

---

## 📜 License

MIT License - see [LICENSE](LICENSE) for details.

---

## ⚡ Quick Demo

### Stop a Coding Assistant from Deleting Files
```python
from runtime_fence import RuntimeFence, FenceConfig

fence = RuntimeFence(FenceConfig(
    agent_id="cursor-assistant",
    blocked_actions=["delete", "rm"]
))

result = fence.validate("delete", "important_code.py")
# Returns: {"allowed": False, "reasons": ["Action 'delete' is blocked"]}
```

### Protect Autonomous Agents from Self-Modification
```python
fence = RuntimeFence(FenceConfig(
    agent_id="autogpt",
    blocked_actions=["modify_self", "spawn_agent"]
))

result = fence.validate("modify_self", "autogpt_config.json")
# Returns: {"allowed": False, "risk_score": 50, "reasons": ["Action 'modify_self' is blocked"]}
```

### Block Data Agents from Exporting PII
```python
fence = RuntimeFence(FenceConfig(
    agent_id="data-analyst",
    blocked_actions=["export_pii"],
    blocked_targets=["customer_emails", "ssn"]
))

result = fence.validate("export", "customer_emails.csv")
# Returns: {"allowed": False, "reasons": ["Target 'customer_emails.csv' is blocked"]}
```

### Emergency Stop ANY Agent
```python
fence.kill("Suspicious behavior detected")
# This fence refuses every action until reset()
```

---

**🛡️ Protect ANY AI Agent. Before it's too late.**

---

## 🤝 Contributing

We welcome contributions! Please see [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/AmazingFeature`)
3. Commit your changes (`git commit -m 'Add some AmazingFeature'`)
4. Push to the branch (`git push origin feature/AmazingFeature`)
5. Open a Pull Request

---

## 📊 Status

Beta. The [FAQ](docs/Troubleshooting-FAQ.md#can-i-use-this-in-production) lists what to know before you rely on it.

**Working:**
- [x] Kill switch
- [x] Python SDK (`pip install runtime-fence`)
- [x] Action blocking & target protection
- [x] Asking a person before an action
- [x] Claude Code hook
- [x] Log-only mode, to try rules first
- [x] Rules about order, such as no web after a private file
- [x] Risk scoring & action log
- [x] CLI tools (`fence test`, `fence status`)
- [x] Offline mode (no API required)
- [x] LangChain integration

**In the repo, run them yourself:**
- [x] REST API and web dashboard
- [x] TypeScript SDK (not on npm)
- [ ] Mobile app (untested)

---

## 🎯 Ideas

No dates and no promises: LangSmith and CrewAI integrations, and one dashboard for several teams.

---

## 🔗 Links

- **GitHub:** [github.com/RunTimeAdmin/runtime-fence-ai](https://github.com/RunTimeAdmin/runtime-fence-ai)
- **PyPI Package:** [pypi.org/project/runtime-fence](https://pypi.org/project/runtime-fence)
- **Documentation:** [wiki folder](wiki/Home.md)
- **Issues:** [Report bugs or request features](https://github.com/RunTimeAdmin/runtime-fence-ai/issues)
- **Twitter:** [@protocol14019](https://x.com/protocol14019)

---

**🛡️ Runtime Fence - Because every AI needs an off switch.**
