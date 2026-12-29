@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
title Server gay thong minh
echo Dang chay server gay thong minh. Dong cua so nay de tat server.
python server_nhan_anh_v2.py
echo.
pause
