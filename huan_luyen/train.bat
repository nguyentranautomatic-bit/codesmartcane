@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
title Train mo hinh gay thong minh
echo ============================================================
echo   TRAIN MO HINH RIENG CHO GAY THONG MINH
echo   - Hay TAT cua so server truoc khi chay.
echo   - Co the mat khoang mot dem. Cam sac cho laptop.
echo   - Muon dung giua chung: bam Ctrl+C. Chay lai se train tiep.
echo ============================================================
python train_smartcane.py %*
echo.
pause
