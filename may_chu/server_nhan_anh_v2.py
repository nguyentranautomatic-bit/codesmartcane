# -*- coding: utf-8 -*-
"""
SERVER GẬY THÔNG MINH v2
------------------------------------------------------------
ESP32-S3 CAM --POST ảnh JPEG--> /upload --> YOLOv8 --> giọng nói tiếng Việt

Header ESP32 có thể gửi kèm (đơn vị cm; -1 hoặc không gửi = không có số liệu):
    X-Dist-Left   : siêu âm hướng trái
    X-Dist-Front  : siêu âm hướng trước (hoặc X-Distance-CM của firmware cũ)
    X-Dist-Right  : siêu âm hướng phải
    X-Mode        : "button" = ảnh do người dùng bấm nút chụp (xem bên dưới)
Không có siêu âm thì server tự ước lượng khoảng cách từ camera (kém chính xác hơn).

Chế độ bấm nút (X-Mode: button): mỗi lần bấm là một yêu cầu, nên server LUÔN đọc một câu kết quả
(kể cả "Chưa phát hiện vật cản"), không bỏ qua câu lặp lại, và ngắt câu đang đọc dở của lần bấm trước.
Không có header này thì giữ cách chạy liên tục cũ (im lặng khi không có gì, không đọc lặp trong vài giây).

Chế độ đồ vật (X-Mode: dovat, gậy gửi khi GIỮ nút chụp khoảng 1 giây): đọc tên đồ dùng hằng ngày
(điện thoại, cốc, kính, dép, điều khiển...) và đếm tiền theo mệnh giá, không đo khoảng cách.

Cảnh báo té ngã (POST /fall, header X-Fall: suspect / alarm / cancel, gậy có MPU6050 gửi): laptop hỏi
người dùng, không ai bấm nút hủy thì đọc to cảnh báo cho người xung quanh, ghi vào nhat_ky_nga.txt.

Các mô hình: yolo11m.pt (80 loại thông dụng) + mô hình phụ yolov8s-oiv7.pt (thêm cửa, cầu thang, cây,
cột đèn, biển báo, thùng rác, tủ, kệ... và đồ dùng hằng ngày) + smartcane_vn.pt nếu đã train (vạch qua đường,
đèn đi bộ, cọc tiêu, rào chắn, cầu thang lên/xuống, ổ gà, hố ga, cửa đóng/mở, cột điện)
+ smartcane_dovat.pt nếu đã train (tiền Việt Nam theo mệnh giá, chìa khóa, ví, thuốc)
+ smartcane_loidi.pt nếu đã train (gạch dẫn đường cho người khiếm thị trên vỉa hè).
Cùng một vật được nhiều mô hình thấy thì chỉ đọc một lần. Đèn giao thông được đọc màu (đỏ/vàng/xanh).
"""
import hashlib
import hmac
import io
import math
import os
import queue
import re
import threading
import time
import wave

import numpy as np
import pygame
from flask import Flask, jsonify, request, send_from_directory
from gtts import gTTS
from PIL import Image
from ultralytics import YOLO

# ===================== CẤU HÌNH =====================
MODEL_NAME = "yolo11m.pt"   # YOLO11 bản m: chính xác hơn yolov8s rõ rệt; lần đầu tự tải (~40 MB, cần Internet)
FALLBACK_MODEL_NAME = "yolov8s.pt"   # không tải được yolo11m thì dùng bản cũ có sẵn; máy yếu có thể đặt MODEL_NAME = "yolov8s.pt"
IMG_SIZE = 640
CONF_THRESHOLD = 0.35       # độ tin cậy tối thiểu cho vật cản và đèn/biển giao thông (bỏ sót nguy hiểm hơn báo nhầm)
STRICT_CONF = 0.55          # vật khác (đồ trong nhà...) phải chắc chắn hơn mới đọc, tránh báo nhầm kiểu "bồn cầu"
BLUR_MIN = 15.0             # độ nét (phương sai Laplacian trên ảnh rộng 640 px); thấp hơn = ảnh nhòe hoặc vật quá sát
BLUR_CONF = 0.60            # ảnh nhòe: chỉ đọc vật có độ tin cậy từ mức này
BLUR_TEXT = "Ảnh bị mờ hoặc vật ở quá gần. Hãy giữ gậy yên rồi bấm chụp lại."

# ---- Chế độ nhận diện đồ vật: GIỮ nút chụp khoảng 1 giây (gậy rung 3 nhịp ngắn rồi mới chụp) ----
# Không đo khoảng cách, không báo "vật cản"; đọc tên đồ vật (to nhất, tức là gần camera nhất, đọc trước)
# và đếm tiền. Chỉ đọc TÊN, không chữ "có", không hướng, không khoảng cách:
#   "Cái chai, điện thoại"   |   "1 tờ 100 nghìn, 2 tờ 50 nghìn. Tổng cộng 200 nghìn đồng."
OBJ_MAX_ITEMS = 4           # mỗi lần đọc tối đa 4 loại đồ vật (ngoài tiền)
OBJ_MAIN_CONF = 0.45        # ngưỡng cho YOLO gốc ở chế độ này (người dùng chủ động hỏi nên hạ bớt so với STRICT_CONF)
OBJ_EXTRA_CONF = 0.35       # ngưỡng cho mô hình phụ Open Images
OBJ_SKIP = {"người"}        # không đọc: người cầm vật thường lọt vào ảnh
OBJ_CLEAR_TEXT = "Không nhận ra đồ vật nào. Hãy cầm vật cách camera khoảng 30 đến 40 phân rồi giữ nút chụp lại."
OBJ_BLUR_TEXT = "Ảnh bị mờ. Hãy cầm vật cách camera khoảng 30 đến 40 phân, giữ yên rồi giữ nút chụp lại."

MAX_ANNOUNCE = 3            # mỗi lần đọc tối đa 3 cảnh báo (mỗi hướng có vật được ít nhất 1)
READ_ORDER = ("front", "left", "right")   # thứ tự đọc: phía trước -> bên trái -> bên phải
DISTANCE_ZONES = {"front"}  # chỉ đọc khoảng cách ở hướng có cảm biến siêu âm (gậy có 1 cảm biến ở phía trước);
                            # bên trái/phải chỉ đọc tên vật. Khoảng cách đọc ra lấy từ siêu âm, không lấy từ camera.
MAX_RANGE_M = 8.0           # xa hơn mức này thì bỏ qua
SENSOR_ALERT_M = 2.5        # siêu âm thấy vật gần hơn mức này mà YOLO không gọi tên được -> báo "vật cản"
URGENT_M = 1.0              # gần hơn mức này -> "Cẩn thận" và ngắt câu đang đọc
STEP_M = 0.65               # 1 bước chân ≈ 0.65 m
DISTANCE_UNIT = "both"      # "meter" | "step" | "both"

# Ước lượng khoảng cách từ camera: d = chiều_cao_thật * tiêu_cự_px / chiều_cao_khung_px
CAMERA_HFOV_DEG = 65.0      # góc nhìn ngang của ống kính (ước chừng)
FOCAL_PX_AT_640 = (640 / 2) / math.tan(math.radians(CAMERA_HFOV_DEG / 2))
# Hiệu chuẩn chính xác hơn: cho 1 người cao ~1.7 m đứng đúng 3 m trước camera, xem dòng
# "[det] person ... khung_cao=XXXpx" trong cửa sổ server, rồi đặt:
#     FOCAL_PX_AT_640 = XXX * 3 / 1.7
EDGE_PX = 3                 # khung chạm mép ảnh -> vật bị cắt, không ước lượng được

REPEAT_COOLDOWN_S = 6.0     # không đọc lại cùng một câu trong khoảng này
URGENT_COOLDOWN_S = 2.0
MAX_SPEECH_AGE_S = 8.0      # câu chờ quá lâu thì bỏ (đã lỗi thời)
CLEAR_TEXT = "Chưa phát hiện vật cản."   # chế độ bấm nút: câu đọc khi không có gì

# ---- Loa ----
# Không giữ nút loa trên gậy: đọc trên laptop, ra loa mặc định của Windows (nối loa Bluetooth với laptop là xong).
# SPEAKER_DEVICE: để trống = loa mặc định. Gõ một phần tên loa Bluetooth (vd "JBL") để luôn đọc ra loa đó;
# khi chạy, server in ra tên các loa đang có trên máy để bạn chép vào đây.
SPEAKER_DEVICE = ""
# Giữ nút loa trên gậy khi bấm chụp: server gửi file WAV 16 kHz cho gậy tự đọc, laptop im lặng.
CANE_RATE = 16000

# ---- Kết nối từ xa (ngrok) ----
# Mã bí mật của gậy: gậy gửi kèm mỗi yêu cầu (header X-Cane-Key); sai mã thì từ chối, để người lạ biết
# địa chỉ ngrok cũng không dùng được server. Phải GIỐNG HỆT CANE_KEY trong firmware (main.cpp). "" = không kiểm tra.
CANE_KEY = ""

UPLOAD_FOLDER = "received_images"
TTS_CACHE = "tts_cache"
RAW_PATH = os.path.join(UPLOAD_FOLDER, "cane_capture.jpg")
ANNOTATED_PATH = os.path.join(UPLOAD_FOLDER, "last_annotated.jpg")

# Lưu lại MỌI ảnh gậy gửi lên (xem lại, gom ảnh để train), không ghi đè:
#   received_images\tat_ca\<ngày>\<giờ phút giây>_<duong|dovat>.jpg        ảnh gốc
#   received_images\tat_ca\<ngày>\khung\<cùng tên>.jpg                    ảnh có khung vật nhận ra
SAVE_ALL_IMAGES = True
SAVE_ALL_ANNOTATED = True
ALL_IMAGES_DIR = os.path.join(UPLOAD_FOLDER, "tat_ca")

# False = đọc tên MỌI vật YOLO nhận ra (đủ 80 loại, kể cả đồ trong nhà như laptop, chai, cốc).
# True  = chỉ đọc vật cản trên đường đi (OBSTACLE_LABELS); vật khác siêu âm thấy thì gọi chung là "vật cản".
ONLY_OBSTACLES = False

# Tên tiếng Việt cho đủ 80 loại vật YOLOv8 (bộ COCO) nhận ra được
VIET_LABELS = {
    "person": "người", "bicycle": "xe đạp", "car": "ô tô", "motorcycle": "xe máy",
    "airplane": "máy bay", "bus": "xe buýt", "train": "tàu hỏa", "truck": "xe tải",
    "boat": "thuyền", "traffic light": "đèn giao thông", "fire hydrant": "trụ cứu hỏa",
    "stop sign": "biển báo dừng", "parking meter": "cột thu phí đỗ xe", "bench": "ghế đá",
    "bird": "con chim", "cat": "con mèo", "dog": "con chó", "horse": "con ngựa",
    "sheep": "con cừu", "cow": "con bò", "elephant": "con voi", "bear": "con gấu",
    "zebra": "ngựa vằn", "giraffe": "hươu cao cổ", "backpack": "ba lô", "umbrella": "cái ô",
    "handbag": "túi xách", "tie": "cà vạt", "suitcase": "vali", "frisbee": "đĩa ném",
    "skis": "ván trượt tuyết", "snowboard": "ván trượt tuyết", "sports ball": "quả bóng",
    "kite": "con diều", "baseball bat": "gậy bóng chày", "baseball glove": "găng bóng chày",
    "skateboard": "ván trượt", "surfboard": "ván lướt sóng", "tennis racket": "vợt tennis",
    "bottle": "cái chai", "wine glass": "ly rượu", "cup": "cái cốc", "fork": "cái nĩa",
    "knife": "con dao", "spoon": "cái thìa", "bowl": "cái bát", "banana": "quả chuối",
    "apple": "quả táo", "sandwich": "bánh mì kẹp", "orange": "quả cam",
    "broccoli": "bông cải xanh", "carrot": "củ cà rốt", "hot dog": "xúc xích",
    "pizza": "bánh pizza", "donut": "bánh rán", "cake": "bánh ngọt", "chair": "cái ghế",
    "couch": "ghế sofa", "potted plant": "chậu cây", "bed": "cái giường",
    "dining table": "cái bàn", "toilet": "bồn cầu", "tv": "ti vi",
    "laptop": "máy tính xách tay", "mouse": "chuột máy tính", "remote": "điều khiển",
    "keyboard": "bàn phím", "cell phone": "điện thoại", "microwave": "lò vi sóng",
    "oven": "lò nướng", "toaster": "máy nướng bánh", "sink": "bồn rửa",
    "refrigerator": "tủ lạnh", "book": "quyển sách", "clock": "đồng hồ",
    "vase": "bình hoa", "scissors": "cái kéo", "teddy bear": "gấu bông",
    "hair drier": "máy sấy tóc", "toothbrush": "bàn chải đánh răng",
}
# Vật cản thực sự trên đường đi (dùng khi ONLY_OBSTACLES = True)
OBSTACLE_LABELS = {
    "person", "bicycle", "car", "motorcycle", "bus", "truck", "fire hydrant",
    "bench", "chair", "couch", "potted plant", "dining table", "bed",
    "dog", "cat", "cow", "horse", "suitcase",
}
# Vật liên quan tới việc đi lại: dùng ngưỡng CONF_THRESHOLD; vật khác cần STRICT_CONF
NAV_LABELS = OBSTACLE_LABELS | {"traffic light", "stop sign", "parking meter"}
# Chiều cao thật gần đúng (mét) để ước lượng khoảng cách từ camera.
# Vật không có ở đây vẫn được đọc tên; khoảng cách lấy từ siêu âm nếu vật nằm đúng hướng cảm biến.
REAL_HEIGHT_M = {
    "person": 1.7, "bicycle": 1.0, "car": 1.5, "motorcycle": 1.1, "bus": 3.0,
    "truck": 3.0, "fire hydrant": 0.7, "bench": 0.9, "chair": 0.9, "couch": 0.85,
    "potted plant": 0.6, "dining table": 0.75, "bed": 0.6, "dog": 0.5, "cat": 0.3,
    "cow": 1.4, "horse": 1.6, "suitcase": 0.6,
    "refrigerator": 1.7, "toilet": 0.75, "tv": 0.5, "laptop": 0.24,
    "backpack": 0.45, "bottle": 0.25,
}
ZONE_TEXT = {"left": "Bên trái", "front": "Phía trước", "right": "Bên phải"}

# ===================== MÔ HÌNH PHỤ: NHẬN THÊM VẬT MÀ YOLO GỐC KHÔNG BIẾT =====================
# YOLOv8 bản Open Images V7 (601 loại) do Ultralytics train sẵn. Lần chạy đầu tự tải về (~23 MB, cần Internet).
# Chỉ lấy các loại trong EXTRA_LABELS (cửa, cầu thang, cây, cột đèn, thùng rác...), còn lại bỏ qua.
# Đặt EXTRA_MODEL_NAME = None để tắt (chạy nhanh hơn). Máy mạnh có thể đổi sang "yolov8m-oiv7.pt" cho chính xác hơn.
EXTRA_MODEL_NAME = "yolov8s-oiv7.pt"
EXTRA_CONF = 0.30           # mô hình này thường tự tin thấp hơn, nên ngưỡng thấp hơn mô hình chính
DEDUP_IOU = 0.5             # hai khung cùng tên tiếng Việt chồng nhau hơn mức này -> chỉ đọc 1 lần

EXTRA_LABELS = {
    "Door": "cánh cửa", "Stairs": "cầu thang", "Window": "cửa sổ",
    "Tree": "cái cây", "Palm tree": "cái cây", "Flowerpot": "chậu cây", "Houseplant": "chậu cây",
    "Street light": "cột đèn", "Traffic sign": "biển báo", "Billboard": "biển quảng cáo",
    "Waste container": "thùng rác", "Barrel": "thùng phuy", "Box": "cái hộp",
    "Ladder": "cái thang", "Wheelchair": "xe lăn", "Cart": "xe đẩy",
    "Van": "xe tải nhỏ", "Taxi": "xe taxi", "Ambulance": "xe cứu thương",
    "Swimming pool": "hồ bơi", "Fountain": "đài phun nước", "Tent": "cái lều",
    "Table": "cái bàn", "Desk": "cái bàn", "Coffee table": "cái bàn", "Stool": "ghế đẩu",
    "Shelf": "cái kệ", "Bookcase": "cái kệ",
    "Cabinetry": "cái tủ", "Cupboard": "cái tủ", "Wardrobe": "cái tủ",
    "Chest of drawers": "cái tủ", "Filing cabinet": "cái tủ",
    "Mechanical fan": "cái quạt", "Washing machine": "máy giặt", "Computer monitor": "màn hình máy tính",
    "Bathtub": "bồn tắm", "Lamp": "cái đèn", "Mirror": "cái gương",
    "Whiteboard": "bảng trắng", "Piano": "đàn piano", "Door handle": "tay nắm cửa",
}
# Chiều cao thật gần đúng (mét) cho mô hình phụ; loại không có thì khoảng cách lấy từ siêu âm
EXTRA_HEIGHT_M = {
    "Door": 2.0, "Waste container": 0.9, "Barrel": 0.9, "Wheelchair": 0.9,
    "Stool": 0.45, "Washing machine": 0.85, "Desk": 0.75, "Table": 0.75,
}

# ===================== MÔ HÌNH TỰ TRAIN (train.bat tạo ra) =====================
# Có file này trong thư mục server thì tự dùng; chưa có thì bỏ qua, server vẫn chạy bình thường.
CUSTOM_MODEL_NAME = "smartcane_vn.pt"
CUSTOM_CONF = 0.40
CUSTOM_LABELS = {
    "crosswalk": "vạch qua đường",
    "ped_light_red": "đèn đi bộ màu đỏ", "ped_light_green": "đèn đi bộ màu xanh",
    "traffic_cone": "cọc tiêu", "barrier": "rào chắn",
    "stairs_up": "cầu thang đi lên", "stairs_down": "cầu thang đi xuống",
    "pothole": "ổ gà", "manhole_open": "hố ga hở",
    "door_open": "cửa đang mở", "door_closed": "cửa đang đóng", "door_handle": "tay nắm cửa",
    "utility_pole": "cột điện",
}
CUSTOM_HEIGHT_M = {"door_open": 2.0, "door_closed": 2.0}

# ===================== MÔ HÌNH GẠCH DẪN ĐƯỜNG TỰ TRAIN (Kaggle, SMARTCANE_PROFILE=loidi) =====================
# Gạch nổi (tactile paving) trên vỉa hè. Chỉ chạy ở chế độ đi đường. Chưa có file thì bỏ qua, server vẫn chạy bình thường.
LOIDI_MODEL_NAME = "smartcane_loidi.pt"
LOIDI_CONF = 0.40
LOIDI_LABELS = {"tactile_paving": "gạch dẫn đường"}
UNCOUNTED_NAMES = {"gạch dẫn đường"}     # dải gạch bị người che thành nhiều khúc: đọc tên, không đọc "2 gạch dẫn đường"

# ===================== MÔ HÌNH ĐỒ VẬT TỰ TRAIN (Kaggle, SMARTCANE_PROFILE=dovat) =====================
# Tiền Việt Nam theo mệnh giá (lớp money_1000 ... money_500000), chìa khóa, ví, thuốc: những thứ YOLO gốc và
# Open Images không có. Chỉ chạy ở chế độ đồ vật. Chưa có file thì bỏ qua, các đồ vật khác vẫn đọc được.
DOVAT_MODEL_NAME = "smartcane_dovat.pt"
DOVAT_CONF = 0.45
# Tên trùng với YOLO gốc / Open Images thì dùng CÙNG tên tiếng Việt để cùng một vật chỉ đọc một lần
DOVAT_LABELS = {"keys": "chìa khóa", "wallet": "cái ví", "medicine": "thuốc",
                "helmet": "mũ bảo hiểm", "glasses": "kính mắt", "earphones": "tai nghe", "charger": "đồ sạc",
                "power_bank": "sạc dự phòng", "remote": "điều khiển", "watch": "đồng hồ đeo tay", "card": "cái thẻ",
                "pen": "cái bút", "outlet": "ổ cắm điện", "light_switch": "công tắc điện", "shoe": "đôi giày",
                "sandal": "đôi dép"}
MONEY_RE = re.compile(r"^money_(\d+)$")

# Đồ dùng hằng ngày mô hình phụ Open Images nhận được (chỉ đọc ở chế độ đồ vật).
# Vật trùng với YOLO gốc dùng CÙNG tên tiếng Việt để hai mô hình thấy cùng một vật thì chỉ đọc một lần.
EVERYDAY_LABELS = {
    # bếp, ăn uống
    "Mug": "cái cốc", "Coffee cup": "cái cốc", "Measuring cup": "cái cốc", "Wine glass": "ly rượu",
    "Plate": "cái đĩa", "Bowl": "cái bát", "Chopsticks": "đôi đũa", "Spoon": "cái thìa", "Fork": "cái nĩa",
    "Kitchen knife": "con dao", "Knife": "con dao", "Ladle": "cái muôi", "Spatula": "cái xẻng nấu ăn",
    "Cutting board": "cái thớt", "Kettle": "ấm đun nước", "Teapot": "ấm trà", "Frying pan": "cái chảo",
    "Wok": "cái chảo", "Pressure cooker": "nồi áp suất", "Slow cooker": "nồi điện", "Bottle": "cái chai",
    "Jug": "cái bình", "Pitcher (Container)": "cái bình", "Tin can": "cái lon",
    "Salt and pepper shakers": "lọ gia vị", "Microwave oven": "lò vi sóng", "Refrigerator": "tủ lạnh",
    "Toaster": "máy nướng bánh", "Blender": "máy xay sinh tố", "Food processor": "máy xay",
    "Gas stove": "bếp ga", "Oven": "lò nướng", "Tap": "vòi nước", "Sink": "bồn rửa",
    "Banana": "quả chuối", "Apple": "quả táo", "Orange": "quả cam", "Bread": "bánh mì",
    "Egg (Food)": "quả trứng", "Milk": "sữa", "Plastic bag": "túi ni lông",
    # đồ dùng cá nhân, quần áo
    "Glasses": "kính mắt", "Sunglasses": "kính râm", "Watch": "đồng hồ đeo tay", "Handbag": "túi xách",
    "Backpack": "ba lô", "Briefcase": "cặp tài liệu", "Suitcase": "vali", "Helmet": "mũ bảo hiểm",
    "Bicycle helmet": "mũ bảo hiểm", "Hat": "cái mũ", "Sun hat": "cái mũ", "Fedora": "cái mũ",
    "Cowboy hat": "cái mũ", "Sandal": "đôi dép", "Footwear": "giày dép", "Boot": "đôi ủng",
    "High heels": "giày cao gót", "Umbrella": "cái ô", "Shirt": "cái áo", "Jacket": "áo khoác",
    "Trousers": "cái quần", "Dress": "cái váy", "Sock": "đôi tất", "Glove": "găng tay", "Scarf": "khăn quàng",
    "Belt": "thắt lưng", "Toothbrush": "bàn chải đánh răng", "Towel": "khăn tắm", "Toilet paper": "giấy vệ sinh",
    "Paper towel": "giấy lau", "Facial tissue holder": "hộp khăn giấy", "Hair dryer": "máy sấy tóc",
    "Scissors": "cái kéo", "Cosmetics": "mỹ phẩm", "Perfume": "chai nước hoa", "Lipstick": "thỏi son",
    "Soap dispenser": "chai xà phòng", "Syringe": "ống tiêm", "Band-aid": "băng dán cá nhân",
    "Coin": "đồng xu", "Pillow": "cái gối",
    # học tập, giấy tờ
    "Pen": "cái bút", "Pencil case": "hộp bút", "Book": "quyển sách", "Calculator": "máy tính cầm tay",
    "Ruler": "cái thước", "Stapler": "cái dập ghim", "Adhesive tape": "cuộn băng dính", "Envelope": "phong bì",
    "Ring binder": "bìa hồ sơ",
    # điện, điện tử
    "Mobile phone": "điện thoại", "Telephone": "điện thoại", "Corded phone": "điện thoại bàn",
    "Remote control": "điều khiển", "Laptop": "máy tính xách tay", "Tablet computer": "máy tính bảng",
    "Computer keyboard": "bàn phím", "Computer mouse": "chuột máy tính", "Headphones": "tai nghe",
    "Television": "ti vi", "Camera": "máy ảnh", "Light bulb": "bóng đèn", "Light switch": "công tắc điện",
    "Power plugs and sockets": "ổ cắm điện", "Ceiling fan": "quạt trần", "Alarm clock": "đồng hồ báo thức",
    "Wall clock": "đồng hồ treo tường", "Clock": "đồng hồ", "Flashlight": "đèn pin",
    # đồ khác trong nhà
    "Picture frame": "khung ảnh", "Candle": "cây nến", "Teddy bear": "gấu bông", "Doll": "búp bê",
    "Ball": "quả bóng", "Football": "quả bóng",
}
OBJ_EXTRA_LABELS = {**EXTRA_LABELS, **EVERYDAY_LABELS}   # chế độ đồ vật: thêm đồ dùng, vẫn giữ cửa, bàn, tủ...

# Đèn giao thông của YOLO gốc: đoán màu đang sáng từ ảnh (không cần train)
LIGHT_COLOR_TEXT = {"red": "đèn giao thông màu đỏ", "yellow": "đèn giao thông màu vàng",
                    "green": "đèn giao thông màu xanh"}

# Vật nằm trên mặt đất hoặc ở xa: siêu âm không đo được, nên KHÔNG lấy số đo siêu âm làm khoảng cách của chúng
NO_SENSOR_NAMES = {
    "đèn giao thông", "vạch qua đường", "ổ gà", "hố ga hở", "cầu thang đi xuống",
    "biển báo", "biển quảng cáo", "cột đèn", "gạch dẫn đường",
} | set(LIGHT_COLOR_TEXT.values()) | {"đèn đi bộ màu đỏ", "đèn đi bộ màu xanh"}

# Đọc trước tiên (sau các vật đang rất gần): thông tin để sang đường và chỗ có thể sụt chân
PRIORITY_NAMES = {
    "đèn giao thông", "đèn đi bộ màu đỏ", "đèn đi bộ màu xanh", "vạch qua đường",
    "cầu thang đi xuống", "hố ga hở", "ổ gà",
} | set(LIGHT_COLOR_TEXT.values())

# Cùng một vật nhưng các mô hình gọi tên khác nhau -> gộp lại, ưu tiên tên cụ thể của mô hình tự train
DEDUP_GROUP = {
    "cánh cửa": "door", "cửa đang mở": "door", "cửa đang đóng": "door",
    "cầu thang": "stairs", "cầu thang đi lên": "stairs", "cầu thang đi xuống": "stairs",
    "đèn giao thông": "light", "đèn đi bộ màu đỏ": "light", "đèn đi bộ màu xanh": "light",
    "cột đèn": "pole", "cột điện": "pole",
    "đồng hồ": "clock", "đồng hồ treo tường": "clock", "đồng hồ báo thức": "clock",
    "điện thoại": "phone", "điện thoại bàn": "phone",
    "cái mũ": "hat", "mũ bảo hiểm": "hat",
    "giày dép": "shoe", "đôi dép": "shoe", "đôi ủng": "shoe", "giày cao gót": "shoe", "đôi giày": "shoe",
    "đồ sạc": "charger", "sạc dự phòng": "charger",
}
for _t in LIGHT_COLOR_TEXT.values():
    DEDUP_GROUP[_t] = "light"
SOURCE_RANK = {"custom": 0, "dovat": 0, "loidi": 0, "main": 1, "extra": 2}

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(TTS_CACHE, exist_ok=True)

app = Flask(__name__)

print(f"[*] Đang tải mô hình {MODEL_NAME} (lần đầu tự tải về, cần Internet) ...")
try:
    model = YOLO(MODEL_NAME)
except Exception as e:
    print(f"[!] Không tải được {MODEL_NAME} ({e}) -> dùng {FALLBACK_MODEL_NAME}")
    MODEL_NAME = FALLBACK_MODEL_NAME
    model = YOLO(MODEL_NAME)
extra_model = None
if EXTRA_MODEL_NAME:
    try:
        print(f"[*] Đang tải mô hình phụ {EXTRA_MODEL_NAME} (lần đầu tự tải về, cần Internet) ...")
        extra_model = YOLO(EXTRA_MODEL_NAME)
    except Exception as e:
        print(f"[!] Không tải được mô hình phụ, chỉ dùng {MODEL_NAME}: {e}")
custom_model = None
if CUSTOM_MODEL_NAME and os.path.exists(CUSTOM_MODEL_NAME):
    try:
        print(f"[*] Đang tải mô hình tự train {CUSTOM_MODEL_NAME} ...")
        custom_model = YOLO(CUSTOM_MODEL_NAME)
    except Exception as e:
        print(f"[!] Không tải được {CUSTOM_MODEL_NAME}: {e}")
loidi_model = None
if LOIDI_MODEL_NAME and os.path.exists(LOIDI_MODEL_NAME):
    try:
        print(f"[*] Đang tải mô hình gạch dẫn đường {LOIDI_MODEL_NAME} ...")
        loidi_model = YOLO(LOIDI_MODEL_NAME)
    except Exception as e:
        print(f"[!] Không tải được {LOIDI_MODEL_NAME} (thử: pip install -U ultralytics): {e}")
dovat_model = None
if DOVAT_MODEL_NAME and os.path.exists(DOVAT_MODEL_NAME):
    try:
        print(f"[*] Đang tải mô hình đồ vật {DOVAT_MODEL_NAME} ...")
        dovat_model = YOLO(DOVAT_MODEL_NAME)
    except Exception as e:
        print(f"[!] Không tải được {DOVAT_MODEL_NAME} (thử: pip install -U ultralytics): {e}")


def init_audio():
    """Mở loa để đọc cảnh báo. Có SPEAKER_DEVICE thì chọn đúng loa đó (vd loa Bluetooth), không thì loa mặc định."""
    names = []
    try:
        from pygame._sdl2 import audio as sdl2_audio
        pygame.mixer.init()
        names = list(sdl2_audio.get_audio_device_names(False))
        pygame.mixer.quit()
    except Exception:
        pass
    if names:
        print("[*] Loa đang có trên máy: " + " | ".join(names))
    dev = next((n for n in names if SPEAKER_DEVICE and SPEAKER_DEVICE.lower() in n.lower()), None)
    if dev:
        pygame.mixer.init(devicename=dev)
        print(f"[*] Đọc cảnh báo ra loa: {dev}")
        return dev
    if SPEAKER_DEVICE:
        print(f"[!] Không thấy loa có tên '{SPEAKER_DEVICE}' (đã bật và kết nối Bluetooth chưa?) -> dùng loa mặc định")
    pygame.mixer.init()
    return None


init_audio()


# ===================== TIỆN ÍCH =====================
def parse_cm(value):
    """Header (cm) -> mét. Trả về None nếu không hợp lệ (cảm biến HC-SR04 đo 2..400 cm)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v < 2 or v > 450:
        return None
    return v / 100.0


def zone_of(cx, width):
    if cx < width / 3:
        return "left"
    if cx > width * 2 / 3:
        return "right"
    return "front"


def meters_text(d):
    r = round(d * 2) / 2          # làm tròn tới 0.5 m
    whole = int(r)
    if r == whole:
        return f"{whole} mét"
    return "nửa mét" if whole == 0 else f"{whole} mét rưỡi"


def distance_text(d, near=False):
    """Khoảng cách (m) -> câu nói. Trả về '' nếu không biết."""
    if d is None:
        return "rất gần" if near else ""
    if d < 0.8:
        return "rất gần"
    parts = []
    if DISTANCE_UNIT in ("meter", "both"):
        parts.append(meters_text(d))
    if DISTANCE_UNIT in ("step", "both"):
        parts.append(f"{max(1, round(d / STEP_M))} bước")
    return "khoảng " + ", ".join(parts)


def haptic_level(d):
    """Mức rung gợi ý cho ESP32: 3 = khẩn, 0 = không cần rung."""
    if d is None:
        return 1
    if d < 1.0:
        return 3
    if d < 2.0:
        return 2
    if d < 3.5:
        return 1
    return 0


def fuse(sensor_m, cam_m):
    """Kết hợp siêu âm và ước lượng camera. Trả về (khoảng_cách_m, đã_dùng_siêu_âm)."""
    if sensor_m is not None and cam_m is not None:
        ratio = sensor_m / cam_m
        if 0.6 <= ratio <= 1.6:           # hai số gần nhau -> tin siêu âm (chính xác hơn)
            return sensor_m, True
        return cam_m, False               # lệch nhiều: siêu âm đang thấy vật khác (hoặc bỏ sót)
    if sensor_m is not None:
        return sensor_m, True
    return cam_m, False


# ===================== NHẬN DIỆN + PHÂN TÍCH =====================
def light_color(img, box):
    """Đoán đèn đang sáng màu gì trong khung đèn giao thông: "red" | "yellow" | "green" | None (không chắc)."""
    try:
        x1, y1, x2, y2 = (int(round(v)) for v in box)
        if x2 - x1 < 3 or y2 - y1 < 3:
            return None
        hsv = np.asarray(img.crop((x1, y1, x2, y2)).convert("HSV")).reshape(-1, 3).astype(int)
    except Exception:
        return None
    h, sat, val = hsv[:, 0], hsv[:, 1], hsv[:, 2]
    lit = (sat >= 100) & (val >= 140)                  # điểm ảnh sáng và đậm màu = bóng đèn đang bật
    red = int(np.sum(lit & ((h <= 12) | (h >= 235))))  # thang màu của PIL: 0-255 ứng với 0-360 độ
    yellow = int(np.sum(lit & (h >= 18) & (h <= 45)))
    green = int(np.sum(lit & (h >= 60) & (h <= 135)))
    best = max(red, yellow, green)
    if best < max(4, 0.02 * len(h)):
        return None
    return "red" if best == red else ("yellow" if best == yellow else "green")


def money_value(label_en):
    """"money_50000" -> 50000; lớp khác -> None."""
    m = MONEY_RE.match(str(label_en))
    return int(m.group(1)) if m else None


def money_words(v):
    """50000 -> "50 nghìn", 1200000 -> "1 triệu 200 nghìn"."""
    mil, k = divmod(int(v) // 1000, 1000)
    parts = ([f"{mil} triệu"] if mil else []) + ([f"{k} nghìn"] if k else [])
    return " ".join(parts) or "0"


def dovat_name(label_en):
    v = money_value(label_en)
    return f"tờ {money_words(v)}" if v else DOVAT_LABELS.get(label_en)


def _collect(result, names, width, height, focal, src, img=None, obj_mode=False):
    """Đổi khung của một mô hình thành danh sách vật.
    src = "main" (YOLO gốc), "extra" (mô hình phụ Open Images), "custom" (mô hình tự train đi đường),
    "loidi" (mô hình tự train gạch dẫn đường) hoặc "dovat" (mô hình tự train đồ vật). obj_mode = chế độ nhận diện đồ vật (giữ nút)."""
    out = []
    for box in result.boxes:
        name_en = names[int(box.cls[0])]
        conf = float(box.conf[0])
        if src == "main":
            name_vi = VIET_LABELS.get(name_en)
            real_h = REAL_HEIGHT_M.get(name_en)
            if name_vi is None or (ONLY_OBSTACLES and not obj_mode and name_en not in OBSTACLE_LABELS):
                print(f"[det] {name_en:<13} tin_cậy={conf:.2f} -> bỏ qua (không nằm trong danh sách đọc)")
                continue
            need = OBJ_MAIN_CONF if obj_mode else (CONF_THRESHOLD if name_en in NAV_LABELS else STRICT_CONF)
            if conf < need:
                print(f"[det] {name_en:<13} tin_cậy={conf:.2f} -> bỏ qua (chưa đủ chắc, cần {need:.2f})")
                continue
        elif src == "custom":
            name_vi = CUSTOM_LABELS.get(name_en)
            real_h = CUSTOM_HEIGHT_M.get(name_en)
            if name_vi is None:
                continue
        elif src == "loidi":
            name_vi = LOIDI_LABELS.get(name_en)
            real_h = None
            if name_vi is None:
                continue
        elif src == "dovat":
            name_vi = dovat_name(name_en)
            real_h = None
            if name_vi is None:
                continue
        else:
            name_vi = (OBJ_EXTRA_LABELS if obj_mode else EXTRA_LABELS).get(name_en)
            real_h = EXTRA_HEIGHT_M.get(name_en)
            if name_vi is None:
                continue                    # mô hình phụ có 601 loại: chỉ lấy loại có trong bảng tên
        x1, y1, x2, y2 = box.xyxy[0].tolist()
        if src == "main" and name_en == "traffic light" and img is not None:
            color = light_color(img, (x1, y1, x2, y2))
            if color:
                name_vi = LIGHT_COLOR_TEXT[color]
        zone = zone_of((x1 + x2) / 2, width)
        box_h = max(1.0, y2 - y1)
        truncated = y1 < EDGE_PX or y2 > height - EDGE_PX

        cam_m = None
        if not truncated and real_h and box_h >= 12:
            cam_m = real_h * focal / box_h
        near = truncated and (box_h / height) > 0.7   # vật bị cắt và chiếm gần hết ảnh = rất gần

        est = f"{cam_m:.1f}m" if cam_m is not None else ("bị cắt" if truncated else "-")
        tag = {"main": "det", "extra": "det+", "custom": "det*", "dovat": "det$", "loidi": "det#"}[src]
        print(f"[{tag}] {name_en:<13} {zone:<5} tin_cậy={conf:.2f} khung_cao={box_h:.0f}px ước_lượng={est} -> {name_vi}")
        out.append({"name": name_vi, "zone": zone, "cam_m": cam_m, "near": near,
                    "conf": conf, "box": (x1, y1, x2, y2), "label_en": name_en, "src": src,
                    "no_sensor": name_vi in NO_SENSOR_NAMES})
    return out


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _group(name):
    return DEDUP_GROUP.get(name, name)


def dedup(dets):
    """Nhiều mô hình (hoặc hai loại cùng nhóm, như Table và Desk, cánh cửa và cửa đang mở) cùng thấy một vật
    -> chỉ giữ một: ưu tiên mô hình tự train, rồi YOLO gốc, rồi mô hình phụ; cùng nguồn thì giữ khung tin cậy cao hơn.
    Hai vật thật cùng loại của cùng một mô hình (2 người đứng gần) thì giữ nguyên."""
    order = sorted(range(len(dets)), key=lambda i: (SOURCE_RANK.get(dets[i]["src"], 9), -dets[i]["conf"]))
    keep = []
    for i in order:
        d = dets[i]
        dup = any(_group(dets[k]["name"]) == _group(d["name"])
                  and (dets[k]["src"] != d["src"] or dets[k]["label_en"] != d["label_en"])
                  and iou(dets[k]["box"], d["box"]) > DEDUP_IOU for k in keep)
        if not dup:
            keep.append(i)
    keep = set(keep)
    return [d for i, d in enumerate(dets) if i in keep]


def detect(img, obj_mode=False):
    """Chạy YOLO (và các mô hình thêm nếu có), trả về (kết quả gốc, danh sách vật đã chia vùng + ước lượng khoảng cách).
    Chế độ đi đường: YOLO gốc + mô hình tự train đi đường + gạch dẫn đường + mô hình phụ (cửa, cầu thang...).
    Chế độ đồ vật (obj_mode): YOLO gốc + mô hình đồ vật (tiền, chìa khóa...) + mô hình phụ (đồ dùng hằng ngày)."""
    width, height = img.size
    focal = FOCAL_PX_AT_640 * (width / 640.0)
    result = model.predict(img, conf=CONF_THRESHOLD, imgsz=IMG_SIZE, verbose=False)[0]
    dets = _collect(result, model.names, width, height, focal, "main", img, obj_mode)

    if obj_mode:
        # agnostic_nms: một tờ tiền chỉ ra một mệnh giá (không bị đoán thành cả 10 nghìn lẫn 100 nghìn)
        others = ((dovat_model, DOVAT_CONF, "dovat", {"agnostic_nms": True}), (extra_model, OBJ_EXTRA_CONF, "extra", {}))
    else:
        others = ((custom_model, CUSTOM_CONF, "custom", {}), (loidi_model, LOIDI_CONF, "loidi", {}),
                  (extra_model, EXTRA_CONF, "extra", {}))
    used = False
    for m, conf, src, kw in others:
        if m is None:
            continue
        used = True
        try:
            r2 = m.predict(img, conf=conf, imgsz=IMG_SIZE, verbose=False, **kw)[0]
            dets += _collect(r2, m.names, width, height, focal, src, img, obj_mode)
        except Exception as e:
            print(f"[!] Mô hình {src} lỗi, bỏ qua lần này: {e}")
    if used:
        dets = dedup(dets)
    return result, dets


def sharpness(img):
    """Độ nét của ảnh: phương sai Laplacian trên ảnh xám thu về rộng 640 px. Lỗi thì trả về None."""
    try:
        import cv2
        import numpy as np
        g = img.convert("L")
        w, h = g.size
        if w != 640:
            g = g.resize((640, max(1, round(h * 640 / w))))
        return float(cv2.Laplacian(np.asarray(g, dtype=np.uint8), cv2.CV_64F).var())
    except Exception as e:
        print(f"[i] Không đo được độ nét: {e}")
        return None


def blur_filter(img, dets):
    """Ảnh nhòe (cầm quá sát, rung tay, mất nét) dễ làm mô hình đoán bậy -> chỉ giữ vật rất chắc chắn.
    Trả về (dets đã lọc, có_nhòe, độ_nét)."""
    sharp = sharpness(img)
    if sharp is None or sharp >= BLUR_MIN:
        return dets, False, sharp
    kept = [d for d in dets if d["conf"] >= BLUR_CONF]
    print(f"[i] Ảnh nhòe (độ nét {sharp:.1f} < {BLUR_MIN:.0f}) -> chỉ giữ vật tin cậy từ {BLUR_CONF:.2f}: "
          f"{len(kept)}/{len(dets)}")
    return kept, True, sharp


def join_vi(parts):
    """["A", "B", "C"] -> "A, B và C"; sau một cụm có khoảng cách thì dùng ", và" cho rõ."""
    out = parts[0]
    for k, p in enumerate(parts[1:], 1):
        if "," in parts[k - 1]:
            out += ", và " + p
        else:
            out += (" và " if k == len(parts) - 1 else ", ") + p
    return out


def analyze(dets, sensors):
    """dets: danh sách vật thể; sensors: {'left'|'front'|'right': mét hoặc None}.
    Đọc theo thứ tự phía trước -> bên trái -> bên phải. Chỉ phía trước (có siêu âm) mới đọc khoảng cách,
    và khoảng cách đó lấy từ siêu âm; ước lượng của camera chỉ dùng để bỏ vật ở quá xa và xếp thứ tự, không đọc ra.
    Trả về (câu_nói, khẩn_cấp, danh_sách_vật, gợi_ý_rung)."""
    groups = {}
    sensor_used = {z: False for z in ZONE_TEXT}

    for d in dets:
        zone = d["zone"]
        spoken = None                     # khoảng cách sẽ đọc ra (chỉ từ siêu âm, chỉ ở DISTANCE_ZONES)
        if zone in DISTANCE_ZONES and not d.get("no_sensor"):
            dist, used = fuse(sensors.get(zone), d["cam_m"])
            if used:
                spoken = dist
                sensor_used[zone] = True
        rough = spoken if spoken is not None else d["cam_m"]
        if rough is not None and rough > MAX_RANGE_M:
            continue                      # quá xa: bỏ qua
        g = groups.setdefault((zone, d["name"]), {"n": 0, "spoken": [], "rough": []})
        g["n"] += 1
        if spoken is not None:
            g["spoken"].append(spoken)
        if rough is not None:
            g["rough"].append(rough)

    items = []
    for (zone, name), g in groups.items():
        dist = min(g["spoken"]) if g["spoken"] else None
        rough = min(g["rough"]) if g["rough"] else None
        phrase = name if g["n"] == 1 or name in UNCOUNTED_NAMES else f"{g['n']} {name}"
        dtxt = distance_text(dist)
        if dtxt:
            phrase += (", gần nhất " if g["n"] > 1 else ", ") + dtxt
        items.append({"zone": zone, "name": name, "dist": dist, "rough": rough, "phrase": phrase})

    # Siêu âm thấy vật gần mà YOLO không giải thích được (cột, tường, bậc...) -> báo "vật cản"
    for zone, label in ZONE_TEXT.items():
        s = sensors.get(zone)
        if zone in DISTANCE_ZONES and s is not None and s <= SENSOR_ALERT_M and not sensor_used[zone]:
            items.append({"zone": zone, "name": "vật cản", "dist": s, "rough": s,
                          "phrase": f"vật cản, {distance_text(s)}"})
    if not items:
        return "", False, [], None

    def rank(i):                          # trong cùng một hướng: rất gần -> đèn/vạch/chỗ sụt chân -> gần hơn
        d = i["dist"]
        if d is not None and d < URGENT_M:
            return (0, d)
        r = d if d is not None else (i["rough"] if i["rough"] is not None else 99.0)
        return (1 if i["name"] in PRIORITY_NAMES else 2, r)

    by_zone = {z: sorted((i for i in items if i["zone"] == z), key=rank) for z in READ_ORDER}
    chosen = []
    for z in READ_ORDER:                  # mỗi hướng có vật thì được đọc ít nhất vật quan trọng nhất
        if by_zone[z] and len(chosen) < MAX_ANNOUNCE:
            chosen.append(by_zone[z].pop(0))
    for z in READ_ORDER:                  # còn chỗ thì đọc thêm, vẫn theo thứ tự trước -> trái -> phải
        while by_zone[z] and len(chosen) < MAX_ANNOUNCE:
            chosen.append(by_zone[z].pop(0))
    pos = {z: k for k, z in enumerate(READ_ORDER)}
    chosen.sort(key=lambda i: (pos[i["zone"]], rank(i)))

    urgent = any(i["dist"] is not None and i["dist"] < URGENT_M for i in chosen)
    sentences = []                        # mỗi hướng một câu: "Bên trái có chậu cây và cái cây"
    for z in READ_ORDER:
        ps = [i["phrase"] for i in chosen if i["zone"] == z]
        if ps:
            sentences.append(f"{ZONE_TEXT[z]} có {join_vi(ps)}")
    text = ". ".join(sentences)
    if urgent:
        text = "Cẩn thận. " + text
    objects = [{"zone": i["zone"], "name": i["name"],
                "dist_m": None if i["dist"] is None else round(i["dist"], 2)} for i in chosen]
    haptic = {"zone": chosen[0]["zone"], "level": haptic_level(chosen[0]["dist"])}
    return text, urgent, objects, haptic


def analyze_objects(dets, size):
    """Chế độ đồ vật. dets: danh sách vật; size: (rộng, cao) của ảnh.
    Trả về (câu_nói, danh_sách_đồ_vật, tiền) với tiền = {"notes": {mệnh_giá: số_tờ}, "total": tổng} hoặc None."""
    width, height = size
    notes, groups = {}, {}
    for d in dets:
        if d["name"] in OBJ_SKIP:
            continue
        v = money_value(d["label_en"]) if d.get("src") == "dovat" else None
        if v:
            notes[v] = notes.get(v, 0) + 1
            continue
        x1, y1, x2, y2 = d["box"]
        area = max(0.0, x2 - x1) * max(0.0, y2 - y1) / float(max(1, width * height))
        g = groups.setdefault(d["name"], {"n": 0, "area": 0.0, "zones": set()})
        g["n"] += 1
        g["area"] = max(g["area"], area)
        g["zones"].add(d["zone"])

    parts, money = [], None
    if notes:
        total = sum(v * n for v, n in notes.items())
        money = {"notes": dict(sorted(notes.items(), reverse=True)), "total": total}
        if sum(notes.values()) == 1:
            parts.append(f"Tờ {money_words(total)} đồng")
        else:
            desc = ", ".join(f"{n} tờ {money_words(v)}" for v, n in sorted(notes.items(), reverse=True))
            parts.append(f"{desc}. Tổng cộng {money_words(total)} đồng")

    # vật to nhất trong ảnh (thường là vật đang cầm, gần camera nhất) đọc trước
    ranked = sorted(groups.items(), key=lambda kv: -kv[1]["area"])[:OBJ_MAX_ITEMS]
    objects = []
    words = []
    for name, g in ranked:
        zone = next(iter(g["zones"])) if len(g["zones"]) == 1 else "front"
        label = name if g["n"] == 1 else f"{g['n']} {name}"   # chỉ đọc tên (và số lượng), không hướng
        words.append(label)
        objects.append({"name": name, "count": g["n"], "zone": zone})
    if words:
        w = ", ".join(words)
        parts.append(w[:1].upper() + w[1:])
    return ". ".join(parts), objects, money


# ===================== GIỌNG NÓI =====================
speech_queue = queue.Queue()
_last = {"text": "", "time": 0.0}
_last_lock = threading.Lock()


def tts_file(text):
    """gTTS có bộ nhớ đệm: câu đã đọc rồi thì phát ngay, không cần Internet."""
    path = os.path.join(TTS_CACHE, hashlib.md5(text.encode("utf-8")).hexdigest() + ".mp3")
    if not os.path.exists(path):
        tmp = path + ".tmp"
        gTTS(text=text, lang="vi").save(tmp)
        os.replace(tmp, path)
    return path


# ---- Âm thanh cho loa trên gậy ----
CANE_FILE_RE = re.compile(r"^[0-9a-f]{32}\.wav$")
_cane_texts = {}                    # tên file WAV -> câu, để gậy tải về hoặc nhờ laptop đọc lại
_cane_lock = threading.Lock()


def pcm_to_wav16k(samples, freq, path):
    """Mẫu âm thanh (1 hoặc 2 kênh, tần số bất kỳ) -> WAV 16 bit, 1 kênh, CANE_RATE Hz.
    Cắt khoảng lặng đầu/cuối, chuẩn hóa âm lượng (khuếch tối đa 4 lần)."""
    a = np.asarray(samples, dtype=np.float32)
    if a.ndim == 2:
        a = a.mean(axis=1)
    if a.size and freq != CANE_RATE:
        n_out = max(1, int(round(a.size * CANE_RATE / float(freq))))
        a = np.interp(np.linspace(0, a.size - 1, n_out), np.arange(a.size), a).astype(np.float32)
    peak = float(np.abs(a).max()) if a.size else 0.0
    if peak > 0:
        loud = np.nonzero(np.abs(a) > 0.02 * peak)[0]
        pad = int(0.05 * CANE_RATE)
        a = a[max(0, loud[0] - pad): loud[-1] + pad + 1]
        a = a * min(4.0, 0.9 * 32767.0 / peak)
    data = np.clip(np.round(a), -32768, 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(CANE_RATE)
        w.writeframes(data.tobytes())
    return data.size


def mp3_to_wav16k(mp3_path, wav_path):
    """Giải mã MP3 của gTTS bằng pygame (không cần cài thêm gì) rồi đổi sang WAV cho loa gậy."""
    from pygame import sndarray
    snd = pygame.mixer.Sound(mp3_path)
    pcm_to_wav16k(sndarray.array(snd), pygame.mixer.get_init()[0], wav_path)


def cane_name(text):
    """Ghi nhận câu cần đọc trên loa gậy, trả về tên file WAV (file được tạo khi gậy tải về)."""
    name = hashlib.md5(text.encode("utf-8")).hexdigest() + ".wav"
    with _cane_lock:
        _cane_texts.pop(name, None)
        _cane_texts[name] = text
        while len(_cane_texts) > 200:
            _cane_texts.pop(next(iter(_cane_texts)))
    return name


def cane_wav_path(name):
    """Đường dẫn file WAV (tạo nếu chưa có). None nếu tên lạ."""
    if not CANE_FILE_RE.match(name or ""):
        return None
    path = os.path.join(TTS_CACHE, name)
    if not os.path.exists(path):
        text = _cane_texts.get(name)
        if not text:
            return None
        tmp = f"{path}.{threading.get_ident()}.tmp"
        mp3_to_wav16k(tts_file(text), tmp)
        os.replace(tmp, path)
    return path


def speech_worker():
    """Một luồng duy nhất phát âm thanh -> không bao giờ đọc chồng nhau."""
    while True:
        text, urgent, created = speech_queue.get()
        if not urgent and time.time() - created > MAX_SPEECH_AGE_S:
            continue
        try:
            print(f"[Loa] {text}")
            pygame.mixer.music.load(tts_file(text))
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                time.sleep(0.05)
        except Exception as e:
            print(f"[!] Lỗi phát âm thanh: {e}")


def say(text, urgent, on_demand=False):
    """on_demand=True (bấm nút): luôn đọc, không áp dụng chống đọc lặp, và ngắt câu đang đọc dở."""
    now = time.time()
    with _last_lock:
        if not on_demand:
            cooldown = URGENT_COOLDOWN_S if urgent else REPEAT_COOLDOWN_S
            if text == _last["text"] and now - _last["time"] < cooldown:
                return
        _last["text"], _last["time"] = text, now
    while not speech_queue.empty():       # chỉ giữ câu mới nhất
        try:
            speech_queue.get_nowait()
        except queue.Empty:
            break
    if urgent or on_demand:
        pygame.mixer.music.stop()         # ngắt câu đang đọc: báo nguy hiểm hoặc trả lời lần bấm mới
    speech_queue.put((text, urgent or on_demand, now))   # trả lời lần bấm không bị coi là "quá cũ"


def announce(text, urgent, on_demand, clear=None):
    """Quyết định đọc gì. Chế độ bấm nút thì lúc nào cũng phải có câu trả lời (clear: câu đọc khi không thấy gì)."""
    clear = clear or CLEAR_TEXT
    if text:
        print(f"[+] CẢNH BÁO{' KHẨN' if urgent else ''}: {text}")
        say(text, urgent, on_demand)
    elif on_demand:
        print(f"[i] {clear}")
        say(clear, False, True)
    else:
        print("[i] An toàn. Không có vật cản.")


def archive_name(obj_mode):
    """Tên file lưu trữ cho lần chụp này: 013512_042_duong.jpg (giờ phút giây_mili giây_chế độ)."""
    now = time.time()
    return time.strftime("%H%M%S", time.localtime(now)) + f"_{int(now * 1000) % 1000:03d}_" + ("dovat" if obj_mode else "duong") + ".jpg"


def archive_dir(annotated=False):
    d = os.path.join(ALL_IMAGES_DIR, time.strftime("%Y-%m-%d"))
    if annotated:
        d = os.path.join(d, "khung")
    os.makedirs(d, exist_ok=True)
    return d


def archive_raw(data, name):
    """Chép ảnh gốc vào thư mục lưu trữ theo ngày. Lỗi ghi file không làm hỏng yêu cầu của gậy."""
    try:
        path = os.path.join(archive_dir(), name)
        with open(path, "wb") as f:
            f.write(data)
        return path
    except Exception as e:
        print(f"[i] Không lưu được ảnh vào {ALL_IMAGES_DIR}: {e}")
        return None


def save_annotated(result, dets=(), arch_name=None):
    """Lưu ảnh có khung của những vật sẽ được đọc, để bạn xem AI đang 'nhìn' thấy gì.
    Xanh lá: mô hình chính, cam: mô hình phụ, tím: mô hình tự train đi đường, vàng: mô hình đồ vật,
    xanh dương: mô hình gạch dẫn đường.
    Vật bị bỏ qua (chưa đủ chắc) không vẽ."""
    try:
        import cv2
        img = result.orig_img.copy()
        colors = {"main": (60, 200, 60), "extra": (0, 165, 255), "custom": (255, 0, 255), "dovat": (0, 230, 255),
                  "loidi": (255, 144, 30)}
        for d in dets:
            c = colors.get(d.get("src"), (200, 200, 200))
            x1, y1, x2, y2 = (int(v) for v in d["box"])
            cv2.rectangle(img, (x1, y1), (x2, y2), c, 2)
            cv2.putText(img, f"{d['label_en']} {d['conf']:.2f}", (x1 + 3, max(14, y1 + 16)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, c, 1, cv2.LINE_AA)
        cv2.imwrite(ANNOTATED_PATH, img)
        if arch_name and SAVE_ALL_ANNOTATED:
            cv2.imwrite(os.path.join(archive_dir(annotated=True), arch_name), img)
    except Exception as e:
        print(f"[i] Không lưu được ảnh chú thích: {e}")


# ===================== API =====================
def key_denied():
    """Trả về phản hồi 403 nếu yêu cầu không kèm đúng mã bí mật của gậy, ngược lại None."""
    if not CANE_KEY:
        return None
    got = (request.headers.get("X-Cane-Key", "") or "").strip()
    if hmac.compare_digest(got.encode("utf-8"), CANE_KEY.encode("utf-8")):
        return None
    print("[!] Từ chối một yêu cầu không có mã bí mật của gậy")
    return jsonify(status="error", message="sai mã gậy"), 403


@app.route("/upload", methods=["POST"])
def upload_image():
    denied = key_denied()
    if denied:
        return denied
    data = request.get_data()
    if not data:
        return jsonify(status="error", message="không có ảnh"), 400
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception as e:
        print(f"[!] Ảnh lỗi (có thể bị cắt giữa chừng): {e}")
        return jsonify(status="error", message="ảnh không hợp lệ"), 400

    with open(RAW_PATH, "wb") as f:
        f.write(data)

    sensors = {
        "left": parse_cm(request.headers.get("X-Dist-Left")),
        "front": parse_cm(request.headers.get("X-Dist-Front") or request.headers.get("X-Distance-CM")),
        "right": parse_cm(request.headers.get("X-Dist-Right")),
    }

    mode = request.headers.get("X-Mode", "").strip().lower()
    obj_mode = mode in ("dovat", "object", "objects")   # giữ nút chụp ~1 giây: nhận diện đồ vật
    on_demand = mode == "button" or obj_mode
    to_cane = request.headers.get("X-Speaker", "").strip().lower() == "cane"   # đang giữ nút loa trên gậy
    arch_name = archive_name(obj_mode) if SAVE_ALL_IMAGES else None
    arch_path = archive_raw(data, arch_name) if arch_name else None

    t0 = time.time()
    result, dets = detect(img, obj_mode)
    dets, blurry, sharp = blur_filter(img, dets)
    money = None
    if obj_mode:
        text, objects, money = analyze_objects(dets, img.size)
        urgent, haptic, clear = False, None, OBJ_CLEAR_TEXT
        if blurry and not text:
            text = OBJ_BLUR_TEXT
    else:
        text, urgent, objects, haptic = analyze(dets, sensors)
        clear = CLEAR_TEXT
        if blurry and not text and on_demand:
            text = BLUR_TEXT
    ms = int((time.time() - t0) * 1000)
    save_annotated(result, dets, arch_name if arch_path else None)

    shown = {k: (None if v is None else round(v, 2)) for k, v in sensors.items()}
    sharp_txt = "-" if sharp is None else f"{sharp:.0f}"
    head = "ĐỒ VẬT | " if obj_mode else ("BẤM NÚT | " if on_demand else "")
    heap_txt = request.headers.get("X-Heap", "")
    print(f"[i] {head}siêu âm(m)={shown} | độ nét={sharp_txt} | xử lý {ms} ms"
          + (f" | RAM gậy {int(heap_txt) // 1024} KB" if heap_txt.isdigit() else "")
          + (f" | lưu {arch_path}" if arch_path else ""))
    audio = None
    speak = text or (clear if on_demand else "")
    if to_cane and speak:
        audio = "/tts/" + cane_name(speak)          # gậy tự tải về và đọc trên loa gậy
        print(f"[+] CẢNH BÁO{' KHẨN' if urgent else ''} (loa gậy): {speak}")
    else:
        announce(text, urgent, on_demand, clear)

    return jsonify(status="success", alert=text, urgent=urgent, mode="dovat" if obj_mode else "duong",
                   objects=objects, money=money, haptic=haptic, ms=ms, blurry=blurry, audio=audio), 200


@app.route("/tts/<name>", methods=["GET"])
def cane_audio(name):
    """Gậy tải câu cảnh báo dạng WAV 16 kHz để đọc trên loa gậy."""
    denied = key_denied()
    if denied:
        return denied
    try:
        path = cane_wav_path(name)
    except Exception as e:
        print(f"[!] Không tạo được âm thanh cho loa gậy: {e}")
        return jsonify(status="error", message="không tạo được âm thanh"), 500
    if path is None:
        return jsonify(status="error", message="không có câu này"), 404
    return send_from_directory(os.path.abspath(TTS_CACHE), name, mimetype="audio/wav")


@app.route("/replay/<name>", methods=["GET"])
def replay(name):
    """Loa gậy không đọc được (mất WiFi giữa chừng, lỗi loa...) -> laptop đọc thay."""
    denied = key_denied()
    if denied:
        return denied
    text = _cane_texts.get(name)
    if not text:
        return jsonify(status="error", message="không có câu này"), 404
    print(f"[i] Loa gậy không đọc được -> đọc trên laptop: {text}")
    say(text, False, True)
    return jsonify(status="success"), 200


# ===================== CẢNH BÁO TÉ NGÃ (MPU6050 trên gậy) =====================
# Gậy nằm ngang dưới đất liên tục 10 giây -> gậy gửi "suspect" (hỏi người dùng). Không ai bấm nút
# trong 15 giây -> "alarm", gậy gửi lại mỗi 20 giây cho tới khi có người bấm nút -> "cancel".
FALL_TEXTS = {
    "suspect": "Gậy đang nằm dưới đất. Bạn có bị ngã không? Nếu không sao, hãy bấm nút trên gậy.",
    "alarm": "Cảnh báo! Cảnh báo! Người dùng gậy có thể đã bị ngã, cần người giúp đỡ ngay!",
    "cancel": "Đã hủy cảnh báo ngã.",
}
FALL_LOG = "nhat_ky_nga.txt"


@app.route("/fall", methods=["POST"])
def fall_event():
    denied = key_denied()
    if denied:
        return denied
    kind = request.headers.get("X-Fall", "").strip().lower()
    text = FALL_TEXTS.get(kind)
    if text is None:
        return jsonify(status="error", message="X-Fall phải là suspect, alarm hoặc cancel"), 400
    to_cane = request.headers.get("X-Speaker", "").strip().lower() == "cane"
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[NGÃ] {stamp} {kind}{' (loa gậy)' if to_cane else ''}: {text}")
    try:
        with open(FALL_LOG, "a", encoding="utf-8") as f:
            f.write(f"{stamp}\t{kind}\t{request.remote_addr}\n")
    except Exception as e:
        print(f"[!] Không ghi được {FALL_LOG}: {e}")
    if to_cane:                              # gậy tự tải câu này về đọc trên loa gậy
        return jsonify(status="success", kind=kind, text=text, audio="/tts/" + cane_name(text)), 200
    say(text, kind != "cancel", True)       # luôn đọc ngay, ngắt câu đang đọc dở
    return jsonify(status="success", kind=kind, text=text, audio=None), 200


# ===================== CHẨN ĐOÁN KHI GẬY CHẠY PIN =====================
# Mỗi lần khởi động, gậy gửi về: vì sao khởi động lại, lần trước đang làm bước nào, đã chạy bao lâu, RAM còn trống.
DIAG_LOG = "nhat_ky_chan_doan.txt"
RESET_VI = {
    "brownout": "SỤT ÁP NGUỒN (pin / hộp pin / mạch tăng áp không giữ nổi điện áp)",
    "panic": "LỖI PHẦN MỀM (crash)",
    "task_wdt": "BỊ TREO quá lâu, tự khởi động lại",
    "int_wdt": "BỊ TREO (ngắt), tự khởi động lại",
    "wdt": "BỊ TREO, tự khởi động lại",
    "poweron": "bật nguồn / nút RESET",
    "ext": "nút RESET",
    "sw": "vừa nạp code",
    "deepsleep": "thức dậy từ chế độ ngủ",
    "other": "không rõ",
}
STEP_VI = {
    "idle": "đang chờ, không làm gì",
    "boot": "đang khởi động",
    "cam_on": "đang BẬT CAMERA",
    "capture": "đang CHỤP ẢNH",
    "send": "đang GỬI ẢNH qua WiFi",
    "audio_get": "đang TẢI TIẾNG ĐỌC từ laptop",
    "audio_play": "đang ĐỌC TRÊN LOA",
    "fall_send": "đang BÁO TÉ NGÃ",
}
ABNORMAL_RESETS = ("brownout", "panic", "task_wdt", "int_wdt", "wdt")


def _int_header(name, default=0):
    try:
        return int(request.headers.get(name, default))
    except (TypeError, ValueError):
        return default


@app.route("/diag", methods=["POST"])
def diag_event():
    denied = key_denied()
    if denied:
        return denied
    reset = request.headers.get("X-Reset", "other").strip().lower()
    step = request.headers.get("X-Last-Step", "idle").strip().lower()
    up, heap = _int_header("X-Last-Uptime"), _int_header("X-Last-Heap")
    presses, boots = _int_header("X-Presses"), _int_header("X-Boots")
    heap_now, rssi = _int_header("X-Heap"), _int_header("X-Rssi")
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    why = RESET_VI.get(reset, reset)
    if reset in ABNORMAL_RESETS:
        msg = (f"Gậy vừa khởi động lại do {why}, lúc {STEP_VI.get(step, step)} "
               f"(đã chạy {up} s, bấm chụp {presses} lần, RAM trống {heap // 1024} KB)")
        if boots > 1:
            msg += f" – bất thường lần thứ {boots} liên tiếp"
        print("\n" + "=" * 70 + f"\n[CHẨN ĐOÁN] {stamp} {msg}")
        if reset == "brownout":
            print("   -> Nguồn yếu đúng lúc trên: kiểm tra pin, lò xo/dây hộp pin, mạch tăng áp.")
        elif reset in ("task_wdt", "int_wdt", "wdt"):
            print("   -> Gậy kẹt ở bước trên hơn 45 giây (mạng chậm, camera hoặc loa bị kẹt).")
        else:
            print("   -> Lỗi phần mềm: chụp màn hình dòng này gửi lại để sửa code.")
        print("=" * 70)
    else:
        print(f"[CHẨN ĐOÁN] {stamp} Gậy khởi động bình thường ({why}). RAM trống {heap_now // 1024} KB, WiFi {rssi} dBm")
    try:
        with open(DIAG_LOG, "a", encoding="utf-8") as f:
            f.write(f"{stamp}\t{reset}\t{step}\tchay={up}s\tbam={presses}\tram={heap}\tlan={boots}\twifi={rssi}dBm\n")
    except Exception as e:
        print(f"[!] Không ghi được {DIAG_LOG}: {e}")
    return jsonify(status="success"), 200


if __name__ == "__main__":
    import numpy as np
    print("[*] Khởi động mô hình (chạy thử 1 ảnh trống)...")
    model.predict(np.zeros((480, 640, 3), dtype=np.uint8), imgsz=IMG_SIZE, verbose=False)
    if custom_model is not None:
        custom_model.predict(np.zeros((480, 640, 3), dtype=np.uint8), imgsz=IMG_SIZE, verbose=False)
        print(f"[*] Dùng thêm mô hình tự train {CUSTOM_MODEL_NAME}: {', '.join(sorted(set(CUSTOM_LABELS.values())))}")
    if loidi_model is not None:
        loidi_model.predict(np.zeros((480, 640, 3), dtype=np.uint8), imgsz=IMG_SIZE, verbose=False)
        print(f"[*] Dùng thêm mô hình gạch dẫn đường {LOIDI_MODEL_NAME}")
    if extra_model is not None:
        extra_model.predict(np.zeros((480, 640, 3), dtype=np.uint8), imgsz=IMG_SIZE, verbose=False)
        print(f"[*] Dùng thêm mô hình phụ {EXTRA_MODEL_NAME}: nhận thêm {len(set(EXTRA_LABELS.values()))} loại vật (cửa, cầu thang, cây, cột đèn...)"
              f" và {len(set(EVERYDAY_LABELS.values()))} loại đồ dùng hằng ngày ở chế độ đồ vật")
    if dovat_model is not None:
        dovat_model.predict(np.zeros((480, 640, 3), dtype=np.uint8), imgsz=IMG_SIZE, verbose=False)
        _ten = sorted({dovat_name(n) or n for n in dovat_model.names.values() if not money_value(n)})
        _tien = sum(1 for n in dovat_model.names.values() if money_value(n))
        print(f"[*] Dùng thêm mô hình đồ vật {DOVAT_MODEL_NAME} ({len(dovat_model.names)} loại): "
              f"tiền Việt Nam {_tien} mệnh giá, {', '.join(_ten)}")
    else:
        print(f"[i] Chưa có {DOVAT_MODEL_NAME}: chế độ đồ vật vẫn chạy, nhưng chưa nhận ra tiền, chìa khóa, ví, thuốc")
    print("[*] Bấm nhanh nút trên gậy: dò đường. Giữ nút khoảng 1 giây (rung 3 nhịp): nhận diện đồ vật, đếm tiền.")
    print(f"[*] Cảnh báo té ngã từ gậy (MPU6050): đọc to trên laptop, ghi vào {FALL_LOG}")
    threading.Thread(target=speech_worker, daemon=True).start()
    print(f"[*] Mã bí mật của gậy: {'BẬT (chỉ nhận yêu cầu từ gậy có đúng mã)' if CANE_KEY else 'TẮT'}")
    if os.name == "nt":   # giữ laptop không tự ngủ khi server đang chạy (gậy ở xa vẫn gửi ảnh về được); màn hình vẫn tắt được
        try:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
            print("[*] Đã giữ laptop không tự ngủ trong lúc server chạy (gập máy vẫn có thể ngủ, tùy cài đặt nắp máy)")
        except Exception as e:
            print(f"[!] Không giữ được laptop thức: {e}")
    print("[*] Server Gậy Thông Minh v2 đang chạy tại port 5000...")
    app.run(host="0.0.0.0", port=5000, threaded=True)
