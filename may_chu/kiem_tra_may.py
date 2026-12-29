# Kiem tra cau hinh may de chuan bi train YOLO. Chi doc thong tin, khong cai dat hay thay doi gi.
# Ket qua duoc file kiem_tra_may.bat ghi vao thong_tin_may.txt.
import datetime
import os
import platform
import shutil
import subprocess
import sys


def run(cmd):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, shell=True)
        return (out.stdout or out.stderr).strip() or "(khong co ket qua)"
    except Exception as e:
        return "(loi: %s)" % e


print("Thoi gian   :", datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
print("Python      :", sys.version.split()[0], "|", sys.executable)
print("He dieu hanh:", platform.platform())
print("CPU         :", platform.processor(), "| so luong:", os.cpu_count())

try:
    import torch
    print("torch       :", torch.__version__, "| CUDA (GPU NVIDIA dung duoc):", torch.cuda.is_available())
    if torch.cuda.is_available():
        p = torch.cuda.get_device_properties(0)
        print("GPU         : %s, %.1f GB" % (p.name, p.total_memory / 1024 ** 3))
except Exception as e:
    print("torch       : loi", e)

try:
    import ultralytics
    print("ultralytics :", ultralytics.__version__)
except Exception as e:
    print("ultralytics : loi", e)

for d in ("F:\\", "C:\\"):
    try:
        u = shutil.disk_usage(d)
        print("O %s con trong: %.1f GB / %.1f GB" % (d, u.free / 1024 ** 3, u.total / 1024 ** 3))
    except Exception as e:
        print("O %s: loi %s" % (d, e))

print("--- nvidia-smi ---")
print(run("nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv"))
print("--- Card do hoa (Windows) ---")
print(run('powershell -NoProfile -Command "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"'))
print("--- RAM (GB) ---")
print(run('powershell -NoProfile -Command "[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)"'))
