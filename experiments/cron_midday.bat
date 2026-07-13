@echo off
cd /d "C:\Users\Sujay Bhilegaonkar\Documents\claude-trader-clone"
set PYTHONIOENCODING=utf-8
echo ==== %date% %time% MIDDAY ==== >> experiments\cron.log
"C:\Users\Sujay Bhilegaonkar\AppData\Local\Programs\Python\Python310\python.exe" experiments\freeze_snapshot.py open >> experiments\cron.log 2>&1
"C:\Users\Sujay Bhilegaonkar\AppData\Local\Programs\Python\Python310\python.exe" experiments\fast_clock.py >> experiments\cron.log 2>&1
