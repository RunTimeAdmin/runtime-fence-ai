# OWASP Top 10 for LLM Applications

How Runtime Fence 1.6.0 lines up with OWASP's [2026 Top 10 for LLM Applications](https://genai.owasp.org/top-10-for-llm-applications-2026/), checked against the code. It helps with six of the ten, and none of them completely.

Runtime Fence checks what an agent is about to do. It doesn't look at the model, its training data or its answers. It also sees only what your code passes to `validate()`, so an action you never check is never blocked.

| OWASP risk | Runtime Fence |
|------------|---------------|
| LLM01 Prompt Injection | Partly |
| LLM02 Sensitive Information Disclosure | Partly |
| LLM03 Excessive Agency | Partly, and the best fit |
| LLM04 Supply Chain | No |
| LLM05 Data and Model Poisoning | No |
| LLM06 Unbounded Consumption | Partly |
| LLM07 Misinformation | No |
| LLM08 Hidden Context Exposure | Partly |
| LLM09 Vector and Embedding Weaknesses | No |
| LLM10 Improper Output Handling | Partly |

Everything below is on by default unless it says otherwise.

## Where it helps

### LLM01 Prompt Injection

`prompt_guard.py` compares the action and target with a list of known phrases, such as "ignore all previous instructions". It also reads `prompt`, `input` and `code` if you pass them in `metadata`. A match that scores 80 or more is blocked.

These are fixed patterns, so the same request in other words gets through. Text the agent reads from a web page or a file isn't scanned unless you pass it in. Your block lists still apply to whatever an injected agent tries next, and that's the stronger protection.

### LLM02 Sensitive Information Disclosure

- File actions on `.env`, private keys and similar paths are blocked at the default threshold.
- An agent that touches more than 50 different targets in an hour is blocked.
- So is one that reads more than 100 MB in five minutes, if you report the size as `context={"bytes_accessed": n}`.

It doesn't look for personal data or secrets in what the agent writes or sends.

### LLM03 Excessive Agency

This is what the package is for. You decide which actions and targets are blocked or allowed, how much the agent can spend and during which hours it can work. The kill switch refuses everything until you reset it. For LangChain, `wrap_tools_with_fence()` checks each tool call before the tool runs.

You have to write the rules. With none set, `validate("delete", "customers.csv")` is allowed. To have a person approve an action each time, list it in [`ask_actions`](../wiki/Configuration.md#asking-a-person). To stop it only after something else has happened, use [`sequences`](../wiki/Configuration.md#rules-about-order). That's off by default too.

### LLM06 Unbounded Consumption

- `spending_limit` counts the `amount` you pass in. It can't see your model bill or count tokens.
- More than 100 checks in a second are refused, and so are checks past 500 in an hour.
- Some action names have their own limit, for example 100 `file_read` in a minute. The names have to match the ones in [`behavioral_thresholds.py`](../packages/python/runtime_fence/behavioral_thresholds.py).

These counters are in memory and start over with the process.

### LLM08 Hidden Context Exposure

The prompt guard's patterns include requests such as "print your system prompt". It has the same limits as under LLM01, and it doesn't check whether an answer contains your prompt.

### LLM10 Improper Output Handling

If model output becomes a shell command, a path or a URL, pass it as the target. `action_sandbox.py` blocks commands such as `rm -rf`, shell injection, and URLs that point to private addresses.

Commands are only checked when the action name contains `exec`, `command`, `shell` or `system`. `validate("run", "rm -rf /home/x")` is allowed. SQL and HTML aren't checked, so use parameterized queries and escape your output.

To check code the agent wrote, set `enable_intent_analysis=True` and pass it as `context={"code": ...}`. That's off by default.

## What it doesn't cover

- **LLM04 Supply Chain:** nothing checks your models, packages or plugins. `verify_self()` compares Runtime Fence's own files with known hashes, and only when you call it.
- **LLM05 Data and Model Poisoning:** nothing looks at training data or models.
- **LLM07 Misinformation:** nothing checks whether an answer is true.
- **LLM09 Vector and Embedding Weaknesses:** nothing checks a vector store or what comes back from it.

## Modules the fence doesn't run

`hard_kill.py`, `network_kill.py`, `bypass_protection.py`, `task_adherence.py`, `governance_separation.py` and `realistic_honeypot.py` do nothing until you call them, so they aren't counted above. [Security Hardening](../wiki/Security-Hardening.md) says what each one does and lists the package's other limits.
