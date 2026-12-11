"""
ks_pricing.py — pricing layer of the P2P market (KS pricing rule folder)
=======================================================================

This module ONLY prices pairs that the existing matching (backend/matching.py,
match_p2p) has already formed. It never changes who trades with whom or how
much, so the power-flow verification of the existing pipeline stays valid:

    cost-path matching (backend)  ->  PF verify POST_MATCH (backend)
        ->  pricing (THIS MODULE)  ->  fairness indices  ->  settlement

It plays the same role as clearPrice = (offer + bid) / 2 in matching.py
(the "Average (fixed-k)" rule), so every rule here returns, per pair,
k_ij and p_ij = a_i + k_ij (b_j - a_i).

Notation (same as the paper)
    a_i  ask (offering price) of seller i          THB/kWh
    b_j  bid (bidding price) of buyer j            THB/kWh
    q_ij matched energy of pair (i, j)             kWh
    FiT  2.20 THB/kWh (seller's outside option)
    ToU  5.80 THB/kWh (buyer's outside option, peak hours)
    W    = ToU - FiT = 3.60 THB/kWh (gain of one locally traded kWh)

Proposed rule — KS (multi-k)
    seller satisfaction  S^s_ij = (p_ij - FiT) / (b_j - FiT)
    buyer  satisfaction  S^b_ij = (ToU - p_ij) / (ToU - a_i)
    k_ij solves S^s_ij(k) = S^b_ij(k)  (one k per pair)
    -> found by bisection (Burden & Faires, Algorithm 2.1) and cross-checked
       against the closed form of the same equation.

Only the standard library and numpy are used, so the module can be imported
by the Flask backend, by the notebook and by the tests alike.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

FIT_DEFAULT = 2.20
TOU_DEFAULT = 5.80
EPS_BRACKET = 1e-12          # a pair with b - a below this has no bracket to split

# ----------------------------------------------------------------------------
# Rule names (labels used in the paper; single-k / multi-k always stated)
# ----------------------------------------------------------------------------
AVERAGE   = "Average (fixed-k)"
KCDA      = "k-CDA (single-k) group BD=0"
BEST_K    = "Best single-k / ACO bound (single-k)"
KS_SINGLE = "KS (single-k)"
NBS       = "NBS (multi-k)"
KS_MULTI  = "KS (multi-k)"
ALL_RULES = [AVERAGE, KCDA, BEST_K, KS_SINGLE, NBS, KS_MULTI]
PROPOSED  = KS_MULTI


@dataclass
class Pair:
    """One matched pair, as produced by match_p2p (one entry of `logs`)."""
    seller: str
    buyer: str
    q: float          # kWh
    a: float          # ask of the seller
    b: float          # bid of the buyer

    @property
    def bracket(self) -> float:
        return self.b - self.a


@dataclass
class Priced:
    rule: str
    k: List[float]
    p: List[float]
    info: Dict[str, float] = field(default_factory=dict)


# ============================================================================
# 1) Bisection — Burden & Faires, Numerical Analysis 9th ed., Algorithm 2.1
#    (printed p. 49). Midpoint written as lo + (hi - lo)/2 and the sign tested
#    with sgn() products, as advised on p. 54.
# ============================================================================
def _sgn(x: float) -> int:
    return (x > 0) - (x < 0)


def bisection(f: Callable[[float], float], lo: float = 0.0, hi: float = 1.0,
              tol: float = 1e-12, n0: int = 200,
              log: Optional[list] = None) -> Tuple[float, int]:
    """Return (root, iterations). f(lo) and f(hi) must not have the same sign."""
    fa = f(lo)
    if fa == 0:
        return lo, 0
    fb = f(hi)
    if fb == 0:
        return hi, 0
    if _sgn(fa) * _sgn(fb) > 0:
        raise ValueError("bisection: f(lo) and f(hi) have the same sign")
    for i in range(1, n0 + 1):
        p = lo + (hi - lo) / 2.0
        fp = f(p)
        if log is not None:
            log.append({"it": i, "lo": lo, "hi": hi, "k": p, "f": fp})
        if fp == 0 or (hi - lo) / 2.0 < tol:
            return p, i
        if _sgn(fa) * _sgn(fp) > 0:
            lo, fa = p, fp
        else:
            hi = p
    return lo + (hi - lo) / 2.0, n0


# ============================================================================
# 2) Satisfaction ratios (KS) and benefit difference (BD)
# ============================================================================
def sat_seller(p: float, a: float, b: float, fit: float = FIT_DEFAULT) -> float:
    """S^s = (p - FiT)/(b - FiT): share of the seller's ideal gain (U_min=FiT, U_max=b)."""
    return (p - fit) / (b - fit)


def sat_buyer(p: float, a: float, b: float, tou: float = TOU_DEFAULT) -> float:
    """S^b = (ToU - p)/(ToU - a): share of the buyer's ideal gain (U_min=ToU, U_max=a)."""
    return (tou - p) / (tou - a)


def benefit_difference(p: float, tou: float = TOU_DEFAULT, fit: float = FIT_DEFAULT) -> float:
    """BD = (ToU - p) - (p - FiT): buyer gain minus seller gain per kWh."""
    return (tou - p) - (p - fit)


# ============================================================================
# 3) KS (multi-k) — the proposed rule
# ============================================================================
def ks_k_bisection(a: float, b: float, tou: float = TOU_DEFAULT, fit: float = FIT_DEFAULT,
                   tol: float = 1e-12, log: Optional[list] = None) -> Tuple[float, int]:
    """k_ij of one pair from g(k) = S^s(k) - S^b(k) = 0 on [0, 1].

    g is increasing in k, g(0) = (a-FiT)/(b-FiT) - 1 <= 0 and
    g(1) = 1 - (ToU-b)/(ToU-a) >= 0 whenever FiT <= a <= b <= ToU, so the
    root is bracketed and bisection always converges (Theorem 2.1).
    """
    if b - a <= EPS_BRACKET:
        return 0.5, 0                       # no bracket: p = a = b for any k

    def g(k: float) -> float:
        p = a + k * (b - a)
        return sat_seller(p, a, b, fit) - sat_buyer(p, a, b, tou)

    return bisection(g, 0.0, 1.0, tol=tol, log=log)


def ks_price_closed_form(a: float, b: float, tou: float = TOU_DEFAULT,
                         fit: float = FIT_DEFAULT) -> float:
    """Closed form of S^s = S^b (the same equation solved for p):
        p = [ToU (b - FiT) + FiT (ToU - a)] / [(ToU - a) + (b - FiT)]
    Used only to cross-check the bisection result."""
    return (tou * (b - fit) + fit * (tou - a)) / ((tou - a) + (b - fit))


def ks_common_satisfaction(a: float, b: float, tou: float = TOU_DEFAULT,
                           fit: float = FIT_DEFAULT) -> float:
    """s*_ij = W / (W + b - a), the satisfaction both traders reach (Proposition 1)."""
    w = tou - fit
    return w / (w + (b - a))


# ============================================================================
# 4) The six rules compared in the paper
# ============================================================================
def _price(pairs: Sequence[Pair], ks_: Sequence[float]) -> List[float]:
    return [pr.a + k * (pr.b - pr.a) for pr, k in zip(pairs, ks_)]


def rule_average(pairs, tou=TOU_DEFAULT, fit=FIT_DEFAULT) -> Priced:
    """Average (fixed-k): k = 0.5 -> p = (a + b)/2 = clearPrice of matching.py."""
    k = [0.5] * len(pairs)
    return Priced(AVERAGE, k, _price(pairs, k))


def rule_kcda_group_bd0(pairs, tou=TOU_DEFAULT, fit=FIT_DEFAULT) -> Priced:
    """k-CDA (single-k) group BD = 0: one k per round with sum_ij q_ij BD_ij = 0.
    sum q (ToU + FiT - 2a - 2k(b-a)) = 0  ->  k = sum q (M - a) / sum q (b - a),
    M = (ToU + FiT)/2, then k is kept inside [0, 1] (k-DA definition)."""
    m = (tou + fit) / 2.0
    num = sum(pr.q * (m - pr.a) for pr in pairs)
    den = sum(pr.q * pr.bracket for pr in pairs)
    k1 = 0.5 if den <= EPS_BRACKET else min(1.0, max(0.0, num / den))
    k = [k1] * len(pairs)
    return Priced(KCDA, k, _price(pairs, k), {"k_round": k1})


def rule_best_single_k(pairs, tou=TOU_DEFAULT, fit=FIT_DEFAULT) -> Priced:
    """Best single k (= what an ACO search converges to): the k in [0, 1] that
    minimises sum q |BD|. Since |BD_ij| = 2 (b-a) |k~_ij - k| with
    k~_ij = (M - a)/(b - a), the optimum is the weighted median of k~_ij with
    weights w_ij = q_ij (b_j - a_i)."""
    m = (tou + fit) / 2.0
    items = sorted(((m - pr.a) / pr.bracket, pr.q * pr.bracket)
                   for pr in pairs if pr.bracket > EPS_BRACKET and pr.q > 0)
    if not items:
        k1 = 0.5
    else:
        half, acc, k1 = sum(w for _, w in items) / 2.0, 0.0, items[-1][0]
        for kt, w in items:
            acc += w
            if acc >= half - 1e-15:
                k1 = kt
                break
        k1 = min(1.0, max(0.0, k1))
    k = [k1] * len(pairs)
    return Priced(BEST_K, k, _price(pairs, k), {"k_round": k1})


def rule_ks_single(pairs, tou=TOU_DEFAULT, fit=FIT_DEFAULT, tol=1e-12) -> Priced:
    """KS (single-k): one k per round with sum_ij q_ij (S^s_ij - S^b_ij) = 0,
    found by bisection on [0, 1]."""
    live = [pr for pr in pairs if pr.bracket > EPS_BRACKET and pr.q > 0]

    def G(k: float) -> float:
        return sum(pr.q * (sat_seller(pr.a + k * pr.bracket, pr.a, pr.b, fit)
                           - sat_buyer(pr.a + k * pr.bracket, pr.a, pr.b, tou)) for pr in live)

    if not live:
        k1 = 0.5
    elif G(0.0) >= 0:
        k1 = 0.0
    elif G(1.0) <= 0:
        k1 = 1.0
    else:
        k1, _ = bisection(G, 0.0, 1.0, tol=tol)
    k = [k1] * len(pairs)
    return Priced(KS_SINGLE, k, _price(pairs, k), {"k_round": k1})


def rule_nbs_multi(pairs, tou=TOU_DEFAULT, fit=FIT_DEFAULT) -> Priced:
    """NBS (multi-k) (Nash, per-pair BD = 0, the BC-MMR form): p_ij is the
    point of [a_i, b_j] closest to M = (ToU + FiT)/2 = 4.00 THB/kWh."""
    m = (tou + fit) / 2.0
    p = [min(max(m, pr.a), pr.b) for pr in pairs]
    k = [((pp - pr.a) / pr.bracket) if pr.bracket > EPS_BRACKET else 0.5
         for pp, pr in zip(p, pairs)]
    return Priced(NBS, k, p)


def rule_ks_multi(pairs, tou=TOU_DEFAULT, fit=FIT_DEFAULT, tol=1e-12,
                  check_closed_form: bool = True) -> Priced:
    """KS (multi-k), the proposed rule: k_ij from S^s_ij = S^b_ij per pair."""
    ks_, its, gap = [], 0, 0.0
    for pr in pairs:
        k, n = ks_k_bisection(pr.a, pr.b, tou, fit, tol=tol)
        ks_.append(k)
        its = max(its, n)
        if check_closed_form and pr.bracket > EPS_BRACKET:
            gap = max(gap, abs(pr.a + k * pr.bracket - ks_price_closed_form(pr.a, pr.b, tou, fit)))
    return Priced(KS_MULTI, ks_, _price(pairs, ks_),
                  {"max_iterations": its, "max_gap_vs_closed_form": gap})


RULE_FUNCS: Dict[str, Callable[..., Priced]] = {
    AVERAGE: rule_average,
    KCDA: rule_kcda_group_bd0,
    BEST_K: rule_best_single_k,
    KS_SINGLE: rule_ks_single,
    NBS: rule_nbs_multi,
    KS_MULTI: rule_ks_multi,
}


def price_round(pairs: Sequence[Pair], rule: str = PROPOSED,
                tou: float = TOU_DEFAULT, fit: float = FIT_DEFAULT) -> Priced:
    return RULE_FUNCS[rule](list(pairs), tou=tou, fit=fit)


# ============================================================================
# 5) Fairness indices of the paper
# ============================================================================
def indices(pairs: Sequence[Pair], prices: Sequence[float],
            tou: float = TOU_DEFAULT, fit: float = FIT_DEFAULT) -> Dict[str, float]:
    """Primary  = sum q |BD| / sum q   (distance from the fair point BD = 0)
       Secondary = sum q BD / sum q    (signed: + buyers ahead, - sellers ahead)"""
    Q = sum(pr.q for pr in pairs)
    if Q <= 0:
        return {"energy_kwh": 0.0, "primary": float("nan"), "secondary": float("nan"),
                "max_abs_bd": float("nan"), "sum_q_abs_bd": 0.0, "sum_q_bd": 0.0}
    bd = [benefit_difference(p, tou, fit) for p in prices]
    sa = sum(pr.q * abs(x) for pr, x in zip(pairs, bd))
    ss = sum(pr.q * x for pr, x in zip(pairs, bd))
    return {"energy_kwh": Q, "primary": sa / Q, "secondary": ss / Q,
            "max_abs_bd": max(abs(x) for x in bd), "sum_q_abs_bd": sa, "sum_q_bd": ss}


# ============================================================================
# 6) Admissibility screen A1-A4 (Stage 1 of the paper's two-stage evaluation)
#    All four are checked on the SAME allocation (matching fixed).
#    A1 individual rationality      a_i <= p_ij <= b_j
#    A2 interior weighting          0 < k_ij < 1          (pairs with b > a)
#    A3 response to submitted prices  p_ij rises when a_i rises and when b_j rises
#    A4 pair independence           p_ij does not move when a trader outside
#                                   the pair changes its submitted price
# ============================================================================
def _with_price(pairs: Sequence[Pair], who: str, side: str, delta: float) -> List[Pair]:
    out = []
    for pr in pairs:
        a, b = pr.a, pr.b
        if side == "ask" and pr.seller == who:
            a = a + delta
        if side == "bid" and pr.buyer == who:
            b = b + delta
        out.append(Pair(pr.seller, pr.buyer, pr.q, a, b))
    return out


def admissibility(pairs: Sequence[Pair], rule: str, tou: float = TOU_DEFAULT,
                  fit: float = FIT_DEFAULT, delta: float = 1e-4,
                  tol_ir: float = 1e-9, tol_move: float = 1e-12) -> Dict[str, bool]:
    """Return {"A1": ok, "A2": ok, "A3": ok, "A4": ok} for ONE round.
    A finite perturbation delta (THB/kWh) is used for A3 and A4; the matching
    is held fixed, so only the pricing rule is tested."""
    pairs = [pr for pr in pairs if pr.q > 0]
    base = price_round(pairs, rule, tou, fit)
    res = {"A1": True, "A2": True, "A3": True, "A4": True}
    for pr, k, p in zip(pairs, base.k, base.p):
        if p < pr.a - tol_ir or p > pr.b + tol_ir:
            res["A1"] = False
        if pr.bracket > EPS_BRACKET and not (1e-12 < k < 1 - 1e-12):
            res["A2"] = False
    # A3: LOWER own ask by delta -> own price must fall; RAISE own bid by delta
    #     -> own price must rise (keeps a <= b, so no pair has to be skipped,
    #     and a pair with a = b = 4.00 is tested too).
    # A4: move every trader's submitted price by +delta and by -delta; the price
    #     of every pair that does not contain that trader must not move.
    sellers = sorted({pr.seller for pr in pairs})
    buyers = sorted({pr.buyer for pr in pairs})
    min_slope = 1e-3
    for who, side in [(s, "ask") for s in sellers] + [(b, "bid") for b in buyers]:
        for d in (delta, -delta):
            moved = price_round(_with_price(pairs, who, side, d), rule, tou, fit).p
            for pr, p0, p1 in zip(pairs, base.p, moved):
                own = (side == "ask" and pr.seller == who) or (side == "bid" and pr.buyer == who)
                if own:
                    a3_step = (side == "ask" and d < 0) or (side == "bid" and d > 0)
                    if a3_step and not ((p1 - p0) / d > min_slope):
                        res["A3"] = False
                elif abs(p1 - p0) > tol_move:
                    res["A4"] = False
    return res


# ============================================================================
# 7) Helpers that connect to the backend output format
# ============================================================================
def pairs_from_logs(logs: Iterable[dict]) -> List[Pair]:
    """Convert matching.match_p2p()['logs'] (or the frozen trades of the hourly
    market) into Pair objects. Accepts keys offer/bid/qty as in matching.py."""
    out = []
    for l in logs:
        out.append(Pair(str(l["seller"]), str(l["buyer"]), float(l["qty"]),
                        float(l["offer"]), float(l["bid"])))
    return out


def pairs_from_match(match_res: dict, offering_price: Dict[str, float],
                     bidding_price: Dict[str, float]) -> List[Pair]:
    """Pairs from match_p2p() using the UNROUNDED energy in match_res['trades'].
    matching.py rounds `logs[i]['qty']` to 4 decimals, so a pair with
    q < 0.00005 kWh shows 0.0 there; `trades` keeps the exact value (the paper
    counts 34,724 pairs in the Main design with trades, 34,723 with logs).
    Pair order follows `logs` (the matching order)."""
    trades = match_res.get("trades", {})
    out, seen = [], set()
    for l in match_res.get("logs", []):
        key = f'{l["seller"]}|{l["buyer"]}'
        if key in seen:
            continue
        seen.add(key)
        q = float(trades.get(key, l["qty"]))
        out.append(Pair(l["seller"], l["buyer"], q,
                        float(offering_price[l["seller"]]), float(bidding_price[l["buyer"]])))
    return out


def participant_table(pairs: Sequence[Pair], prices: Sequence[float],
                      tou: float = TOU_DEFAULT, fit: float = FIT_DEFAULT) -> Dict[str, dict]:
    """Per participant: energy (kWh), average price, money, and gain over the grid
    (seller: (p - FiT) q, buyer: (ToU - p) q). Price AND quantity together."""
    t: Dict[str, dict] = {}
    for pr, p in zip(pairs, prices):
        s = t.setdefault(pr.seller, {"role": "seller", "energy_kwh": 0.0, "money_thb": 0.0, "gain_thb": 0.0})
        b = t.setdefault(pr.buyer, {"role": "buyer", "energy_kwh": 0.0, "money_thb": 0.0, "gain_thb": 0.0})
        s["energy_kwh"] += pr.q; s["money_thb"] += pr.q * p; s["gain_thb"] += pr.q * (p - fit)
        b["energy_kwh"] += pr.q; b["money_thb"] += pr.q * p; b["gain_thb"] += pr.q * (tou - p)
    for v in t.values():
        v["avg_price"] = v["money_thb"] / v["energy_kwh"] if v["energy_kwh"] > 0 else float("nan")
    return t


def compare_rules(pairs: Sequence[Pair], rules: Sequence[str] = ALL_RULES,
                  tou: float = TOU_DEFAULT, fit: float = FIT_DEFAULT) -> Dict[str, dict]:
    """Price one round with every rule; return prices, k and indices per rule."""
    out = {}
    for r in rules:
        pr = price_round(pairs, r, tou, fit)
        out[r] = {"k": pr.k, "price": pr.p, "info": pr.info,
                  "bd": [benefit_difference(p, tou, fit) for p in pr.p],
                  **indices(pairs, pr.p, tou, fit)}
    return out
