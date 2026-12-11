"""
data_rounds.py — the market rounds used in the paper, built from the repo data.

Inputs (all from the existing repo, read only):
    backend/data/Solar_FULL_fromPNiphon.csv   irradiance G (W/m^2), hourly
    backend/data/Load_FULL_standard.csv       per-unit load u, hourly
    backend/server.py                         SELLERS, BUYERS, PLAYER_LOCATIONS,
                                              ACTUAL_LOAD_DATA (peak load per bus)
Design (paper, Section V):
    731 days (2019-01-01 .. 2020-12-31) x 8 delivery hours (09:00 .. 16:00)
    = 5,848 rounds.
    offer of seller s   = min( max(0, 5 kWp x G/1000 - P_peak,s x u), 10.86 )  kWh
    demand of buyer j   = P_peak,j x u                                           kWh
    prices: rng = numpy.random.default_rng(20261105); P = rng.uniform(2.20, 5.80,
            (5848, 10)).round(4); columns 0..4 = asks of C, D, E, F, I;
            columns 5..9 = bids of A, B, G, H, J.
      Main design : ask = min(v, 4.00), bid = max(v, 4.00)
      CS8         : ask = v, bid = v (not clipped)
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, List

import numpy as np
import pandas as pd

import ks_bridge

PV_KWP = 5.0
SAFETY1_CAP = 10.86           # server._DEFAULT_ER hard_per (Safety 1)
SEED = 20261105
HOURS = list(range(9, 17))    # delivery rounds 09:00 .. 16:00
DAYS = pd.date_range("2019-01-01", "2020-12-31", freq="D")
MID = 4.00                    # (FiT + ToU)/2, used by the Main-design clipping


@dataclass
class Round:
    t: int
    day: pd.Timestamp
    hour: int
    G: float
    u: float
    offer: Dict[str, float]
    demand: Dict[str, float]
    ask_raw: Dict[str, float]
    bid_raw: Dict[str, float]

    def prices(self, design: str = "Main"):
        if design == "Main":
            return ({s: min(v, MID) for s, v in self.ask_raw.items()},
                    {b: max(v, MID) for b, v in self.bid_raw.items()})
        if design == "CS8":
            return dict(self.ask_raw), dict(self.bid_raw)
        raise ValueError(design)


def load_profiles():
    data = os.path.join(ks_bridge.BACKEND_DIR, "data")
    sol = pd.read_csv(os.path.join(data, "Solar_FULL_fromPNiphon.csv"))
    sol["ts"] = pd.to_datetime(sol["Datetime"], dayfirst=True)
    G = sol.set_index("ts")["Solar"]
    ld = pd.read_csv(os.path.join(data, "Load_FULL_standard.csv"), encoding="utf-8-sig").iloc[:, :2]
    ld["d"] = pd.to_datetime(ld["Day"], format="%d_%b_%Y")
    ld["h"] = ld.groupby("d").cumcount()
    U = pd.Series(ld["Load"].values, index=ld["d"] + pd.to_timedelta(ld["h"], unit="h"))
    return G, U


def build_rounds() -> List[Round]:
    server, _ = ks_bridge.backend()
    sellers, buyers = list(server.SELLERS), list(server.BUYERS)
    loc = server.PLAYER_LOCATIONS
    ppeak = {p: server.ACTUAL_LOAD_DATA[int(loc[p][3:])][0] * 1000.0 for p in loc}   # MW -> kW
    G, U = load_profiles()
    n = len(DAYS) * len(HOURS)
    P = np.random.default_rng(SEED).uniform(2.2, 5.8, (n, 10)).round(4)
    rounds = []
    for t in range(n):
        d, h = DAYS[t // 8], HOURS[t % 8]
        ts = d + pd.Timedelta(hours=h)
        g = float(G.get(ts, 0.0))
        u = float(U.get(ts, np.nan))
        offer = {s: min(max(0.0, PV_KWP * g / 1000.0 - ppeak[s] * u), SAFETY1_CAP) for s in sellers}
        demand = {b: ppeak[b] * u for b in buyers}
        rounds.append(Round(t, d, h, g, u, offer, demand,
                            {s: float(P[t, i]) for i, s in enumerate(sellers)},
                            {b: float(P[t, 5 + i]) for i, b in enumerate(buyers)}))
    return rounds
