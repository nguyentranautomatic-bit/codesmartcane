# -*- coding: utf-8 -*-
"""Thử nhận diện một ảnh bất kỳ như thể camera trên gậy chụp.

Cách dùng: bỏ ảnh (jpg/png) vào thư mục thu_anh_cam\\vao rồi chạy thu_anh_cam.bat.
Mỗi ảnh được:
  1. cắt về tỉ lệ 4:3 (lấy phần giữa ảnh), giống khung hình OV5640 trên gậy,
  2. thu/phóng về đúng 640x480 (FRAMESIZE_VGA trong main.cpp),
  3. nén JPEG cho giống ảnh gậy gửi lên (jpeg_quality 12 trên ESP32),
  4. chạy ĐÚNG các mô hình và cách đọc của server_nhan_anh_v2.py (chế độ bấm nút dò đường).
Kết quả nằm trong thu_anh_cam\\ra:
  <tên>_cam.jpg    ảnh sau khi chỉnh về 640x480 (đúng thứ mô hình nhìn thấy)
  <tên>_khung.jpg  ảnh có khung các vật gậy sẽ đọc
  ket_qua.txt      câu gậy sẽ đọc cho từng ảnh
Không phát loa, không đụng tới server đang chạy (chạy song song được).
"""
import glob
import io
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)                     # server đọc mô hình theo đường dẫn tương đối
sys.path.insert(0, HERE)

from PIL import Image

CAM_W, CAM_H = 640, 480            # FRAMESIZE_VGA
CAM_JPEG_Q = 60                    # gần với jpeg_quality 12 của ESP32 (ảnh gậy khoảng 15-40 KB)
IN_DIR = os.path.join("thu_anh_cam", "vao")
OUT_DIR = os.path.join("thu_anh_cam", "ra")
EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".webp")
COLORS = {"main": (60, 200, 60), "extra": (0, 165, 255), "custom": (255, 0, 255), "dovat": (0, 230, 255),
          "loidi": (255, 144, 30)}


def to_cam(path):
    """Ảnh bất kỳ -> ảnh giống camera gậy: 4:3, 640x480, nén JPEG. Trả về (ảnh PIL, byte JPEG)."""
    im = Image.open(path).convert("RGB")
    w, h = im.size
    target = CAM_W / CAM_H
    if abs(w / h - target) > 0.01:
        if w / h > target:         # ảnh rộng hơn camera: cắt bớt hai bên
            nw = round(h * target)
            x0 = (w - nw) // 2
            im = im.crop((x0, 0, x0 + nw, h))
        else:                      # ảnh cao hơn camera: cắt bớt trên dưới
            nh = round(w / target)
            y0 = (h - nh) // 2
            im = im.crop((0, y0, w, y0 + nh))
    im = im.resize((CAM_W, CAM_H), Image.BILINEAR)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=CAM_JPEG_Q)
    data = buf.getvalue()
    return Image.open(io.BytesIO(data)).convert("RGB"), data


def draw(img, dets, path):
    import cv2
    import numpy as np
    arr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    for d in dets:
        c = COLORS.get(d.get("src"), (200, 200, 200))
        x1, y1, x2, y2 = (int(v) for v in d["box"])
        cv2.rectangle(arr, (x1, y1), (x2, y2), c, 2)
        cv2.putText(arr, f"{d['label_en']} {d['conf']:.2f}", (x1 + 3, max(14, y1 + 16)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, c, 1, cv2.LINE_AA)
    cv2.imwrite(path, arr)


def main():
    os.makedirs(IN_DIR, exist_ok=True)
    os.makedirs(OUT_DIR, exist_ok=True)
    files = sorted(f for f in glob.glob(os.path.join(IN_DIR, "*")) if f.lower().endswith(EXTS))
    if not files:
        print(f"[!] Chưa có ảnh trong {os.path.abspath(IN_DIR)}. Bỏ ảnh vào đó rồi chạy lại.")
        return
    print("[*] Đang tải các mô hình của server (giống lúc mở server)...")
    import server_nhan_anh_v2 as S

    sensors = {"left": None, "front": None, "right": None}   # ảnh thử không có siêu âm
    report = []
    for f in files:
        name = os.path.splitext(os.path.basename(f))[0]
        img, data = to_cam(f)
        with open(os.path.join(OUT_DIR, name + "_cam.jpg"), "wb") as fo:
            fo.write(data)
        print("\n" + "=" * 70)
        print(f"[*] {os.path.basename(f)} -> {CAM_W}x{CAM_H}, {len(data) // 1024} KB")
        t0 = time.time()
        result, dets = S.detect(img, False)
        dets, blurry, sharp = S.blur_filter(img, dets)
        text, urgent, objects, haptic = S.analyze(dets, sensors)
        ms = int((time.time() - t0) * 1000)
        speak = text or S.CLEAR_TEXT
        draw(img, dets, os.path.join(OUT_DIR, name + "_khung.jpg"))
        print(f"[+] Gậy sẽ đọc: {speak}   ({ms} ms)")

        report.append(f"=== {os.path.basename(f)}  ({CAM_W}x{CAM_H}, {len(data) // 1024} KB, "
                      f"độ nét {'-' if sharp is None else f'{sharp:.0f}'}{', ẢNH NHÒE' if blurry else ''}, {ms} ms)")
        for d in sorted(dets, key=lambda d: -d["conf"]):
            dist = "-" if d["cam_m"] is None else f"{d['cam_m']:.1f} m"
            report.append(f"   [{d['src']:<6}] {d['label_en']:<16} {d['conf']:.2f}  {d['zone']:<5} {dist:<7} -> {d['name']}")
        if not dets:
            report.append("   (không có vật nào đủ chắc)")
        report.append(f"   GẬY ĐỌC: {speak}{'  [KHẨN]' if urgent else ''}")
        report.append("")

    out = os.path.join(OUT_DIR, "ket_qua.txt")
    with open(out, "w", encoding="utf-8") as fo:
        fo.write("\n".join(report))
    print("\n" + "\n".join(report))
    print(f"[*] Xong. Ảnh có khung và ket_qua.txt ở: {os.path.abspath(OUT_DIR)}")
    if os.name == "nt":
        try:
            os.startfile(os.path.abspath(OUT_DIR))
        except Exception:
            pass


if __name__ == "__main__":
    main()
