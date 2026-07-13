@echo off
cd /d "C:\Users\Sujay Bhilegaonkar\Documents\claude-trader-clone"
set PYTHONIOENCODING=utf-8
echo ==== %date% %time% SCOREBOARD ==== >> experiments\cron.log
"C:\Users\Sujay Bhilegaonkar\AppData\Local\Programs\Python\Python310\python.exe" experiments\scoreboard.py >> experiments\cron.log 2>&1
