# SPIFFE Integration

The Runtime Fence uses SPIFFE (Secure Production Identity Framework For Everyone) patterns to provide cryptographic identity for AI agents.

## Why SPIFFE?

| Traditional (API Keys) | Runtime Fence (SPIFFE) |
|------------------------|----------------------|
| Shared secrets | Unique identity per agent |
| 24-hour revocation | <30 second kill |
| "Some agent accessed X" | "Agent-7 accessed X at Y" |
| Manual rotation | Auto-rotating (5 min) |

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    RUNTIME FENCE STACK                      │
├─────────────────────────────────────────────────────────────┤
│  Layer 2: IDENTITY (SPIFFE)                                 │
│  • Each agent: unique cryptographic identity                │
│  • Auto-rotating credentials (no static keys)               │
│  • Instant revocation = instant kill                        │
│  • Immutable audit trail with SPIFFE IDs                    │
├─────────────────────────────────────────────────────────────┤
│  Layer 1: SAFETY (Runtime Fence)                            │
│  • Monitor agent actions in real-time                       │
│  • Circuit breaker auto-kill on anomalies                   │
│  • Rate limiting and boundary enforcement                   │
│  • Safe resume after kill                                   │
└─────────────────────────────────────────────────────────────┘
```

## SPIFFE ID Format

```
spiffe://killswitch.ai/{agent-type}/{agent-id}

Examples:
spiffe://killswitch.ai/agent/7b3a5f2e-1234-5678-9abc-def012345678
spiffe://killswitch.ai/admin/panel-controller
```

## Where it lives

The code is in `packages/python/runtime_fence/spiffe.py`. It is off by default. Turn it on in `FenceConfig` with `spiffe_enabled=True`, `spiffe_workload_api` and `spiffe_trust_domain`.

## Competitive Advantage

| Feature | Runtime Fence | OpenAI | AWS | 1Password |
|---------|-------------|--------|-----|-----------|
| Identity | Unique SPIFFE ID | Shared API key | IAM role | Vault |
| Kill Speed | <30 seconds | 24+ hours | Manual | Hours |
| Audit | Hash-chained | Basic logs | CloudTrail | Vault logs |
| Auto-Kill | Circuit breaker | None | None | None |

## Related Pages

- [[Home]]
- [[API-Reference]]
- [[Enterprise-Edition]]
