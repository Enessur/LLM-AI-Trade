"""Symbol universe selection from Hyperliquid (read-only).

top_symbols_by_volume() ranks perps by 24h notional volume (dayNtlVlm) and
returns the N most-liquid coin names. Most-liquid = lowest slippage = safest for
paper/live. Used to build the trading universe instead of hardcoding BTC.
"""

from __future__ import annotations

import json
import urllib.request

MAINNET_INFO = "https://api.hyperliquid.xyz/info"
TESTNET_INFO = "https://api.hyperliquid-testnet.xyz/info"


def top_symbols_by_volume(n: int = 3, testnet: bool = False, timeout_s: int = 20) -> list[str]:
    url = TESTNET_INFO if testnet else MAINNET_INFO
    data = json.dumps({"type": "metaAndAssetCtxs"}).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    # payload = [ {"universe": [{"name": ...}, ...]}, [ {"dayNtlVlm": ...}, ... ] ]
    meta, ctxs = payload[0], payload[1]
    names = [u["name"] for u in meta["universe"]]
    ranked = []
    for name, ctx in zip(names, ctxs):
        try:
            vol = float(ctx.get("dayNtlVlm", 0) or 0)
        except (TypeError, ValueError):
            vol = 0.0
        ranked.append((vol, name))
    ranked.sort(reverse=True)
    return [name for _, name in ranked[:n]]
