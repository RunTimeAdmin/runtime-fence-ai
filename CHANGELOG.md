# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.6.0] - 2026-12-27

### Added
- `sequences` in a policy file: once an action matches a rule's `first` step, later ones that match `then` are refused, or put to a person with `do: ask`. Use it for pairs that are only risky together, such as reading a private file and then going to the web. It doesn't expire. `fence hook` remembers first steps for the whole Claude Code session. See [Rules About Order](wiki/Configuration.md#rules-about-order) for what it can't see.
- `ApprovalRequest` has a `reason`, which names the sequence rule behind a question.

### Changed
- `fence hook` refuses calls that name `.runtime_fence`, the folder where it keeps those first steps. That includes shell commands which only list it. The `Read`, `Glob` and `Grep` tools still can.

## [1.5.0] - 2026-12-27

### Added
- Log-only mode, to see what your rules would refuse before you turn them on. With `FenceConfig(log_only=True)`, `validate()` allows the action, sets `would_block` on the result and logs the reasons. `fence hook --log-only FILE` does it for Claude Code and writes a line for each call it would have refused or asked about. Nothing is protected while it's on, except that `fence.kill()` still stops the agent. It's off by default, works offline only, and a policy file can't turn it on. See [Trying Rules First](wiki/Configuration.md#trying-rules-first).
- `get_status()` includes `log_only` and `would_block_count`.

### Security
- The `runtime_fence` log escapes line breaks and control characters. A target with a line break in it could fake a log line, and some broken characters kept a line out of the file.

## [1.4.0] - 2026-12-27

### Added
- `fence hook` checks Claude Code's tool calls against a policy file before they run. It refuses what the policy blocks, has Claude Code ask you about anything in `ask_actions`, and refuses when it can't check. See [Claude Code](wiki/Configuration.md#claude-code) for the settings and the limits.

### Changed
- `import runtime_fence` no longer loads `requests` until the fence contacts an API, so it starts faster.

## [1.3.0] - 2026-12-27

### Added
- The fence can ask a person first. List actions in `ask_actions`, in `FenceConfig` or a policy file, and set `approver` to `ask_in_terminal` or your own function. A yes covers that one call. No answer within `approval_timeout` (five minutes) refuses it, and so does an error or having no approver. Nothing changes unless you set `ask_actions`.

### Changed
- Tools from `wrap_tools_with_fence()` run the fence's check in a thread when called with `await`, so waiting for an answer doesn't stop the event loop. The tool itself runs where it did before.

## [1.2.3] - 2026-12-27

### Changed
- The API enforces an agent's `permissions` and `rateLimit`. It used to save them and ignore them. `permissions` lists the actions the agent may take, by exact name, and an empty list allows any. `rateLimit` is checks per minute. **Look at your agents before you update:** one registered with `["read"]` is now refused `read_file`. Breaking either limit refuses the action and never kills the agent.

### Removed
- The web app's pricing page. It said "Live" and listed plans from $5 to $5,000 a month, but nothing is on sale and its buttons did nothing. The fence is free.
- API code for settings, usage tracking and Stripe subscriptions, which the API never ran, and the `stripe` package. The database tables stay. The web app no longer connects to Supabase.

### Security
- Blocking an action now blocks it in any letter case and with spaces around it. `blocked_actions=["delete"]` used to stop `delete` and let `Delete` through. The same goes for policy files, presets, the sandbox's write and delete checks, and the limits on repeated actions. An action allowlist still needs the exact name.
- The API stores only a SHA-256 hash of each API key. It used to store the key itself, so a copy of the `users` table gave working access to every account. Existing keys keep working. To convert the ones already saved, update the API, then run `infrastructure/database/hash_api_keys.sql`. Backups and database request logs from before that can still hold the old keys: if any may have leaked, replace the keys with `POST /api/auth/refresh-key`.
- Behind a proxy, the API counted every caller as one address, so anyone could use up the 100 requests a minute and get kill requests refused. Set `TRUST_PROXY` to the number of proxies in front of the API and each caller gets their own limit. Nothing changes until you set it.

### Fixed
- Without a database, `POST /api/auth/refresh-key` left dashboards opened with the old key connected. It closes them now.
- An API key used while it was being replaced could still kill agents during a database outage, for up to 15 minutes. Now it can't.

## [1.2.2] - 2026-12-27

### Security
- `fail_mode="cached"` no longer trusts a file. The fence read saved answers from `.runtime_fence/policy_cache.json` in the temp folder, so anyone who could write there could get an action approved while the API was down. Block lists and spending limits still applied, and the default, `closed`, wasn't affected. Answers now stay in memory and a restart forgets them. You can delete the old file.

### Removed
- `cache_file_path` in `FailModeConfig`. There is no file any more.

### Fixed
- The OWASP page is rewritten from the code for OWASP's 2026 list. It called all ten risks "Implemented", used the 2023-24 names under a 2025 label, and credited modules the fence never runs. The fence helps with six of the ten, partly.

## [1.2.1] - 2026-12-27

### Added
- `GET /api/v1/admin/agents` lists every agent for an admin, with its owner and how many SDK clients are connected.
- `/admin` shows those agents, and its buttons kill, reset, start a global kill and lift it.

### Fixed
- `kill_process()` ends console programs on Windows. It used to return `PERMISSION_DENIED` and leave them running.
- On Mac and Linux, `kill_process()` no longer ends its caller or other programs in the same process group. It signals the group only when the target leads one the caller isn't in.
- `kill_process_tree()` finishes when the caller is part of the tree. The caller, and any process between it and the root, stay running and are reported as `FAILED`.
- `kill_process()` refuses 0 and negative process IDs, which mean a whole group on Mac and Linux.
- A process that has ended but hasn't been collected by its parent counts as dead.
- "Emergency Kill" on `/dashboard` and `/admin` did nothing, and `/dashboard` still reported a global kill as active. `/dashboard` and `/dashboard/runtime`, which showed sample agents, now go to `/agents`.
- `/admin` no longer shows invented revenue, module status and service health.
- `/settings` no longer says "Saved!". It never sent the rules to an agent or the API. It now says so and exports them.
- The API reference describes the API as it is. It used to list endpoints for settings, audit logs, subscriptions and webhooks that don't exist.
- The FAQ is rewritten from the code. It claimed a 99.9% uptime SLA, SOC 2 and ISO 27001 readiness, and a self-audit report that isn't in the repo, and its examples called functions that don't exist.
- The README, wiki and landing page no longer claim kill times nobody measured, SPIFFE revocation, a circuit breaker for agents or hash-chained audit logs. The preset, configuration and alert pages match the code.
- The Integration Guide checks the real command and path. Its old example said `rm -rf /` was blocked, but the decorator only saw a fixed label and let it through.

## [1.2.0] - 2026-12-27

### Fixed
- `validate()` now blocks a blocked action, a blocked target, a policy block or allowlist miss, and a spend over the limit on every `risk_threshold`. Before, one blocked action (risk 50) or an over-limit spend (risk 40) came back `allowed=True` on the default HIGH threshold. Risk scores are unchanged.
- `from runtime_fence import RuntimeFence` works in an installed package. The `runtime_fence/` folder used to hide `runtime_fence.py`, so the import failed in 1.1.0. The engine is now `runtime_fence/core.py`.
- The LangChain callback stops a refused tool. LangChain used to log the exception and run the tool anyway. `wrap_tools_with_fence()` now checks each call itself, and the whole tool input is checked instead of the first 100 characters.
- An API error (401, 500) or any answer other than `allowed: true` blocks the action. They used to come back as allowed.
- Presets apply. They were always replaced by an empty policy.
- `allowed_actions`, `allowed_targets`, `spending`, `max_risk_score` and `default_risk_threshold` in a policy are enforced. They were parsed and ignored.
- Per-agent policy rules apply to the fence's own `agent_id`.
- `allowed_domains` blocks other domains. It only added 60 to the risk score, under the default threshold. `blocked_domains` covers subdomains and ignores case.
- Working hours and cooldowns from the config, the policy and the agent's own rules all apply. One used to replace the others.
- LangChain tools count against `spending_limit` through their `amount` argument, and each argument is checked as its own target.
- A kill that arrives while an action is being checked stops that action, and threads can't overspend between them.
- An error inside a behavioral, exfiltration, intent or sliding-window check blocks the action.
- Policy patterns such as `*.pem` and `C:\Windows\*` match. They used to raise `re.error`.
- Benign actions no longer start at risk 50.
- A critical-risk action caught by the prompt guard, LLM judge or sandbox trips the kill switch, as documented.
- Negative and NaN amounts are refused. `wrap_function` counts default and string amounts.
- `kill()` makes no network call offline, and sends the API key when online.
- `verify_self()` and `IntegrityVerifier` pass on a clean install, and cover every module in the package.
- Every decision is in `action_log`, including sandbox, prompt, time and rate-limit blocks.
- `enable_llm_judge` works with `enable_prompt_guard=False`.
- `validate()` no longer waits for a disk flush on every call.

### Changed
- `offline_mode` defaults to on unless `api_key` or `api_url` is set.
- A missing or invalid policy file, an unknown policy key, a bad time zone or an unknown preset raises at startup.
- `blocked_targets` in `FenceConfig` takes globs and regexes and ignores case. Start a pattern with `re:` to make it a regex.
- A spending limit of 0 in a policy means spend nothing. Leave the key out for no limit.
- `pystray` and `Pillow` moved to the `desktop` extra. The tray app needs `pip install runtime-fence[desktop]`.
- `action_log` keeps the last 10,000 results.
- Alert emails come from `SMTP_USER` unless `ALERT_FROM_EMAIL` is set. The old default was an address at a domain the project no longer has.
- Security reports go through GitHub's private vulnerability reporting.
- Importing the library no longer configures the root logger.

### Security
- Only an agent's owner or an admin can kill it, and only an admin can start a global kill. `POST /api/v1/killswitch/trigger` let any account do both.
- `/api/v1/validate`, `/api/runtime/assess`, agent status and audit status check the owner. An agent id that belongs to another account can't be registered again.
- The WebSocket needs an API key or JWT in the first message's `token`. It used to send every agent's activity to anyone who connected. The Python SDK sends its `api_key`.
- The web app's wallet login is gone. It issued a session for any wallet address without a signature.
- A revoked JWT stays revoked. It worked again if someone revoked it twice, and whenever the database couldn't be read. Revoking also closes the dashboards that token opened.
- A spending limit or target allowlist blocks on its own. Going over one only raised a score, so a payment far past the limit could pass.
- Limits must be real numbers and lists. `"1,000"` used to be accepted and never enforced, and 0 meant no limit.

### Added
- `/login` in the web app, with email and password.
- An account can have up to 100 agents and 20 open dashboards.
- `GET /api/v1/agents` lists the caller's agents. The agents page uses the API instead of reading the database from the browser.

### Fixed (API and web)
- The built API and the CLI start. Both crashed on launch because `@killswitch/core` was compiled to modules Node can't load, and the API's build landed in the wrong folder.
- API keys work as Bearer tokens, which is how both SDKs send them. Every SDK call used to get a 401.
- With Supabase set up, all kills survive an API restart: global ones, ones the engine triggers itself, and any number of them. So do agents and their limits.
- A kill works while the database is down, for a user who logged in within the last 15 minutes. The answer says `saved: false`.
- A kill that arrives during a reset wins.
- Kill requests have their own rate limit, so a busy agent can't use up the requests its owner needs to stop it.
- Kill and reset refuse a body that isn't a JSON object. A wrong content type used to turn a kill of one agent into a kill of everything.
- Registering a killed agent again leaves it killed, and a client that connects after a kill is told about it.
- Killing an unknown agent as an admin is a 404. It used to report success.
- An empty `agentId` is an error. It used to mean a global kill.
- `/api/runtime/assess` applies the spending limit.
- The dashboard's kill buttons report a failure. The runtime page showed "terminated" even when the request failed.

### Removed
- All of the $KILLSWITCH token: the token, staking and governance pages, holder tiers and discounts, the Solana payment options, the Bags.fm vote provider, and the two docs on oracle staking claims.
- The unused S3 audit export, which broke the API build because its AWS package was never a dependency.
- Wallet code in the web app (`ethers`, `lib/web3.ts`, `lib/spiffe`).
- Landing page claims about uptime, test counts and a live API.
- The top-level `python/` folder (a copy of the package modules) and `requirements.txt` (nothing used it).

## [1.2.0] - 2025-04-16

### Added
- SPIFFE/SPIRE Workload API integration for agent identity verification
- Distributed kill propagation via WebSocket pub/sub (<30s SLA)
- Immutable hash-chained audit logs with optional S3 export
- Audit chain verification endpoint (`/api/audit/verify`)
- Rate limiting in `RuntimeFence.validate()` (self-DoS prevention)
- Async sentence-transformers model preloading
- CODE_OF_CONDUCT.md (Contributor Covenant v2.1)
- OWASP Top 10 for LLM Applications security mapping

### Changed
- Security modules (behavioral, intent, sliding_window) now wired into `validate()` flow
- Process kill uses `os.killpg()` for process-group termination
- Network kill adds `atexit` cleanup handler
- Breach callbacks debounced (60s cooldown)
- Behavioral thresholds persisted via SQLite

## [1.1.0] - 2025-04-14

### Added
- Kill state persistence to Supabase with startup restore
- Tenant isolation on kill/reset endpoints
- JWT refresh (`/api/auth/refresh`) and revocation (`/api/auth/revoke`) endpoints
- Token blacklist table with Supabase persistence
- Supabase-backed rate limiting with in-memory fallback
- SupabaseVoteProvider for real governance voting
- Governance tables (proposals, votes) with RLS
- Sentence-transformers optional dependency for drift detection
- `freeze_hashes.py` CI/CD script for build-time hash freezing
- `FailModeHandler` integration (CLOSED/CACHED/OPEN strategy)
- Encrypted policy cache with system-level path
- NET_ADMIN capability check on startup

### Fixed
- JWT hardcoded fallback secret removed (hard exit if missing)
- `Math.random()` replaced with `crypto.randomBytes()` for API keys
- `EMBEDDED_CRITICAL_HASHES` populated via `_compute_critical_hashes()`
- `verify_self()` performs actual hash comparison (was always True)
- HMAC uses proper `hmac.new()` (was vulnerable string concatenation)
- `__builtins__` replaced with `import builtins` for cross-platform reliability
- MD5 cache keys replaced with SHA-256
- `--pid-owner` replaced with `--uid-owner` (kernel 3.14+ compatible)
- macOS pf uses per-user anchor rules (was blocking globally)
- AWS SG blocking replaces instance SGs (was only adding)
- `fence_proxy.py` implements real CONNECT tunneling (was fake 200)
- RiskLevel.HIGH threshold fixed to 70 (was 75)
- LLM risk scores floor-bound by intent category
- `sliding_window._total` clamped to prevent negative values
- DNS tunneling detection uses Shannon entropy + CDN whitelist
- ExfiltrationDetector uses time-windowed eviction
- Breach history bounded to deque(maxlen=1000)
- LLM JSON parsing handles nested braces and markdown fences
- `reset()` requires reason parameter and optional auth token

### Removed
- All Solana token economics (SOLANA_RPC_URL, governance, staking)
- False Solidity contract claims
- `contracts/` directory
- Orphaned environment variables

## [1.0.0] - 2025-04-12

### Added
- Initial release of Runtime Fence AI
- Core `RuntimeFence` Python class with decorator pattern
- 10 security hardening modules
- TypeScript kill switch engine
- Express REST API with JWT authentication
- Next.js dashboard
- Supabase schema with RLS
- SPIFFE-inspired identity patterns
- Comprehensive documentation and wiki
