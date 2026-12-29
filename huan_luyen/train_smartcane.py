# -*- coding: utf-8 -*-
"""
TRAIN MÔ HÌNH RIÊNG CHO GẬY THÔNG MINH  ->  smartcane_vn.pt
Chạy bằng cách bấm đúp train.bat (nhớ TẮT cửa sổ server trước).

Các bước tự động:
  1. Nếu máy có card NVIDIA mà PyTorch đang là bản chỉ chạy CPU -> tự cài bản PyTorch dùng GPU.
  2. Tải các bộ ảnh đã gán nhãn công khai trên Roboflow Universe (cần mã API miễn phí trong roboflow_key.txt).
  3. Gộp lại thành 13 lớp chung, chia phần train / kiểm tra.
  4. Train YOLOv8, chép mô hình tốt nhất thành smartcane_vn.pt cạnh server. Server tự dùng ở lần chạy sau.

Bị ngắt giữa chừng (mất điện, tắt cửa sổ): chạy lại train.bat, ảnh đã tải được giữ, train chạy tiếp từ chỗ dừng.
Muốn train lại từ đầu: chạy  train.bat --moi
Mọi thứ in ra màn hình cũng được ghi vào train_log.txt.

MÔ HÌNH ĐỒ VẬT (smartcane_dovat.pt): chạy với  --dovat  hoặc đặt biến môi trường SMARTCANE_PROFILE=dovat
(notebook kaggle_train_dovat.ipynb đã đặt sẵn). 25 loại: tiền Việt Nam theo 9 mệnh giá, chìa khóa, ví, thuốc,
mũ bảo hiểm, kính, tai nghe, đồ sạc, sạc dự phòng, điều khiển, đồng hồ đeo tay, thẻ, bút, ổ cắm, công tắc, giày, dép.
Mô hình nền YOLO11m (to hơn, chính xác hơn); SMARTCANE_HOURS = số giờ train tối đa (Kaggle: 8.5).

MÔ HÌNH GẠCH DẪN ĐƯỜNG (smartcane_loidi.pt): chạy với  --loidi  hoặc SMARTCANE_PROFILE=loidi
(notebook kaggle_train_loidi.ipynb đã đặt sẵn). 1 loại: tactile_paving = gạch dẫn đường cho người khiếm thị.
"""
import datetime
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = os.path.join(ROOT, "roboflow_key.txt")
# Trên Colab: ảnh để ở ổ máy ảo cho nhanh, kết quả train để trên Google Drive để mất kết nối vẫn train tiếp được
# (thư mục ảnh DATA_DIR, tên mô hình OUT_MODEL... đặt trong use_profile() bên dưới)
RUNS_DIR = os.environ.get("SMARTCANE_RUNS_DIR") or os.path.join(ROOT, "runs_train")
LOG_FILE = os.path.join(ROOT, "train_log.txt")
GPU_FLAG = os.path.join(ROOT, ".gpu_khong_chay")   # (file .gpu_cai_khong_duoc của bản cũ được bỏ qua)
API = "https://api.roboflow.com"

# 13 lớp của mô hình. Server đọc tên tiếng Việt theo đúng các tên này (CUSTOM_LABELS) -> đừng đổi thứ tự.
CLASSES_VN = [
    "crosswalk", "ped_light_red", "ped_light_green", "traffic_cone", "barrier",
    "stairs_up", "stairs_down", "pothole", "manhole_open",
    "door_open", "door_closed", "door_handle", "utility_pole",
]

# Bộ ảnh công khai trên Roboflow Universe: (workspace, project, loại, mặc định cho tên lớp mơ hồ).
# Mặc định có thể là 1 bảng {tên lớp gốc: lớp của mình} khi bộ gốc đặt tên lớp bằng số.
# Bộ nào không tải được (đã bị xóa, chuyển riêng tư, không phải bộ phát hiện vật) thì tự bỏ qua.
# (13/11/2026: bỏ 5 bộ không còn tải được hoặc không phải bộ phát hiện vật; thêm bộ cho rào chắn, cửa, cầu thang.)
DATASETS_VN = [
    ("zebradetection", "zebra_crossing_detection", "crosswalk", None),
    ("firsttry-ekt4d", "crosswalkai-zebracrossing", "crosswalk", None),
    ("pedestrian-traffic-lights-classification", "ptl-rdoud", "ped_light", None),
    ("imagelable-a", "pedestrian-traffic-lights", "ped_light", None),
    ("robotica-xftin", "traffic-cones-4laxg", "cone_barrier", None),
    ("barricade-detection", "barrier-gjg4c", "cone_barrier", None),
    ("barricade-detection", "barricade-detection-ucmpe", "cone_barrier", None),
    ("sid-klalj", "barricade-detection", "cone_barrier", None),
    ("abhiyaan", "barricade-detection-lyr93", "cone_barrier", None),
    ("stairs-blind", "up_down_stairs", "stairs", None),
    ("stairs-blind", "stairs_detection-9av4i", "stairs", None),
    ("blindassist", "stairs-for-blind", "stairs", None),
    # bộ này đặt tên lớp là 0/1/2; đã xem ảnh: 0 = ổ gà, 1 = vết nứt (bỏ), 2 = hố ga hở
    ("potholecnn", "pothole-cracks-open_manhole", "road", {"0": "pothole", "1": None, "2": "manhole_open"}),
    ("aibased-solution-for-realtime-detection-of-road-anomalies-d6eay", "open-manholes", "road", "manhole_open"),
    ("done", "potholes-detection-7lpcp", "road", None),
    ("open-closed-doors-detection", "open-closed-door-detection-2", "door", None),
    ("openclose-door-dataset", "open-close-door-detection", "door", None),
    ("object-detection-dd0tg", "door-open-close-detection", "door", None),
    ("lds8chapter10hang-le", "object-detection_door_close-vs-door_open", "door", None),
    ("uaeu", "door-and-handles-detection", "door", None),
    ("chetan-gupta", "electric-pole-detection", "pole", "utility_pole"),     # chỉ có 1 lớp tên "object" = cột điện
    ("electricpoles", "electric-pole-detection-1-class", "pole", None),
]

# ---- Mô hình ĐỒ VẬT: những thứ YOLO gốc (80 loại) và Open Images (601 loại) không có ----
# Server đọc tên theo đúng các tên này (money_<mệnh giá> -> "tờ 50 nghìn", DOVAT_LABELS) -> đừng đổi.
DENOMS = (1000, 2000, 5000, 10000, 20000, 50000, 100000, 200000, 500000)
NEW_ITEMS = ["helmet", "glasses", "earphones", "charger", "power_bank", "remote", "watch", "card", "pen",
             "outlet", "light_switch", "shoe", "sandal"]
CLASSES_DOVAT = [f"money_{v}" for v in DENOMS] + ["keys", "wallet", "medicine"] + NEW_ITEMS

# Tên lớp tiền của các bộ gốc rất lộn xộn ("50K", "50000", "050000", "50" (nghìn), "50.000đ"...): kind "money" tự đọc số.
# Bộ đặt tên lớp là 0, 1, 2... (chỉ số) thì không đoán được mệnh giá -> tự bỏ.
# Mặc định "keys"/"medicine"... = lớp có tên chung chung (vd. "box", "object") vẫn tính là vật đó.
DATASETS_DOVAT = [
    # tiền Việt Nam
    ("vietnam-banknote", "money-ilxtm", "money", None),
    ("minh-nht-nguyn-tn", "vietnam-money-recognize", "money", None),
    ("quan11", "vietnam-money-recognize-dy4cd", "money", None),
    ("cv-aal82", "vietnamese-currency-detector", "money", None),
    ("first-qkz37", "vietnamese-currency-lgi9i", "money", None),
    ("dominic287", "vnd_detection-tiizn", "money", None),
    ("team11", "vnd_detection", "money", None),
    ("thuong-9vmr8", "moneyvietnam", "money", None),
    ("thuong-9vmr8", "moneyclass-6s2vr", "money", None),
    ("tien-ljgmp", "tien2", "money", None),
    # chìa khóa
    ("ara-jurman", "keys-xpqk5", "keys", None),
    ("samples-x5zfd", "keys-jcx6v", "keys", None),
    ("python-jomkr", "key-detection-project", "keys", None),
    ("floreciendo", "keys-djqgd", "keys", None),
    ("keys-hqyfh", "keys_detection", "keys", None),
    ("ugv-c2f1z", "keys-cfm6r", "keys", None),
    ("keychain", "key_detector-frzkk", "keys", None),
    ("paz", "keychain-finder", "keys", None),
    # ví
    ("valuable-object-detection", "wallet-mjzrc", "wallet", None),
    ("minh-sang", "wallet-3t2j4", "wallet", None),
    ("pakin-aawdy", "wallet-hvr9e", "wallet", None),
    ("rsyd", "wallet_detection-ihzhk", "wallet", None),
    ("project-qysdi", "wallet-iiyy3", "wallet", None),
    ("supasins-workspace", "mobile-wallet", "items", None),          # ví + điện thoại (điện thoại bỏ)
    ("1-zohp6", "phone-wallet-detect", "items", None),
    ("fyp-pube6", "belonging-detection", "items", None),
    # thuốc: hộp, lọ, vỉ thuốc
    ("one4all", "medicineboxdetection-4yibx", "medicine", "medicine"),  # chỉ có 1 lớp tên "box" = hộp thuốc
    ("fernando-vela-rdnuo", "medicineboxes", "medicine", "medicine"),
    ("yaohe", "medicine-box-jdjcw", "medicine", "medicine"),
    ("work-hrt3r", "boxdrug", "medicine", "medicine"),
    ("lauder-object", "pill-bottle-detection-1isnp", "medicine", "medicine"),
    ("mandam", "pill-bottles-gtnpm", "medicine", "medicine"),
    ("sastra-qv7ma", "blister_pack_28th_aug_2023", "medicine", "medicine"),
    ("datapcbboard", "blister-pack-9t2sb", "medicine", "medicine"),
    ("nasta-workspace-wpfwq", "medicine-detection-sfupc", "medicine", None),
    ("teal-capper", "medication-detection-fgqw6", "medicine", None),
    # ---- 18/11/2026: thêm đồ dùng hằng ngày ----
    # bộ nhiều lớp: chỉ lấy lớp có trong danh sách (chìa khóa, sạc, tai nghe, điều khiển, đồng hồ, bút, thẻ...)
    ("household-detection-using-deep-learning", "household-object-detection", "items", None),
    ("maxim-porhun", "devices_dataset", "items", None),
    ("roboticsarms", "object-detection-using-ssd", "items", None),
    ("yolo-pyqox", "train-for-yolo", "items", None),
    ("ravi-e8hze", "netra-jshxx", "items", None),
    ("basic-model-ohjas", "lost-n-found-kiqop", "items", None),
    ("niranjan-dmfve", "indoor-object-detection-xd5l7", "items", None),
    ("itemseeker", "itemseeker-fuvvg", "items", None),
    ("ia-act", "my-first-project-3xogl", "items", None),
    ("hussein-olcjp", "hussein-rhofn", "items", None),
    ("bartmart", "product-detection-shj6n", "items", None),
    ("hoor-alghamdi", "arabic-py06e", "items", None),
    # đồ sạc
    ("saakshi-saigaonkar", "charger_dataset", "charger", None),
    ("yashs-workspace-qeaqs", "mobile-charger-detection", "charger", None),
    # ổ cắm điện, công tắc
    ("ferds2", "socket-and-switch-nieqa", "socket_switch", None),
    ("yolov5-power-socket-detection", "power-socket-detection-rofcv", "outlet", None),
    ("live-easy-media-amcjd", "electrical-outlet", "outlet", None),
    ("augmentation-jm9dz", "power-outlet-mfgrj", "outlet", None),
    ("augmentation-jm9dz", "light-switch-do2zh", "light_switch", None),
    ("fernando-dalai-aguilar-sanchez-rqni0", "switch-socket-detector", "socket_switch", None),
    # mũ bảo hiểm (bỏ lớp "không đội mũ")
    ("dendel-pino-27gsx", "motor-helmet-object-detection", "helmet", None),
    ("mapua-university", "motorcycle-helmet-detection-dataset", "helmet", None),
    ("data-science-173-msp9r", "motorcycle-helmet-detection", "helmet", None),
    ("projectt", "motorcycle-helmet-object-detection", "helmet", None),
    ("bnhs", "helmet-detection-pfoht", "helmet", None),
    # kính mắt
    ("salian-crizmar-e", "eyeglasses-detection-gpmhh", "glasses", None),
    ("it-3pwlf", "glasses-detection-v2", "glasses", None),
    ("dvaled-thesis", "eyeglasses", "glasses", None),
    ("cw-vnv8b", "eyeglasses-detection-agpnf", "glasses", None),
    ("objectdetectiontut", "spectacle-detection-whi30", "glasses", None),
    # tai nghe
    ("just-a-guy-bqxzq", "headphone-earphone-detection-v2", "earphones", None),
    ("jugaad-hwthv", "earphone-detection-fbkhf", "earphones", None),
    ("project-qysdi", "earbuds-vepar", "earphones", None),
    ("airpods-model", "earphone-detection-watyx", "earphones", None),
    # thẻ (ATM, căn cước)
    ("valuable-object-detection", "id-card-j6yzx", "card", None),
    ("karthik-b1wgt", "credit-card-object-detection", "card", None),
    ("big-oh-tech", "id-card-object-detection", "card", None),
    # bút
    ("diplom2024", "pen_pencils", "pen", None),
    ("ai-projects-kurhm", "pen-detection-ybgkd", "pen", None),
    ("drenaya", "pen-wjb09", "pen", None),
    # đồng hồ đeo tay
    ("vincent-y20l1", "watch-detection-ce95k", "watch", None),
    ("project-qysdi", "watch-cozrm", "watch", None),
    ("yoga-llbbb", "wristwatch-model-detection", "watch", None),
    # điều khiển ti vi, quạt, máy lạnh
    ("camera-ysgam", "remote-control-detection", "remote", None),
    ("remote-irjhf", "remote-control", "remote", None),
    ("tahsin", "tv-remote", "remote", None),
    # giày, dép
    ("something2", "socks-flipflops-sandals-shoes-belts", "footwear", None),
    ("kenesuuu", "shoe-boot-sandal", "footwear", None),
    ("first-b9hns", "shoes_slippers", "footwear", None),
    ("am-p", "sandals-sneakers-boots", "footwear", None),
    ("arjon-del-rosario", "sandals-fnnnf", "sandal", None),
    ("nurbanu", "mydata_slippers", "sandal", None),
]

# ---- Mô hình GẠCH DẪN ĐƯỜNG (tactile paving): 1 lớp, tách riêng để không phải train lại 13 lớp đi đường ----
# kind "tactile"     = chỉ lấy lớp có tên là gạch dẫn đường, lớp khác bỏ (ảnh không có gạch thành ảnh nền, dạy bớt báo nhầm)
# kind "tactile_all" = mọi lớp trong bộ đều là một kiểu gạch dẫn đường (thẳng, rẽ, dừng...)
CLASSES_LOIDI = ["tactile_paving"]
DATASETS_LOIDI = [
    ("axonix", "-pv2pi", "tactile", None),                                   # blind path
    ("project-fnwdv", "-yc00c", "tactile", None),                            # blindside
    ("dyplomatiki", "tactile-paving-0ldu6", "tactile", None),                # tgs_directional, tgs_warning...
    ("trotoar", "guiding-block", "tactile_all", None),                       # Indonesia: kanan, kiri, lurus = phải, trái, thẳng
    ("final-frumy", "detection2-9wpxq", "tactile", None),                    # go-block, stop-block
    ("sefa-edndk", "tactile", "tactile", None),
    ("thesis-jjmi5", "tactile-paving-segmentation", "tactile", None),
    ("yolov8-euuri", "tactile-paving-image-dataset-cb4u9", "tactile_all", None),   # dot, line
    ("tactile-paving-detection", "tactile_paving", "tactile_all", None),     # GO, STOP
    ("cv-i8trm", "blind-road", "tactile", None),
    ("jihoon-xw2ya", "project-3xdqo", "tactile_all", None),                  # yellow-block, broken (gạch vỡ)
    ("tong-gae", "braille-blocks-detection", "tactile_all", None),           # Braille-Blocks, Dots, Lines
    ("taejang-school", "-braille-block-detect", "tactile", None),
    ("yolontut", "blind-9cbyd", "tactile", None),
    # các bộ nhiều lớp có kèm gạch dẫn đường: vừa thêm gạch, vừa cho ảnh nền đường phố
    ("wotr", "wotr", "tactile", None),                                       # blind_road
    ("deteksi-objek-fvfsn", "deteksi-objek-sekitar", "tactile", None),       # Guiding Block Garis / Bulat
    ("pzone", "personal-mobility-no-parking-zone-detection", "tactile", None),     # braille_block
    ("blindaidproject", "blind_aid_yolov8n-o7fs2", "tactile", None),         # straight/left-turn/stop tactile paving
]

# Giới hạn ảnh lấy từ mỗi bộ (để các lớp cân bằng và train không quá lâu)
CAP_GPU = {"train": 1000, "val": 200}     # lần train thêm: tăng từ 600/150 để có nhiều ảnh hơn
CAP_CPU = {"train": 300, "val": 80}

PROFILES = {
    "vn": dict(classes=CLASSES_VN, datasets=DATASETS_VN, run="smartcane_vn", out="smartcane_vn.pt",
               data="dataset_vn", result="train_ket_qua.txt"),
    # lần 2 (25 lớp, YOLO11m): đổi tên thư mục để không train tiếp nhầm từ bản 12 lớp cũ
    "dovat": dict(classes=CLASSES_DOVAT, datasets=DATASETS_DOVAT, run="smartcane_dovat2", out="smartcane_dovat.pt",
                  data="dataset_dovat2", result="train_ket_qua_dovat.txt", model="yolo11m.pt"),
    # YOLO11s: nhỏ, vì server đã chạy 3 mô hình khác cho mỗi ảnh. Đổi màu mạnh: gạch ở Việt Nam có loại xám, ảnh gốc đa số gạch vàng
    "loidi": dict(classes=CLASSES_LOIDI, datasets=DATASETS_LOIDI, run="smartcane_loidi", out="smartcane_loidi.pt",
                  data="dataset_loidi", result="train_ket_qua_loidi.txt", model="yolo11s.pt",
                  negatives=0.15, union=True, noleak=True, min_free_gb=5,
                  args=dict(hsv_h=0.05, hsv_s=0.9, hsv_v=0.5, degrees=5.0)),
}


def use_profile(name):
    """Chọn mô hình cần train: "vn" (đi đường, mặc định), "dovat" (đồ vật) hoặc "loidi" (gạch dẫn đường).
    Đặt lại các biến toàn cục."""
    global OPTS, PROFILE, CLASSES, DATASETS, RUN_NAME, OUT_MODEL, DATA_DIR, RAW_DIR, MERGED_DIR, RESULT_FILE, BASE_MODEL
    p = OPTS = PROFILES[name]
    BASE_MODEL = os.environ.get("SMARTCANE_MODEL") or p.get("model", "yolov8s.pt")
    PROFILE, CLASSES, DATASETS, RUN_NAME = name, list(p["classes"]), list(p["datasets"]), p["run"]
    DATA_DIR = os.environ.get("SMARTCANE_DATA_DIR") or os.path.join(ROOT, p["data"])
    RAW_DIR = os.path.join(DATA_DIR, "raw")
    MERGED_DIR = os.path.join(DATA_DIR, "merged")
    OUT_MODEL = os.environ.get("SMARTCANE_OUT") or os.path.join(ROOT, p["out"])
    RESULT_FILE = os.path.join(ROOT, p["result"])


def profile_from(argv, env):
    if "--loidi" in argv or (env.get("SMARTCANE_PROFILE") or "").strip().lower() == "loidi":
        return "loidi"
    if "--dovat" in argv or (env.get("SMARTCANE_PROFILE") or "").strip().lower() == "dovat":
        return "dovat"
    return "vn"


use_profile(profile_from(sys.argv, os.environ))


# ===================== GHI LOG =====================
class Tee:
    """Ghi ra màn hình và file nhật ký cùng lúc. Thuộc tính khác (encoding, isatty, fileno...) lấy từ màn hình,
    vì vài thư viện hỏi tới (vd. ray trên Kaggle hỏi sys.stdout.encoding)."""
    def __init__(self, *streams):
        self.streams = streams

    def __getattr__(self, name):
        if name == "streams":
            raise AttributeError(name)
        return getattr(self.streams[0], name)

    def write(self, s):
        for st in self.streams:
            try:
                st.write(s)
                st.flush()
            except Exception:
                pass

    def flush(self):
        for st in self.streams:
            try:
                st.flush()
            except Exception:
                pass


def say(*a):
    print(*a, flush=True)


def keep_awake():
    """Không cho Windows ngủ trong lúc train (tự hết tác dụng khi tắt cửa sổ)."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
            say("[*] Đã tạm tắt chế độ ngủ của máy trong lúc train.")
        except Exception:
            pass


# ===================== 1. GPU =====================
def py_check(code):
    try:
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300)
        return (out.stdout or "").strip()
    except Exception:
        return ""


CUDA_TAGS = ("cu128", "cu126", "cu129", "cu130")


def server_running(port=5000):
    """Server đang mở thì nó giữ file của PyTorch và chiếm card -> phải tắt trước khi train."""
    import socket
    s = socket.socket()
    s.settimeout(0.5)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    except OSError:
        return False
    finally:
        s.close()


def gpu_setup(call=None, check=None):
    """True nếu PyTorch dùng được GPU NVIDIA (tự cài bản GPU khi cần)."""
    call = call or subprocess.call
    check = check or py_check
    cuda = lambda: check("import torch;print(torch.cuda.is_available())") == "True"
    if cuda():
        say("[*] PyTorch đã dùng được GPU.")
        return True
    if not shutil.which("nvidia-smi"):
        say("[i] Không thấy card NVIDIA, sẽ train bằng CPU (chậm).")
        return False
    if os.path.exists(GPU_FLAG):
        say("[i] Lần trước đã cài bản GPU nhưng card không chạy được (thường do driver NVIDIA cũ). Train bằng CPU.")
        say(f"    Cập nhật driver NVIDIA rồi xóa file {os.path.basename(GPU_FLAG)} để thử lại.")
        return False
    ver = check("import torch;print(torch.__version__)")
    say(f"[*] Máy có card NVIDIA nhưng PyTorch đang là bản chỉ chạy CPU{f' ({ver})' if ver else ''}.")
    say("    Đang cài PyTorch bản GPU (tải khoảng 2-3 GB, chỉ làm 1 lần)...")
    pip_ok = False
    for tag in CUDA_TAGS:
        # --force-reinstall: bản CPU và bản GPU cùng số phiên bản nên pip tưởng "đã có" và bỏ qua
        # --no-deps: chỉ thay torch/torchvision, không đụng numpy, pillow... đang chạy tốt
        cmd = [sys.executable, "-m", "pip", "install", "--force-reinstall", "--no-deps", "--no-cache-dir",
               "torch", "torchvision", "--index-url", f"https://download.pytorch.org/whl/{tag}"]
        say("    > " + " ".join(cmd[2:]))
        rc = call(cmd)
        pip_ok = pip_ok or rc == 0
        if rc == 0 and cuda():
            say(f"[*] Xong: PyTorch đã dùng được GPU ({tag}). Server cũng sẽ chạy nhanh hơn nhờ GPU.")
            return True
    if check("import torch, torchvision;print('ok')") != "ok":
        say("[!] PyTorch bị hỏng sau khi cài, đang cài lại bản thường để server vẫn chạy được...")
        call([sys.executable, "-m", "pip", "install", "--force-reinstall", "--no-deps", "--no-cache-dir",
              "torch", "torchvision"])
    if pip_ok:
        open(GPU_FLAG, "w").write("cai xong nhung torch.cuda.is_available() = False\n")
        say("[!] Đã cài nhưng card vẫn không chạy được, thường do driver NVIDIA cũ. Train tạm bằng CPU.")
    else:
        say("[!] Không cài được PyTorch bản GPU (xem lỗi pip ở trên, thường do mạng). Train tạm bằng CPU.")
    return False


# ===================== 2. TẢI DỮ LIỆU TỪ ROBOFLOW =====================
def read_key():
    """Mã API Roboflow: lấy từ biến môi trường ROBOFLOW_API_KEY (Kaggle) hoặc file roboflow_key.txt (laptop)."""
    env = os.environ.get("ROBOFLOW_API_KEY", "").strip()
    if env:
        return env
    if not os.path.exists(KEY_FILE):
        return ""
    for line in open(KEY_FILE, encoding="utf-8-sig"):
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    return ""


def http_json(url, timeout=60):
    """GET -> (mã HTTP, JSON hoặc None). Không bao giờ ném lỗi."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8") or "null")
        except Exception:
            body = None
        return e.code, body
    except Exception as e:
        return 0, {"error": str(e)}


def list_versions(ws, proj, key):
    code, js = http_json(f"{API}/{ws}/{proj}?api_key={key}")
    nums = []
    if code == 200 and isinstance(js, dict):
        for v in js.get("versions") or []:
            m = re.search(r"/(\d+)$", str(v.get("id", "")))
            if m:
                nums.append(int(m.group(1)))
    return sorted(set(nums), reverse=True), code, js


def export_link(ws, proj, ver, key, fmt="yolov8", wait_s=5, max_wait_s=600, http=None, sleep=None):
    """Xin link tải bản xuất YOLOv8. Roboflow trả 202 + progress khi đang tạo -> hỏi lại tới khi có link."""
    http = http or http_json
    sleep = sleep or time.sleep
    waited = 0
    while True:
        code, js = http(f"{API}/{ws}/{proj}/{ver}/{fmt}?api_key={key}")
        if code == 200 and isinstance(js, dict) and (js.get("export") or {}).get("link"):
            return js["export"]["link"], None
        if code in (200, 202) and waited < max_wait_s:
            prog = js.get("progress") if isinstance(js, dict) else None
            say(f"      đang tạo bản tải về... {'' if prog is None else prog}")
            sleep(wait_s)
            waited += wait_s
            continue
        return None, f"HTTP {code}: {str(js)[:300]}"


def short_name(name, limit=60):
    """Tên file quá dài -> cắt bớt + 10 ký tự băm (ảnh và nhãn cùng tên gốc vẫn ra cùng tên mới)."""
    stem, ext = os.path.splitext(name)
    if len(stem) <= limit:
        return name
    h = hashlib.sha1(stem.encode("utf-8")).hexdigest()[:10]
    return stem[:limit - 11] + "_" + h + ext


def long_path(path):
    """Windows: cho phép đường dẫn dài hơn 260 ký tự."""
    path = os.path.abspath(path)
    if os.name == "nt" and len(path) > 240 and not path.startswith("\\\\?\\"):
        return "\\\\?\\" + path
    return path


def safe_extract(zip_path, dest):
    """Giải nén từng file, chặn đường dẫn trèo ra ngoài, rút gọn tên file quá dài."""
    base = os.path.realpath(dest)
    with zipfile.ZipFile(zip_path) as z:
        for m in z.infolist():
            parts = [p for p in m.filename.replace("\\", "/").split("/") if p not in ("", ".")]
            if not parts:
                continue
            if m.is_dir():
                target = os.path.realpath(os.path.join(dest, *parts))
            else:
                parts[-1] = short_name(parts[-1])
                target = os.path.realpath(os.path.join(dest, *parts))
            if not (target == base or target.startswith(base + os.sep)):
                raise ValueError(f"đường dẫn lạ trong file zip: {m.filename}")
            if m.is_dir():
                os.makedirs(long_path(target), exist_ok=True)
                continue
            os.makedirs(long_path(os.path.dirname(target)), exist_ok=True)
            with z.open(m) as src, open(long_path(target), "wb") as out:
                shutil.copyfileobj(src, out)


def download(url, path):
    tmp = path + ".part"
    with urllib.request.urlopen(url, timeout=120) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got, last = 0, 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if got - last > (20 << 20):
                last = got
                say(f"      {got >> 20} MB" + (f" / {total >> 20} MB" if total else ""))
    os.replace(tmp, path)


def fetch_dataset(ws, proj, key):
    """Tải 1 bộ (bản mới nhất có thể tải). Trả về thư mục đã giải nén hoặc None."""
    folder = os.path.join(RAW_DIR, f"{ws}__{proj}")
    if os.path.exists(os.path.join(folder, ".xong")):
        say(f"  [=] {ws}/{proj}: đã tải từ trước")
        return folder
    say(f"  [v] {ws}/{proj}")
    versions, code, js = list_versions(ws, proj, key)
    if code == 401 or code == 403:
        say(f"      [!] Mã API bị từ chối (HTTP {code}). Kiểm tra lại roboflow_key.txt")
        return None
    if not versions:
        versions = list(range(12, 0, -1))      # không đọc được danh sách bản -> thử lần lượt
    for v in versions:
        link, err = export_link(ws, proj, v, key)
        if not link:
            continue
        os.makedirs(folder, exist_ok=True)
        zpath = os.path.join(folder, "data.zip")
        try:
            download(link, zpath)
            safe_extract(zpath, folder)
            os.remove(zpath)
        except Exception as e:
            say(f"      [!] tải/giải nén lỗi: {e}")
            return None
        open(os.path.join(folder, ".xong"), "w").write(f"version {v}\n")
        say(f"      xong (bản {v})")
        return folder
    say(f"      [!] bỏ qua: không có bản nào tải được ({err if versions else code})")
    return None


# ===================== 3. GỘP + ĐỔI TÊN LỚP =====================
def _tokens(n):
    return set(t for t in re.split(r"[^a-z0-9]+", n) if t)


def map_class(kind, name, default=None):
    """Tên lớp của bộ gốc -> 1 trong CLASSES, hoặc None (bỏ)."""
    raw = str(name)
    if isinstance(default, dict):           # bộ có bảng tên lớp riêng (vd. tên lớp là số)
        if raw in default:
            return default[raw]
        default = None
    n = raw.lower().replace("_", " ").replace("-", " ").strip()
    flat = n.replace(" ", "")
    tk = _tokens(n)
    if kind == "crosswalk":
        if tk & {"light", "lights", "signal", "sign", "car", "person", "people"}:
            return None
        if any(k in flat for k in ("crosswalk", "zebra", "crossing", "passadeira", "pedestrianlane")) or tk & {"walk", "cross"}:
            return "crosswalk"
        return default
    if kind == "ped_light":
        if tk & {"red", "stop", "dont", "wait", "redman", "redlight"} or "dontwalk" in flat:
            return "ped_light_red"
        if tk & {"green", "go", "walk", "walking", "greenman", "greenlight"}:
            return "ped_light_green"
        return None
    if kind == "cone_barrier":
        if any(k in flat for k in ("cone", "delineator", "delinator", "bollard")) or "锥" in raw:
            return "traffic_cone"
        if any(k in flat for k in ("barrier", "barricade", "jersey", "drum", "barrel", "fence")) or "墩" in raw or "隔离" in raw:
            return "barrier"
        return None
    if kind == "stairs":
        if tk & {"up", "upstairs", "upward", "ascending", "ascend"} or "upstair" in flat or "stairsup" in flat or "stairup" in flat:
            return "stairs_up"
        if tk & {"down", "downstairs", "downward", "descending", "descend"} or "downstair" in flat or "stairsdown" in flat or "stairdown" in flat:
            return "stairs_down"
        return default
    if kind == "road":
        if "manhole" in flat or "sewer" in flat:
            if any(k in flat for k in ("open", "uncover", "missing", "broken")):
                return "manhole_open"
            if any(k in flat for k in ("close", "cover")):
                return None
            return default
        if "pothole" in flat:
            return "pothole"
        return None
    if kind == "door":
        if tk & {"handle", "handles", "knob", "doorknob", "doorhandle"} or "handle" in flat:
            return "door_handle"
        if tk & {"open", "opened", "opening"} or "opendoor" in flat or "dooropen" in flat:
            return "door_open"
        if tk & {"closed", "close", "shut"} or "closeddoor" in flat or "doorclosed" in flat:
            return "door_closed"
        return None
    if kind == "pole":
        if "pole" in flat or "电杆" in raw:
            return "utility_pole"
        return default
    if kind in ("tactile", "tactile_all"):
        return tactile_class(kind, raw, flat, tk)
    if kind == "money":
        return money_class(raw)
    if kind in ITEM_WORDS or kind in ITEM_KINDS:
        return item_class(kind, n, flat, tk, default)
    return None


TACTILE_WORDS = ("tactile", "braille", "braile", "blindpath", "blindroad", "blindway", "blindside", "guidingblock",
                 "guideblock", "goblock", "stopblock", "yellowblock", "podota")
NOT_TACTILE = {"obstacle", "person", "people", "car", "bicycle", "bike", "crosswalk", "zebra", "stairs", "curb", "background"}


def tactile_class(kind, raw, flat, tk):
    """Tên lớp gạch dẫn đường của các bộ gốc (Anh, Trung, Hàn, Ba Lan...) -> "tactile_paving"."""
    if tk & {"no", "not", "without", "non"}:
        return None
    if any(k in flat for k in TACTILE_WORDS) or flat.startswith("tgs") or any(k in raw for k in ("盲道", "점자", "点字")):
        return "tactile_paving"
    if kind == "tactile_all" and not tk & NOT_TACTILE:
        return "tactile_paving"
    return None


def union_boxes(lines, gap=0.015):
    """Có bộ khoanh từng viên gạch, có bộ khoanh cả dải -> gộp các khung cùng lớp chạm nhau thành một dải,
    để mọi bộ cùng một cách khoanh. lines: [(lớp, (cx, cy, w, h))]."""
    bs = [[c, cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2] for c, (cx, cy, w, h) in lines]
    changed = True
    while changed:
        changed = False
        out = []
        for b in bs:
            for o in out:
                if (o[0] == b[0] and b[1] <= o[3] + gap and o[1] <= b[3] + gap
                        and b[2] <= o[4] + gap and o[2] <= b[4] + gap):
                    o[1], o[2], o[3], o[4] = min(o[1], b[1]), min(o[2], b[2]), max(o[3], b[3]), max(o[4], b[4])
                    changed = True
                    break
            else:
                out.append(b[:])
        bs = out
    return [(c, ((x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1)) for c, x1, y1, x2, y2 in bs]


def drop_leaks(max_bits=4):
    """Nhiều bộ trên mạng chép ảnh của nhau: ảnh kiểm tra mà gần giống ảnh train thì điểm đẹp giả.
    So dấu vân tay ảnh (dHash 64 bit), bỏ ảnh TRAIN trùng với ảnh kiểm tra. Trả về số ảnh đã bỏ."""
    import numpy as np
    from PIL import Image

    def prints(split):
        d = os.path.join(MERGED_DIR, "images", split)
        names, rows = [], []
        for f in sorted(os.listdir(d)):
            try:
                with Image.open(os.path.join(d, f)) as im:
                    g = np.asarray(im.convert("L").resize((9, 8)), dtype=np.int16)
            except Exception:
                continue
            names.append(f)
            rows.append(np.packbits((g[:, 1:] > g[:, :-1]).ravel()))
        return names, (np.stack(rows) if rows else np.zeros((0, 8), np.uint8))

    tn, th = prints("train")
    _vn, vh = prints("val")
    if not len(th) or not len(vh):
        return 0
    bits = np.array([bin(i).count("1") for i in range(256)], np.uint8)
    n = 0
    for f, h in zip(tn, th):
        if bits[vh ^ h].sum(axis=1).min() <= max_bits:
            os.remove(os.path.join(MERGED_DIR, "images", "train", f))
            os.remove(os.path.join(MERGED_DIR, "labels", "train", os.path.splitext(f)[0] + ".txt"))
            n += 1
    return n


MONEY_SHORT = (1, 2, 5, 10, 20, 50, 100, 200, 500)       # bộ ghi mệnh giá theo nghìn: "50" = 50 nghìn
OTHER_MONEY = ("usd", "dollar", "euro", "eur", "yen", "won", "baht", "rupee", "riel", "kip", "yuan", "rmb",
               "peso", "ringgit", "rupiah", "$", "만", "円", "元")


def money_class(raw):
    """Tên lớp tiền -> "money_<mệnh giá>" hoặc None. "50K", "50000", "050000", "50.000đ", "50" -> money_50000."""
    n = str(raw).lower().strip()
    if any(k in n for k in OTHER_MONEY):
        return None                                   # tiền nước khác
    n = re.sub(r"(?<=\d)[.,\s](?=\d{3}(?!\d))", "", n)   # 50.000 / 50,000 / 50 000 -> 50000
    m = re.search(r"\d+", n)
    if not m:
        return None
    v = int(m.group(0))
    rest = n[m.end():].lstrip(" _-")
    if rest.startswith(("k", "nghin", "nghìn", "ngan", "ngàn")):
        v *= 1000
    elif v in MONEY_SHORT:
        v *= 1000
    return f"money_{v}" if v in DENOMS else None


# lớp -> (từ khóa, cụm chữ dính liền, từ loại trừ)
ITEM_WORDS = {
    "keys": ({"key", "keys", "keychain", "keychains", "keyring", "keyrings", "carkey", "housekey", "doorkey"},
             ("keychain", "keyring", "housekey", "carkey", "doorkey"), set()),
    "wallet": ({"wallet", "wallets", "purse", "purses", "billfold"}, ("wallet",), set()),
    "medicine": ({"medicine", "medicines", "medication", "medications", "drug", "drugs", "pill", "pills",
                  "capsule", "capsules", "blister", "blisters", "pharmaceutical", "thuoc"},
                 ("medicine", "medic", "pillbottle", "pillbox", "blister", "capsule", "drug"), set()),
    "helmet": ({"helmet", "helmets"}, ("helmet",), {"hard", "hardhat", "safety", "construction"}),
    "glasses": ({"glasses", "eyeglasses", "eyeglass", "spectacles", "spectacle", "sunglasses", "sunglass",
                 "eyewear", "kacamata"}, ("eyeglass", "spectacle", "sunglass"), {"wine", "drinking", "water"}),
    "earphones": ({"earphone", "earphones", "earbud", "earbuds", "airpods", "airpod", "headphone", "headphones",
                   "headset", "headsets"}, ("earphone", "earbud", "airpod", "headphone", "headset"), set()),
    "power_bank": ({"powerbank", "powerbanks"}, ("powerbank",), set()),
    "charger": ({"charger", "chargers", "adapter", "adaptor", "adapters", "adopter"},
                ("charger", "usbcable", "chargingcable", "cablecharger", "chargercable", "poweradapter"),
                {"ev", "car", "vehicle", "station"}),
    "remote": ({"remote", "remotes", "remotecontrol", "kumanda"}, ("remote",), {"sensing", "sensor"}),
    "watch": ({"watch", "watches", "wristwatch", "wristwatches", "smartwatch", "smartwatches"},
              ("wristwatch", "smartwatch", "handwatch"), set()),
    "card": ({"card", "cards", "idcard", "creditcard"}, ("idcard", "creditcard", "bankcard", "atmcard", "debitcard"),
             {"graphics", "graphic", "sd", "sim", "memory", "reader", "gpu", "video", "sound", "network", "playing"}),
    "pen": ({"pen", "pens", "pencil", "pencils", "ballpoint", "marker", "markers"}, ("ballpoint",),
            {"drive", "pendrive", "tablet", "stylus"}),
    "outlet": ({"outlet", "outlets", "socket", "sockets", "enchufe", "enchufes", "receptacle"},
               ("outlet", "powersocket", "wallsocket"), {"ev", "charging", "car", "lamp", "bulb"}),
    "light_switch": ({"switch", "switches", "lightswitch"}, ("lightswitch",), {"network", "ethernet", "nintendo"}),
    "sandal": ({"sandal", "sandals", "slipper", "slippers", "flipflop", "flipflops", "sendal"},
               ("sandal", "slipper", "flipflop"), set()),
    "shoe": ({"shoe", "shoes", "sneaker", "sneakers", "boot", "boots", "footwear", "heels", "highheels", "sepatu"},
             ("sneaker",), {"horn", "lace", "polish"}),
}
# thứ tự xét: cụ thể trước (sạc dự phòng trước đồ sạc, dép trước giày...)
ITEM_ORDER = ("power_bank", "charger", "earphones", "helmet", "glasses", "light_switch", "outlet", "card", "pen",
              "remote", "watch", "sandal", "shoe", "keys", "wallet", "medicine")
# kind gom nhiều lớp
ITEM_KINDS = {"items": tuple(ITEM_ORDER), "footwear": ("sandal", "shoe"), "socket_switch": ("outlet", "light_switch")}
NEGATIVE = {"no", "not", "without", "non", "none", "missing", "nohelmet", "noglasses", "unhelmeted"}
NOT_ITEM = {"keyboard", "keypad", "keyhole", "board", "pad", "hole", "point", "points", "keypoint", "piano",
            "hand", "hands", "finger", "person", "people", "face", "phone", "mobile", "cellphone", "smartphone",
            "barcode", "qr", "text", "label", "background", "lock", "padlock"}


def item_class(kind, n, flat, tk, default):
    """Bộ ảnh đồ vật -> 1 lớp đồ vật hoặc None.
    kind = tên 1 lớp (vd "helmet": bộ chỉ chụp mũ bảo hiểm), "items" (bộ lẫn nhiều thứ), "footwear", "socket_switch"."""
    if tk & NEGATIVE or "nohelmet" in flat or "withouthelmet" in flat or "withoutglasses" in flat:
        return None                                    # "no helmet", "without glasses": lớp phủ định
    wanted = ITEM_KINDS.get(kind, (kind,))
    for cls in ITEM_ORDER:
        if cls not in wanted:
            continue
        words, parts, bad = ITEM_WORDS[cls]
        if tk & bad:
            continue
        if tk & words or any(p in flat for p in parts):
            return cls
        if cls == "medicine" and kind == "medicine" and tk & {"tablet", "tablets"}:
            return cls                                 # "tablet" ở bộ thuốc = viên thuốc, không phải máy tính bảng
    if tk & NOT_ITEM or "keyboard" in flat or "keypad" in flat:
        return None
    return None if kind in ITEM_KINDS else default


def names_are_indices(names):
    """Tên lớp chỉ là 0, 1, 2... -> không biết lớp nào là gì."""
    return bool(names) and [str(x).strip() for x in names] == [str(i) for i in range(len(names))]


def read_names(folder):
    """Đọc danh sách tên lớp từ data.yaml của bản xuất YOLOv8 (không cần thư viện yaml)."""
    for root, _dirs, files in os.walk(folder):
        if "data.yaml" in files:
            txt = open(os.path.join(root, "data.yaml"), encoding="utf-8").read()
            m = re.search(r"^names:\s*\[(.*?)\]\s*$", txt, re.M | re.S)
            if m:
                items = re.findall(r"""'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)"|([^,\s][^,]*)""", m.group(1))
                return root, [(a or b or c).strip() for a, b, c in items]
            m = re.search(r"^names:\s*\n((?:(?:[ \t]+|-).*\n?)+)", txt, re.M)
            if m:
                names = {}
                for line in m.group(1).splitlines():
                    mm = re.match(r"\s*(\d+)\s*:\s*['\"]?(.*?)['\"]?\s*$", line)
                    if mm:
                        names[int(mm.group(1))] = mm.group(2)
                    else:
                        mm = re.match(r"\s*-\s*['\"]?(.*?)['\"]?\s*$", line)
                        if mm:
                            names[len(names)] = mm.group(1)
                return root, [names[i] for i in sorted(names)]
    return None, []


def to_box(parts):
    """Dòng nhãn YOLO (hộp hoặc đa giác) -> (cx, cy, w, h) chuẩn hóa, hoặc None."""
    try:
        vals = [float(x) for x in parts]
    except ValueError:
        return None
    if len(vals) == 4:
        cx, cy, w, h = vals
    elif len(vals) >= 6 and len(vals) % 2 == 0:
        xs, ys = vals[0::2], vals[1::2]
        x1, x2, y1, y2 = max(0.0, min(xs)), min(1.0, max(xs)), max(0.0, min(ys)), min(1.0, max(ys))
        cx, cy, w, h = (x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1
    else:
        return None
    if w <= 0.002 or h <= 0.002:
        return None
    return cx, cy, w, h


IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".webp")


def split_items(base):
    """{'train': [(ảnh, nhãn)], 'val': [...]} từ thư mục bản xuất Roboflow (train/valid/test)."""
    out = {"train": [], "val": []}
    for sub, dst in (("train", "train"), ("valid", "val"), ("val", "val"), ("test", "val")):
        img_dir = os.path.join(base, sub, "images")
        lab_dir = os.path.join(base, sub, "labels")
        if not os.path.isdir(img_dir):
            continue
        for f in sorted(os.listdir(img_dir)):
            if f.lower().endswith(IMG_EXT):
                out[dst].append((os.path.join(img_dir, f), os.path.join(lab_dir, os.path.splitext(f)[0] + ".txt")))
    if not out["val"] and len(out["train"]) >= 10:      # bộ không có phần kiểm tra -> tách 10%
        rnd = random.Random(0)
        items = out["train"][:]
        rnd.shuffle(items)
        k = max(1, len(items) // 10)
        out["val"], out["train"] = items[:k], items[k:]
    return out


def merge(folders, caps, seed=0):
    """Gộp các bộ đã tải vào MERGED_DIR. folders: [(thư mục, loại, mặc định, nhãn ngắn)]. Trả về {lớp: số khung}."""
    if os.path.exists(MERGED_DIR):
        shutil.rmtree(MERGED_DIR)
    for s in ("train", "val"):
        os.makedirs(os.path.join(MERGED_DIR, "images", s))
        os.makedirs(os.path.join(MERGED_DIR, "labels", s))
    counts = {c: 0 for c in CLASSES}
    rnd = random.Random(seed)
    for idx, (folder, kind, default, tag) in enumerate(folders):
        base, names = read_names(folder)
        if not base:
            say(f"  [!] {tag}: không thấy data.yaml, bỏ qua")
            continue
        if kind == "money" and not isinstance(default, dict) and names_are_indices(names):
            say(f"  [!] {tag}: tên lớp chỉ là số thứ tự ({', '.join(names)}), không biết mệnh giá -> bỏ qua")
            continue
        mapping = {i: map_class(kind, n, default) for i, n in enumerate(names)}
        say(f"  {tag}: " + ", ".join(f"{n} -> {mapping[i] or 'bỏ'}" for i, n in enumerate(names)))
        if not any(mapping.values()):
            say("      [!] không lớp nào dùng được, bỏ qua bộ này")
            continue
        for split, items in split_items(base).items():
            items = items[:]
            rnd.shuffle(items)
            used = nen = 0
            cap_nen = int(caps[split] * OPTS.get("negatives", 0))      # ảnh nền (không có vật cần tìm) tối đa mỗi bộ
            for img, lab in items:
                if used >= caps[split] and nen >= cap_nen:
                    break
                if not os.path.exists(lab):
                    continue
                lines = []
                for line in open(lab, encoding="utf-8", errors="ignore"):
                    parts = line.split()
                    if len(parts) < 5 or not parts[0].isdigit():
                        continue
                    target = mapping.get(int(parts[0]))
                    box = to_box(parts[1:]) if target else None
                    if box:
                        lines.append((CLASSES.index(target), box))
                if lines and used >= caps[split]:
                    continue
                if not lines and nen >= cap_nen:
                    continue        # ảnh không còn nhãn nào dùng được
                if OPTS.get("union"):
                    lines = union_boxes(lines)
                stem = f"d{idx:02d}_{os.path.splitext(os.path.basename(img))[0]}"[:120]
                ext = os.path.splitext(img)[1].lower()
                shutil.copyfile(img, os.path.join(MERGED_DIR, "images", split, stem + ext))
                with open(os.path.join(MERGED_DIR, "labels", split, stem + ".txt"), "w") as f:
                    for c, (cx, cy, w, h) in lines:
                        f.write(f"{c} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}\n")
                        if split == "train":
                            counts[CLASSES[c]] += 1
                if lines:
                    used += 1
                else:
                    nen += 1
            if cap_nen:
                say(f"      {split}: {used} ảnh có vật, {nen} ảnh nền")
    if OPTS.get("noleak"):
        say(f"  Bỏ {drop_leaks()} ảnh train trùng với ảnh kiểm tra (để điểm chấm là thật)")
        counts = {c: 0 for c in CLASSES}                                # đếm lại sau khi bỏ
        lab_dir = os.path.join(MERGED_DIR, "labels", "train")
        for f in os.listdir(lab_dir):
            for line in open(os.path.join(lab_dir, f)):
                counts[CLASSES[int(line.split()[0])]] += 1
    yaml_path = os.path.join(MERGED_DIR, "data.yaml")
    with open(yaml_path, "w", encoding="utf-8") as f:
        f.write(f"path: {MERGED_DIR.replace(os.sep, '/')}\ntrain: images/train\nval: images/val\nnames:\n")
        for i, c in enumerate(CLASSES):
            f.write(f"  {i}: {c}\n")
    return counts, yaml_path


# ===================== 4. TRAIN =====================
def env_float(name, default):
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


def env_int(name, default):
    """Đọc số nguyên từ biến môi trường (dùng khi chạy trên Kaggle), sai/thiếu thì lấy mặc định."""
    try:
        v = int(os.environ.get(name, ""))
        return v if v > 0 else default
    except ValueError:
        return default


def prev_device(run_dir):
    """Thiết bị của lần train trước (đọc args.yaml do ultralytics ghi): "cpu", "0"... hoặc None."""
    try:
        with open(os.path.join(run_dir, "args.yaml"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("device:"):
                    return line.split(":", 1)[1].strip().strip("'\"")
    except OSError:
        pass
    return None


def train(yaml_path, gpu, fresh):
    from ultralytics import YOLO
    run_dir = os.path.join(RUNS_DIR, RUN_NAME)
    last = os.path.join(run_dir, "weights", "last.pt")
    if not fresh and gpu and os.path.exists(last) and prev_device(run_dir) == "cpu":
        say("[i] Lần trước train dở bằng CPU, giờ đã có GPU -> train lại từ đầu bằng GPU (nhanh và tốt hơn).")
        fresh = True
    if fresh and os.path.exists(run_dir):
        shutil.rmtree(run_dir)
    if os.path.exists(last):
        say("[*] Train tiếp từ lần dừng trước ...")
        try:
            YOLO(last).train(resume=True)
        except Exception as e:
            if "nothing to resume" not in str(e).lower() and "is finished" not in str(e).lower():
                raise
            say("[i] Lần train trước đã xong, dùng kết quả đó. (Muốn train lại: train.bat --moi)")
    else:
        base = os.path.join(ROOT, BASE_MODEL if gpu else "yolov8n.pt")
        if not os.path.exists(base):
            base = os.path.basename(base)                 # ultralytics tự tải
        args = dict(data=yaml_path, project=RUNS_DIR, name=RUN_NAME, exist_ok=True, patience=15,
                    workers=env_int("SMARTCANE_WORKERS", 2), plots=True, seed=0)
        args.update(OPTS.get("args", {}))
        if gpu:
            # card 4 GB của laptop: lô 8. Kaggle (card 16 GB) đặt SMARTCANE_BATCH=32 (YOLO11m: 16) cho nhanh hơn
            args.update(epochs=env_int("SMARTCANE_EPOCHS", 80), patience=20, imgsz=640,
                        batch=env_int("SMARTCANE_BATCH", 8), device=0)
            hours = env_float("SMARTCANE_HOURS", 0)
            if hours > 0:
                args["time"] = hours                   # ultralytics tự chia số vòng cho vừa số giờ này
        else:
            args.update(epochs=25, imgsz=512, batch=8, device="cpu")
        say(f"[*] Bắt đầu train từ {os.path.basename(base)}: {args['epochs']} vòng"
            + (f" (tối đa {args['time']} giờ)" if args.get("time") else "")
            + f", ảnh {args['imgsz']}px, lô {args['batch']}, {'GPU' if gpu else 'CPU'}")
        YOLO(base).train(**args)
    best = os.path.join(run_dir, "weights", "best.pt")
    if not os.path.exists(best):
        raise RuntimeError("không thấy best.pt sau khi train")
    if os.path.exists(OUT_MODEL):
        shutil.copyfile(OUT_MODEL, OUT_MODEL + ".bak")
    shutil.copyfile(best, OUT_MODEL)
    return best


def main():
    log = open(LOG_FILE, "a", encoding="utf-8")
    sys.stdout = Tee(sys.__stdout__, log)
    sys.stderr = Tee(sys.__stderr__, log)
    out_name = os.path.basename(OUT_MODEL)
    say("\n" + "=" * 60)
    say(f"TRAIN {out_name} ({ {'dovat': 'đồ vật', 'loidi': 'gạch dẫn đường'}.get(PROFILE, 'đi đường') }, {len(CLASSES)} lớp)  -  "
        + datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    say("=" * 60)
    fresh = "--moi" in sys.argv

    key = read_key()
    if not key:
        say("[!] Chưa có mã API Roboflow.")
        say("    1. Đăng ký miễn phí tại https://app.roboflow.com")
        say("    2. Tìm mục API Key trong phần Settings, chép Private API Key")
        say("    3. Mở roboflow_key.txt, dán mã vào dòng cuối, lưu lại, rồi chạy lại train.bat")
        return 1
    if server_running():
        say("[!] Server gậy thông minh đang chạy (cổng 5000). Tắt cửa sổ server rồi chạy lại train.bat.")
        return 1
    keep_awake()

    say("\n[1/4] Kiểm tra GPU")
    gpu = gpu_setup()
    caps = CAP_GPU if gpu else CAP_CPU
    cap = env_int("SMARTCANE_CAP", 0)                  # laptop: đặt 600 cho mỗi vòng nhanh hơn
    if cap:
        caps = {"train": cap, "val": max(20, cap // 4)}

    say(f"\n[2/4] Tải {len(DATASETS)} bộ ảnh từ Roboflow Universe vào {RAW_DIR}")
    os.makedirs(RAW_DIR, exist_ok=True)
    folders = []
    for ws, proj, kind, default in DATASETS:
        can = OPTS.get("min_free_gb", 0)               # ổ đĩa sắp đầy thì thôi tải thêm, dùng các bộ đã có
        if can and not os.path.exists(os.path.join(RAW_DIR, f"{ws}__{proj}", ".xong")):
            con = shutil.disk_usage(RAW_DIR).free / 1024 ** 3
            if con < can:
                say(f"  [i] Ổ đĩa chỉ còn {con:.1f} GB -> không tải {ws}/{proj}")
                continue
        f = fetch_dataset(ws, proj, key)
        if f:
            folders.append((f, kind, default, f"{ws}/{proj}"))
    if not folders:
        say("[!] Không tải được bộ nào. Xem lỗi ở trên (mã API, mạng).")
        return 1

    say(f"\n[3/4] Gộp {len(folders)} bộ, đổi tên lớp")
    counts, yaml_path = merge(folders, caps)
    say("  Số khung để train theo lớp:")
    for c in CLASSES:
        say(f"    {c:<16} {counts[c]:>6}" + ("   <- KHÔNG có ảnh, lớp này sẽ không nhận được" if counts[c] == 0 else ""))
    if sum(counts.values()) == 0:
        say("[!] Không có ảnh nào dùng được.")
        return 1

    say("\n[4/4] Train (có thể mất khoảng một đêm; cứ để máy chạy)")
    t0 = time.time()
    best = train(yaml_path, gpu, fresh)
    say(f"\n[*] XONG sau {(time.time() - t0) / 3600:.1f} giờ. Mô hình: {OUT_MODEL}")
    say(f"    (bản gốc: {best})")
    say(f"    Chép {out_name} vào thư mục server rồi chạy lại server: nó sẽ tự dùng.")
    with open(RESULT_FILE, "w", encoding="utf-8") as f:
        json.dump({"xong": datetime.datetime.now().isoformat(timespec="seconds"), "gpu": gpu, "loai": PROFILE,
                   "so_khung": counts, "mo_hinh": OUT_MODEL}, f, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except KeyboardInterrupt:
        say("\n[i] Đã dừng. Chạy lại train.bat để train tiếp.")
        code = 1
    except Exception as e:
        import traceback
        traceback.print_exc()
        say(f"\n[!] Lỗi: {e}\n    Gửi file train_log.txt cho Claude để xem.")
        code = 1
    sys.exit(code)
