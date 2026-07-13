# League Runbooks — what actually runs, when, on what

These are the operational scripts/prompts for the scheduled sessions once everything is
built. Three runbooks: OPEN, CLOSE, WEEKEND — plus the midday cron which is pure code.

> **NO-GEMINI MODE (active since 2026-07-04).** No Gemini access yet, so the Gemini
> session below does NOT run. Instead, the Claude session handles arms 2, 9, and
> arm 10's second room via ISOLATED SUBAGENTS (see the amended OPEN sequence). Decision
> files are tagged `model: "claude"` (arm 2/9) and `claude+claude` (arm 10) so the data
> stays honest. Caveats while this mode is active:
> - Arm 2 vs Arm 0 still isolates *harness vs judgment*, but no longer tests
>   model-agnosticism (same model both sides).
> - Arm 10's agreement rate measures same-model consistency across isolated contexts,
>   not cross-model agreement. Interpret its scoreboard row accordingly.
> - When Gemini access arrives: restore the Gemini session below, flip the MODEL
>   constants in arm2_apply.py / arm9_apply.py / arm10_merge.py back, and note the
>   switch date in POSTMORTEMS.md.

## Cron / scheduled tasks (pure code — no model, no tokens)

| Time (ET) | Command |
|---|---|
| 12:30 PM Mon–Fri | `python experiments/freeze_snapshot.py open && python experiments/fast_clock.py` (fresh marks, then stops/TPs) |
| 4:10 PM Mon–Fri | `python experiments/scoreboard.py` (daily standings refresh) |

(Windows Task Scheduler: use `cmd /c` with the repo root as working directory and
`PYTHONIOENCODING=utf-8` set. The 12:30 snapshot is reused as the marking source; it does
not generate any prompts.)

## OPEN session (~9:35 AM ET) — one Claude Code session + one Gemini session

### Claude session prompt (NO-GEMINI MODE — single session covers everything):
```
Read experiments/design/02_RUNBOOKS.md and execute the OPEN sequence:
1. python experiments/freeze_snapshot.py open
2. python experiments/screener.py --snapshot <the new file> --top 5
3. Run Arm 0's session per CLAUDE_TRADER.md (existing runbook, 8-ticker universe).
4. python experiments/arm1_coinflip.py --snapshot <file>
4b. python experiments/arm1b_trend.py --snapshot <file>    (forward-test candidate — see Stage-0 note below)
5. python experiments/arm7_mirror.py --snapshot <file>      (after Arm 0 finishes)
6. python experiments/arm2_build_prompt.py --snapshot <file>
7. python experiments/arm8_build_prompt.py --snapshot <file> (usually prints "no windows")
8. python experiments/arm9_build_prompt.py --snapshot <file>
9. python experiments/arm10_build_prompt.py --snapshot <file>
10. Answer the generated prompts via ISOLATED SUBAGENTS — one subagent per prompt
    file, in parallel. Each subagent gets ONLY this instruction (no session context,
    no other arms' data, no market commentary from this conversation):
      "Read <prompt file path>. Answer it. Write ONLY the JSON response to
       <response file path>."
    - arm2:  prompts/<date>_open_prompt.md  -> <date>_open_response.json
    - arm9:  prompts/<date>_open_prompt.md  -> <date>_open_response.json
    - arm8 (only if step 7 generated a prompt): -> <date>_open_response.json
    - arm10 ROOM A: -> <date>_open_response_claude.json
    - arm10 ROOM B: -> <date>_open_response_gemini.json
      (Room B is a SECOND independent subagent. Same filename convention as the
       Gemini design so nothing else changes. Neither room may see the other's
       response, this session's reasoning, or the other arms' answers.)
11. python experiments/arm2_apply.py
    python experiments/arm9_apply.py
    python experiments/arm8_apply.py   (only if arm8 had a prompt)
    python experiments/arm10_merge.py
12. python experiments/fast_clock.py
Report: what each arm did, any errors verbatim.
```

### Gemini session prompt (INACTIVE — restore when Gemini access exists):
```
You are the decision model for three experiment arms. Working directory:
C:\Users\Sujay Bhilegaonkar\Documents\claude-trader-clone
1. Find the newest *_prompt.md in experiments/arms/arm2/prompts/ without a matching
   _response.json. Read it, answer it, write ONLY the JSON to the _response.json path.
2. Same for experiments/arms/arm9/prompts/.
3. Same for experiments/arms/arm10/prompts/, but write to ..._response_gemini.json.
   Do not read any _response_claude.json file.
4. Run: python experiments/arm2_apply.py
        python experiments/arm9_apply.py
        python experiments/arm10_merge.py
   (each auto-finds the newest snapshot and response)
Report what executed and any errors verbatim.
```

Note: `arm2_apply.py` / `arm9_apply.py` / `arm10_merge.py` must accept being run with no
`--snapshot` flag by defaulting to the newest snapshot file. Build them that way.

> **STAGE-0 FORWARD TEST (arm1b, active since 2026-07-09).** arm1b (trend harness) is
> a candidate being forward-tested on live paper before any real-money decision. It is
> pure code (opens at OPEN via step 4b; `fast_clock.py` handles its exits like any
> virtual arm) and is opted in via the user-level env var `LEAGUE_EXTRA_ARMS=arm1b`
> (set with `setx`, so scheduled sessions + both Task Scheduler crons inherit it). It is
> deliberately NOT in the base `VIRTUAL_ARMS` list, so historical sim scoreboards stay
> clean. Go/no-go criteria and rationale: `experiments/design/STAGE0_FORWARD_TEST.md`.
> To retire the test: `setx LEAGUE_EXTRA_ARMS ""` and drop step 4b.

## CLOSE session (~3:50 PM ET)

Same as OPEN with `close` instead of `open`, two differences:
- Arm 0 runs its close-session runbook (leans toward exits, conf ≥ 0.72 for new).
- Virtual arms (1, 2, 8, 9, 10) do NOT open new positions at close — their build_prompt
  scripts must detect `session == "close"` and only emit position-review prompts if the
  arm has open positions, else skip. (`fast_clock.py` handles the mechanical exits;
  close-session LLM review is only for thesis-broken early exits: response schema
  `{"close_ids": ["<position id>", ...], "reason": "..."}`, applied by each arm's apply
  script at sell fill prices.)
- Arm 7 still mirrors any Arm 0 close-session entries.

## WEEKEND session (Saturday, Claude)

```
1. python experiments/arm8_settle.py          (settle beliefs, Brier, calibration)
2. Update experiments/calendar.json: for each of the 17 tickers, verify/refresh the next
   earnings date from news headlines in this week's snapshots; add known macro dates
   (CPI/FOMC/NFP) for the next 4 weeks. Only write dates you are confident in; leave
   unknown ones absent.
3. python experiments/scoreboard.py
4. Read experiments/SCOREBOARD.md and write a 10-line weekly review at the bottom of
   experiments/design/POSTMORTEMS.md: leaders, laggards, anything anomalous (a book
   whose equity didn't change all week = a wiring bug, investigate).
5. Week 4 only: apply the culling rule from 00_OVERVIEW.md.
```

## Failure conventions (all scripts)

- Exit code 0 with a clear printed message for "nothing to do" cases (no windows, no
  responses yet, at cap). Non-zero ONLY for real errors.
- Never let one arm's exception stop the sequence: the session prompts above run arms
  as independent commands, and each script must fail alone.
- Every script appends one line to `experiments/run_log.jsonl`:
  `{"ts": ..., "script": ..., "args": ..., "ok": true/false, "note": "..."}` —
  the weekend review scans this for silent breakage.
