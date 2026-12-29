@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
title Gay thong minh - chay tu xa (server + ngrok)
where ngrok >nul 2>nul
if errorlevel 1 (
  echo [!] Chua cai ngrok. Mo Command Prompt va go:  winget install ngrok -s msstore
  echo     roi chay:  ngrok config add-authtoken ^<ma authtoken tren trang ngrok.com^>
  pause
  exit /b
)
echo [*] Mo server gay thong minh trong cua so rieng...
start "Server gay thong minh" cmd /k "set PYTHONIOENCODING=utf-8&& python server_nhan_anh_v2.py"
echo [*] Doi server khoi dong (tai mo hinh)...
timeout /t 20 /nobreak >nul
echo [*] Mo ngrok: http://TEN-MIEN-CUA-BAN.ngrok-free.dev se chuyen ve server tren may nay (cong 5000).
echo     Dung http (khong ma hoa) vi ESP32 bat tay HTTPS voi ngrok bi loi -29312.
echo     Gay phai dung DUNG dia chi nay trong SERVER_URL. Dong cua so nay = tat ket noi tu xa.
ngrok http 5000 --url http://TEN-MIEN-CUA-BAN.ngrok-free.dev
pause