# SPIFFE Integration

This is experimental and does very little today. With `spiffe_enabled=True`, the fence connects to a SPIRE agent when it starts, fetches its identity once and logs it. Nothing else uses that identity: `validate()` doesn't check it, a kill doesn't revoke it, and it isn't refreshed.

Kills go through the fence itself or the API. See the [API Reference](../docs/API-Reference.md).

## Turning it on

You need a running SPIRE agent that has an entry for your process.

```bash
pip install "runtime-fence[spiffe]"
```

```python
fence = RuntimeFence(FenceConfig(
    agent_id="my-agent",
    spiffe_enabled=True,
    spiffe_workload_api="unix:///tmp/spire-agent/public/api.sock",
    spiffe_trust_domain="runtime-fence.local",
))
```

If the package or the SPIRE agent is missing, the fence logs it and carries on without an identity.

The code is in `packages/python/runtime_fence/spiffe.py`. `SpiffeIdentityManager` can also check another agent's ID against your trust domain, if you call it yourself.

## Related Pages

- [Home](Home.md)
- [Security Hardening](Security-Hardening.md)
