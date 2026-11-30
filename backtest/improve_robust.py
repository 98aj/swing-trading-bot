"""Stress test: base v3 vs candidate v4 (12-1 momentum + daily stop check) on the honest data."""
from dataclasses import replace


def variants(B):
    C = replace(B, lb_short=252, stop_check="daily")
    out = {}
    for tag, P in (("v3", B), ("v4", C)):
        out[f"{tag} base"] = P
        out[f"{tag} slippage 0.3%"] = replace(P, slippage=0.003)
        out[f"{tag} start 2016"] = replace(P, start="2016-01-01")
        out[f"{tag} start 2021"] = replace(P, start="2021-01-01")
        out[f"{tag} 50k / 6 stocks"] = replace(P, capital=50_000, top_n=6, exit_rank=12)
        out[f"{tag} top 175"] = replace(P, pit_size=175)
        out[f"{tag} top 225"] = replace(P, pit_size=225)
        out[f"{tag} skip 10d"] = replace(P, skip_recent=10)
        out[f"{tag} skip 42d"] = replace(P, skip_recent=42)
    return out
