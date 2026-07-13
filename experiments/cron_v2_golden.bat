@echo off
rem V2 golden-diff gate on the first normal-trading-day pairs (2026-07-06).
rem One-time task, fires Mon 2026-07-06 4:30 PM ET after the close session has
rem frozen the real snapshots. See design/03_BACKTEST.md section 13.
cd /d "C:\Users\Sujay Bhilegaonkar\Documents\claude-trader-clone"
set PYTHONIOENCODING=utf-8
set PY="C:\Users\Sujay Bhilegaonkar\AppData\Local\Programs\Python\Python310\python.exe"

echo ==== %date% %time% V2 GOLDEN DIFF 2026-07-06 ==== >> experiments\cron.log

for %%S in (open close) do (
    if exist "experiments\snapshots\2026-07-06_%%S.json" (
        %PY% experiments\rebuild_snapshot.py --date 2026-07-06 --session %%S --out-dir experiments\sim\validation\rebuilt --feed iex >> experiments\cron.log 2>&1
        %PY% experiments\golden_diff.py --real experiments\snapshots\2026-07-06_%%S.json --rebuilt experiments\sim\validation\rebuilt\2026-07-06_%%S.json >> experiments\cron.log 2>&1
    ) else (
        echo SKIP %%S: real snapshot experiments\snapshots\2026-07-06_%%S.json not found >> experiments\cron.log
    )
)
echo ==== V2 golden diff done ==== >> experiments\cron.log
