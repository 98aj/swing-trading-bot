"""Round 2: combinations of round-1 ideas + neighbourhood checks on universe size."""
from dataclasses import replace


def variants(B):
    D = replace(B, stop_check="daily")
    M = replace(B, lb_short=252)                     # pure 12-1 momentum
    MD = replace(M, stop_check="daily")
    MDN = replace(MD, near_high=0.20)
    return {
        "base (honest v3)": B,
        "daily stop": D,
        "12m only": M,
        "12m + daily stop": MD,
        "daily stop + near 52w high": replace(D, near_high=0.20),
        "12m + daily + near high": MDN,
        "12m + daily + near high + min TO 5cr": replace(MDN, min_turnover_cr=5.0),
        "daily stop + inverse-vol": replace(D, sizing="vol"),
        "12m + daily + inverse-vol": replace(MD, sizing="vol"),
        "daily stop + 10 stocks": replace(D, top_n=10, exit_rank=20),
        "12m + daily + 10 stocks": replace(MD, top_n=10, exit_rank=20),
        "daily stop + 5x ATR": replace(D, atr_mult=5.0),
        # neighbourhood: is top-200 a lucky peak?
        "base top 175": replace(B, pit_size=175),
        "base top 225": replace(B, pit_size=225),
        "base top 250": replace(B, pit_size=250),
        "12m + daily top 150": replace(MD, pit_size=150),
        "12m + daily top 250": replace(MD, pit_size=250),
        "daily stop top 150": replace(D, pit_size=150),
        "daily stop top 250": replace(D, pit_size=250),
    }
