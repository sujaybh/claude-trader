"""T-series offline unit tests for the backtest suite (design/04_BACKTEST_TESTS.md).

Zero network, zero prompts. Usage: python experiments/test_backtest.py
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import copy
import json
import shutil
import subprocess
import tempfile
from datetime import date, timedelta

import bt_common
import common
import pricing
import spread_model

REAL_SNAPSHOT = os.path.join(_HERE, "snapshots", "2026-07-04_close.json")

PASS = FAIL = 0
def check(name: str, ok: bool, detail: str = ""):
    global PASS, FAIL
    if ok:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


# ── T1: IV solver round-trip ─────────────────────────────────────────────────

def t1():
    for S in (22, 100, 745):
        for k_mult in (0.97, 1.0, 1.03):
            for T in (2 / 365, 10 / 365, 40 / 365):
                for iv in (0.15, 0.35, 0.90):
                    for typ in ("call", "put"):
                        K = round(S * k_mult, 2)
                        px = pricing.bs_price(typ, S, K, T, iv)
                        got = bt_common.solve_iv(typ, S, K, T, px)
                        if px <= max(0.0, (S - K) if typ == "call" else (K - S)) + 1e-6:
                            continue  # at intrinsic — solver rightly returns None
                        check(f"T1 roundtrip {typ} S={S} K={K} T={T:.3f} iv={iv}",
                              got is not None and abs(got - iv) < 1e-3, f"got {got}")
    check("T1 below intrinsic -> None",
          bt_common.solve_iv("call", 100, 90, 0.1, 9.0) is None)
    check("T1 zero price -> None", bt_common.solve_iv("call", 100, 100, 0.1, 0) is None)
    check("T1 T<=0 -> None", bt_common.solve_iv("call", 100, 100, 0, 5.0) is None)


# ── T2: greeks sanity ────────────────────────────────────────────────────────

def t2():
    g_call = bt_common.bs_greeks("call", 100, 100, 30 / 365, 0.3)
    g_put = bt_common.bs_greeks("put", 100, 100, 30 / 365, 0.3)
    check("T2 call delta in (0,1)", 0 < g_call["delta"] < 1, str(g_call))
    check("T2 put delta in (-1,0)", -1 < g_put["delta"] < 0, str(g_put))
    check("T2 delta parity ~1", abs(g_call["delta"] - g_put["delta"] - 1.0) < 2e-2)
    check("T2 ATM |delta| ~0.5", abs(g_call["delta"] - 0.5) < 0.1, str(g_call["delta"]))
    check("T2 gamma>0 vega>0", g_call["gamma"] > 0 and g_call["vega"] > 0)
    check("T2 theta<0", g_call["theta"] < 0 and g_put["theta"] < 0)
    check("T2 degenerate -> None", bt_common.bs_greeks("call", 100, 100, 0.1, 0)["delta"] is None)

    # Loose spot-check vs the live snapshot's greeks (feed differences OK)
    snap = common.load_json(REAL_SNAPSHOT)
    if snap:
        checked = 0
        today = common.parse_date(snap["date"])
        for ticker, tdata in snap["tickers"].items():
            for cname, chain in (tdata.get("chains") or {}).items():
                T = max((common.parse_date(chain["expiration"]) - today).days, 1) / 365
                for c in chain["contracts"]:
                    if checked >= 25:
                        break
                    if not c.get("mid") or not c.get("iv") or c.get("delta") is None:
                        continue
                    ours = bt_common.bs_greeks(c["type"], tdata["price"], c["strike"],
                                               T, c["iv"])["delta"]
                    check(f"T2 live delta {c['occ']}", abs(ours - c["delta"]) < 0.10,
                          f"ours {ours} live {c['delta']}")
                    checked += 1
    else:
        print("  SKIP  T2 live spot-check (no real snapshot)")


# ── T3: strike grid ──────────────────────────────────────────────────────────

def t3():
    grid = bt_common.strike_grid(745.0, 0.011)
    for k in range(737, 754):
        check(f"T3 SPY grid has {k}", float(k) in grid)
    lo, hi = 745 * 0.989, 745 * 1.011
    check("T3 grid within radius", all(lo - 1e-9 <= k <= hi + 1e-9 for k in grid))
    check("T3 no non-positive strikes", all(k > 0 for k in bt_common.strike_grid(1.0, 0.5)))
    check("T3 grid sorted+unique", grid == sorted(set(grid)))


# ── T4: expiry-for-date parity + fixtures ────────────────────────────────────

def t4():
    from data.options import _next_expiry
    for schedule in ("mwf", "weekly"):
        for dmin, dmax in ((1, 3), (4, 14), (15, 45)):
            live = _next_expiry(schedule, dmin, dmax)
            ours = bt_common.expiry_for_date(schedule, dmin, dmax, date.today())
            check(f"T4 parity {schedule} {dmin}-{dmax}", live == ours,
                  f"live {live} ours {ours}")
    d = date(2026, 4, 14)  # a Tuesday
    check("T4 fixture is Tuesday", d.weekday() == 1)
    e = bt_common.expiry_for_date("mwf", 1, 3, d)
    check("T4 mwf 1-3 from Tue -> Wed", e == date(2026, 4, 15), str(e))
    e = bt_common.expiry_for_date("weekly", 4, 14, d)
    check("T4 weekly 4-14 from Tue -> Fri 24th",
          e == date(2026, 4, 24) and e.weekday() == 4, str(e))
    e = bt_common.expiry_for_date("weekly", 15, 45, d)
    check("T4 weekly 15-45 dte bounds", 15 <= (e - d).days <= 45 and e.weekday() == 4,
          str(e))
    # Holiday adjustment: Juneteenth (Fri 2026-06-19) and observed July 4
    # (Fri 2026-07-03) expiries actually listed on the prior Thursday
    e = bt_common.expiry_for_date("weekly", 4, 14, date(2026, 6, 15))
    check("T4 Juneteenth Friday -> Thursday", e == date(2026, 6, 18), str(e))
    e = bt_common.expiry_for_date("weekly", 15, 45, date(2026, 6, 15))
    check("T4 July-3 holiday -> Thursday July 2", e == date(2026, 7, 2), str(e))
    e = bt_common.expiry_for_date("weekly", 4, 14, date(2026, 3, 24))
    check("T4 Good Friday -> Thursday", e == date(2026, 4, 2), str(e))


# ── T5: spread model ─────────────────────────────────────────────────────────

def t5():
    tmp = tempfile.mkdtemp(prefix="sm_")
    try:
        # Synthetic snapshot: ticker XX with known spread% population 0.02..0.20
        contracts = []
        for i, s in enumerate([0.02 + 0.01 * j for j in range(19)]):
            mid = 2.0
            contracts.append({"occ": f"XX2607{i:02d}C00100000", "type": "call",
                              "strike": 100.0 + (i % 3) * 0.5, "mid": mid,
                              "bid": mid * (1 - s / 2), "ask": mid * (1 + s / 2)})
        snap = {"date": "2026-07-01", "session": "open",
                "tickers": {"XX": {"price": 100.0, "chains": {
                    "medium": {"expiration": "2026-07-10", "dte": 9,
                               "contracts": contracts}}}}}
        with open(os.path.join(tmp, "2026-07-01_open.json"), "w") as f:
            json.dump(snap, f)
        # A synthetic-quotes file must be ignored by fit
        fake = copy.deepcopy(snap)
        fake["meta"] = {"synthetic_quotes": True}
        with open(os.path.join(tmp, "2026-07-02_open.json"), "w") as f:
            json.dump(fake, f)

        m = spread_model.fit(tmp, pctile=0.5)
        check("T5 n_obs counts only real files", m["meta"]["n_obs"] == 19,
              str(m["meta"]["n_obs"]))
        got = spread_model.spread_pct(m, "XX", 100.0, 100.0, 9)
        check("T5 median recovered", abs(got - 0.11) < 0.015, str(got))
        m65 = spread_model.fit(tmp, pctile=0.65)
        check("T5 pctile monotone",
              spread_model.spread_pct(m65, "XX", 100.0, 100.0, 9) > got)
        # Fallback chain: unknown bucket -> ticker; unknown ticker -> global
        check("T5 ticker fallback",
              spread_model.spread_pct(m, "XX", 100.0, 200.0, 60) == m["ticker"]["XX"])
        check("T5 global fallback",
              spread_model.spread_pct(m, "YY", 50.0, 50.0, 9) == m["global"])
        bid, ask = spread_model.apply(m, "XX", 100.0, 100.0, 9, 2.0)
        check("T5 apply bid<mid<ask", 0 <= bid < 2.0 < ask)
        check("T5 apply symmetric", abs((ask - 2.0) - (2.0 - bid)) < 1e-9)
        # Cold-start model
        cold = spread_model.load_model(os.path.join(tmp, "nonexistent.json"))
        check("T5 cold start global",
              spread_model.spread_pct(cold, "ZZ", 1, 1, 1) == spread_model.FALLBACK_SPREAD)
        # Fit on the real snapshot, if present
        if os.path.exists(REAL_SNAPSHOT):
            mr = spread_model.fit(os.path.dirname(REAL_SNAPSHOT))
            check("T5 real fit >=15 tickers", len(mr["ticker"]) >= 15,
                  str(len(mr["ticker"])))
            check("T5 real fit global sane", 0 < mr["global"] < 1.0, str(mr["global"]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ── T7: LEAGUE_DATA_DIR isolation ────────────────────────────────────────────

def t7():
    tmp = tempfile.mkdtemp(prefix="iso_")
    try:
        code = ("import common, ledger, os, json; "
                "led=ledger.load('arm1'); "
                "print(json.dumps({'snap': common.SNAPSHOTS_DIR, "
                "'arms': common.ARMS_DIR, 'cal': common.CALENDAR_FILE, "
                "'varms': common.VIRTUAL_ARMS}))")
        env = dict(os.environ, LEAGUE_DATA_DIR=tmp, PYTHONIOENCODING="utf-8")
        out = subprocess.run([sys.executable, "-c", code], cwd=_HERE, env=env,
                             capture_output=True, text=True)
        info = json.loads(out.stdout.strip().splitlines()[-1])
        check("T7 snapshots under tmp", info["snap"].startswith(tmp), info["snap"])
        check("T7 arms under tmp", info["arms"].startswith(tmp), info["arms"])
        check("T7 calendar under tmp", info["cal"].startswith(tmp), info["cal"])
        check("T7 arm0 in sim VIRTUAL_ARMS", info["varms"][0] == "arm0")
        check("T7 sim ledger created in tmp",
              os.path.exists(os.path.join(tmp, "arms", "arm1", "ledger.json")))

        env2 = {k: v for k, v in os.environ.items() if k != "LEAGUE_DATA_DIR"}
        env2["PYTHONIOENCODING"] = "utf-8"
        out2 = subprocess.run([sys.executable, "-c", code.replace(
            "ledger.load('arm1'); ", "")], cwd=_HERE, env=env2,
            capture_output=True, text=True)
        info2 = json.loads(out2.stdout.strip().splitlines()[-1])
        check("T7 live paths without env",
              info2["arms"] == os.path.join(_HERE, "arms"), info2["arms"])
        check("T7 live VIRTUAL_ARMS excludes arm0", info2["varms"][0] == "arm1")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ── T8: golden diff harness flags known perturbations ────────────────────────

def t8():
    import golden_diff
    real = common.load_json(REAL_SNAPSHOT)
    if not real:
        print("  SKIP  T8 (no real snapshot)")
        return
    clean = golden_diff.compare(real, copy.deepcopy(real))
    check("T8 identical -> PASS", clean["pass"],
          str([c for c in clean["checks"] if not c["ok"]][:3]))

    pert = copy.deepcopy(real)
    tick = next(t for t, td in pert["tickers"].items()
                if td.get("price") and td.get("chains"))
    pert["tickers"][tick]["price"] += 0.50
    cname = next(iter(pert["tickers"][tick]["chains"]))
    chain = pert["tickers"][tick]["chains"][cname]
    with_mid = [c for c in chain["contracts"] if c.get("mid")]
    if with_mid:
        with_mid[0]["mid"] *= 2
        del chain["contracts"][-3:]
    rep = golden_diff.compare(real, pert)
    names = {c["name"] for c in rep["checks"] if not c["ok"]}
    check("T8 price flagged", f"{tick}.price" in names, str(sorted(names))[:200])
    check("T8 perturbed -> FAIL overall", not rep["pass"])


# ── T11: event calendar reads both "event" and "label" macro keys ────────────

def t11():
    import events
    # Live freezer writes {"date","event"}; backfill_calendar.py writes
    # {"date","label"}. _relevant_events must surface both, or macro windows
    # silently never fire (the run2 sniper-arm regression).
    cal = {"earnings": {}, "macro": [
        {"date": "2026-06-05", "event": "NFP"},     # live-style
        {"date": "2026-06-10", "label": "CPI"},     # backfill-style
        {"date": "2026-06-17"},                     # malformed -> skipped
    ]}
    got = {d: n for d, n in events._relevant_events("SPY", cal)}
    check("T11 event-key macro surfaced", got.get("2026-06-05") == "NFP", str(got))
    check("T11 label-key macro surfaced", got.get("2026-06-10") == "CPI", str(got))
    check("T11 dateless-name entry skipped", "2026-06-17" not in got, str(got))
    check("T11 label window fires (T-2 of CPI)",
          events.in_window("SPY", "2026-06-08", cal), "label window")
    dte = events.days_to_event("SPY", "2026-06-08", cal)
    check("T11 label nearest-event computed", dte == (2, "CPI"), str(dte))


# ── T12: arm1b trend direction (sign of 5-day move, hash fallback) ───────────

def t12():
    import arm1b_trend
    up = {"daily_bars": [{"close": 100.0}, {"close": 110.0}]}
    down = {"daily_bars": [{"close": 100.0}, {"close": 90.0}]}
    flat = {"daily_bars": [{"close": 100.0}, {"close": 100.0}]}
    none = {"daily_bars": [{"close": 100.0}]}     # <2 bars -> r5 None -> hash fallback
    check("T12 uptrend -> call", arm1b_trend.direction("2026-04-01", "X", up) == "call")
    check("T12 downtrend -> put", arm1b_trend.direction("2026-04-01", "X", down) == "put")
    check("T12 flat -> call (>=0)", arm1b_trend.direction("2026-04-01", "X", flat) == "call")
    # No history: falls back to arm1's deterministic hash and stays reproducible.
    import arm1_coinflip
    d1 = arm1b_trend.direction("2026-04-01", "X", none)
    check("T12 no-history == coinflip hash",
          d1 == arm1_coinflip.coin_flip("2026-04-01", "X"), d1)
    check("T12 direction is deterministic",
          arm1b_trend.direction("2026-04-01", "X", none) == d1)


# ── T10: sim_arm0 batched build/parse/apply ──────────────────────────────────

def _run_sim(tmp, *args):
    env = dict(os.environ, LEAGUE_DATA_DIR=tmp, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, os.path.join(_HERE, "sim_arm0.py"), *args],
                          cwd=_ROOT, env=env, capture_output=True, text=True)


def t10():
    real = common.load_json(REAL_SNAPSHOT)
    if not real:
        print("  SKIP  T10 (no real snapshot)")
        return
    tmp = tempfile.mkdtemp(prefix="arm0_")
    try:
        snap = copy.deepcopy(real)
        snap["session"] = "open"
        snap["date"] = "2026-04-15"
        os.makedirs(os.path.join(tmp, "snapshots"))
        snap_path = os.path.join(tmp, "snapshots", "2026-04-15_open.json")
        with open(snap_path, "w") as f:
            json.dump(snap, f)

        out = _run_sim(tmp, "--build", "--snapshot", snap_path)
        check("T10 build rc=0", out.returncode == 0, out.stderr[-300:])
        pdir = os.path.join(tmp, "arms", "arm0", "prompts")
        prompts = sorted(os.listdir(pdir)) if os.path.isdir(pdir) else []
        check("T10 two open-session groups", len(prompts) == 2, str(prompts))
        if len(prompts) == 2:
            ga = open(os.path.join(pdir, prompts[0]), encoding="utf-8").read()
            check("T10 groupA has SPY", "### SPY" in ga)
            check("T10 groupA lacks TSM", "### TSM" not in ga)

        # Refuse to run without LEAGUE_DATA_DIR
        env_live = {k: v for k, v in os.environ.items() if k != "LEAGUE_DATA_DIR"}
        out_live = subprocess.run(
            [sys.executable, os.path.join(_HERE, "sim_arm0.py"), "--build"],
            cwd=_ROOT, env=env_live, capture_output=True, text=True)
        check("T10 refuses live tree", out_live.returncode == 1, out_live.stdout[:200])

        # Find a tradeable contract for a buy fixture
        import fills
        buy_key = buy_occ = None
        for t in bt_common.ARM0_OPEN_GROUPS[0]:
            chain = (snap["tickers"].get(t, {}).get("chains") or {}).get("medium")
            for c in (chain or {}).get("contracts", []):
                if c.get("mid") and fills.is_tradeable(c)[0] and \
                        common.standard_qty(c["mid"]) >= 1:
                    buy_key, buy_occ = f"{t}:medium", c["occ"]
                    direction = "buy_call" if c["type"] == "call" else "buy_put"
                    break
            if buy_occ:
                break

        respA = {"SPY:medium": {"action": "hold", "occ": None, "qty": 0,
                                "confidence": 0.2, "reasoning": "t"},
                 "BAD KEY": {"action": "buy_call", "occ": "X", "qty": 1,
                             "confidence": 0.9, "reasoning": "t"},
                 "SPY:long": {"action": "buy_call", "occ": "SPY991231C00001000",
                              "qty": 1, "confidence": 0.9,
                              "reasoning": "not in chain -> blocked"}}
        if buy_occ:
            respA[buy_key] = {"action": direction, "occ": buy_occ, "qty": 1,
                              "confidence": 0.95, "reasoning": "fixture buy"}
        for i, prompt in enumerate(prompts):
            body = respA if i == 0 else {"TSM:medium": {
                "action": "buy_put", "occ": "whatever", "qty": 1,
                "confidence": 0.10, "reasoning": "below gate -> blocked"}}
            with open(os.path.join(pdir, prompt.replace("_prompt.md",
                                                        "_response.json")), "w") as f:
                json.dump(body, f)

        out = _run_sim(tmp, "--apply", "--snapshot", snap_path)
        check("T10 apply rc=0", out.returncode == 0,
              (out.stdout + out.stderr)[-400:])
        led = common.load_json(os.path.join(tmp, "arms", "arm0", "ledger.json"))
        if buy_occ:
            check("T10 fixture buy opened",
                  led and len(led["positions"]) == 1 and
                  led["positions"][0]["occ"] == buy_occ,
                  json.dumps((led or {}).get("positions")))
            smap = common.load_json(os.path.join(tmp, "arms", "arm0",
                                                 "strategy_map.json"), {})
            check("T10 strategy recorded",
                  list(smap.values()) == [buy_key.split(":")[1]], str(smap))
        else:
            check("T10 no tradeable fixture but no crash", led is not None)
            print("  NOTE  T10: no tradeable contract in real snapshot for a buy fixture")
        check("T10 blocked stayed blocked",
              led is not None and all(p["occ"] != "SPY991231C00001000"
                                      for p in led["positions"]))
        ddir = os.path.join(tmp, "arms", "arm0", "decisions")
        decs = os.listdir(ddir) if os.path.isdir(ddir) else []
        check("T10 decision files written", len(decs) >= 2, str(decs)[:200])
        # Idempotency: second apply is a no-op
        out2 = _run_sim(tmp, "--apply", "--snapshot", snap_path)
        check("T10 idempotent re-apply", "nothing to do" in out2.stdout,
              out2.stdout[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    for name, fn in [("T1 iv solver", t1), ("T2 greeks", t2), ("T3 strike grid", t3),
                     ("T4 expiry", t4), ("T5 spread model", t5),
                     ("T7 isolation", t7), ("T8 golden diff", t8),
                     ("T11 event keys", t11), ("T12 arm1b trend", t12),
                     ("T10 sim_arm0", t10)]:
        before = FAIL
        print(f"[{name}]")
        fn()
        print(f"  {'ok' if FAIL == before else 'FAILURES ABOVE'}")
    print(f"\n{PASS} passed, {FAIL} failed")
    print("(T6 schema + T9 driver run after the first rebuilt snapshot exists — "
          "see design/04_BACKTEST_TESTS.md)")
    common.log_run("test_backtest.py", sys.argv[1:], FAIL == 0,
                   f"pass={PASS} fail={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
