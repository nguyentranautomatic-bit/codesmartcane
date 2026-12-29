# Gậy thông minh hỗ trợ người khiếm thị (Đồ án 2)

## Các thư mục

| Thư mục | Nội dung |
|---|---|
| `gay_esp32/` | Chương trình nạp cho gậy (ESP32-S3 CAM, dự án PlatformIO) |
| `may_chu/` | Máy chủ chạy trên laptop (Flask + YOLO): nhận ảnh từ gậy, nhận diện, đọc kết quả bằng tiếng Việt |
| `huan_luyen/` | Chương trình và sổ tay Kaggle dùng để huấn luyện các mô hình riêng |

## Nạp chương trình cho gậy

1. Mở thư mục `gay_esp32/` bằng VS Code có cài PlatformIO.
2. Trong `src/main.cpp`, phần CẤU HÌNH, điền tên và mật khẩu WiFi (`WIFI_SSID`, `WIFI_PASS`, `WIFI2_SSID`, `WIFI2_PASS`) và địa chỉ máy chủ.
3. Nối cáp USB rồi bấm Upload. Cách dùng nút và các lệnh kiểm tra ghi ở đầu file `main.cpp`.

## Chạy máy chủ

1. Cài thư viện: `pip install flask gtts pygame numpy pillow ultralytics`
2. Mở `may_chu/chay_server.bat`. Máy chủ chạy ở cổng 5000. Lần đầu cần Internet để tải các mô hình YOLO có sẵn.

Các file chính:

- `server_nhan_anh_v2.py`: máy chủ
- `smartcane_vn.pt`: mô hình đi đường, 13 lớp
- `smartcane_dovat.pt`: mô hình đồ vật và tiền Việt Nam, 12 lớp
- `thu_anh_cam.py`: thử nhận diện một ảnh bất kỳ, không cần gậy
- `chay_tu_xa.bat`: chạy máy chủ kèm ngrok để dùng gậy ở xa laptop

## Huấn luyện

- `kaggle_train_smartcane.ipynb`: mô hình đi đường (22 bộ dữ liệu)
- `kaggle_train_dovat.ipynb`: mô hình đồ vật (36 bộ dữ liệu)
- `kaggle_train_dovat_v2.ipynb`: bản mở rộng 25 lớp (88 bộ dữ liệu)
- `train_smartcane.py`: chạy huấn luyện trên laptop

Cần mã API miễn phí của Roboflow, đặt trong biến `ROBOFLOW_API_KEY` (Kaggle) hoặc file `roboflow_key.txt` (laptop).

## Thông tin đã bỏ khỏi bản này

- Tên và mật khẩu WiFi trong `main.cpp` được thay bằng chữ mẫu.
- `CANE_KEY` trong `main.cpp` và `server_nhan_anh_v2.py` để trống, nghĩa là máy chủ không kiểm tra mã. Khi mở máy chủ ra Internet, đặt một mã riêng và ghi giống nhau ở cả hai file.
- Tên miền ngrok trong `main.cpp` và `chay_tu_xa.bat` đổi thành `TEN-MIEN-CUA-BAN.ngrok-free.dev`.
