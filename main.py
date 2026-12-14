"""
=============================================================================
童軍倉庫智慧櫃位引導與借還終端機 (CIRCUS Pi EZ Start Kit+ V2.04 實體版)
Scout Smart Warehouse Terminal — Real Hardware Edition
=============================================================================
【CIRCUS Pi EZ Start Kit+ V2.04 實測腳位對照表】
1. 板載 I2C OLED (SSD1306 128x64): SDA = GPIO 21, SCL = GPIO 22
2. 板載 蜂鳴器 (IO0):              PWM = GPIO 14
3. 板載 3 顆全彩 RGB LED (IO16):   DIN = GPIO 26 (亮度限 20% 保護電源)
4. 板載 藍色旋鈕 / 可變電阻 (IO2): ADC = GPIO 34 (旋轉瀏覽全部裝備)
5. 板載 按鈕 A (IO11):             IN  = GPIO 5  (切換模式: 借出/歸還/防潮)
6. 板載 按鈕 B (IO15):             IN  = GPIO 36 (確認執行借還與開鎖)
7. 板載 DHT11 溫濕度 (IO7):        PIN = GPIO 15 (倉庫防潮監測)
8. 外接 SG90 360° 伺服馬達 (IO10): PWM = GPIO 17 (正轉開鎖 / 反轉上鎖)
   ※ 注意：IO8 (GPIO 35) 為純輸入腳，無法輸出 PWM，故馬達改接 IO10 (GPIO 17)
9. 外接 4x4 矩陣鍵盤 (5 線接白針 IO9, IO12, IO14, IO4, IO5):
   Rows = [GPIO 12 (IO5), GPIO 16 (IO4), GPIO 27 (IO14)]
   Cols = [GPIO 4 (IO12), GPIO 32 (IO9)]
   對應按鍵：5, 6, 8, 9, 0 (一鍵快選熱門器材) 與 # (確認借還開鎖)
=============================================================================
"""

import time
from machine import Pin, I2C, PWM, ADC
import neopixel
import dht
import ssd1306

# ===========================================================================
# 0. 硬體腳位與參數集中設定區（老師問「換零件改哪裡」就指這裡！）
# ===========================================================================
PIN_OLED_SDA = 21
PIN_OLED_SCL = 22
PIN_BUZZER   = 14
PIN_RGB      = 26
NUM_RGB      = 3
RGB_BRIGHT   = 0.20

PIN_KNOB     = 34
PIN_BTN_A    = 5
PIN_BTN_B    = 36
PIN_DHT11    = 15

PIN_SERVO        = 17   # IO10 (避開純輸入腳 IO8=GPIO35)
SERVO_OPEN_DUTY  = 98   # 360度馬達：正轉開鎖
SERVO_CLOSE_DUTY = 56   # 360度馬達：反轉上鎖
SERVO_RUN_MS     = 450  # 每次轉動 0.45 秒
DOOR_OPEN_SEC    = 3    # 開鎖後自動上鎖秒數

KEYPAD_ROWS = [12, 16, 27]  # IO5(藍), IO4(綠), IO14(黃)
KEYPAD_COLS = [4, 32]       # IO12(橘), IO9(紅)

HUMIDITY_ALERT = 75         # 倉庫濕度超過 75% 觸發防潮警報

# ===========================================================================
# 1. 硬體物件初始化
# ===========================================================================
i2c = I2C(0, scl=Pin(PIN_OLED_SCL), sda=Pin(PIN_OLED_SDA), freq=400000)
oled = ssd1306.SSD1306_I2C(128, 64, i2c, addr=0x3C)

np = neopixel.NeoPixel(Pin(PIN_RGB, Pin.OUT), NUM_RGB)
buzzer = PWM(Pin(PIN_BUZZER), freq=1000, duty=0)
servo = PWM(Pin(PIN_SERVO), freq=50, duty=0)

knob = ADC(Pin(PIN_KNOB))
knob.atten(ADC.ATTN_11DB)
knob.width(ADC.WIDTH_12BIT)

btn_a = Pin(PIN_BTN_A, Pin.IN)
btn_b = Pin(PIN_BTN_B, Pin.IN)
dht_sensor = dht.DHT11(Pin(PIN_DHT11))

# ===========================================================================
# 2. LED / 蜂鳴器 / 360° 馬達控制函式
# ===========================================================================
def scale_rgb(r, g, b):
    return (int(r * RGB_BRIGHT), int(g * RGB_BRIGHT), int(b * RGB_BRIGHT))

def set_rgb_all(r, g, b):
    c = scale_rgb(r, g, b)
    for i in range(NUM_RGB):
        np[i] = c
    np.write()

def clear_rgb():
    set_rgb_all(0, 0, 0)

def guide_rgb_for_cabinet(cab):
    """Pick-to-Light 分區色光：A藍 / B綠 / C黃 / D紫"""
    c = cab.upper()
    if c == "A":
        set_rgb_all(0, 120, 255)
    elif c == "B":
        set_rgb_all(0, 255, 80)
    elif c == "C":
        set_rgb_all(255, 190, 0)
    else:
        set_rgb_all(200, 0, 255)

def beep(freq, ms):
    try:
        buzzer.freq(freq)
        buzzer.duty(512)
        time.sleep_ms(ms)
    finally:
        buzzer.duty(0)

def sound_click():
    beep(1200, 35)

def sound_ok():
    beep(880, 80)
    time.sleep_ms(40)
    beep(1320, 120)

def sound_alert():
    for _ in range(3):
        beep(420, 100)
        time.sleep_ms(60)

def stop_servo():
    servo.duty(0)

def unlock_and_relock():
    """SG90 360° 連續旋轉型：正轉開鎖 -> 等待 -> 反轉上鎖"""
    servo.duty(SERVO_OPEN_DUTY)
    time.sleep_ms(SERVO_RUN_MS)
    stop_servo()
    time.sleep(DOOR_OPEN_SEC)
    servo.duty(SERVO_CLOSE_DUTY)
    time.sleep_ms(SERVO_RUN_MS)
    stop_servo()

# ===========================================================================
# 3. 外接矩陣鍵盤驅動 (3 Rows x 2 Cols -> 5,6 / 8,9 / 0,#)
# ===========================================================================
class Keypad3x2:
    def __init__(self, row_pins, col_pins):
        self.rows = [Pin(p, Pin.OUT, value=1) for p in row_pins]
        self.cols = [Pin(p, Pin.IN, Pin.PULL_UP) for p in col_pins]
        self.keys = [
            ["5", "6"],
            ["8", "9"],
            ["0", "#"],
        ]

    def scan(self):
        for r_i, r_pin in enumerate(self.rows):
            r_pin.value(0)
            time.sleep_us(50)
            for c_i, c_pin in enumerate(self.cols):
                if c_pin.value() == 0:
                    time.sleep_ms(20)  # 除彈跳 Debounce
                    if c_pin.value() == 0:
                        k = self.keys[r_i][c_i]
                        while c_pin.value() == 0:
                            time.sleep_ms(10)
                        r_pin.value(1)
                        return k
            r_pin.value(1)
        return None

keypad = Keypad3x2(KEYPAD_ROWS, KEYPAD_COLS)

# ===========================================================================
# 4. 童軍庫房真實器材資料庫
# ===========================================================================
ITEMS = [
    {"code": "A1-2", "name": "Pliers/Tools",  "stock": 4,  "total": 4},
    {"code": "A1-7", "name": "Scout Ropes",   "stock": 12, "total": 12},
    {"code": "B3-1", "name": "Gas Stove",     "stock": 1,  "total": 1},
    {"code": "B3-4", "name": "Camp Lantern",  "stock": 2,  "total": 2},
    {"code": "C1-1", "name": "Kitchen Tools", "stock": 5,  "total": 5},
    {"code": "C2-3", "name": "Kettle/Pots",   "stock": 2,  "total": 2},
    {"code": "D2-1", "name": "Activity Tape", "stock": 8,  "total": 8},
    {"code": "D2-7", "name": "Walkie Talkie", "stock": 4,  "total": 4},
]

# 外接鍵盤數字鍵快捷對應到熱門器材索引
KEY_SHORTCUT = {"5": 0, "6": 2, "8": 3, "9": 4, "0": 7}

MODE_BORROW = 0
MODE_RETURN = 1
MODE_ENV    = 2
MODE_NAMES  = ["BORROW", "RETURN", "ENV-DHT"]

current_mode = MODE_BORROW
selected_idx = 0
last_knob_bucket = -1

# ===========================================================================
# 5. OLED 畫面渲染
# ===========================================================================
def show_oled(header, l1, l2, l3, l4=""):
    oled.fill(0)
    oled.text(header[:16], 0, 0)
    oled.hline(0, 10, 128, 1)
    oled.text(l1[:16], 0, 14)
    oled.text(l2[:16], 0, 26)
    oled.text(l3[:16], 0, 38)
    if l4:
        oled.text(l4[:16], 0, 52)
    oled.show()

def render_main_ui():
    if current_mode == MODE_ENV:
        render_env_ui()
        return
    it = ITEMS[selected_idx]
    guide_rgb_for_cabinet(it["code"][0])
    show_oled(
        f"MODE: {MODE_NAMES[current_mode]}",
        f"[{it['code']}]",
        it["name"],
        f"Stock: {it['stock']}/{it['total']}",
        "A:Mode B/#:Go"
    )

def render_env_ui():
    try:
        dht_sensor.measure()
        t = dht_sensor.temperature()
        h = dht_sensor.humidity()
        if h >= HUMIDITY_ALERT:
            set_rgb_all(255, 0, 0)
            show_oled("WAREHOUSE ENV", f"Temp: {t} C", f"Humi: {h} %", "ALERT: TOO WET!", "A:Back to Mode")
            beep(600, 120)
        else:
            set_rgb_all(0, 200, 120)
            show_oled("WAREHOUSE ENV", f"Temp: {t} C", f"Humi: {h} %", "Status: DRY OK", "A:Back to Mode")
    except Exception:
        show_oled("WAREHOUSE ENV", "Reading DHT11..", "Please wait", "", "A:Back to Mode")

# ===========================================================================
# 6. 核心借還執行邏輯 (含缺貨防呆與 360° 馬達開鎖)
# ===========================================================================
def execute_action():
    if current_mode == MODE_ENV:
        render_env_ui()
        return

    it = ITEMS[selected_idx]
    if current_mode == MODE_BORROW:
        if it["stock"] <= 0:
            sound_alert()
            for _ in range(3):
                set_rgb_all(255, 0, 0)
                time.sleep_ms(120)
                clear_rgb()
                time.sleep_ms(100)
            show_oled("OUT OF STOCK!", f"[{it['code']}]", it["name"], "Stock: 0", "Cannot Borrow!")
            time.sleep(2)
            render_main_ui()
            return

        it["stock"] -= 1
        sound_ok()
        set_rgb_all(0, 255, 0)
        show_oled("BORROW OK!", f"[{it['code']}]", f"Left: {it['stock']}/{it['total']}", "Door UNLOCKED", f"Lock in {DOOR_OPEN_SEC}s...")
        unlock_and_relock()
        render_main_ui()

    elif current_mode == MODE_RETURN:
        if it["stock"] >= it["total"]:
            sound_alert()
            show_oled("ALREADY FULL!", f"[{it['code']}]", f"Stock: {it['stock']}/{it['total']}", "No need return", "")
            time.sleep(1.8)
            render_main_ui()
            return

        it["stock"] += 1
        sound_ok()
        set_rgb_all(0, 255, 0)
        show_oled("RETURN OK!", f"[{it['code']}]", f"Now: {it['stock']}/{it['total']}", "Door UNLOCKED", f"Lock in {DOOR_OPEN_SEC}s...")
        unlock_and_relock()
        render_main_ui()

# ===========================================================================
# 7. 主迴圈
# ===========================================================================
def main():
    global current_mode, selected_idx, last_knob_bucket

    stop_servo()
    show_oled("SCOUT WAREHOUSE", "CircusPi ESP32", "Ready to Go!", "Knob / Keypad", "A:Mode B/#:Go")
    sound_ok()
    time.sleep(1.2)

    last_knob_bucket = min(len(ITEMS) - 1, knob.read() * len(ITEMS) // 4096)
    selected_idx = last_knob_bucket
    render_main_ui()

    last_env_tick = time.ticks_ms()

    while True:
        # 1) 偵測藍色旋鈕切換器材
        if current_mode != MODE_ENV:
            bucket = min(len(ITEMS) - 1, knob.read() * len(ITEMS) // 4096)
            if bucket != last_knob_bucket:
                last_knob_bucket = bucket
                selected_idx = bucket
                sound_click()
                render_main_ui()

        # 2) 偵測板載按鈕 A (切換模式)
        if btn_a.value() == 0:
            time.sleep_ms(30)
            if btn_a.value() == 0:
                sound_click()
                current_mode = (current_mode + 1) % 3
                render_main_ui()
                while btn_a.value() == 0:
                    time.sleep_ms(10)

        # 3) 偵測板載按鈕 B (確認借還)
        if btn_b.value() == 0:
            time.sleep_ms(30)
            if btn_b.value() == 0:
                execute_action()
                while btn_b.value() == 0:
                    time.sleep_ms(10)

        # 4) 偵測外接矩陣鍵盤 (5/6/8/9/0 快選器材，# 確認借還)
        k = keypad.scan()
        if k is not None:
            print("[Keypad] Pressed:", k)
            sound_click()
            if k == "#":
                execute_action()
            elif k in KEY_SHORTCUT:
                if current_mode == MODE_ENV:
                    current_mode = MODE_BORROW
                selected_idx = KEY_SHORTCUT[k]
                render_main_ui()

        # 5) 若在溫濕度防潮模式，每 2.5 秒自動更新讀數
        if current_mode == MODE_ENV and time.ticks_diff(time.ticks_ms(), last_env_tick) > 2500:
            last_env_tick = time.ticks_ms()
            render_env_ui()

        time.sleep_ms(25)

if __name__ == "__main__":
    main()
