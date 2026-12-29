@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo Dang kiem tra may, doi khoang 10 giay...
python kiem_tra_may.py > thong_tin_may.txt 2>&1
echo.
type thong_tin_may.txt
echo.
echo Xong. Ket qua da luu vao thong_tin_may.txt, ban co the dong cua so nay.
pause
