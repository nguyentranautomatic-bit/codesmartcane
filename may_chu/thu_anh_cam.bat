@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
title Thu nhan dien anh nhu camera gay
echo Dang thu nhan dien cac anh trong thu_anh_cam\vao (chinh ve 640x480 giong camera gay)...
python thu_anh_cam.py
echo.
pause
