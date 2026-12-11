"""
Tests for the KS pricing rule folder.   Run from the repo root:

    python -m pytest "KS pricing rule/tests" -q

Groups
  1. KS (multi-k) maths: bisection = closed form, S^s = S^b, Proposition 1
  2. The other five rules behave as defined in the paper
  3. A1-A4 screen gives the expected pass/fail pattern
  4. Integration: same matching / PF / clearPrice as the existing backend,
     hourly-market shadow bill, and NO change to the existing app
"""
import os
import random
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import ks_bridge  # noqa: E402  (also puts backend/ on sys.path)
import ks_pricing as KP  # noqa: E402

F, T = KP.FIT_DEFAULT, KP.TOU_DEFAULT


def random_pairs(n, seed=0, lo=F, hi=T):
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        a = rnd.uniform(lo, hi)
        b = rnd.uniform(a, hi)
        out.append(KP.Pair(f"S{i % 5}", f"B{(i * 3) % 5}", rnd.uniform(0.2, 5.0), a, b))
    return out


# ---------------------------------------------------------------- 1. KS maths
def test_bisection_matches_closed_form():
    worst = 0.0
    for pr in random_pairs(20000, seed=1):
        k, n = KP.ks_k_bisection(pr.a, pr.b)
        worst = max(worst, abs(pr.a + k * pr.bracket - KP.ks_price_closed_form(pr.a, pr.b)))
        assert n <= 45
    assert worst < 1e-9


def test_equal_satisfaction_and_proposition1():
    for pr in random_pairs(5000, seed=2):
        p = KP.ks_price_closed_form(pr.a, pr.b)
        ss, sb = KP.sat_seller(p, pr.a, pr.b), KP.sat_buyer(p, pr.a, pr.b)
        s_star = KP.ks_common_satisfaction(pr.a, pr.b)
        assert abs(ss - sb) < 1e-12 and abs(ss - s_star) < 1e-12
        assert 0.5 - 1e-12 <= s_star <= 1.0 + 1e-12
        bd_avg = KP.benefit_difference((pr.a + pr.b) / 2)
        assert abs(KP.benefit_difference(p) - s_star * bd_avg) < 1e-12     # Proposition 1
        assert abs(KP.benefit_difference(p)) <= abs(bd_avg) + 1e-12


def test_worked_example_I_to_J():
    # Pair I -> J of the server defaults: a = 3.1638, b = 5.80
    p = KP.ks_price_closed_form(3.1638, 5.80)
    k, _ = KP.ks_k_bisection(3.1638, 5.80)
    assert round(p, 4) == 4.2782 and round(k, 4) == 0.4227
    assert round(KP.benefit_difference(p), 3) == -0.556


def test_bisection_10_iterations_for_tol_1e3():
    # Burden & Faires Example 2 (p. 52): 2^-N (1 - 0) < 1e-3 -> N = 10
    # (a = 3.0, b = 5.0 is NOT used: its root is exactly k = 0.5, so Step 4
    #  stops at the first midpoint with f(p) = 0.)
    k, n = KP.ks_k_bisection(3.1638, 5.80, tol=1e-3)
    assert n == 10 and abs(k - 0.4227) < 1e-3


# ---------------------------------------------------------------- 2. other rules
def test_average_is_clearPrice():
    prs = random_pairs(50, seed=3)
    assert all(abs(p - (x.a + x.b) / 2) < 1e-15 for p, x in zip(KP.rule_average(prs).p, prs))


def test_nbs_sits_at_4_when_bracket_contains_it():
    pr = KP.rule_nbs_multi([KP.Pair("C", "A", 1.0, 3.0, 5.0), KP.Pair("D", "B", 1.0, 4.3, 5.0)])
    assert pr.p == [4.0, 4.3]


def test_kcda_group_bd_zero():
    prs = [KP.Pair("C", "A", 2.0, 3.0, 5.0), KP.Pair("D", "B", 1.0, 3.5, 4.9)]
    p = KP.rule_kcda_group_bd0(prs).p
    assert abs(KP.indices(prs, p)["secondary"]) < 1e-12


def test_best_single_k_is_optimal():
    prs = random_pairs(7, seed=4)
    best = KP.indices(prs, KP.rule_best_single_k(prs).p)["primary"]
    for i in range(1001):
        k = i / 1000
        assert best <= KP.indices(prs, [x.a + k * x.bracket for x in prs])["primary"] + 1e-12


# ---------------------------------------------------------------- 3. A1-A4
def test_screen_pattern():
    prs = [KP.Pair("C", "A", 2.0, 3.1, 5.5), KP.Pair("D", "B", 1.5, 3.6, 4.6),
           KP.Pair("E", "A", 1.0, 2.9, 5.5)]
    expect = {KP.AVERAGE: (True, True, True, True), KP.KS_MULTI: (True, True, True, True),
              KP.NBS: (True, True, False, True), KP.KS_SINGLE: (True, True, True, False)}
    for rule, ok in expect.items():
        res = KP.admissibility(prs, rule)
        assert tuple(res[c] for c in ("A1", "A2", "A3", "A4")) == ok, rule


def test_pair_independence_under_safety2_cut():
    # Safety 2 cancels every trade of seller D: KS (multi-k) prices of the other
    # pairs must not move, while a single-k price does.
    prs = random_pairs(8, seed=5)
    kept = [x for x in prs if x.seller != "S1"]
    full_m, cut_m = KP.rule_ks_multi(prs).p, KP.rule_ks_multi(kept).p
    assert [p for x, p in zip(prs, full_m) if x.seller != "S1"] == cut_m
    full_s, cut_s = KP.rule_ks_single(prs).p, KP.rule_ks_single(kept).p
    assert any(abs(a - b) > 1e-9 for a, b in zip([p for x, p in zip(prs, full_s) if x.seller != "S1"], cut_s))


# ---------------------------------------------------------------- 4. integration
@pytest.fixture(scope="module")
def app():
    import runpy
    return runpy.run_path(os.path.join(HERE, "run_with_ks.py"), run_name="ks_test")["app"]


def test_existing_routes_kept_and_ks_added(app):
    rules = {r.rule for r in app.url_map.iter_rules()}
    for r in ("/api/analyze", "/api/energy_range", "/api/powerflow_case", "/api/market/preview",
              "/api/market/clear", "/api/market/deliver", "/api/market/settle", "/health"):
        assert r in rules
    assert {"/api/ks/compare", "/api/ks/market/slot/<slot_id>", "/ks"} <= rules


def test_same_matching_and_pf_as_backend(app):
    c = app.test_client()
    base = c.post("/api/analyze", json={}).get_json()
    ks = c.post("/api/ks/compare", json={}).get_json()
    assert ks["success"] and ks["pf_verify"]["pass"]
    assert [round(x, 9) for x in ks["rules"][KP.AVERAGE]["price"]] == \
           [round(l["clearPrice"], 9) for l in base["matching"]["logs"]]
    # energy = unrounded match_res["trades"] (logs round qty to 4 decimals)
    assert [p["q"] for p in ks["pairs"]] == [base["matching"]["trades"][f'{l["seller"]}|{l["buyer"]}']
                                             for l in base["matching"]["logs"]]


def test_market_slot_shadow_bill(app):
    c = app.test_client()
    o = {"slot_id": "ks_test", "hour": 13,
         "offering_price": {"C": 3.0, "D": 3.2, "E": 3.4, "F": 3.6, "I": 3.1},
         "bidding_price": {"A": 5.0, "B": 4.6, "G": 4.4, "H": 5.2, "J": 4.8},
         "seller_energy_kwh": {s: 4.0 for s in "CDEFI"}, "buyer_energy_kwh": {b: 3.0 for b in "ABGHJ"}}
    c.post("/api/market/clear", json=o)
    s = c.get("/api/ks/market/slot/ks_test").get_json()
    assert s["success"] and s["tou"] == 5.80
    assert s["rules"][KP.KS_MULTI]["primary"] <= s["rules"][KP.AVERAGE]["primary"] + 1e-12


def test_no_file_outside_this_folder_changed():
    root = os.path.dirname(HERE)
    try:
        out = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=True).stdout
    except Exception:
        pytest.skip("not a git checkout")
    changed = [l[3:].strip().strip('"') for l in out.splitlines() if l.strip()]
    outside = [p for p in changed if not p.startswith("KS pricing rule")
               and "__pycache__" not in p and not p.endswith(".pyc")]
    assert outside == [], f"files outside 'KS pricing rule/' changed: {outside}"
