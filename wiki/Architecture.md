# Architecture

## System Overview

The Python package is the part that matters. It runs inside your agent's process, checks each action and works without a server. You can also run the API and web app, which add accounts, a list of your agents and remote kills.

## Data Flow

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│   AI Agent   │────▶│  Runtime     │────▶│   Target     │
│              │     │  Fence       │     │   Service    │
└──────────────┘     └──────────────┘     └──────────────┘
       │                    │                    │
       │                    ▼                    │
       │           ┌──────────────┐              │
       │           │  Risk Score  │              │
       │           │  (0-100)     │              │
       │           └──────────────┘              │
       │                    │                    │
       │         ┌──────────┴──────────┐        │
       │         ▼                     ▼        │
       │  ┌────────────┐       ┌────────────┐   │
       │  │  ALLOW     │       │  BLOCK     │   │
       │  │  (score<70)│       │  (score≥70)│   │
       │  └────────────┘       └────────────┘   │
       │                              │         │
       │                              ▼         │
       │                    ┌──────────────┐    │
       │                    │  Kill Switch │    │
       │                    │  (if needed) │    │
       │                    └──────────────┘    │
       │                              │         │
       ▼                              ▼         ▼
┌─────────────────────────────────────────────────────┐
│              ACTION LOG (in memory)                  │
│  [Action] [Target] [Risk Score] [Reasons] [Time]    │
└─────────────────────────────────────────────────────┘
```

## Kill Switch Flow

```
┌─────────────┐
│  Dashboard  │
│  KILL btn   │
└──────┬──────┘
       │
       ▼
┌─────────────────┐
│ POST /api/v1/   │
│ killswitch/     │
│ trigger         │
└────────┬────────┘
         │
         ▼
┌─────────────────────┐
│ API memory          │
│ status =            │
│ 'suspended'         │
└─────────┬───────────┘
          │
          ▼
┌─────────────────────┐
│ WebSocket message   │
│ to the agent and    │
│ its dashboards      │
└─────────┬───────────┘
          │
          ▼
┌─────────────────────┐
│ Saved in Supabase   │
│ agents, kill_signals│
└─────────────────────┘
          │
          ▼
    ┌───────────┐
    │  Agent    │
    │  KILLED   │
    └───────────┘
```

## Component Architecture

```
┌────────────────────────────────────────────────────────────────┐
│                        FRONTEND (Next.js)                       │
├────────────────────────────────────────────────────────────────┤
│  /                    Landing page                              │
│  /agents              Agent dashboard + kill controls           │
│  /subscription        Pricing + tier management                 │
│  /login               Email and password, against the API       │
│  /admin               All agents, global kill, resets           │
└────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌────────────────────────────────────────────────────────────────┐
│                        API LAYER (Next.js)                      │
├────────────────────────────────────────────────────────────────┤
│  /api/health          System status                             │
└────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌────────────────────────────────────────────────────────────────┐
│                        SERVICES                                 │
├────────────────────────────────────────────────────────────────┤
│  services/api         Express: login, agents, kill, WebSocket  │
└────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌────────────────────────────────────────────────────────────────┐
│                        DATABASE (Supabase)                      │
├────────────────────────────────────────────────────────────────┤
│  users                 Accounts, API keys, tiers                │
│  agents                Agents and who owns them                 │
│  kill_signals          Who killed what, and why                 │
│  audit_logs            Not written to yet                      │
└────────────────────────────────────────────────────────────────┘
```

## Security

- **Accounts:** email and password, or an API key. Tokens last 24 hours.
- **Permissions:** an account sees and kills its own agents. Only an admin sees every agent, resets one or starts a global kill.
- **Limits:** 100 requests a minute from each IP address, with a separate limit for kills. Behind a proxy, set [`TRUST_PROXY`](../docs/API-Reference.md#behind-a-proxy).
- **Agents:** an agent connects with its owner's API key. See [SPIFFE Integration](SPIFFE-Integration.md) for the experimental identity support.

## Related Pages

- [Home](Home.md)
- [SPIFFE Integration](SPIFFE-Integration.md)
- [Enterprise Edition](Enterprise-Edition.md)
- [API Reference](API-Reference.md)
