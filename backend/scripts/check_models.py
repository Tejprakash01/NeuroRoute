"""Ping every configured model with a tiny request and report which ones work.

Usage:  python -m scripts.check_models
Free-tier model names change over time; use this to see what needs updating in app/models.yaml.
"""
import asyncio
import time

from app.providers.hub import ModelHub


async def main():
    hub = ModelHub()
    hub.patience = 10
    print("providers:", hub.provider_status())
    for key, spec in hub.models.items():
        if not hub.key_for(spec.provider):
            print(f"  SKIP {key:18s} (no {spec.provider} key)")
            continue
        t0 = time.perf_counter()
        try:
            r = await hub._call(spec, [{"role": "user", "content": "Reply with the single word: pong"}], 0, 20, None)
            print(f"  OK   {key:18s} {spec.id:45s} {(time.perf_counter()-t0)*1000:6.0f} ms  -> {r.text[:30]!r}")
        except Exception as e:
            print(f"  FAIL {key:18s} {spec.id:45s} {str(e)[:150]}")
    try:
        v, _ = await hub.embed(["hello world"])
        print(f"  OK   embedding {hub.embedding['id']} dim={v.shape[1]}")
    except Exception as e:
        print(f"  FAIL embedding: {str(e)[:150]}")
    await hub.client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
