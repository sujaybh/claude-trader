"""Answer a sim day's pending LLM prompts via Codex/GPT-5.5 (WSL), no Claude budget.

This is the automation HANDOFF.md section 2 flagged as "not yet built": it wraps the
pending-prompt manifest that `sim_day.py --phase *-code` prints and dispatches each
`prompt -> response` pair to the Codex CLI running inside WSL, per the invocation
rules in CLAUDE.md (scratch .sh file, login shell for PATH, `-C /mnt/c/...`,
`< /dev/null`, generous timeout). Codex reads the prompt file and writes ONLY the JSON
response file; this script then validates it parses (strip_json_fences) and retries
once before giving up.

Hygiene (03_BACKTEST.md section 7.1): the Codex instruction references ONLY the prompt
file path, frames the sim date as "today", never says "backtest", and forbids web
lookups — the prompt file is fully self-contained.

Usage:
  python experiments/sim_dispatch.py --run run2 --date 2026-04-01 --session open
  python experiments/sim_dispatch.py --run run2 --date 2026-04-01 --session open \
        --only arm0                      # dispatch just one arm's prompts
  python experiments/sim_dispatch.py --run run2 --date 2026-04-01 --session open \
        --skip arm10                     # leave arm10 for a Claude subagent (room A)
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
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

import bt_common
import common

CODEX_TIMEOUT = 420          # seconds per codex call (real calls run 20-90s; be generous)
CODEX_SANDBOX = "workspace-write"


def _win_to_wsl(path: str) -> str:
    """C:\\Users\\x\\y -> /mnt/c/Users/x/y (spaces preserved; caller must quote)."""
    p = os.path.abspath(path)
    drive, rest = os.path.splitdrive(p)
    letter = drive.rstrip(":").lower()
    return f"/mnt/{letter}" + rest.replace("\\", "/")


def _arm_of(prompt_path: str) -> str:
    # .../arms/<arm>/prompts/<file>_prompt.md
    return os.path.basename(os.path.dirname(os.path.dirname(prompt_path)))


def _pending_pairs(run_id: str, date: str, session: str,
                   only: str | None, skip: set[str]) -> list[tuple[str, str, str]]:
    """Returns [(arm, prompt_path, response_path), ...] still needing an answer.
    Mirrors sim_day._pending_prompts but returns structured tuples and applies
    arm filters. arm10 yields two rows (room A = _response_claude, room B =
    _response_gemini)."""
    arms_dir = os.path.join(bt_common.sim_run_dir(run_id), "arms")
    pairs: list[tuple[str, str, str]] = []
    pattern = os.path.join(arms_dir, "*", "prompts", f"{date}_{session}*_prompt.md")
    for prompt in sorted(globmod.glob(pattern)):
        arm = _arm_of(prompt)
        if only and arm != only:
            continue
        if arm in skip:
            continue
        base = prompt[:-len("_prompt.md")]
        if arm == "arm10":
            for suffix in ("_response_claude.json", "_response_gemini.json"):
                resp = base + suffix
                if not os.path.exists(resp):
                    pairs.append((arm, prompt, resp))
        else:
            resp = base + "_response.json"
            if not os.path.exists(resp):
                pairs.append((arm, prompt, resp))
    return pairs


def _codex_instruction(prompt_wsl: str, resp_wsl: str) -> str:
    return (
        "You are the decision engine of a live options-trading system. "
        f"Read the file at '{prompt_wsl}'. It contains all the context you need and "
        "states today's date and the exact JSON schema you must return. Follow its "
        "instructions exactly and decide as if trading right now. Then write ONLY the "
        f"resulting JSON to '{resp_wsl}', overwriting that file completely with no "
        "markdown code fences, no commentary, and no other text. Do not use web search "
        "or any external lookup — use only what the prompt file itself contains."
    )


def _run_codex(prompt_path: str, resp_path: str) -> tuple[bool, str]:
    prompt_wsl = _win_to_wsl(prompt_path)
    resp_wsl = _win_to_wsl(resp_path)
    proj_wsl = _win_to_wsl(_ROOT)
    instruction = _codex_instruction(prompt_wsl, resp_wsl)
    # Write a BOM-free scratch script (CLAUDE.md: never inline the codex call through
    # the PowerShell->wsl->bash quote hops; a scratch .sh under the project avoids it).
    fd, sh_path = tempfile.mkstemp(suffix=".sh", dir=_HERE, text=True)
    try:
        script = (
            "#!/bin/bash\n"
            f'codex exec -s {CODEX_SANDBOX} -C "{proj_wsl}" '
            f"{_shq(instruction)} < /dev/null\n"
        )
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(script)
        sh_wsl = _win_to_wsl(sh_path)
        try:
            proc = subprocess.run(
                ["wsl", "bash", "-l", sh_wsl],
                capture_output=True, text=True, timeout=CODEX_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            return False, f"codex timed out after {CODEX_TIMEOUT}s"
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip()[-400:]
            return False, f"codex rc={proc.returncode}: {tail}"
        return True, ""
    finally:
        try:
            os.remove(sh_path)
        except OSError:
            pass


def _shq(s: str) -> str:
    """Single-quote a string for POSIX sh."""
    return "'" + s.replace("'", "'\\''") + "'"


def _validate(resp_path: str) -> tuple[bool, str]:
    if not os.path.exists(resp_path):
        return False, "response file not written"
    try:
        with open(resp_path, "r", encoding="utf-8") as f:
            raw = f.read()
        obj = json.loads(common.strip_json_fences(raw))
    except Exception as e:
        return False, f"unparseable: {type(e).__name__}: {e}"
    if not isinstance(obj, (dict, list)):
        return False, f"top-level JSON is {type(obj).__name__}, expected object/array"
    return True, ""


def dispatch_one(arm: str, prompt_path: str, resp_path: str, retries: int = 1) -> bool:
    label = os.path.basename(resp_path)
    for attempt in range(retries + 1):
        t0 = time.time()
        ok, err = _run_codex(prompt_path, resp_path)
        dt = time.time() - t0
        if ok:
            good, verr = _validate(resp_path)
            if good:
                print(f"  [{arm}] {label} OK ({dt:.0f}s)")
                return True
            err = verr
            # a bad file must not linger and satisfy a later --apply
            try:
                os.remove(resp_path)
            except OSError:
                pass
        print(f"  [{arm}] {label} FAIL attempt {attempt + 1}/{retries + 1} "
              f"({dt:.0f}s): {err}")
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description="Dispatch a sim day's prompts to Codex/GPT-5.5")
    ap.add_argument("--run", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--session", required=True, choices=["open", "close"])
    ap.add_argument("--only", default=None, help="dispatch only this arm (e.g. arm0)")
    ap.add_argument("--skip", default="", help="comma-separated arms to skip")
    ap.add_argument("--retries", type=int, default=1)
    ap.add_argument("--workers", type=int, default=3,
                    help="concurrent codex calls (each prompt is independent)")
    args = ap.parse_args()

    skip = {s.strip() for s in args.skip.split(",") if s.strip()}
    pairs = _pending_pairs(args.run, args.date, args.session, args.only, skip)
    if not pairs:
        print(f"no pending prompts for {args.date} {args.session} "
              f"(run={args.run}, only={args.only}, skip={sorted(skip)})")
        return 0

    print(f"dispatching {len(pairs)} prompt(s) to Codex for {args.date} {args.session} "
          f"(workers={args.workers}):")
    failed = []
    workers = max(1, min(args.workers, len(pairs)))
    if workers == 1:
        for arm, prompt, resp in pairs:
            if not dispatch_one(arm, prompt, resp, retries=args.retries):
                failed.append(os.path.basename(resp))
    else:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(dispatch_one, arm, prompt, resp, args.retries): resp
                    for arm, prompt, resp in pairs}
            for fut in futs:
                if not fut.result():
                    failed.append(os.path.basename(futs[fut]))

    print(f"\ndispatch done: {len(pairs) - len(failed)}/{len(pairs)} answered")
    if failed:
        print("FAILED (answer these manually or rerun): " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
