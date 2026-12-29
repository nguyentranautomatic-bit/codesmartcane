// =====================================================================
//  GAY THONG MINH - FIRMWARE ESP32-S3 CAM
//  1 sieu am phia truoc + 1 motor rung + 1 nut bam + camera OV5640 gui anh len server
//
//  CACH DUNG: BAM NUT -> chup 1 anh -> gui server -> server phan tich va doc ket qua
//  (khong chup lien tuc). Giu nut khong tinh la bam nhieu lan.
//  Camera chi bat khi bam nut, chup xong tat ngay cho do nong (CAMERA_ON_DEMAND = true).
//  Moi lan bam se cham hon khoang 1 giay vi camera can bat len va chinh sang.
//
//  Hai tang canh bao:
//   - TANG PHAN XA (chay ngay tren ESP32, ~70 ms/lan do, khong can bam nut): sieu am
//     thay vat gan hon 1.5 m -> rung NGAY, khong can WiFi hay AI.
//       < 0.5 m: rung lien tuc | 0.5-1 m: nhip nhanh | 1-1.5 m: nhip cham
//     (dat REFLEX_ENABLED = false neu chi muon sieu am do khi bam nut)
//   - TANG AI (qua server, vai giay sau khi bam): server tra ve huong + muc do
//       1 nhip = trai, 2 nhip = truoc, 3 nhip = phai
//       nhip dai = rat gan (<1 m), vua = 1-2 m, ngan = 2-3.5 m
//   Khi tang phan xa dang rung thi no duoc uu tien.
//
//  Rung phan hoi cho nut bam:
//   - 1 tick rat ngan (40 ms)  = da chup anh, dang gui di
//   - 1 nhip rat dai (0.8 giay) = loi (khong co WiFi / server khong tra loi / camera hong)
//   - 2 nhip ngan khi bat nguon = da san sang (co WiFi)
//
//  CHE DO TEST TREN BAN (chi cam cap USB, khong pin, khong can camera/WiFi/server):
//   - Dat BENCH_MODE = true: bo qua camera + WiFi, chay ngay sieu am + motor + nut bam.
//   - Mo Serial Monitor 115200 va go 1 ky tu de thu tung phan (go ? de xem danh sach lenh):
//       m = motor rung 1 giay | 1/2/3 = bao trai/truoc/phai | a = tick | e = loi | r = san sang
//       x = bat/tat rung phan xa | c = gia lap bam nut
//       b = thu nut chup + nut loa (10 giay) | k = thu camera (chup 1 khung) | w = thu WiFi + server
//       d = bat/tat in khoang cach sieu am
//   - Cac lenh nay dung duoc ca khi BENCH_MODE = false.
//
//  MOTOR RUNG: dung module rung 3 chan (VCC / GND / IN), IN noi GPIO2. Module co san mach
//  dong ngat nen bo transistor C1815, dien tro 1k/10k va diode 1N4007 cua mach cu.
//  Neu module rung ngay khi bat nguon -> doi MOTOR_ACTIVE_LOW = true.
//
//  LOA TREN GAY (SPEAKER_ENABLED): mach khuech dai I2S MAX98357A + loa 4-8 ohm, 1-3 W.
//   - SPEAKER_ALWAYS = true (mac dinh): MOI cau tra loi (do duong, do vat, canh bao nga) doc tren loa gay,
//     khong can nut loa.
//   - SPEAKER_ALWAYS = false: GIU nut loa (GPIO38) trong luc bam nut chup -> doc ra loa tren gay;
//     KHONG giu -> server doc tren laptop, ra loa khong day (Bluetooth) dang noi voi laptop.
//   - Loa gay khong doc duoc (WiFi chap chon, loi I2S...) -> tu nho laptop doc thay.
//   - Go 's' trong Serial Monitor de phat tieng beep thu loa (khong can server).
//   Noi day: MAX98357A VIN -> 5V, GND -> GND, LRC -> GPIO42, BCLK -> GPIO41, DIN -> GPIO40,
//            SD va GAIN de trong; loa noi 2 chan + / - cua mach. Nut loa (chi can khi SPEAKER_ALWAYS = false): GPIO38 va GND.
//
//  NUT CHUP: bam nhanh roi nha = DO DUONG (vat can, khoang cach, den, vach qua duong...).
//             GIU khoang 1 giay (rung 3 nhip ngan) = NHAN DIEN DO VAT (dien thoai, coc, chia khoa, dem tien...).
//
//  PHAT HIEN TE NGA (cam bien MPU6050 / module GY-521):
//   - Gay NAM NGANG tren dat lien tuc 10 giay (khong can va dap) -> nghi nguoi dung bi nga.
//     Bao xong thi phai dung gay len roi nam lai moi bao lan nua. Bat nguon khi gay dang nam san cung tinh.
//   - Gay rung lien tuc, laptop hoi: "Ban co bi nga khong? Neu khong sao, hay bam nut tren gay".
//   - Bam nut (nhanh hay giu deu duoc) trong 15 giay -> huy. Khong ai huy -> laptop doc to canh bao
//     "Nguoi dung gay co the da bi nga" va nhac lai moi 20 giay cho den khi bam nut.
//   - Noi day: VCC -> 3V3, GND -> GND, SDA -> GPIO1, SCL -> GPIO3 (AD0, INT, XDA, XCL de trong).
//   - Gan board GY-521 ap sat than gay, mui ten X tren board chay DOC theo than gay (xem CANE_AXIS).
//   - Khong lap MPU6050 thi gay van chay binh thuong, chi khong co phat hien te nga.
//
//  DIEM PHAT DIEN THOAI (mac dinh): laptop va gay cung vao diem phat iPhone (WIFI2_SSID), laptop chay
//  chay_server.bat; gay tu tim IP laptop (xem serverUrl()). Muon gui qua Internet: USE_NGROK = true va
//  laptop chay chay_tu_xa.bat (server + ngrok).
//  Moi yeu cau kem ma bi mat CANE_KEY (header X-Cane-Key); server tu choi yeu cau sai ma.
//  Laptop o xa nen de SPEAKER_ALWAYS = true (doc tren loa gay).
//
//  Dung duoc voi PlatformIO (src/main.cpp) hoac Arduino IDE (doi ten .ino).
// =====================================================================
#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>
#include <Wire.h>
#include <math.h>
#include "esp_camera.h"
#include "esp_system.h"
#include "esp_task_wdt.h"
#include "esp_heap_caps.h"
#include "driver/gpio.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include <math.h>
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  #include <ESP_I2S.h>
  #define SPK_NEW_API 1
#else
  #include "driver/i2s.h"
  #define SPK_NEW_API 0
#endif

// ===================== CAU HINH =====================
// WiFi 1 = WiFi nha; WiFi 2 = diem phat WiFi (hotspot) cua dien thoai khi ra ngoai (de "" neu khong dung).
// Gay tu thu lan luot cac mang, mang nao bat duoc thi dung mang do.
const char* WIFI_SSID  = "TEN_WIFI_NHA";
const char* WIFI_PASS  = "MAT_KHAU_WIFI_NHA";
const char* WIFI2_SSID = "TEN_DIEM_PHAT_DIEN_THOAI";       // ten diem phat WiFi cua dien thoai
const char* WIFI2_PASS = "MAT_KHAU_DIEM_PHAT";       // mat khau diem phat WiFi cua dien thoai
static const bool WIFI_PHONE_FIRST = true;   // true = thu diem phat dien thoai (WiFi 2) TRUOC WiFi nha; false = WiFi nha truoc
// May chu:
//  - Tu xa qua Internet (ngrok): "https://<ten>.ngrok-free.dev/upload"  (laptop o nha chay chay_tu_xa.bat)
//  - Cung mang WiFi voi laptop:   "http://<IP laptop>:5000/upload"       (vd. "http://192.168.1.5:5000/upload")
// Dia chi server (laptop chay chay_server.bat), chon theo mang gay dang dung:
//  - Diem phat dien thoai (WIFI2_SSID): gay TU TIM laptop trong dai IP diem phat iPhone 172.20.10.2..14,
//    cong SERVER_PORT. Chi can laptop va gay cung vao diem phat, khong can biet IP laptop.
//  - WiFi nha (WIFI_SSID): SERVER_URL_HOME.
//  - USE_NGROK = true: luon gui qua ngrok (laptop chay chay_tu_xa.bat).
const char* SERVER_URL_HOME  = "http://172.20.10.2/upload";
const char* SERVER_URL_NGROK = "http://TEN-MIEN-CUA-BAN.ngrok-free.dev/upload";
static const bool     USE_NGROK   = false;
static const uint16_t SERVER_PORT = 5000;
const char* CANE_KEY   = "";   // ma bi mat cua gay: phai GIONG HET CANE_KEY trong server_nhan_anh_v2.py

// ===================== CHAN =====================
#define TRIG_PIN   21
#define ECHO_PIN   47    // HC-SR04 thuong (5V): Echo PHAI qua cau chia ap 1k + 2k. HC-SR04P (3.3V): noi thang
#define MOTOR_PIN  2     // chan IN cua module rung 3 chan (VCC -> 5V hoac 3V3, GND -> GND). Module co san mach dong ngat, khong can transistor
static const bool MOTOR_ACTIVE_LOW = false;   // false: HIGH = rung (module da test tren Uno). Doi thanh true neu module rung khi chan o muc LOW
#define BUTTON_PIN 39    // nut chup o tay cam: mot chan noi GPIO39, chan kia noi GND (dung dien tro keo len co san). Truoc day la GPIO14
#define BOOT_BUTTON_PIN 0   // nut BOOT tren board: dung de thu ma khong can noi day nut ngoai
#define MPU_SDA_PIN 1       // MPU6050 (GY-521): SDA -> GPIO1
#define MPU_SCL_PIN 3       //                   SCL -> GPIO3, VCC -> 3V3, GND -> GND
#define SPK_BUTTON_PIN 38   // nut loa (chi dung khi SPEAKER_ALWAYS = false): giu khi bam chup -> doc loa gay. GPIO38 va GND
#define I2S_LRC_PIN    42   // MAX98357A: LRC (WS)
#define I2S_BCLK_PIN   41   // MAX98357A: BCLK
#define I2S_DOUT_PIN   40   // MAX98357A: DIN

// Camera (bo chan da kiem tra hoat dong tren board Meltsee ESP32-S3-WROOM N16R8 CAM)
#define PWDN_GPIO_NUM   -1
#define RESET_GPIO_NUM  -1
#define XCLK_GPIO_NUM   15
#define SIOD_GPIO_NUM   4
#define SIOC_GPIO_NUM   5
#define Y9_GPIO_NUM     16
#define Y8_GPIO_NUM     17
#define Y7_GPIO_NUM     18
#define Y6_GPIO_NUM     12
#define Y5_GPIO_NUM     10
#define Y4_GPIO_NUM     8
#define Y3_GPIO_NUM     9
#define Y2_GPIO_NUM     11
#define VSYNC_GPIO_NUM  6
#define HREF_GPIO_NUM   7
#define PCLK_GPIO_NUM   13

// ===================== THAM SO =====================
static const uint32_t BUTTON_DEBOUNCE_MS = 30;      // chong doi nut: phai on dinh ngan nay moi tinh la bam
static const uint32_t CAPTURE_SETTLE_MS  = 150;     // doi gay het rung do ngon tay bam nut roi moi chup
static bool           CAMERA_ON_DEMAND   = true;    // true = camera chi chay luc bam nut, chup xong tat ngay (do nong, do ton pin)
static const uint32_t CAMERA_WARMUP_MS   = 800;     // sau khi bat camera, bo anh trong khoang nay cho kip chinh sang/mau. Anh toi hoac am mau -> tang 1200-1500
static const bool     WIFI_POWER_SAVE    = true;    // true = WiFi ngu giua cac goi (mat hon, ton it pin hon). Gui anh bi cham/chap chon -> dat false
static const uint32_t WIFI_RETRY_MS      = 8000;    // mat WiFi thi thu noi lai moi 8 s
static const bool     WIFI_TX_LOW        = true;    // nguon 2 pin AA: giam cong suat phat WiFi (15 dBm) cho do dong dinh. WiFi yeu/xa router -> dat false
static const bool     USE_BOOT_BUTTON    = true;    // true = nut BOOT tren board cung chup duoc (de thu)
static const uint32_t LONG_PRESS_MS      = 800;     // giu nut chup lau hon muc nay = che do nhan dien do vat
static bool           FALL_ENABLED       = true;    // false = tat phat hien te nga
static const int      CANE_AXIS          = 0;       // truc MPU6050 nam DOC than gay: 0 = X (mui ten X tren GY-521), 1 = Y, 2 = Z
static const uint32_t FALL_LIE_MS        = 10000;   // gay nam ngang lien tuc lau hon muc nay = nghi bi nga (khong can va dap)
static const float    FALL_LYING_DEG     = 25.0f;   // than gay lech mat dat it hon muc nay = gay dang nam tren dat
static const uint32_t FALL_CANCEL_MS     = 15000;   // thoi gian bam nut de huy truoc khi bao dong
static const uint32_t FALL_REPEAT_MS     = 20000;   // dang bao dong: nhac laptop doc lai moi 20 s
static const bool     DEBUG_IMU          = false;   // true = in gia toc + goc gay ra Serial moi 1 s (de kiem tra cach gan)
static bool           SPEAKER_ENABLED    = true;    // false = chua lap loa tren gay (luon doc qua laptop)
static const float    SPEAKER_VOLUME     = 0.6f;    // 0..1: am luong loa gay. 1.0 = to nhat (server da chuan hoa tieng ~90%). Dang chay pin qua XL6009 nen de 0.6 cho do sut ap; nguon khoe (USB / 2 cell + ha ap) thi tang len 1.0
static bool           SPEAKER_ALWAYS     = true;    // true = 100% doc tren loa gay (khong can nut loa); false = chi khi giu nut loa
static const bool     SPEAKER_STOP_ON_RELEASE = false;  // true = tha nut loa la dung doc ngay; false = doc het cau (an toan hon)
static const size_t   AUDIO_MAX_BYTES    = 640 * 1024;  // toi da ~20 s am thanh 16 kHz (de trong PSRAM)
static bool           REFLEX_ENABLED     = true;    // false = tat rung phan xa, sieu am chi do de gui kem anh
static bool           BENCH_MODE         = false;   // true = test tren ban: bo qua camera + WiFi, chi can cam USB (xem huong dan o dau file)
static const float    REFLEX_CM       = 150.0f;     // gan hon muc nay -> rung phan xa
static const float    REFLEX_FAST_CM  = 100.0f;     // gan hon muc nay -> nhip nhanh
static const float    REFLEX_SOLID_CM = 50.0f;      // gan hon muc nay -> rung lien tuc
static const uint32_t SENSOR_PERIOD_MS = 70;        // chu ky do sieu am
static const uint32_t ECHO_TIMEOUT_MS  = 28;        // ~4.8 m
static bool           DEBUG_DISTANCE   = false;     // in khoang cach ra Serial moi 0.5 s (go d de bat/tat)
// Neu server bao trai/phai nguoc voi thuc te: doi CAM_HMIRROR. Neu anh bi lon nguoc: doi CAM_VFLIP.
static const bool     CAM_VFLIP   = false;
static const bool     CAM_HMIRROR = true;    // OV5640 tren gay: anh bi lat nhu camera truoc dien thoai -> bat lat ngang

// ===================== SIEU AM (do bang ngat -> khong bi WiFi lam lech) =====================
static volatile uint32_t g_echoRiseUs  = 0;
static volatile uint32_t g_echoWidthUs = 0;
static volatile bool     g_echoDone    = false;
static volatile float    g_distCm      = -1.0f;   // khoang cach da loc (cm), -1 = khong thay vat

void IRAM_ATTR echoISR() {
  uint32_t now = micros();
  if (gpio_get_level((gpio_num_t)ECHO_PIN)) {
    g_echoRiseUs = now;
  } else {
    g_echoWidthUs = now - g_echoRiseUs;
    g_echoDone = true;
  }
}

static float echoWidthToCm(uint32_t us) {
  float cm = (float)us * 0.0343f / 2.0f;
  if (cm < 2.0f || cm > 400.0f) return -1.0f;
  return cm;
}

static float measureCm() {
  g_echoDone = false;
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(3);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);
  uint32_t t0 = millis();
  while (!g_echoDone && millis() - t0 < ECHO_TIMEOUT_MS) vTaskDelay(1);
  if (!g_echoDone) return -1.0f;
  return echoWidthToCm(g_echoWidthUs);
}

static float medianOf3(float a, float b, float c) {
  if (a > b) { float t = a; a = b; b = t; }
  if (b > c) { float t = b; b = c; c = t; }
  if (a > b) { float t = a; a = b; b = t; }
  return b;
}

struct SensorState {
  float    hist[3] = {999.0f, 999.0f, 999.0f};   // 999 = khong co echo
  int      idx = 0;
  uint32_t validCount = 0;
};

// Mot lan do + loc trung vi cua 3 lan gan nhat (can >= 2/3 lan thay vat moi tin)
static void sensorTick(SensorState& st) {
  float d = measureCm();
  if (d > 0) st.validCount++;
  st.hist[st.idx] = (d > 0) ? d : 999.0f;
  st.idx = (st.idx + 1) % 3;
  float m = medianOf3(st.hist[0], st.hist[1], st.hist[2]);
  g_distCm = (m >= 450.0f) ? -1.0f : m;
}

static void sensorTask(void*) {
  SensorState st;
  uint32_t bootMs = millis(), lastPrint = 0;
  bool warned = false;
  for (;;) {
    uint32_t t0 = millis();
    sensorTick(st);
    if (!warned && st.validCount == 0 && millis() - bootMs > 4000) {
      warned = true;
      Serial.println("[!] Sieu am chua thu duoc echo nao: kiem tra VCC/GND, Trig (GPIO21), Echo (GPIO47)");
    }
    if (DEBUG_DISTANCE && millis() - lastPrint > 500) {
      lastPrint = millis();
      float d = g_distCm;
      if (d > 0) Serial.printf("[US] %.0f cm\n", d);
      else       Serial.println("[US] khong co vat");
    }
    uint32_t used = millis() - t0;
    vTaskDelay(pdMS_TO_TICKS(used >= SENSOR_PERIOD_MS ? 1 : SENSOR_PERIOD_MS - used));
  }
}

// ===================== MOTOR RUNG =====================
struct Pattern { uint8_t pulses; uint16_t onMs; uint16_t gapMs; };

static QueueHandle_t g_patQ = nullptr;   // hang doi 1 phan tu: mau rung cho motor (server hoac phan hoi nut bam)

// Motor tren module can ~50 ms moi len du manh: neu go 'a' thay tick qua yeu thi tang 40 len 60-80
static const Pattern PAT_ACK   = {1, 40, 0};     // 1 tick rat ngan: da chup anh
static const Pattern PAT_READY = {2, 80, 100};   // 2 nhip ngan: da san sang
static const Pattern PAT_ERROR = {1, 800, 0};    // 1 nhip rat dai: loi
static const Pattern PAT_MODE  = {3, 50, 70};    // 3 nhip rat ngan: da vao che do nhan dien do vat
static const uint32_t MODE_BUZZ_MS = 3 * 50 + 2 * 70 + 40;   // thoi gian rung PAT_MODE (+ du) de cho het rung
static bool g_objMode = false;                   // lan chup nay la che do do vat (giu nut)

static void buzz(const Pattern& p) {
  if (g_patQ) xQueueOverwrite(g_patQ, &p);
}

// Ghi ra chan IN cua module rung, tu dao muc neu module kich muc thap
static void motorPinWrite(bool on) {
  digitalWrite(MOTOR_PIN, (on != MOTOR_ACTIVE_LOW) ? HIGH : LOW);
}

static bool reflexActive(float d) {
  return REFLEX_ENABLED && d > 0 && d < REFLEX_CM;
}

static void reflexTiming(float d, uint16_t& onMs, uint16_t& offMs) {
  if (d < REFLEX_SOLID_CM)     { onMs = 100; offMs = 0;   }   // lien tuc
  else if (d < REFLEX_FAST_CM) { onMs = 100; offMs = 100; }   // nhanh
  else                         { onMs = 100; offMs = 300; }   // cham
}

// zone: 0 = trai, 1 = truoc, 2 = phai; level: 1..3
static bool makePattern(int zone, int level, Pattern& p) {
  if (zone < 0 || zone > 2 || level <= 0) return false;
  p.pulses = (uint8_t)(zone + 1);
  p.onMs   = (level >= 3) ? 300 : (level == 2 ? 150 : 70);
  p.gapMs  = 150;
  return true;
}

struct MotorFsm {
  enum Mode : uint8_t { MODE_IDLE, MODE_REFLEX, MODE_SERVER };
  Mode     mode = MODE_IDLE;
  bool     on = false;
  uint8_t  idx = 0;
  uint32_t until = 0;
  Pattern  pat = {0, 0, 0};

  void start(const Pattern& p, uint32_t now) {
    pat = p; mode = MODE_SERVER; idx = 0; on = true; until = now + p.onMs;
  }

  // Tra ve true = motor bat. Phan xa luon uu tien, no cat ngang mau rung cua server.
  bool step(uint32_t now, float dist) {
    bool reflex = reflexActive(dist);
    if (reflex) {
      uint16_t onMs, offMs;
      reflexTiming(dist, onMs, offMs);
      if (mode != MODE_REFLEX) { mode = MODE_REFLEX; on = true; until = now + onMs; return true; }
      if (offMs == 0)          { on = true; until = now + onMs; return true; }
      if ((int32_t)(now - until) >= 0) { on = !on; until = now + (on ? onMs : offMs); }
      return on;
    }
    if (mode == MODE_REFLEX) { mode = MODE_IDLE; on = false; }
    if (mode == MODE_SERVER) {
      if ((int32_t)(now - until) >= 0) {
        if (on) {
          on = false;
          idx++;
          if (idx >= pat.pulses) { mode = MODE_IDLE; return false; }
          until = now + pat.gapMs;
        } else {
          on = true;
          until = now + pat.onMs;
        }
      }
      return on;
    }
    return false;
  }
};

static void motorTick(MotorFsm& fsm, bool& lastOut) {
  float d = g_distCm;
  uint32_t now = millis();
  bool reflex = reflexActive(d);
  if (!reflex && fsm.mode == MotorFsm::MODE_IDLE && g_patQ) {
    Pattern p;
    if (xQueueReceive(g_patQ, &p, 0) == pdTRUE) fsm.start(p, now);
  }
  bool out = fsm.step(now, d);
  if (out != lastOut) {
    motorPinWrite(out);
    lastOut = out;
  }
}

static void motorTask(void*) {
  MotorFsm fsm;
  bool lastOut = false;
  for (;;) {
    motorTick(fsm, lastOut);
    vTaskDelay(pdMS_TO_TICKS(10));
  }
}

// ===================== MPU6050: PHAT HIEN TE NGA =====================
static const uint8_t  MPU_ADDR          = 0x68;    // chan AD0 de trong / noi GND
static const float    FALL_UPRIGHT_DEG  = 35.0f;   // nghieng hon muc nay = gay da duoc dung len -> san sang bao lan moi
static const uint32_t FALL_GLITCH_MS    = 500;     // goc lech thoang qua ngan hon muc nay (rung motor, cham nhe) thi bo qua
static const uint32_t FALL_BUZZ_MS      = 3000;    // dang canh bao nga: rung lai moi 3 s
static const Pattern  PAT_FALL          = {5, 250, 150};   // 5 nhip dai: canh bao nga

static bool              g_imuOk     = false;
static volatile bool     g_fallFlag  = false;      // imuTask bao: vua phat hien nga
static volatile float    g_tiltDeg   = -1.0f;      // goc than gay so voi mat dat (do)
static volatile float    g_accelG    = 0.0f;       // do lon gia toc (g)
static volatile float    g_ax = 0, g_ay = 0, g_az = 0;   // 3 truc (g), de xem MPU gan dung chieu chua (lenh i)

// Goc than gay so voi mat dat: 0 = nam ngang, 90 = dung thang
static float caneTiltDeg(float ax, float ay, float az) {
  float a = sqrtf(ax * ax + ay * ay + az * az);
  if (a < 0.05f) return -1.0f;
  float along = (CANE_AXIS == 0) ? ax : (CANE_AXIS == 1 ? ay : az);
  float r = fabsf(along) / a;
  if (r > 1.0f) r = 1.0f;
  return asinf(r) * 57.29578f;
}

// Nhan biet nga: than gay nam ngang lien tuc FALL_LIE_MS. Khong can va dap. Tra ve true DUNG 1 LAN;
// phai dung gay len (nghieng > FALL_UPRIGHT_DEG) roi nam lai moi bao lan nua.
struct FallDetector {
  bool     armed = true;       // false = da bao roi, cho dung gay len moi tinh lan moi
  bool     lying = false;
  bool     has   = false;
  float    fx = 0, fy = 0, fz = 0;   // gia toc da loc: motor rung khong lam lech goc
  uint32_t tLie = 0, tOut = 0;

  bool update(float ax, float ay, float az, uint32_t now) {
    if (!has) { fx = ax; fy = ay; fz = az; has = true; }
    fx += 0.05f * (ax - fx);  fy += 0.05f * (ay - fy);  fz += 0.05f * (az - fz);   // ~0,2 s
    float tilt = caneTiltDeg(fx, fy, fz);
    if (tilt < 0.0f) return false;
    if (tilt > FALL_UPRIGHT_DEG && !armed) { armed = true; lying = false; }   // vua dung len: dem lai tu dau
    if (tilt < FALL_LYING_DEG) {
      if (!lying) { lying = true; tLie = now; }
      tOut = now;
    } else if (lying && (uint32_t)(now - tOut) > FALL_GLITCH_MS) {
      lying = false;                                       // da nhac gay len: dem lai tu dau
    }
    if (!lying || !armed || (uint32_t)(now - tLie) < FALL_LIE_MS) return false;
    armed = false;
    return true;
  }
};

static bool mpuWrite(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  Wire.write(val);
  return Wire.endTransmission() == 0;
}

static bool mpuRead(uint8_t reg, uint8_t* buf, int n) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)MPU_ADDR, n) != n) return false;
  for (int i = 0; i < n; i++) buf[i] = (uint8_t)Wire.read();
  return true;
}

// Gia toc 3 truc, don vi g (thang do +-8 g: 4096 = 1 g)
static bool mpuReadAccel(float& ax, float& ay, float& az) {
  uint8_t b[6];
  if (!mpuRead(0x3B, b, 6)) return false;
  ax = (int16_t)((b[0] << 8) | b[1]) / 4096.0f;
  ay = (int16_t)((b[2] << 8) | b[3]) / 4096.0f;
  az = (int16_t)((b[4] << 8) | b[5]) / 4096.0f;
  return true;
}

static bool mpuInit() {
  Wire.begin(MPU_SDA_PIN, MPU_SCL_PIN, 100000);          // 100 kHz: cham hon nhung ben hon khi tiep xuc header khong tot
  Wire.setTimeOut(20);                                   // loi thi bo cuoc nhanh, khong treo lau
  uint8_t who = 0;
  if (!mpuRead(0x75, &who, 1)) return false;             // khong co thiet bi o dia chi 0x68
  Serial.printf("[IMU] MPU6050 WHO_AM_I = 0x%02X\n", who);  // 0x68 la MPU6050 that; ban sao co the khac, van dung duoc
  return mpuWrite(0x6B, 0x01)                             // het ngu, dong ho tu con quay X
      && mpuWrite(0x1A, 0x02)                             // loc thong thap ~94 Hz (giu duoc dinh va dap)
      && mpuWrite(0x1C, 0x10);                            // gia toc +-8 g
}

// Go ket bus I2C: sau khi nguon chap chon hoac tiep xuc long, MPU co the giu SDA o muc thap
// -> moi lan doc deu bao "i2cWriteReadNonStop returned Error -1". Phat 9 nhip SCL + dieu kien STOP de MPU nha bus.
static void i2cBusRecover() {
  Wire.end();
  pinMode(MPU_SDA_PIN, INPUT_PULLUP);
  pinMode(MPU_SCL_PIN, OUTPUT_OPEN_DRAIN);
  digitalWrite(MPU_SCL_PIN, HIGH);
  delayMicroseconds(5);
  for (int i = 0; i < 9 && digitalRead(MPU_SDA_PIN) == LOW; i++) {
    digitalWrite(MPU_SCL_PIN, LOW);  delayMicroseconds(5);
    digitalWrite(MPU_SCL_PIN, HIGH); delayMicroseconds(5);
  }
  pinMode(MPU_SDA_PIN, OUTPUT_OPEN_DRAIN);              // STOP: SDA len cao trong luc SCL dang cao
  digitalWrite(MPU_SDA_PIN, LOW);  delayMicroseconds(5);
  digitalWrite(MPU_SCL_PIN, HIGH); delayMicroseconds(5);
  digitalWrite(MPU_SDA_PIN, HIGH); delayMicroseconds(5);
  pinMode(MPU_SDA_PIN, INPUT);
  pinMode(MPU_SCL_PIN, INPUT);
}

static const uint32_t MPU_FAIL_COUNT = 10;      // ~0,2 s doc loi lien tiep = MPU mat ket noi
static const uint32_t MPU_RETRY_MS   = 2000;    // mat ket noi: thu ket noi lai moi 2 s (khong doc 100 lan/giay nua -> het loi tran man hinh)

static void imuTask(void*) {
  FallDetector fd;
  uint32_t lastPrint = 0, errs = 0, lastLieS = 0;
  for (;;) {
    float ax, ay, az;
    if (mpuReadAccel(ax, ay, az) && (ax != 0 || ay != 0 || az != 0)) {   // ca 3 truc = 0: MPU bi sut ap nen ngu -> khoi dong lai no
      errs = 0;
      uint32_t now = millis();
      g_accelG = sqrtf(ax * ax + ay * ay + az * az);
      g_tiltDeg = caneTiltDeg(ax, ay, az);
      g_ax = ax; g_ay = ay; g_az = az;
      if (FALL_ENABLED && fd.update(ax, ay, az, now)) g_fallFlag = true;
      uint32_t lieS = (fd.lying && fd.armed) ? (now - fd.tLie) / 1000 : 0;    // in dem giay de de kiem tra
      if (lieS != lastLieS) {
        lastLieS = lieS;
        if (lieS > 0) Serial.printf("[NGA] Gay dang nam (goc %.0f do): %u/%u giay\n", (float)g_tiltDeg, (unsigned)lieS, (unsigned)(FALL_LIE_MS / 1000));
      }
      if (DEBUG_IMU && now - lastPrint > 1000) {
        lastPrint = now;
        Serial.printf("[IMU] |a| = %.2f g, than gay lech mat dat %.0f do\n", (float)g_accelG, (float)g_tiltDeg);
      }
    } else if (++errs >= MPU_FAIL_COUNT) {
      if (errs == MPU_FAIL_COUNT)
        Serial.println("[!] MPU6050 mat ket noi: tam dung, thu ket noi lai moi 2 s. Kiem tra MPU cam chat, day SDA (GPIO1), SCL (GPIO3)");
      vTaskDelay(pdMS_TO_TICKS(MPU_RETRY_MS));
      i2cBusRecover();
      if (mpuInit()) {
        errs = 0;
        g_imuOk = true;
        { bool ar = fd.armed; fd = FallDetector(); fd.armed = ar; }   // bat dau dem lai, khong dung so lieu cu
        Serial.println("[IMU] MPU6050 ket noi lai OK");
      }
      continue;
    }
    vTaskDelay(pdMS_TO_TICKS(10));                        // 100 lan/giay
  }
}

// ===================== DOC JSON TRA VE TU SERVER =====================
// Server tra ve vd: {"alert":"...","haptic":{"level":2,"zone":"front"},...}  hoac "haptic":null
// Ham nay chiu duoc ca dang gon lan dang co xuong dong/khoang trang, va thu tu khoa bat ky.
static int valueStart(const String& s, const char* key, int from) {
  String k = String("\"") + key + "\"";
  int i = s.indexOf(k, from);
  if (i < 0) return -1;
  i += (int)k.length();
  int n = (int)s.length();
  while (i < n && (s[i] == ' ' || s[i] == '\t' || s[i] == '\r' || s[i] == '\n')) i++;
  if (i >= n || s[i] != ':') return -1;
  i++;
  while (i < n && (s[i] == ' ' || s[i] == '\t' || s[i] == '\r' || s[i] == '\n')) i++;
  return (i < n) ? i : -1;
}

static bool parseHaptic(const String& body, Pattern& out) {
  int h = valueStart(body, "haptic", 0);
  if (h < 0 || body[h] != '{') return false;       // null hoac khong co
  int e = body.indexOf('}', h);
  if (e < 0) return false;
  int lv = valueStart(body, "level", h);
  int zn = valueStart(body, "zone", h);
  if (lv < 0 || lv >= e || zn < 0 || zn >= e) return false;
  int level = (int)body.substring(lv, e).toInt();
  int zone = -1;
  if (body[zn] == '"') {
    String z = body.substring(zn + 1, e);
    if (z.startsWith("left"))       zone = 0;
    else if (z.startsWith("front")) zone = 1;
    else if (z.startsWith("right")) zone = 2;
  }
  return makePattern(zone, level, out);
}

// ===================== CAMERA =====================
static bool g_camOk = false;

static bool initCamera() {
  if (!psramFound()) {
    Serial.println("[!] Khong thay PSRAM (Tools > PSRAM > OPI PSRAM)");
    return false;
  }
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer   = LEDC_TIMER_0;
  c.pin_d0 = Y2_GPIO_NUM; c.pin_d1 = Y3_GPIO_NUM; c.pin_d2 = Y4_GPIO_NUM; c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM; c.pin_d5 = Y7_GPIO_NUM; c.pin_d6 = Y8_GPIO_NUM; c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk  = XCLK_GPIO_NUM;
  c.pin_pclk  = PCLK_GPIO_NUM;
  c.pin_vsync = VSYNC_GPIO_NUM;
  c.pin_href  = HREF_GPIO_NUM;
  c.pin_sccb_sda = SIOD_GPIO_NUM;   // core cu bao loi: doi thanh pin_sscb_sda
  c.pin_sccb_scl = SIOC_GPIO_NUM;   // core cu bao loi: doi thanh pin_sscb_scl
  c.pin_pwdn  = PWDN_GPIO_NUM;
  c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = 20000000;
  c.pixel_format = PIXFORMAT_JPEG;
  c.frame_size   = FRAMESIZE_VGA;     // 640x480, khop voi 640 trong server
  c.jpeg_quality = 12;                // 10-15: so nho = anh net hon nhung nang hon
  c.fb_count     = 2;
  c.fb_location  = CAMERA_FB_IN_PSRAM;
  c.grab_mode    = CAMERA_GRAB_LATEST;

  esp_err_t err = esp_camera_init(&c);
  if (err != ESP_OK) {
    Serial.printf("[!] esp_camera_init loi 0x%X\n", (unsigned)err);
    return false;
  }
  sensor_t* s = esp_camera_sensor_get();
  if (s) {
    s->set_vflip(s, CAM_VFLIP ? 1 : 0);
    s->set_hmirror(s, CAM_HMIRROR ? 1 : 0);
  }
  return true;
}

// ---- Bat / tat camera theo tung lan bam nut (CAMERA_ON_DEMAND) ----
// Board nay khong noi chan PWDN cua camera ra GPIO (PWDN_GPIO_NUM = -1) nen khong ngat dien han duoc.
// Thay vao do: dua OV5640 vao che do ngu (thanh ghi 0x3008 = 0x42) roi go driver,
// driver tat luon xung nhip XCLK. Camera gan nhu khong chay nen het nong.
static bool g_camRunning = false;

static bool cameraOn() {
  if (g_camRunning) return true;
  g_camRunning = initCamera();
  if (g_camRunning) Serial.println("[CAM] Bat camera");
  return g_camRunning;
}

static void cameraOff() {
  if (!CAMERA_ON_DEMAND || !g_camRunning) return;   // che do chup lien tuc cu: giu camera chay
  sensor_t* s = esp_camera_sensor_get();
  if (s && s->id.PID == OV5640_PID && s->set_reg) s->set_reg(s, 0x3008, 0xff, 0x42);   // OV5640 ngu
  esp_camera_deinit();                                // giai phong bo dem, dung XCLK
  g_camRunning = false;
  Serial.println("[CAM] Tat camera");
}

// ===================== WIFI + GUI ANH =====================
// Nhieu mang WiFi: WiFi 1 (nha) va WiFi 2 (diem phat cua dien thoai), thu lan luot
static int g_wifiIdx = 0;                       // mang dang dung / dang thu
static int wifiCount() { return (WIFI2_SSID && WIFI2_SSID[0]) ? 2 : 1; }
static int wifiSlot(int i) { return (WIFI_PHONE_FIRST && wifiCount() == 2) ? 1 - i : i; }   // thu tu thu: 0 = WiFi nha, 1 = dien thoai
static const char* wifiSsid(int i) { return wifiSlot(i) == 0 ? WIFI_SSID : WIFI2_SSID; }
static void wifiBeginIdx(int i) { WiFi.begin(wifiSsid(i), wifiSlot(i) == 0 ? WIFI_PASS : WIFI2_PASS); }

// ---- Tim laptop tren diem phat dien thoai ----
static int g_phoneHost = 0;                     // so cuoi IP laptop tren diem phat (0 = chua tim thay)

static bool onPhoneWifi() {
  return WiFi.status() == WL_CONNECTED && WIFI2_SSID && WIFI2_SSID[0] && WiFi.SSID() == String(WIFI2_SSID);
}

// Thu mo cong SERVER_PORT o 172.20.10.2..14 (diem phat iPhone cap IP trong dai nay, .1 la dien thoai).
// May nao dang mo cong 5000 = laptop dang chay chay_server.bat. Mat toi da khoang 4 giay, tim xong thi nho lai.
static bool findLaptopOnPhone() {
  IPAddress me = WiFi.localIP();
  int base = me[3] & 0xF0;                      // dau khoi /28 chua IP cua gay (iPhone: 0 -> .0 .. .15)
  for (int k = 0; k < 14; k++) {
    int last = (k == 0) ? (g_phoneHost ? g_phoneHost : base + 2) : base + 1 + k;
    if (k > 0 && last == (g_phoneHost ? g_phoneHost : base + 2)) continue;   // da thu o luot dau
    if (last == me[3] || last <= base || last >= base + 15) continue;
    IPAddress ip(me[0], me[1], me[2], last);
    WiFiClient c;
    if (c.connect(ip, SERVER_PORT, 300)) {
      c.stop();
      g_phoneHost = last;
      Serial.printf("[+] Tim thay laptop tren diem phat: %s:%u\n", ip.toString().c_str(), (unsigned)SERVER_PORT);
      return true;
    }
  }
  g_phoneHost = 0;
  Serial.println("[!] Khong tim thay laptop tren diem phat: laptop da vao diem phat va chay chay_server.bat chua? (tuong lua Windows?)");
  return false;
}

static String serverUrl() {
  if (USE_NGROK) return String(SERVER_URL_NGROK);
  if (onPhoneWifi()) {
    if (!g_phoneHost) findLaptopOnPhone();
    IPAddress me = WiFi.localIP();
    int last = g_phoneHost ? g_phoneHost : ((me[3] & 0xF0) + 2);   // chua tim thay: doan .2 (may vao diem phat dau tien)
    return String("http://") + IPAddress(me[0], me[1], me[2], last).toString() + ":" + String(SERVER_PORT) + "/upload";
  }
  return String(SERVER_URL_HOME);
}

static void serverForget() { g_phoneHost = 0; }  // gui loi: lan sau tim lai laptop (co the laptop doi IP)

static void connectWiFi() {
  if (WiFi.status() == WL_CONNECTED) return;
  WiFi.mode(WIFI_STA);
  for (int i = 0; i < wifiCount() && WiFi.status() != WL_CONNECTED; i++) {
    g_wifiIdx = i;
    Serial.printf("[*] Ket noi WiFi %s ", wifiSsid(i));
    if (i > 0) WiFi.disconnect();
    wifiBeginIdx(i);
    uint32_t t0 = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) {
      delay(500);
      Serial.print(".");
    }
    if (WiFi.status() != WL_CONNECTED) Serial.println(" khong duoc");
  }
  if (WiFi.status() == WL_CONNECTED) {
    WiFi.setSleep(WIFI_POWER_SAVE); // true: WiFi ngu giua cac goi cho mat; false: tre thap nhat nhung nong hon
    if (WIFI_TX_LOW) WiFi.setTxPower(WIFI_POWER_15dBm);   // phat yeu hon mot chut: bot dong dinh, pin AA do sut ap
    WiFi.setAutoReconnect(true);
    Serial.printf("\n[+] Da ket noi, IP: %s\n", WiFi.localIP().toString().c_str());
    if (!USE_NGROK && onPhoneWifi()) findLaptopOnPhone();
  } else {
    Serial.println("\n[!] Ket noi WiFi that bai (tang phan xa van chay binh thuong)");
  }
}

// ===================== LOA TREN GAY (I2S -> MAX98357A) =====================
static bool speakerHeld() {
  return SPEAKER_ENABLED && (SPEAKER_ALWAYS || digitalRead(SPK_BUTTON_PIN) == LOW);
}

#if SPK_NEW_API
static I2SClass g_i2s;
static bool spkBegin(uint32_t rate) {
  g_i2s.setPins(I2S_BCLK_PIN, I2S_LRC_PIN, I2S_DOUT_PIN);
  return g_i2s.begin(I2S_MODE_STD, rate, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO);
}
static void spkWrite(const int16_t* frames, size_t nFrames) {
  g_i2s.write((uint8_t*)frames, nFrames * 4);
}
static void spkEnd() { g_i2s.end(); }
#else
static bool spkBegin(uint32_t rate) {
  i2s_config_t cfg;
  memset(&cfg, 0, sizeof(cfg));
  cfg.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX);
  cfg.sample_rate = rate;
  cfg.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
  cfg.channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT;
  cfg.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  cfg.dma_buf_count = 8;
  cfg.dma_buf_len = 256;
  cfg.tx_desc_auto_clear = true;
  if (i2s_driver_install(I2S_NUM_0, &cfg, 0, nullptr) != ESP_OK) return false;
  i2s_pin_config_t pins;
  memset(&pins, 0, sizeof(pins));
  pins.mck_io_num = I2S_PIN_NO_CHANGE;
  pins.bck_io_num = I2S_BCLK_PIN;
  pins.ws_io_num = I2S_LRC_PIN;
  pins.data_out_num = I2S_DOUT_PIN;
  pins.data_in_num = I2S_PIN_NO_CHANGE;
  if (i2s_set_pin(I2S_NUM_0, &pins) != ESP_OK) {
    i2s_driver_uninstall(I2S_NUM_0);
    return false;
  }
  i2s_zero_dma_buffer(I2S_NUM_0);
  return true;
}
static void spkWrite(const int16_t* frames, size_t nFrames) {
  size_t written = 0;
  i2s_write(I2S_NUM_0, frames, nFrames * 4, &written, portMAX_DELAY);
}
static void spkEnd() {
  i2s_zero_dma_buffer(I2S_NUM_0);
  i2s_driver_uninstall(I2S_NUM_0);
}
#endif

static int16_t scaleSample(int32_t s) {
  int32_t v = (int32_t)(s * SPEAKER_VOLUME);
  if (v > 32767) v = 32767;
  if (v < -32768) v = -32768;
  return (int16_t)v;
}

// File WAV server gui: PCM 16 bit, 1 kenh, 16 kHz (doc duoc ca 2 kenh / tan so khac)
struct WavInfo { uint32_t rate; uint16_t channels; uint16_t bits; size_t dataOff; size_t dataLen; };
static uint16_t rdLE16(const uint8_t* p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static uint32_t rdLE32(const uint8_t* p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static bool parseWav(const uint8_t* b, size_t n, WavInfo& w) {
  if (!b || n < 44 || memcmp(b, "RIFF", 4) != 0 || memcmp(b + 8, "WAVE", 4) != 0) return false;
  bool haveFmt = false;
  size_t i = 12;
  while (i + 8 <= n) {
    uint32_t sz = rdLE32(b + i + 4);
    if (memcmp(b + i, "fmt ", 4) == 0) {
      if (sz < 16 || i + 8 + 16 > n) return false;
      if (rdLE16(b + i + 8) != 1) return false;          // chi nhan PCM, khong nen
      w.channels = rdLE16(b + i + 10);
      w.rate     = rdLE32(b + i + 12);
      w.bits     = rdLE16(b + i + 22);
      haveFmt = true;
    } else if (memcmp(b + i, "data", 4) == 0) {
      w.dataOff = i + 8;
      w.dataLen = sz < n - w.dataOff ? sz : n - w.dataOff;
      return haveFmt && w.bits == 16 && (w.channels == 1 || w.channels == 2) &&
             w.rate >= 8000 && w.rate <= 48000;
    }
    if (sz > n) return false;
    i += 8 + (size_t)sz + (sz & 1);
  }
  return false;
}

static bool playWav(const uint8_t* b, size_t n) {
  WavInfo w;
  if (!parseWav(b, n, w)) {
    Serial.println("[!] Am thanh khong dung dinh dang WAV 16 bit");
    return false;
  }
  if (!spkBegin(w.rate)) {
    Serial.println("[!] Khong khoi dong duoc I2S cho loa");
    return false;
  }
  const size_t CHUNK = 256;
  static int16_t out[CHUNK * 2];
  size_t frameBytes = 2u * w.channels;
  size_t frames = w.dataLen / frameBytes;
  const uint8_t* d = b + w.dataOff;
  bool stopped = false;
  for (size_t f = 0; f < frames;) {
    size_t k = frames - f < CHUNK ? frames - f : CHUNK;
    for (size_t j = 0; j < k; j++) {
      const uint8_t* p = d + (f + j) * frameBytes;
      int16_t l = scaleSample((int16_t)rdLE16(p));
      int16_t r = w.channels == 2 ? scaleSample((int16_t)rdLE16(p + 2)) : l;
      out[2 * j] = l;
      out[2 * j + 1] = r;
    }
    spkWrite(out, k);
    f += k;
    if (SPEAKER_STOP_ON_RELEASE && !speakerHeld()) { stopped = true; break; }
  }
  memset(out, 0, sizeof(out));
  spkWrite(out, CHUNK);                    // vai ms im lang cho khoi 'bup' cuoi cau
  spkEnd();
  if (stopped) Serial.println("[i] Da tha nut loa: dung doc");
  return true;
}

// Tieng beep thu loa (lenh 's'), khong can server
static bool playTone(uint16_t hz, uint16_t ms) {
  const uint32_t rate = 16000;
  if (!spkBegin(rate)) return false;
  const size_t CHUNK = 256;
  static int16_t out[CHUNK * 2];
  size_t total = (size_t)rate * ms / 1000;
  for (size_t f = 0; f < total;) {
    size_t k = total - f < CHUNK ? total - f : CHUNK;
    for (size_t j = 0; j < k; j++) {
      float x = sinf(6.2831853f * hz * (float)(f + j) / (float)rate);
      int16_t v = scaleSample((int32_t)(x * 12000.0f));
      out[2 * j] = v;
      out[2 * j + 1] = v;
    }
    spkWrite(out, k);
    f += k;
  }
  memset(out, 0, sizeof(out));
  spkWrite(out, CHUNK);
  spkEnd();
  return true;
}

// ---- HTTP (cung mang) hoac HTTPS (ngrok) tuy dia chi; moi yeu cau deu kem ma bi mat cua gay ----
static const uint32_t NET_CONNECT_MS = 8000;    // du cho bat tay HTTPS qua 4G
static const uint32_t NET_TIMEOUT_MS = 20000;
static WiFiClient       g_netPlain;
static WiFiClientSecure g_netTls;
static bool httpBegin(HTTPClient& http, const String& url) {
  bool ok;
  if (url.startsWith("https://")) {
    g_netTls.setInsecure();                      // khong kiem chung chi (du cho do an); du lieu van duoc ma hoa
    ok = http.begin(g_netTls, url);
  } else {
    ok = http.begin(g_netPlain, url);
  }
  if (ok) {
    if (CANE_KEY[0]) http.addHeader("X-Cane-Key", CANE_KEY);
    http.addHeader("ngrok-skip-browser-warning", "1");
  }
  return ok;
}

static String serverBase() {                // "http://ip:5000/upload" -> "http://ip:5000"
  String u = serverUrl();
  int i = u.indexOf("/upload");
  return i > 0 ? u.substring(0, i) : u;
}

// ===================== CHAN DOAN KHI CHAY PIN =====================
// Chay pin thi khong co Serial. Gay ghi "dang lam buoc nao" vao RTC RAM (giu duoc qua lan khoi dong lai,
// chi mat khi rut nguon han). Neu gay khoi dong lai vi SUT AP / CRASH / TREO, lan sau co WiFi gay gui ve
// laptop (POST /diag): ly do + buoc dang lam + da chay bao lau + RAM con trong. Cua so server in ra va ghi
// vao file nhat_ky_chan_doan.txt.
static const bool     DIAG_ENABLED = true;
static const uint32_t LOOP_WDT_S   = 45;     // vong lap chinh dung qua 45 s -> tu khoi dong lai, bao "BI TREO"
enum { ST_IDLE = 0, ST_CAM_ON, ST_CAPTURE, ST_SEND, ST_AUDIO_GET, ST_AUDIO_PLAY, ST_FALL_SEND, ST_BOOT, ST_COUNT };
static const char* const STEP_CODE[ST_COUNT] = { "idle", "cam_on", "capture", "send", "audio_get", "audio_play", "fall_send", "boot" };
static const uint32_t DIAG_MAGIC = 0xC0FFEE42u;
static RTC_NOINIT_ATTR uint32_t r_magic;
static RTC_NOINIT_ATTR uint32_t r_step;
static RTC_NOINIT_ATTR uint32_t r_upS;
static RTC_NOINIT_ATTR uint32_t r_heap;
static RTC_NOINIT_ATTR uint32_t r_boots;
static RTC_NOINIT_ATTR uint32_t r_presses;

static uint32_t     g_prevStep = ST_IDLE, g_prevUp = 0, g_prevHeap = 0, g_prevPresses = 0;
static bool         g_diagPending = false;
static uint8_t      g_diagTries   = 0;
static uint32_t     g_diagNext    = 0;
static bool         g_wdtOn       = false;
static TaskHandle_t g_loopTask    = nullptr;

static void diagStep(uint32_t st) {
  r_step = st;
  r_upS  = millis() / 1000;
  r_heap = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
  if (g_wdtOn && xTaskGetCurrentTaskHandle() == g_loopTask) esp_task_wdt_reset();   // moi buoc co them 45 s
}

static const char* resetReasonCode() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON:   return "poweron";
    case ESP_RST_EXT:       return "ext";
    case ESP_RST_SW:        return "sw";
    case ESP_RST_PANIC:     return "panic";
    case ESP_RST_INT_WDT:   return "int_wdt";
    case ESP_RST_TASK_WDT:  return "task_wdt";
    case ESP_RST_WDT:       return "wdt";
    case ESP_RST_BROWNOUT:  return "brownout";
    case ESP_RST_DEEPSLEEP: return "deepsleep";
    default:                return "other";
  }
}

static bool resetAbnormal() {
  esp_reset_reason_t w = esp_reset_reason();
  return w == ESP_RST_BROWNOUT || w == ESP_RST_PANIC || w == ESP_RST_INT_WDT || w == ESP_RST_TASK_WDT || w == ESP_RST_WDT;
}

// Goi som nhat trong setup(): doc lai buoc cua lan chay truoc roi bat dau ghi cho lan nay
static void diagBoot() {
  bool valid = (r_magic == DIAG_MAGIC) && r_step < ST_COUNT;
  g_prevStep    = valid ? r_step : ST_IDLE;
  g_prevUp      = valid ? r_upS : 0;
  g_prevHeap    = valid ? r_heap : 0;
  g_prevPresses = valid ? r_presses : 0;
  r_boots   = resetAbnormal() ? ((valid ? r_boots : 0) + 1) : 0;
  r_magic   = DIAG_MAGIC;
  r_presses = 0;
  diagStep(ST_BOOT);
  g_diagPending = DIAG_ENABLED;            // luon bao 1 lan sau moi lan khoi dong (ke ca binh thuong)
  if (resetAbnormal())
    Serial.printf("[DIAG] Lan truoc gay dung o buoc '%s' (da chay %lu s, bam chup %lu lan, RAM trong %lu byte), bat thuong lan thu %lu\n",
                  STEP_CODE[g_prevStep], (unsigned long)g_prevUp, (unsigned long)g_prevPresses,
                  (unsigned long)g_prevHeap, (unsigned long)r_boots);
}

static void sendDiag() {
  HTTPClient http;
  http.setConnectTimeout(NET_CONNECT_MS);
  http.setTimeout(8000);
  if (!httpBegin(http, serverBase() + "/diag")) return;
  http.addHeader("X-Reset", resetReasonCode());
  http.addHeader("X-Last-Step", STEP_CODE[g_prevStep < ST_COUNT ? g_prevStep : ST_IDLE]);
  http.addHeader("X-Last-Uptime", String((unsigned long)g_prevUp));
  http.addHeader("X-Last-Heap", String((unsigned long)g_prevHeap));
  http.addHeader("X-Presses", String((unsigned long)g_prevPresses));
  http.addHeader("X-Boots", String((unsigned long)r_boots));
  http.addHeader("X-Heap", String((unsigned long)heap_caps_get_free_size(MALLOC_CAP_INTERNAL)));
  http.addHeader("X-Rssi", String((int)WiFi.RSSI()));
  static uint8_t empty[1] = {0};
  int code = http.POST(empty, 0);
  http.end();
  Serial.printf("[DIAG] Gui bao cao khoi dong ve laptop: %d\n", code);
  if (code == 200 || code == 404) g_diagPending = false;   // 404: server cu chua co /diag, thoi khong gui nua
}

// Goi trong loop(): co WiFi thi gui bao cao, loi thi thu lai moi 30 s (toi da 10 lan)
static void diagTick(uint32_t now) {
  if (!g_diagPending || WiFi.status() != WL_CONNECTED || (int32_t)(now - g_diagNext) < 0) return;
  g_diagNext = now + 30000;
  if (++g_diagTries > 10) { g_diagPending = false; return; }
  sendDiag();
}

static void startLoopWatchdog() {
  if (!LOOP_WDT_S) return;
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  esp_task_wdt_config_t cfg = { .timeout_ms = LOOP_WDT_S * 1000, .idle_core_mask = 0, .trigger_panic = true };
  if (esp_task_wdt_reconfigure(&cfg) != ESP_OK) esp_task_wdt_init(&cfg);
#else
  esp_task_wdt_init(LOOP_WDT_S, true);     // da khoi tao san thi chi doi thoi gian
#endif
  g_loopTask = xTaskGetCurrentTaskHandle();
  esp_err_t r = esp_task_wdt_add(g_loopTask);
  g_wdtOn = (r == ESP_OK || r == ESP_ERR_INVALID_ARG);   // INVALID_ARG: vong lap da duoc theo doi san
  Serial.printf("[*] Tu khoi dong lai neu treo qua %lu s: %s\n", (unsigned long)LOOP_WDT_S, g_wdtOn ? "bat" : "KHONG bat duoc");
}

// Server tra ve "audio":"/tts/<ten>.wav" khi gay xin doc tren loa gay
static String parseAudio(const String& body) {
  int a = valueStart(body, "audio", 0);
  if (a < 0 || body[a] != '"') return String();
  int e = body.indexOf('"', a + 1);
  if (e < 0) return String();
  String p = body.substring(a + 1, e);
  return p.startsWith("/") ? p : String();
}

static uint8_t* httpGetToPsram(const String& url, size_t& n) {
  n = 0;
  HTTPClient http;
  http.setConnectTimeout(NET_CONNECT_MS);
  http.setTimeout(NET_TIMEOUT_MS);
  if (!httpBegin(http, url)) return nullptr;
  int code = http.GET();
  int len = (code == 200) ? http.getSize() : -1;
  if (code != 200 || len <= 44 || (size_t)len > AUDIO_MAX_BYTES) {
    Serial.printf("[!] Tai am thanh loi: ma %d, %d byte\n", code, len);
    http.end();
    return nullptr;
  }
  uint8_t* buf = (uint8_t*)ps_malloc((size_t)len);
  if (!buf) {
    Serial.println("[!] Het bo nho de tai am thanh");
    http.end();
    return nullptr;
  }
  WiFiClient* s = http.getStreamPtr();
  size_t got = 0;
  uint32_t t0 = millis();
  while (s && got < (size_t)len && (uint32_t)(millis() - t0) < NET_TIMEOUT_MS) {
    int a = s->available();
    if (a > 0) {
      size_t want = (size_t)len - got;
      if ((size_t)a < want) want = (size_t)a;
      int r = s->read(buf + got, want);
      if (r > 0) got += (size_t)r;
    } else {
      delay(2);
    }
  }
  http.end();
  if (got != (size_t)len) {
    Serial.printf("[!] Tai am thanh thieu: %u / %d byte\n", (unsigned)got, len);
    free(buf);
    return nullptr;
  }
  n = got;
  return buf;
}

static bool playFromServer(const String& path) {
  size_t n = 0;
  diagStep(ST_AUDIO_GET);
  uint8_t* buf = httpGetToPsram(serverBase() + path, n);
  if (!buf) return false;
  Serial.printf("[Loa] Doc tren loa gay (%u byte)\n", (unsigned)n);
  diagStep(ST_AUDIO_PLAY);
  bool ok = playWav(buf, n);
  free(buf);
  return ok;
}

// Loa gay khong doc duoc -> nho laptop doc thay: "/tts/abc.wav" -> GET /replay/abc.wav
static bool askServerToSpeak(const String& path) {
  int slash = -1;
  for (int i = (int)path.length() - 1; i >= 0; i--) {
    if (path[i] == '/') { slash = i; break; }
  }
  String name = path.substring((unsigned)(slash + 1), path.length());
  HTTPClient http;
  http.setConnectTimeout(NET_CONNECT_MS);
  http.setTimeout(NET_TIMEOUT_MS);
  if (!httpBegin(http, serverBase() + "/replay/" + name)) return false;
  int code = http.GET();
  http.end();
  return code == 200;
}

// Chup DUNG 1 anh (sau khi tay het rung) roi gui len server. Tra ve true neu server tra loi 200.
// toCane = true: dang giu nut loa -> xin server gui am thanh ve doc tren loa gay.
static bool captureAndSend(bool toCane = false) {
  camera_fb_t* fb = nullptr;
  float dist = -1.0f;
  diagStep(ST_CAM_ON);
  if (CAMERA_ON_DEMAND) {
    // Camera dang tat: bat len, bo vai anh dau (toi, am mau) cho cam bien kip chinh sang
    if (!cameraOn()) {
      Serial.println("[!] Khong bat duoc camera");
      return false;
    }
    diagStep(ST_CAPTURE);
    uint32_t t0 = millis();
    uint32_t wait = CAMERA_WARMUP_MS > CAPTURE_SETTLE_MS ? CAMERA_WARMUP_MS : CAPTURE_SETTLE_MS;
    for (int i = 0; i < 100 && (uint32_t)(millis() - t0) < wait; i++) {   // 100: chan tren phong khi camera treo
      camera_fb_t* w = esp_camera_fb_get();
      if (!w) break;
      esp_camera_fb_return(w);
    }
    while ((uint32_t)(millis() - t0) < CAPTURE_SETTLE_MS) delay(10);   // luon cho gay het rung
    dist = g_distCm;
    fb = esp_camera_fb_get();
  } else {
    delay(CAPTURE_SETTLE_MS);              // cho cay gay het rung sau cu bam nut
    camera_fb_t* stale = esp_camera_fb_get();   // khung nam san trong bo dem co the chup TRUOC luc bam
    if (stale) esp_camera_fb_return(stale);
    dist = g_distCm;                       // khoang cach phia truoc tai thoi diem chup
    fb = esp_camera_fb_get();              // khung moi, chup sau khi bam
  }
  if (!fb) {
    Serial.println("[!] Khong chup duoc anh");
    cameraOff();
    return false;
  }
  buzz(PAT_ACK);                         // 1 tick: da chup, dang gui (anh da lay xong nen rung khong lam nhoe anh)
  Serial.printf("[*] Anh %u byte, khoang cach truoc: %.1f cm\n", (unsigned)fb->len, dist);

  // Che do bat theo yeu cau: chep anh ra PSRAM roi tat camera NGAY, khong de camera chay trong luc gui
  size_t   len = fb->len;
  uint8_t* jpg = nullptr;
  if (CAMERA_ON_DEMAND) {
    jpg = (uint8_t*)ps_malloc(len);
    if (jpg) {
      memcpy(jpg, fb->buf, len);
      esp_camera_fb_return(fb);
      fb = nullptr;
      cameraOff();
    }                                    // het bo nho: gui thang tu bo dem, tat camera sau khi gui
  }
  uint8_t* data = jpg ? jpg : fb->buf;

  String distStr = String(dist, 1);      // -1.0 neu khong co vat
  diagStep(ST_SEND);
  HTTPClient http;
  http.setConnectTimeout(NET_CONNECT_MS);
  http.setTimeout(NET_TIMEOUT_MS);
  httpBegin(http, serverUrl());
  http.addHeader("Content-Type", "image/jpeg");
  http.addHeader("X-Mode", g_objMode ? "dovat" : "button");   // button: do duong; dovat: nhan dien do vat (giu nut)
  http.addHeader("X-Dist-Front", distStr);     // server v2
  http.addHeader("X-Distance-CM", distStr);    // server cu (v1)
  http.addHeader("X-Speaker", toCane ? "cane" : "wifi");   // cane = doc tren loa gay, wifi = laptop doc
  http.addHeader("X-Heap", String((unsigned long)heap_caps_get_free_size(MALLOC_CAP_INTERNAL)));   // RAM trong: server in ra de theo doi
  int code = http.POST(data, len);
  if (fb) {
    esp_camera_fb_return(fb);                  // luon tra bo dem ve cho driver
    cameraOff();
  }
  free(jpg);

  bool ok = false;
  String audio;
  if (code == 200) {
    ok = true;
    String body = http.getString();
    audio = parseAudio(body);
    Pattern p;
    if (parseHaptic(body, p)) {
      buzz(p);
      Serial.printf("[+] Server: rung %u nhip, moi nhip %u ms\n", (unsigned)p.pulses, (unsigned)p.onMs);
    } else {
      Serial.println("[+] Server: OK (khong can rung)");
    }
  } else if (code > 0) {
    Serial.printf("[!] Server tra ve ma %d\n", code);
  } else {
    Serial.printf("[!] Gui that bai: %s\n", http.errorToString(code).c_str());
    serverForget();                            // lan bam sau tim lai laptop
  }
  http.end();
  if (ok && toCane && audio.length() > 0 && !playFromServer(audio)) {
    Serial.println("[!] Loa gay khong doc duoc -> nho laptop doc thay");
    askServerToSpeak(audio);
  }
  return ok;
}

// ===================== NUT BAM =====================
struct Debounce {
  bool     stable  = false;     // trang thai on dinh: true = dang bam
  bool     lastRaw = false;
  uint32_t since   = 0;

  // Tra ve true DUNG 1 LAN luc nut vua duoc bam (da on dinh >= BUTTON_DEBOUNCE_MS)
  bool update(bool raw, uint32_t now) {
    if (raw != lastRaw) { lastRaw = raw; since = now; }
    if (raw != stable && (uint32_t)(now - since) >= BUTTON_DEBOUNCE_MS) {
      stable = raw;
      return raw;
    }
    return false;
  }
  // Lay trang thai hien tai lam moc (dung luc khoi dong va sau khi xu ly xong,
  // de giu nut hoac bam trong luc dang xu ly khong bi tinh thanh lan bam moi)
  void sync(bool raw, uint32_t now) { stable = raw; lastRaw = raw; since = now; }
};

static Debounce g_btn;

// Phan biet bam nhanh / giu nut (dua tren trang thai da chong doi cua g_btn)
enum { PRESS_NONE = 0, PRESS_SHORT = 1, PRESS_LONG = 2 };
struct PressFsm {
  bool     down  = false;   // dang giu nut
  bool     fired = false;   // lan giu nay da xu ly roi (giu lau, hoac dang giu tu truoc) -> nha ra khong tinh nua
  uint32_t t0    = 0;

  int update(bool pressed, uint32_t now) {
    if (pressed && !down) { down = true; fired = false; t0 = now; return PRESS_NONE; }
    if (pressed && !fired && (uint32_t)(now - t0) >= LONG_PRESS_MS) { fired = true; return PRESS_LONG; }
    if (!pressed && down) { down = false; bool f = fired; fired = false; return f ? PRESS_NONE : PRESS_SHORT; }
    return PRESS_NONE;
  }
  // Sau khi xu ly xong / luc khoi dong: neu van dang giu thi lan nha tay sap toi khong tinh la bam
  void sync(bool pressed) { down = pressed; fired = pressed; }
};
static PressFsm g_press;
static uint32_t g_lastWifiTry = 0;

static bool readButtonRaw() {
  if (digitalRead(BUTTON_PIN) == LOW) return true;                         // nut ngoai o tay cam
  if (USE_BOOT_BUTTON && digitalRead(BOOT_BUTTON_PIN) == LOW) return true; // nut BOOT tren board
  return false;
}

static void handlePress(bool objMode = false) {
  g_objMode = objMode;
  r_presses++;
  Serial.println(objMode ? "[BTN] Giu nut: nhan dien do vat" : "[BTN] Da bam nut");
  if (objMode) {
    buzz(PAT_MODE);                              // 3 nhip ngan: biet la dang o che do do vat
    if (!CAMERA_ON_DEMAND) delay(MODE_BUZZ_MS);  // camera chay san: cho het rung moi chup (bat camera thi da du lau)
  }
  bool cane = speakerHeld();              // dang giu nut loa -> doc tren loa gay
  if (cane) Serial.println(SPEAKER_ALWAYS ? "[BTN] Ket qua doc tren loa gay" : "[BTN] Dang giu nut loa: ket qua doc tren loa gay");
  bool ok = false;
  if (!g_camOk)                           Serial.println("[!] Camera chua san sang");
  else if (WiFi.status() != WL_CONNECTED) Serial.println("[!] Chua co WiFi");
  else                                    ok = captureAndSend(cane);
  if (!ok) buzz(PAT_ERROR);
  g_btn.sync(readButtonRaw(), millis());   // bo qua nut giu / bam them trong luc dang xu ly
  g_press.sync(g_btn.stable);
  g_objMode = false;
  diagStep(ST_IDLE);
}

// ===================== CANH BAO TE NGA =====================
enum { FALL_OFF = 0, FALL_ASK = 1, FALL_ALARM = 2 };
static uint8_t  g_fallSt    = FALL_OFF;   // ASK: dang hoi nguoi dung (cho bam nut huy); ALARM: dang bao dong
static uint32_t g_fallT0    = 0;
static uint32_t g_fallSent  = 0;
static uint32_t g_fallBuzz  = 0;

static String fallUrl() {                     // "http://ip:5000/upload" -> "http://ip:5000/fall"
  String u = serverUrl();
  int i = u.indexOf("/upload");
  return (i > 0 ? u.substring(0, i) : u) + "/fall";
}

// kind: "suspect" (hoi nguoi dung), "alarm" (bao dong), "cancel" (da huy)
static bool sendFallEvent(const char* kind) {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.printf("[FALL] Chua co WiFi, khong bao duoc laptop (%s)\n", kind);
    return false;
  }
  static uint8_t empty[1] = {0};
  diagStep(ST_FALL_SEND);
  HTTPClient http;
  http.setConnectTimeout(NET_CONNECT_MS);
  http.setTimeout(NET_TIMEOUT_MS);
  httpBegin(http, fallUrl());
  http.addHeader("X-Fall", kind);
  bool cane = speakerHeld();                  // doc cau hoi / bao dong tren loa gay
  http.addHeader("X-Speaker", cane ? "cane" : "wifi");
  int code = http.POST(empty, 0);
  String audio;
  if (code == 200 && cane) audio = parseAudio(http.getString());
  http.end();
  if (code != 200) Serial.printf("[FALL] Laptop khong nhan (%d)\n", code);
  if (audio.length() > 0 && !playFromServer(audio)) {
    Serial.println("[!] Loa gay khong doc duoc -> nho laptop doc thay");
    askServerToSpeak(audio);
  }
  diagStep(ST_IDLE);
  return code == 200;
}

// Goi trong loop(). Tra ve true neu lan bam nut nay da dung de HUY canh bao nga (khong chup anh).
static bool fallTick(uint32_t now, int press) {
  if (g_fallFlag) {
    g_fallFlag = false;
    if (g_fallSt == FALL_OFF) {
      g_fallSt = FALL_ASK;
      g_fallT0 = g_fallSent = now;
      g_fallBuzz = now - FALL_BUZZ_MS;        // rung ngay
      Serial.println("[FALL] Gay nam duoi dat qua 10 giay: co the nguoi dung bi nga. Bam nut de huy");
      sendFallEvent("suspect");
    }
  }
  if (g_fallSt == FALL_OFF) return false;
  if (press != PRESS_NONE) {
    g_fallSt = FALL_OFF;
    Serial.println("[FALL] Nguoi dung bam nut: huy canh bao nga");
    buzz(PAT_READY);
    sendFallEvent("cancel");
    return true;
  }
  if ((uint32_t)(now - g_fallBuzz) >= FALL_BUZZ_MS) { g_fallBuzz = now; buzz(PAT_FALL); }
  if (g_fallSt == FALL_ASK && (uint32_t)(now - g_fallT0) >= FALL_CANCEL_MS) {
    g_fallSt = FALL_ALARM;
    g_fallSent = now;
    Serial.println("[FALL] Khong ai huy: BAO DONG");
    sendFallEvent("alarm");
  } else if (g_fallSt == FALL_ALARM && (uint32_t)(now - g_fallSent) >= FALL_REPEAT_MS) {
    g_fallSent = now;
    sendFallEvent("alarm");
  }
  return false;
}

// ===================== LENH TEST QUA SERIAL =====================
static const char* resetReasonText() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON:   return "bat nguon / nut RESET";
    case ESP_RST_EXT:       return "chan EN (nut RESET)";
    case ESP_RST_SW:        return "phan mem (vua nap code)";
    case ESP_RST_PANIC:     return "LOI PHAN MEM (crash)";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT:       return "WATCHDOG (bi treo qua lau)";
    case ESP_RST_BROWNOUT:  return "SUT AP NGUON (brownout)";
    case ESP_RST_DEEPSLEEP: return "thuc day tu ngu sau";
    default:                return "khong ro";
  }
}

static void printBenchMenu() {
  Serial.printf("--- Lan khoi dong gan nhat do: %s ---\n", resetReasonText());
  Serial.println("--- LENH TEST: go 1 ky tu roi gui ---");
  Serial.println("  m = motor rung 1 giay (thu day motor + transistor)");
  Serial.println("  1 / 2 / 3 = bao trai / truoc / phai (1 / 2 / 3 nhip)");
  Serial.println("  a = tick 'da chup'   e = rung dai 'loi'   r = 2 nhip 'san sang'");
  Serial.println("  x = bat/tat rung phan xa   c = gia lap bam nut   o = giu nut (do vat)   ? = menu");
  Serial.println("  s = loa gay: phat tieng beep 0.8 giay (thu mach MAX98357A + loa)");
  Serial.println("  f = gia lap te nga   i = doc MPU6050 (gia toc, goc gay)");
  Serial.println("  b = thu nut chup + nut loa trong 10 giay   k = thu camera (chup 1 khung)");
  Serial.println("  w = thu WiFi + duong toi server   d = bat/tat in khoang cach sieu am");
  Serial.println("  (co vat < 1.5 m truoc sieu am thi rung phan xa chen len: bo vat ra hoac go x)");
}

static void benchCommand(char c) {
  Pattern p = {0, 0, 0};
  switch (c) {
    case 'm':
      p.pulses = 1; p.onMs = 1000; p.gapMs = 0;
      buzz(p);
      Serial.println("[TEST] motor rung 1 giay");
      break;
    case '1': case '2': case '3':
      if (makePattern(c - '1', 2, p)) {
        buzz(p);
        Serial.printf("[TEST] bao %s: %u nhip, moi nhip %u ms\n",
                      c == '1' ? "TRAI" : (c == '2' ? "TRUOC" : "PHAI"), (unsigned)p.pulses, (unsigned)p.onMs);
      }
      break;
    case 'a': buzz(PAT_ACK);   Serial.println("[TEST] tick da chup");        break;
    case 'e': buzz(PAT_ERROR); Serial.println("[TEST] rung dai bao loi");    break;
    case 'r': buzz(PAT_READY); Serial.println("[TEST] 2 nhip san sang");     break;
    case 'x':
      REFLEX_ENABLED = !REFLEX_ENABLED;
      Serial.printf("[TEST] rung phan xa: %s\n", REFLEX_ENABLED ? "BAT" : "TAT");
      break;
    case 'c': handlePress(); break;
    case 'o': handlePress(true); break;    // gia lap giu nut: nhan dien do vat
    case 'f':
      g_fallFlag = true;
      Serial.println("[TEST] gia lap te nga (bam nut de huy)");
      break;
    case 'i':
      if (g_imuOk) Serial.printf("[TEST] MPU6050: |a| = %.2f g, than gay lech mat dat %.0f do (nam duoi %.0f do moi tinh) | X=%.2f Y=%.2f Z=%.2f\n",
                                 (float)g_accelG, (float)g_tiltDeg, FALL_LYING_DEG, (float)g_ax, (float)g_ay, (float)g_az);
      else         Serial.println("[TEST] Khong thay MPU6050 (SDA GPIO1, SCL GPIO3, VCC 3V3)");
      break;
    case 's':
      if (playTone(1000, 800)) Serial.println("[TEST] loa gay: beep 1 kHz");
      else                     Serial.println("[TEST] loa gay: khong khoi dong duoc I2S");
      break;
    case 'd':
      DEBUG_DISTANCE = !DEBUG_DISTANCE;
      Serial.printf("[TEST] in khoang cach sieu am: %s\n", DEBUG_DISTANCE ? "BAT" : "TAT");
      break;
    case 'b': {                            // xem trang thai 2 nut trong 10 giay
      pinMode(BUTTON_PIN, INPUT_PULLUP);
      pinMode(SPK_BUTTON_PIN, INPUT_PULLUP);
      Serial.println("[TEST] Bam thu nut chup va nut loa trong 10 giay...");
      int lastC = -1, lastS = -1, nC = 0, nS = 0;
      uint32_t t0 = millis();
      while (millis() - t0 < 10000) {
        int cb = digitalRead(BUTTON_PIN) == LOW ? 1 : 0, sb = digitalRead(SPK_BUTTON_PIN) == LOW ? 1 : 0;
        if (cb != lastC || sb != lastS) {
          if (cb && lastC == 0) nC++;
          if (sb && lastS == 0) nS++;
          Serial.printf("  nut chup (GPIO39): %s | nut loa (GPIO38): %s\n", cb ? "DANG BAM" : "nha", sb ? "DANG BAM" : "nha");
          lastC = cb; lastS = sb;
        }
        delay(20);
      }
      Serial.printf("[TEST] Het 10 giay: nut chup bam %d lan, nut loa bam %d lan\n", nC, nS);
      g_btn.sync(readButtonRaw(), millis());   // cac lan bam trong luc test khong tinh la chup
      g_press.sync(g_btn.stable);
      break;
    }
    case 'k': {                            // thu camera, khong can WiFi
      bool wasOn = g_camRunning;
      if (!cameraOn()) { Serial.println("[TEST] Camera KHONG khoi dong duoc: xem dong loi esp_camera_init o tren, cap FPC camera"); break; }
      camera_fb_t* f = nullptr;
      for (int i = 0; i < 3 && !f; i++) { f = esp_camera_fb_get(); if (!f) delay(100); }
      if (f) {
        Serial.printf("[TEST] Camera OK: anh %ux%u, %u byte JPEG\n", (unsigned)f->width, (unsigned)f->height, (unsigned)f->len);
        esp_camera_fb_return(f);
      } else {
        Serial.println("[TEST] Camera bat duoc nhung khong chup duoc khung nao");
      }
      if (!wasOn) cameraOff();
      break;
    }
    case 'w': {                            // thu WiFi + duong toi server, khong gui anh
      if (WiFi.status() != WL_CONNECTED) { Serial.println("[TEST] Dang noi WiFi..."); connectWiFi(); }
      if (WiFi.status() != WL_CONNECTED) { Serial.println("[TEST] KHONG vao duoc WiFi: kiem tra WIFI_SSID / WIFI_PASS"); break; }
      Serial.printf("[TEST] WiFi OK: IP gay %s, song %d dBm\n", WiFi.localIP().toString().c_str(), (int)WiFi.RSSI());
      if (onPhoneWifi() && !USE_NGROK) { serverForget(); }   // lenh w: tim lai laptop tu dau
      String u = serverUrl();
      Serial.printf("[TEST] Dia chi server: %s\n", u.c_str());
      bool tls = u.startsWith("https://");
      int a0 = u.indexOf("://"); a0 = a0 < 0 ? 0 : a0 + 3;
      int a1 = u.indexOf('/', a0);
      String hp = a1 < 0 ? u.substring(a0, u.length()) : u.substring(a0, a1);
      int cpos = hp.indexOf(':');
      String host = cpos < 0 ? hp : hp.substring(0, cpos);
      uint16_t port = cpos < 0 ? (tls ? 443 : 80) : (uint16_t)hp.substring(cpos + 1, hp.length()).toInt();
      WiFiClient cl;
      if (cl.connect(host.c_str(), port, 3000)) {
        Serial.printf("[TEST] Toi duoc server %s:%u: server dang chay\n", host.c_str(), (unsigned)port);
        cl.stop();
      } else {
        Serial.printf("[TEST] KHONG toi duoc server %s:%u: kiem tra IP laptop, chay_server.bat, tuong lua Windows\n", host.c_str(), (unsigned)port);
      }
      break;
    }
    case '?': case 'h': printBenchMenu(); break;
    default: break;                        // bo qua Enter, khoang trang, ky tu la
  }
}

// ===================== SETUP / LOOP =====================
void setup() {
  Serial.begin(115200);
  delay(1000);
  Serial.println("\n=== GAY THONG MINH - ESP32-S3 CAM ===");
  Serial.printf("[*] Khoi dong lai do: %s\n", resetReasonText());
  diagBoot();

  pinMode(MOTOR_PIN, OUTPUT);
  motorPinWrite(false);                 // tat motor ngay khi khoi dong (dung voi ca module kich muc cao lan muc thap)
  pinMode(TRIG_PIN, OUTPUT);
  digitalWrite(TRIG_PIN, LOW);
  pinMode(ECHO_PIN, INPUT);
  attachInterrupt(digitalPinToInterrupt(ECHO_PIN), echoISR, CHANGE);
  pinMode(BUTTON_PIN, INPUT_PULLUP);
  if (USE_BOOT_BUTTON) pinMode(BOOT_BUTTON_PIN, INPUT_PULLUP);
  if (SPEAKER_ENABLED) pinMode(SPK_BUTTON_PIN, INPUT_PULLUP);   // nut loa: chan kia noi GND

  // Tang phan xa chay doc lap voi camera/WiFi: khoi dong truoc, camera hong cung khong sao
  g_patQ = xQueueCreate(1, sizeof(Pattern));
  xTaskCreatePinnedToCore(sensorTask, "sensor", 4096, nullptr, 2, nullptr, 1);
  xTaskCreatePinnedToCore(motorTask,  "motor",  4096, nullptr, 2, nullptr, 1);

  Pattern hello = {1, 150, 0};            // 1 nhip ngan bao hieu da khoi dong
  xQueueOverwrite(g_patQ, &hello);

  if (BENCH_MODE) {
    g_camOk = false;                       // test tren ban: khong khoi tao camera, khong noi WiFi
    Serial.println("[BENCH] Che do test tren ban: khong camera, khong WiFi");
    printBenchMenu();
  } else {
    g_camOk = initCamera();                // kiem tra camera chay duoc luc bat nguon
    g_camRunning = g_camOk;
    if (g_camOk) {
      cameraOff();                         // CAMERA_ON_DEMAND: tat di, chi bat lai khi bam nut
      connectWiFi();
      if (WiFi.status() == WL_CONNECTED) buzz(PAT_READY);   // 2 nhip ngan: san sang, bam nut duoc roi
      else                               buzz(PAT_ERROR);   // 1 nhip dai: chua co WiFi
    } else {
      Serial.println("[!] Camera loi: chi chay tang phan xa (sieu am + rung)");
      buzz(PAT_ERROR);
    }
  }
  // MPU6050 khoi dong SAU camera: camera dung cong I2C rieng, MPU dung Wire (cong 0)
  g_imuOk = mpuInit();
  xTaskCreatePinnedToCore(imuTask, "imu", 4096, nullptr, 2, nullptr, 1);   // luon chay: luc bat nguon chua thay MPU thi tu thu lai moi 2 s
  if (g_imuOk) {
    Serial.println("[IMU] MPU6050 OK: bat phat hien te nga");
  } else {
    Serial.println("[!] Khong thay MPU6050 (SDA GPIO1, SCL GPIO3): se thu lai moi 2 giay, cac chuc nang khac van chay");
  }
  g_btn.sync(readButtonRaw(), millis());   // dang giu nut luc bat nguon thi khong tinh la bam
  g_press.sync(g_btn.stable);
  Serial.println("[*] San sang: bam nhanh nut = do duong, giu nut ~1 giay = nhan dien do vat");
  diagStep(ST_IDLE);
  startLoopWatchdog();
}

void loop() {
  if (g_wdtOn) esp_task_wdt_reset();
  uint32_t now = millis();
  while (Serial.available() > 0) benchCommand((char)Serial.read());   // lenh test go tu Serial Monitor
  g_btn.update(readButtonRaw(), now);
  int press = g_press.update(g_btn.stable, now);   // bam nhanh roi nha: do duong; giu ~0.8 s: do vat
  if (fallTick(now, press)) press = PRESS_NONE;    // dang canh bao nga: bam nut = huy, khong chup
  if (press == PRESS_SHORT)     handlePress(false);
  else if (press == PRESS_LONG) handlePress(true);

  if (g_camOk && WiFi.status() != WL_CONNECTED && now - g_lastWifiTry > WIFI_RETRY_MS) {
    g_lastWifiTry = now;
    if (wifiCount() > 1) {                 // co 2 mang: moi lan thu doi sang mang kia
      g_wifiIdx = (g_wifiIdx + 1) % wifiCount();
      WiFi.disconnect();
    }
    wifiBeginIdx(g_wifiIdx);               // thu noi lai ngam, khong chan
  }
  diagTick(now);
  delay(10);
}
