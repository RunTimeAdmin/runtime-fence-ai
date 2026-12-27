# API Reference

The REST API in `services/api`. There is no hosted copy, so you run it yourself. It listens on `http://localhost:3001` unless you set `PORT`.

## Authentication

Create an account:

```bash
curl -X POST http://localhost:3001/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email": "you@example.com", "password": "8 to 72 characters", "role": "agent"}'
```

```json
{
  "success": true,
  "user": {
    "id": "user_2e2c28e9-...",
    "email": "you@example.com",
    "role": "agent",
    "apiKey": "ks_..."
  },
  "token": "eyJ..."
}
```

Save the API key. The API keeps only a hash of it, so it can't show it again. You can send either credential:

- the API key, as `X-API-Key: ks_...` or `Authorization: Bearer ks_...`. It doesn't expire.
- the token, as `Authorization: Bearer eyJ...`. It lasts 24 hours.

| Role | Can do |
|------|--------|
| `agent` | Everything an account needs, including `/api/runtime/assess`, which the Python SDK calls. The web app creates these. |
| `user` | The same without `/api/runtime/assess`. This is the default. |
| `admin` | See, kill and reset every agent, and start a global kill. |

Nobody can sign up as an admin. Set `role` to `admin` on the account's row in the `users` table.

## Accounts

| Endpoint | Body | Answer |
|----------|------|--------|
| `POST /api/auth/register` | `email`, `password`, optional `role` | The account, its API key and a token |
| `POST /api/auth/login` | `email`, `password` | The account and a token |
| `GET /api/auth/me` | | `id`, `email`, `role`, `createdAt` |
| `POST /api/auth/refresh` | | A new token. The one you sent stops working. |
| `POST /api/auth/revoke` | | Logs the token out |
| `POST /api/auth/refresh-key` | | A new `apiKey`. The old one stops working. |

## Agents

### POST /api/v1/agents

Registers an agent. Send the same `id` again to change its limits. An account can have up to 100 agents.

```json
{
  "id": "my-agent",
  "name": "My agent",
  "spendingLimit": 100,
  "allowedTargets": ["docs", "shop"]
}
```

| Field | Meaning |
|-------|---------|
| `id` | Required. Up to 128 letters, digits or `. _ : -` |
| `name` | Required |
| `spendingLimit` | The most one action may spend. 0 means nothing. Leave it out for no limit. |
| `allowedTargets` | The only targets the agent may use. Leave it out to allow any. |
| `permissions` | The only actions the agent may take, by exact name: `read` doesn't cover `read_file`. Leave it out or empty to allow any. |
| `rateLimit` | How many checks the agent gets per minute, refused ones included. 0 means none. Leave it out for no limit of its own. |

Answer: `{"success": true, "agentId": "my-agent"}`

### GET /api/v1/agents

Lists your own agents.

```json
{
  "agents": [
    { "id": "my-agent", "name": "My agent", "createdAt": 1798379901779, "status": "active" }
  ],
  "globalKillActive": false
}
```

A killed agent has the status `suspended`. A global kill stops every agent but leaves each status as it was, so check `globalKillActive` too.

### GET /api/v1/agents/:agentId/status

Answer: `{"agentId": "my-agent", "status": "active"}`

### GET /api/v1/admin/agents

Admins only. Lists every agent. Each one also has `ownerId` and `connections`, the number of SDK clients connected right now.

## Checking an action

### POST /api/v1/validate

```json
{ "agentId": "my-agent", "action": "buy", "target": "shop", "amount": 500 }
```

```json
{
  "allowed": false,
  "riskScore": 47.5,
  "riskLevel": "medium",
  "reasons": ["Exceeds spending limit", "new_target"],
  "recommendations": []
}
```

A refused action is a normal 200 answer with `allowed: false`, so read `allowed` and don't rely on the status code. A reason doesn't always mean a refusal: `new_target` only adds to the score.

The API checks the permissions, the rate limit, the spending limit, the allowed targets and unusual behavior. If the risk score gets high enough, it kills the agent. Blocked actions, blocked targets and policy files are checked by the Python package, not here.

### POST /api/runtime/assess

The same check in the form the Python SDK uses. Needs the `agent` or `admin` role.

```json
{ "agentId": "my-agent", "action": "buy", "context": { "target": "shop", "amount": 500 } }
```

```json
{
  "agentId": "my-agent",
  "riskScore": 40,
  "riskLevel": "medium",
  "allowed": false,
  "reasons": ["Exceeds spending limit"],
  "timestamp": 1798379901798
}
```

## Kill switch

### POST /api/v1/killswitch/trigger

```json
{ "agentId": "my-agent", "reason": "Odd purchases" }
```

Answer: `{"success": true, "triggered": true, "saved": true}`

You can kill your own agents. Leave `agentId` out to kill every agent of every user, which only an admin can do.

`saved: false` means the agent is stopped but the database didn't take the kill, so an API restart would undo it. Send the kill again later.

### POST /api/runtime/kill

Takes the same body and does the same thing. The Python SDK uses it. The answer also has `agentId`, `status` and `timestamp`.

### POST /api/v1/killswitch/reset

Admins only. Send `agentId` to let one agent run again. Send `{}` to lift a global kill. Agents that were killed one by one stay killed.

A 409 means a new kill arrived during the reset, so nothing was reset.

### GET /api/v1/killswitch/status

No login needed. Answer: `{"globalKillActive": false}`

## Contract audit requests

These endpoints save a request and hand it back. Nothing runs an audit, so the status stays `pending`.

| Endpoint | Use |
|----------|-----|
| `POST /api/audit/submit` | Body: `contractAddress`, and `auditType` as `basic`, `comprehensive` or `emergency` |
| `GET /api/audit/status/:id` | One of your requests |
| `GET /api/audit/list` | All your requests. An admin sees everyone's. |

## Server status

| Endpoint | Answer |
|----------|--------|
| `GET /health` | `status` and `timestamp` |
| `GET /api/runtime/status` | `operational` (false during a global kill), `globalKillActive`, `version`, `uptime` in seconds, `timestamp` |

Neither needs a login.

## WebSocket

Connect to the API's own address, `ws://localhost:3001`. Send one of these within 10 seconds, with your API key or token:

```json
{ "type": "register", "agent_id": "my-agent", "token": "ks_..." }
```

```json
{ "type": "dashboard", "token": "eyJ..." }
```

`register` gets the kills for that agent. `dashboard` gets `activity` and `kill` messages for all your agents, or for everyone's if you are an admin. An account can have 20 dashboards open.

## Errors and limits

Errors look like `{"error": "You do not own this agent"}`. Some also have a `message`.

| Code | Meaning |
|------|---------|
| 400 | Something in the request is missing or malformed |
| 401 | No valid API key or token |
| 403 | Your role or account isn't allowed to do this |
| 404 | No such agent or request |
| 409 | The email or agent id is taken, or a kill arrived during a reset |
| 415 | A kill or reset wasn't sent as `application/json` |
| 429 | Too many requests. `retryAfter` says how many seconds to wait. |
| 500 | The API failed |
| 503 | The login check is unavailable, usually because the database is down |

Each IP address gets 100 requests a minute. Kill requests have their own 100, so a busy agent can't use up the ones you need to stop it.

### Behind a proxy

If nginx, Cloudflare or a load balancer stands in front of the API, set `TRUST_PROXY` to the number of proxies a request passes through, for example `TRUST_PROXY=1`. Without it, all your callers share one limit, and any of them can use up the requests you need for a kill.

- Each proxy has to add the caller's address to the end of `X-Forwarded-For`.
- Don't set the number too high, and let only the proxy reach the API's port. Otherwise callers can make up an address and skip the limit.

## What the API doesn't have

There are no endpoints for settings, audit logs, subscriptions or webhooks, and you can't delete an agent. Code for some of these is in the repo but isn't connected. For a record of decisions, use `action_log` in the Python package.

## See also

- [Python README](../packages/python/README.md)
- The TypeScript client in `packages/sdk`, which is not on npm
- [Troubleshooting and FAQ](Troubleshooting-FAQ.md)
