"""One simulated League day, end to end — the unit of work a Claude Code session
loops over (03_BACKTEST.md section 6).

Phases (LLM answering happens BETWEEN code phases, done by the orchestrating session
spawning isolated subagents per the hygiene rules in 03_BACKTEST.md section 7.1):

  open-code   stage snapshot, screener, arm1, build all prompts, ledger backup
  open-apply  sim_arm0 apply, arm7, arm2/9/8 apply + arm10 merge, fast_clock
  close-code  stage close snapshot, fast_clock, build close prompts/reviews
  close-apply sim_arm0 apply, close-review applies, arm7, final fast_clock,
              Friday: arm8_settle + scoreboard
  all-no-llm  the whole day with auto-PASS/auto-hold decisions (V5 dry loop)

Usage:
  python experiments/sim_day.py --date 2026-04-15 --run pilot1 --phase open-code
  python experiments/sim_day.py --date 2026-04-15 --run dry --phase all-no-llm
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse
import glob as globmod
import json
import shutil
import subprocess

import bt_common
import common as live_common   # NOTE: paths here are the PARENT's view; children get sim env

SNAPSHOT_MASTER = os.path.join(_HERE, "sim", "snapshots_master")


def _run(run_id: str, script: str, *args: str, check: bool = True) -> int:
    cmd = [sys.executable, os.path.join(_HERE, script), *args]
    print(f"\n>> {script} {' '.join(args)}")
    rc = subprocess.call(cmd, cwd=_ROOT, env=bt_common.sim_env(run_id))
    if rc != 0:
        print(f"!! {script} exited {rc}")
        if check:
            raise SystemExit(rc)
    return rc


def _sim_paths(run_id: str) -> dict:
    root = bt_common.sim_run_dir(run_id)
    return {"root": root,
            "snapshots": os.path.join(root, "snapshots"),
            "arms": os.path.join(root, "arms"),
            "backups": os.path.join(root, "backups")}


def _stage_snapshot(run_id: str, date: str, session: str, master: str) -> str:
    p = _sim_paths(run_id)
    src = os.path.join(master, f"{date}_{session}.json")
    if not os.path.exists(src):
        raise SystemExit(f"missing master snapshot {src} — run rebuild_snapshot.py first")
    os.makedirs(p["snapshots"], exist_ok=True)
    dst = os.path.join(p["snapshots"], f"{date}_{session}.json")
    shutil.copy2(src, dst)
    print(f"staged {os.path.basename(src)}")
    return dst


def _backup_arms(run_id: str, date: str, phase: str) -> None:
    p = _sim_paths(run_id)
    if not os.path.isdir(p["arms"]):
        return
    dst = os.path.join(p["backups"], date, phase)
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    shutil.copytree(p["arms"], dst)
    print(f"arms/ backed up -> {dst}")


def _pending_prompts(run_id: str, date: str, session: str) -> list[str]:
    p = _sim_paths(run_id)
    pending = []
    for prompt in globmod.glob(os.path.join(p["arms"], "*", "prompts",
                                            f"{date}_{session}*_prompt.md")):
        base = prompt[:-len("_prompt.md")]
        # arm10 needs two responses (room A + room B / "gemini" filename convention)
        arm = os.path.basename(os.path.dirname(os.path.dirname(prompt)))
        if arm == "arm10":
            for suffix in ("_response_claude.json", "_response_gemini.json"):
                if not os.path.exists(base + suffix):
                    pending.append(f"{prompt} -> {base + suffix}")
        else:
            if not os.path.exists(base + "_response.json"):
                pending.append(f"{prompt} -> {base}_response.json")
    return pending


def _print_manifest(run_id: str, date: str, session: str) -> None:
    pending = _pending_prompts(run_id, date, session)
    manifest = os.path.join(_sim_paths(run_id)["root"], f"pending_{date}_{session}.json")
    with open(manifest, "w", encoding="utf-8") as f:
        json.dump(pending, f, indent=2)
    print(f"\n{'='*70}\nPROMPTS AWAITING ISOLATED SUBAGENTS ({len(pending)}):")
    for line in pending:
        print("  " + line)
    print(f"(manifest: {manifest})\nSubagent instruction template:\n"
          '  "Read <prompt path>. Answer it. Write ONLY the JSON response to\n'
          '   <response path>." — no web tools, no session context, sim date is today.'
          f"\n{'='*70}")


def _auto_pass_responses(run_id: str, date: str, session: str) -> None:
    """V5 dry loop: satisfy every pending prompt with PASS/empty-review JSON."""
    for line in _pending_prompts(run_id, date, session):
        prompt, resp = [s.strip() for s in line.split("->")]
        if "close" in os.path.basename(prompt) and session == "close":
            body = {"close_ids": [], "reason": "no-llm dry run"}
        else:
            body = {"pick": "PASS", "checklist": {}, "thesis": "no-llm dry run",
                    "close_ids": [], "reason": "no-llm dry run"}
        with open(resp, "w", encoding="utf-8") as f:
            json.dump(body, f, indent=2)
        print(f"auto-PASS -> {os.path.basename(resp)}")


def _is_friday(date: str) -> bool:
    return live_common.parse_date(date).weekday() == 4


# ── Phases ───────────────────────────────────────────────────────────────────

def phase_open_code(run_id, date, master, no_llm=False):
    snap = _stage_snapshot(run_id, date, "open", master)
    _backup_arms(run_id, date, "pre-open")
    _run(run_id, "screener.py", "--snapshot", snap, "--top", "5")
    _run(run_id, "arm1_coinflip.py", "--snapshot", snap, check=False)
    for script in ("arm2_build_prompt.py", "arm8_build_prompt.py",
                   "arm9_build_prompt.py", "arm10_build_prompt.py"):
        _run(run_id, script, "--snapshot", snap, check=False)
    if no_llm:
        _run(run_id, "sim_arm0.py", "--auto-hold", "--snapshot", snap)
        _auto_pass_responses(run_id, date, "open")
    else:
        _run(run_id, "sim_arm0.py", "--build", "--snapshot", snap)
        _print_manifest(run_id, date, "open")
    return snap


def phase_open_apply(run_id, date, master, no_llm=False):
    snap = os.path.join(_sim_paths(run_id)["snapshots"], f"{date}_open.json")
    if not no_llm:
        _run(run_id, "sim_arm0.py", "--apply", "--snapshot", snap)
    _run(run_id, "arm7_mirror.py", "--snapshot", snap, check=False)
    for script in ("arm2_apply.py", "arm9_apply.py", "arm8_apply.py",
                   "arm10_merge.py"):
        _run(run_id, script, check=False)
    _run(run_id, "fast_clock.py", "--snapshot", snap, check=False)
    # TODO(03_BACKTEST.md section 6): midday underlying-only snapshot + extra
    # fast_clock pass, once rebuild_snapshot.py grows a --midday mode.


def phase_close_code(run_id, date, master, no_llm=False):
    snap = _stage_snapshot(run_id, date, "close", master)
    _backup_arms(run_id, date, "pre-close")
    _run(run_id, "fast_clock.py", "--snapshot", snap, check=False)
    for script in ("arm2_build_prompt.py", "arm8_build_prompt.py",
                   "arm9_build_prompt.py", "arm10_build_prompt.py"):
        _run(run_id, script, "--snapshot", snap, check=False)
    if no_llm:
        _run(run_id, "sim_arm0.py", "--auto-hold", "--snapshot", snap)
        _auto_pass_responses(run_id, date, "close")
    else:
        _run(run_id, "sim_arm0.py", "--build", "--snapshot", snap)
        _print_manifest(run_id, date, "close")
    return snap


def phase_close_apply(run_id, date, master, no_llm=False):
    snap = os.path.join(_sim_paths(run_id)["snapshots"], f"{date}_close.json")
    if not no_llm:
        _run(run_id, "sim_arm0.py", "--apply", "--snapshot", snap)
    _run(run_id, "arm7_mirror.py", "--snapshot", snap, check=False)
    for script in ("arm2_apply.py", "arm9_apply.py", "arm8_apply.py",
                   "arm10_merge.py"):
        _run(run_id, script, check=False)
    _run(run_id, "fast_clock.py", "--snapshot", snap, check=False)
    if _is_friday(date):
        _run(run_id, "arm8_settle.py", check=False)
        _run(run_id, "scoreboard.py", check=False)


PHASES = {
    "open-code": phase_open_code, "open-apply": phase_open_apply,
    "close-code": phase_close_code, "close-apply": phase_close_apply,
}


def main() -> int:
    ap = argparse.ArgumentParser(description="One simulated League day")
    ap.add_argument("--date", required=True)
    ap.add_argument("--run", required=True, help="sim run id (LEAGUE_DATA_DIR name)")
    ap.add_argument("--phase", required=True,
                    choices=list(PHASES) + ["all-no-llm"])
    ap.add_argument("--snapshot-master", default=SNAPSHOT_MASTER)
    args = ap.parse_args()

    if args.phase == "all-no-llm":
        phase_open_code(args.run, args.date, args.snapshot_master, no_llm=True)
        phase_open_apply(args.run, args.date, args.snapshot_master, no_llm=True)
        phase_close_code(args.run, args.date, args.snapshot_master, no_llm=True)
        phase_close_apply(args.run, args.date, args.snapshot_master, no_llm=True)
    else:
        PHASES[args.phase](args.run, args.date, args.snapshot_master)
    print(f"\nsim_day {args.date} {args.phase} done (run={args.run})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
