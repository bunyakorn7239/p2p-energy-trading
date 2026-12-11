"""
evaluate.py — the comparison pipeline of the paper, round by round:

    round inputs (data_rounds)  ->  cost-path matching  (backend matching.match_p2p)
        ->  PF verify POST_MATCH (backend server.run_case, must have no violation)
        ->  price the SAME pairs with all six rules (ks_pricing)
        ->  Stage 1: A1-A4 screen      Stage 2: Primary / Secondary

Results are cached in results/ so the notebook does not redo 5,848 power flows
every time (set force=True to recompute).
"""
from __future__ import annotations

import os
import time
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

import ks_bridge
import ks_pricing as KP
import data_rounds as DR

RESULTS_DIR = os.path.join(ks_bridge.HERE, "results")


def run_design(design: str, rounds: Optional[List[DR.Round]] = None, pf: bool = True,
               screen: bool = True, force: bool = False, tag: str = "",
               reuse_pf: bool = False) -> Dict[str, pd.DataFrame]:
    """Return {"pairs": one row per matched pair, "rounds": one row per round}."""
    os.makedirs(RESULTS_DIR, exist_ok=True)
    f_pairs = os.path.join(RESULTS_DIR, f"pairs_{design}{tag}.csv.gz")
    f_rounds = os.path.join(RESULTS_DIR, f"rounds_{design}{tag}.csv.gz")
    if not force and os.path.exists(f_pairs) and os.path.exists(f_rounds):
        return {"pairs": pd.read_csv(f_pairs, parse_dates=["day"]),
                "rounds": pd.read_csv(f_rounds, parse_dates=["day"])}
    server, _ = ks_bridge.backend()
    fit, tou = float(server.FIT_PRICE), float(server.RETAIL_PRICE)
    rounds = rounds if rounds is not None else DR.build_rounds()
    # PF depends only on the allocation, not on prices: when reuse_pf is True and
    # an earlier rounds file exists, its PF columns are reused (no new power flow).
    pf_cache = {}
    if pf and reuse_pf and os.path.exists(f_rounds):
        old = pd.read_csv(f_rounds)
        cols = ["pf_converged", "pf_violations", "vmax", "vmin"]
        if all(c in old for c in cols):
            pf_cache = {int(r["t"]): {c: r[c] for c in cols} for _, r in old.iterrows()}
    prow, rrow = [], []
    t0 = time.time()
    for R in rounds:
        ask, bid = R.prices(design)
        mr = ks_bridge.match_round(ask, bid, R.offer, R.demand)
        pairs = [p for p in KP.pairs_from_match(mr, ask, bid) if p.q > 1e-9]
        row = {"t": R.t, "day": R.day, "hour": R.hour, "G": R.G, "u": R.u,
               "supply_kwh": sum(R.offer.values()), "demand_kwh": sum(R.demand.values()),
               "n_pairs": len(pairs), "traded_kwh": sum(p.q for p in pairs)}
        if pf and R.t in pf_cache:
            row.update(pf_cache[R.t])
        elif pf:
            v = ks_bridge.pf_verify(mr, R.offer, R.demand)
            row.update({"pf_converged": v["converged"], "pf_violations": v["n_violations"],
                        "vmax": v["vmax"], "vmin": v["vmin"]})
        if pairs:
            priced = {r: KP.price_round(pairs, r, tou, fit) for r in KP.ALL_RULES}
            for r, pr in priced.items():
                idx = KP.indices(pairs, pr.p, tou, fit)
                row[f"primary|{r}"] = idx["primary"]
                row[f"secondary|{r}"] = idx["secondary"]
                if screen:
                    for c, ok in KP.admissibility(pairs, r, tou, fit).items():
                        row[f"{c}|{r}"] = ok
            for i, p in enumerate(pairs):
                d = {"t": R.t, "day": R.day, "hour": R.hour, "seller": p.seller, "buyer": p.buyer,
                     "q": p.q, "a": p.a, "b": p.b}
                for r, pr in priced.items():
                    d[f"k|{r}"] = pr.k[i]
                    d[f"p|{r}"] = pr.p[i]
                prow.append(d)
        rrow.append(row)
    P = pd.DataFrame(prow)
    Rd = pd.DataFrame(rrow)
    for r in KP.ALL_RULES:
        P[f"BD|{r}"] = (tou - P[f"p|{r}"]) - (P[f"p|{r}"] - fit)
    P.to_csv(f_pairs, index=False)
    Rd.to_csv(f_rounds, index=False)
    print(f"{design}: {len(rounds)} rounds, {len(P)} pairs, {time.time() - t0:.1f} s")
    return {"pairs": P, "rounds": Rd}


def summary(P: pd.DataFrame, R: pd.DataFrame) -> pd.DataFrame:
    """Two-year indices per rule + share of traded rounds that violate A1-A4."""
    traded = R[R["n_pairs"] > 0]
    Q = P["q"].sum()
    rows = []
    for r in KP.ALL_RULES:
        bd = P[f"BD|{r}"]
        d = {"rule": r,
             "Primary": float((P["q"] * bd.abs()).sum() / Q),
             "Secondary": float((P["q"] * bd).sum() / Q),
             "max|BD|": float(bd.abs().max())}
        for c in ("A1", "A2", "A3", "A4"):
            col = f"{c}|{r}"
            d[f"{c} fail %"] = float(100 * (~traded[col].astype(bool)).mean()) if col in traded else np.nan
        d["passes A1-A4"] = all(d[f"{c} fail %"] == 0 for c in ("A1", "A2", "A3", "A4"))
        rows.append(d)
    out = pd.DataFrame(rows).set_index("rule")
    base = out.loc[KP.AVERAGE, "Primary"]
    out["Primary vs Average %"] = 100 * (out["Primary"] - base) / base
    return out


def proposition1(P: pd.DataFrame, tou: float = KP.TOU_DEFAULT, fit: float = KP.FIT_DEFAULT) -> dict:
    """Proposition 1: BD_KS = s* x BD_Average with s* = W/(W + b - a) in [1/2, 1]."""
    w = tou - fit
    s = w / (w + (P["b"] - P["a"]))
    bd_avg, bd_ks = P[f"BD|{KP.AVERAGE}"], P[f"BD|{KP.KS_MULTI}"]
    return {"pairs": int(len(P)),
            "max |BD_KS - s* BD_avg|": float((bd_ks - s * bd_avg).abs().max()),
            "pairs with |BD_KS| > |BD_avg|": int((bd_ks.abs() > bd_avg.abs() + 1e-12).sum()),
            "pairs that change sign": int(((bd_ks * bd_avg) < -1e-12).sum()),
            "s* min": float(s.min()), "s* max": float(s.max()),
            "s* mean": float(s.mean()), "s* energy-weighted mean": float((s * P["q"]).sum() / P["q"].sum())}


def per_round_comparison(R: pd.DataFrame) -> dict:
    """Share of traded rounds where KS (multi-k) Primary is lower / equal / higher than Average."""
    tr = R[R["n_pairs"] > 0]
    a, k = tr[f"primary|{KP.AVERAGE}"], tr[f"primary|{KP.KS_MULTI}"]
    return {"traded rounds": int(len(tr)),
            "KS lower %": float(100 * (k < a - 1e-12).mean()),
            "equal %": float(100 * ((k - a).abs() <= 1e-12).mean()),
            "KS higher %": float(100 * (k > a + 1e-12).mean())}


def by_period(P: pd.DataFrame, freq: str = "Y") -> pd.DataFrame:
    """Primary of Average and KS (multi-k) per year ('Y') or month ('M')."""
    key = P["day"].dt.to_period(freq)
    g = []
    for per, d in P.groupby(key):
        Q = d["q"].sum()
        pa = (d["q"] * d[f"BD|{KP.AVERAGE}"].abs()).sum() / Q
        pk = (d["q"] * d[f"BD|{KP.KS_MULTI}"].abs()).sum() / Q
        g.append({"period": str(per), "energy_kwh": Q, "Primary Average": pa,
                  "Primary KS (multi-k)": pk, "reduction %": 100 * (pa - pk) / pa})
    return pd.DataFrame(g).set_index("period")
