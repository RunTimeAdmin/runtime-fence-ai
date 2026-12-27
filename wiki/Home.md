# Runtime Fence Wiki

Runtime Fence checks each action your AI agent is about to take, and has a kill switch. It's beta software.

## Quick Links

### Getting Started
- [Installation Guide](Installation.md)
- [Quick Start](Quick-Start.md)
- [Configuration](Configuration.md)
- [Troubleshooting and FAQ](../docs/Troubleshooting-FAQ.md)

### Core Documentation
- [Architecture](Architecture.md)
- [Agent Presets](Agent-Presets.md)
- [Security Hardening](Security-Hardening.md)
- [SPIFFE Integration](SPIFFE-Integration.md)
- [API Reference](../docs/API-Reference.md)

### Plans, nothing on sale
- [Subscriptions](Subscriptions.md)
- [Enterprise Edition](Enterprise-Edition.md)

## What is Runtime Fence?

A Python package that sits in front of your agent's tools. Your code asks the fence before each action, and the fence answers allowed or blocked with the reasons. It works offline. The API and web dashboard are optional, and you run them yourself.

## Core Concepts

### Kill Switch
After `fence.kill()`, or a kill from the API, the fence refuses every action until you reset it. It doesn't end the agent's process. The [FAQ](../docs/Troubleshooting-FAQ.md#the-agent-keeps-running-after-a-kill) covers that.

### Risk Scoring
Every action gets a score from 0 to 100. At 70 it's blocked. At 90 the fence trips its own kill switch, unless you turn that off. Anything on a block list or over a spending limit is refused whatever the score.

### What the fence can't do
It runs inside your agent's Python process, so it can't contain an agent that runs its own code there. Use a container or a separate user account for that.

## Getting Started

```bash
pip install runtime-fence
```

Then:

```python
from runtime_fence import RuntimeFence, FenceConfig

fence = RuntimeFence(FenceConfig(
    agent_id="my-agent",
    blocked_actions=["delete", "exec"],
    spending_limit=100.0
))

result = fence.validate("read", "document.txt")
```

See [Quick Start](Quick-Start.md) for the full walkthrough.
