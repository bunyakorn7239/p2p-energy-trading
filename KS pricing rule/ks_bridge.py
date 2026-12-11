"""
ks_bridge.py — read-only connection between the KS pricing layer and the
existing backend (backend/server.py, backend/matching.py, backend/market.py).

Nothing in backend/ is modified, monkey-patched or re-implemented here:
    * matching            -> backend.matching.match_p2p          (called as is)
    * PF verify           -> backend.server.run_case("POST_MATCH") (called as is)
    * main-page pipeline  -> backend.server.analyze()            (called as is)
    * hourly market slot  -> backend.market.MARKET_SLOTS         (read only)
The bridge only takes their output and prices it with ks_pricing.
"""
from __future__ import annotations

import os
import sys
from typing import Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
BACKEND_DIR = os.path.join(REPO_ROOT, "backend")


def setup_paths() -> None:
    """Make `import server`, `import matching`, `import ks_pricing` work from
    anywhere (the folder name has spaces, so it cannot be a package name)."""
    for p in (BACKEND_DIR, HERE):
        if p not in sys.path:
            sys.path.insert(0, p)


setup_paths()
import ks_pricing as KP  # noqa: E402


def backend():
    """Import the existing backend the same way gunicorn does (server first,
    which also registers the market routes). Returns (server, matching)."""
    import server      # noqa: F401  (existing module, read-only use)
    import matching
    return server, matching


# ----------------------------------------------------------------------------
# Main page (/api/analyze) : same matching + same PF, then re-price
# ----------------------------------------------------------------------------
def analyze_with_ks(payload: Optional[dict] = None, tou: Optional[float] = None,
                    rules: Optional[List[str]] = None) -> dict:
    """Run the EXISTING /api/analyze view unchanged, then price its matched pairs
    with every rule. The allocation and the POST_MATCH power flow come straight
    from the backend, so all rules are compared on identical energy."""
    server, _ = backend()
    payload = payload or {}
    with server.app.test_request_context("/api/analyze", method="POST", json=payload):
        base = server.analyze().get_json()
    if not base.get("success"):
        return base
    fit = float(server.FIT_PRICE)
    tou = float(tou if tou is not None else server.RETAIL_PRICE)
    offer = payload.get("offering_price", server.DEFAULT_OFFERING_PRICE)
    bid = payload.get("bidding_price", server.DEFAULT_BIDDING_PRICE)
    pairs = [p for p in KP.pairs_from_match(base["matching"], offer, bid) if p.q > 1e-9]
    pf = base["power_flow"]["post_match"]
    viol = pf.get("violations", {}) or {}
    n_viol = sum(len(v) for v in viol.values())
    res = KP.compare_rules(pairs, rules or KP.ALL_RULES, tou=tou, fit=fit)
    return {
        "success": True, "tou": tou, "fit": fit,
        "pf_verify": {"converged": pf.get("converged"), "n_violations": n_viol,
                      "violations": viol, "pass": bool(pf.get("converged")) and n_viol == 0},
        "pairs": [pr.__dict__ for pr in pairs],
        "rules": {r: {"k": v["k"], "price": v["price"], "bd": v["bd"],
                      "primary": v["primary"], "secondary": v["secondary"],
                      "max_abs_bd": v["max_abs_bd"], "energy_kwh": v["energy_kwh"],
                      "participants": KP.participant_table(pairs, v["price"], tou, fit)}
                  for r, v in res.items()},
        "proposed": KP.PROPOSED,
        "baseline_clearPrice": [l["clearPrice"] for l in base["matching"]["logs"]],
    }


# ----------------------------------------------------------------------------
# Generic round (used by the notebook): matching + PF verify from the backend
# ----------------------------------------------------------------------------
_PM_CACHE: Dict[tuple, dict] = {}


def match_round(offering_price: Dict[str, float], bidding_price: Dict[str, float],
                seller_energy_kwh: Dict[str, float], buyer_energy_kwh: Dict[str, float],
                sellers=None, buyers=None, player_locations=None) -> dict:
    """Call backend matching.match_p2p exactly as server.analyze does."""
    server, matching = backend()
    sellers = sellers or server.SELLERS
    buyers = buyers or server.BUYERS
    loc = player_locations or server.PLAYER_LOCATIONS
    key = (tuple(sellers), tuple(buyers), tuple(sorted(loc.items())))
    if key not in _PM_CACHE:
        _PM_CACHE[key] = matching.generate_path_matrix(matching.build_graph(), sellers, buyers, loc)
    return matching.match_p2p(path_matrix=_PM_CACHE[key], sellers=sellers, buyers=buyers,
                              bidding_price=bidding_price, offering_price=offering_price,
                              seller_energy_kwh=seller_energy_kwh, buyer_energy_kwh=buyer_energy_kwh)


def pf_verify(match_res: dict, seller_energy_kwh: Dict[str, float],
              buyer_energy_kwh: Dict[str, float], sellers=None, buyers=None,
              player_locations=None) -> dict:
    """POST_MATCH power flow with sold + unsold (FiT residual) + buyer demand,
    the same call server.analyze and market._pf_post make."""
    server, _ = backend()
    sellers = sellers or server.SELLERS
    buyers = buyers or server.BUYERS
    loc = player_locations or server.PLAYER_LOCATIONS
    sold, bought = match_res["soldKwh"], match_res["boughtKwh"]
    unsold = {s: max(0.0, float(seller_energy_kwh.get(s, 0.0)) - float(sold.get(s, 0.0))) for s in sellers}
    pf = server.run_case("POST_MATCH", sellers, buyers, loc,
                         seller_energy_kwh=seller_energy_kwh, buyer_energy_kwh=buyer_energy_kwh,
                         seller_sold_kwh=sold, buyer_bought_kwh=bought, seller_unsold_kwh=unsold)
    viol = pf.get("violations", {}) or {}
    vm = [b.get("vm_pu") for b in pf.get("busVoltages", []) if isinstance(b, dict) and b.get("vm_pu") is not None]
    return {"converged": bool(pf.get("converged")),
            "n_violations": sum(len(v) for v in viol.values()),
            "vmax": max(vm) if vm else None, "vmin": min(vm) if vm else None,
            "max_line_loading_pct": (pf.get("metrics") or {}).get("max_line_loading_pct")}


# ----------------------------------------------------------------------------
# Hourly market (/api/market/*) : shadow KS bill of a cleared slot (read only)
# ----------------------------------------------------------------------------
def reprice_market_slot(slot_id: str, rules: Optional[List[str]] = None) -> dict:
    """Price the frozen trades of a cleared hourly-market slot with every rule.
    settle_slot() keeps billing at clearPrice (k = 0.5); this is a side-by-side
    shadow price only. ToU is taken from market.tou_rate(hour), as settle_slot does."""
    server, _ = backend()
    import market
    slot = market.MARKET_SLOTS.get(slot_id)
    if not slot or not slot.get("clearing") or "frozen_trades" not in slot["clearing"]:
        return {"success": False, "error": f"slot {slot_id!r} has not been cleared (Phase 3)"}
    o = slot["orders"]
    tou = float(market.tou_rate(slot["hour"]))
    fit = float(server.FIT_PRICE)
    trades = slot["clearing"].get("frozen_trades", [])
    logs = [{"seller": t["seller"], "buyer": t["buyer"], "qty": t["qty"],
             "offer": o["offering_price"][t["seller"]], "bid": o["bidding_price"][t["buyer"]]}
            for t in trades if float(t["qty"]) > 0]
    pairs = KP.pairs_from_logs(logs)
    res = KP.compare_rules(pairs, rules or KP.ALL_RULES, tou=tou, fit=fit)
    return {"success": True, "slot_id": slot_id, "hour": slot["hour"], "tou": tou, "fit": fit,
            "phase": slot.get("phase"), "pairs": [pr.__dict__ for pr in pairs],
            "rules": {r: {"k": v["k"], "price": v["price"], "bd": v["bd"],
                          "primary": v["primary"], "secondary": v["secondary"]}
                      for r, v in res.items()},
            "note": "shadow price only - settle_slot still bills clearPrice (k = 0.5)"}
