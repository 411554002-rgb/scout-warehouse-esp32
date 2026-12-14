"""
=============================================================================
童軍倉庫智慧櫃位引導與借還終端機 (CIRCUS Pi EZ Start Kit+ V2.04 實體版)
【無 sleep() 非阻塞狀態機版 — 使用 time.ticks_ms() / time.ticks_diff()】
=============================================================================
【設計亮點】
全程式完全不使用 time.sleep / sleep_ms / sleep_us！
改用 time.ticks_ms() 與 time.ticks_diff() 建立「非阻塞排程器與狀態機」：
  1. 馬達開鎖/等待/關鎖狀態機 (IDLE -> OPENING -> WAITING -> CLOSING)
  2. 蜂鳴器非阻塞音效佇列 (不卡住主迴圈)
  3. 紅燈警報非阻塞閃爍計時器
  4. 按鈕與 3x2 矩陣鍵盤非阻塞除彈跳 (邊緣觸發 + 冷卻計時)
=============================================================================
"""

import time
from machine import Pin, I2C, PWM, ADC
import neopixel
import dht
import ssd1306

# ===========================================================================
# 0. 硬體腳位與參數集中設定區（換零件或微調參數只需要改這裡！）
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

PIN_SERVO        = 17    # IO10 (避開純輸入腳 IO8=GPIO35)
SERVO_OPEN_DUTY  = 98    # 360度馬達：正轉開鎖
SERVO_CLOSE_DUTY = 56    # 360度馬達：反轉上鎖
SERVO_RUN_MS     = 450   # 每次開/關鎖轉動 450 毫秒
DOOR_OPEN_MS     = 3000  # 開鎖後等待 3000 毫秒再自動上鎖

KEYPAD_ROWS = [12, 16, 27]  # IO5(藍), IO4(綠), IO14(黃)
KEYPAD_COLS = [4, 32]       # IO12(橘), IO9(紅)

HUMIDITY_ALERT = 75         # 倉庫濕度 >= 75% 觸發防潮警報
DEBOUNCE_MS    = 220        # 按鍵非阻塞除彈跳冷卻時間 (毫秒)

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
# 2. RGB 燈光控制與非阻塞閃爍狀態機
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
    c = cab.upper()
    if c == "A":
        set_rgb_all(0, 120, 255)
    elif c == "B":
        set_rgb_all(0, 255, 80)
    elif c == "C":
        set_rgb_all(255, 190, 0)
    else:
        set_rgb_all(200, 0, 255)

# 紅燈閃爍非阻塞狀態變數
blink_remaining = 0
blink_on = False
blink_next_ms = 0

def start_red_blink(times=3):
    global blink_remaining, blink_on, blink_next_ms
    blink_remaining = times * 2
    blink_on = False
    blink_next_ms = time.ticks_ms()

def update_blink(now):
    global blink_remaining, blink_on, blink_next_ms
    if blink_remaining <= 0:
        return
    if time.ticks_diff(now, blink_next_ms) >= 0:
        blink_on = not blink_on
        if blink_on:
            set_rgb_all(255, 0, 0)
        else:
            clear_rgb()
        blink_remaining -= 1
        blink_next_ms = time.ticks_add(now, 120)

# ===========================================================================
# 3. 蜂鳴器非阻塞音效佇列 (無 sleep！)
# ===========================================================================
tone_queue = []      # [(freq, duration_ms), ...]
tone_end_ms = 0
tone_active = False

def play_sound(steps):
    global tone_queue, tone_active, tone_end_ms
    tone_queue = list(steps)
    tone_active = False
    tone_end_ms = time.ticks_ms()

def sound_click():
    play_sound([(1200, 35)])

def sound_ok():
    play_sound([(880, 80), (0, 40), (1320, 120)])

def sound_alert():
    play_sound([(420, 100), (0, 60), (420, 100), (0, 60), (420, 100)])

def update_buzzer(now):
    global tone_active, tone_end_ms
    if tone_active:
        if time.ticks_diff(now, tone_end_ms) >= 0:
            buzzer.duty(0)
            tone_active = False
        else:
            return
    if not tone_active and tone_queue:
        freq, dur = tone_queue.pop(0)
        if freq > 0:
            buzzer.freq(freq)
            buzzer.duty(512)
        else:
            buzzer.duty(0)
        tone_end_ms = time.ticks_add(now, dur)
        tone_active = True

# ===========================================================================
# 4. SG90 360° 馬達非阻塞開關鎖狀態機 (無 sleep！)
# ===========================================================================
SERVO_IDLE    = 0
SERVO_OPENING = 1
SERVO_WAITING = 2
SERVO_CLOSING = 3

servo_state = SERVO_IDLE
servo_next_ms = 0

def trigger_unlock_cycle():
    global servo_state, servo_next_ms
    servo.duty(SERVO_OPEN_DUTY)
    servo_state = SERVO_OPENING
    servo_next_ms = time.ticks_add(time.ticks_ms(), SERVO_RUN_MS)

def update_servo(now):
    global servo_state, servo_next_ms
    if servo_state == SERVO_IDLE:
        return
    if time.ticks_diff(now, servo_next_ms) < 0:
        return

    if servo_state == SERVO_OPENING:
        servo.duty(0)  # 斷訊號完全靜止
        servo_state = SERVO_WAITING
        servo_next_ms = time.ticks_add(now, DOOR_OPEN_MS)
    elif servo_state == SERVO_WAITING:
        servo.duty(SERVO_CLOSE_DUTY)  # 開始反轉上鎖
        servo_state = SERVO_CLOSING
        servo_next_ms = time.ticks_add(now, SERVO_RUN_MS)
    elif servo_state == SERVO_CLOSING:
        servo.duty(0)
        servo_state = SERVO_IDLE
        render_main_ui()

# ===========================================================================
# 5. 非阻塞外接矩陣鍵盤掃描 (3 Rows x 2 Cols -> 5,6 / 8,9 / 0,#)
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
        self.last_key = None
        self.last_trigger_ms = 0

    def scan(self, now):
        found = None
        for r_i, r_pin in enumerate(self.rows):
            r_pin.value(0)
            for c_i, c_pin in enumerate(self.cols):
                if c_pin.value() == 0:
                    found = self.keys[r_i][c_i]
                    break
            r_pin.value(1)
            if found is not None:
                break

        # 邊緣觸發 + 非阻塞冷卻計時除彈跳 (完全不用 sleep / while 卡住)
        if found is not None and found != self.last_key:
            if time.ticks_diff(now, self.last_trigger_ms) >= DEBOUNCE_MS:
                self.last_key = found
                self.last_trigger_ms = now
                return found
        elif found is None:
            self.last_key = None
        return None

keypad = Keypad3x2(KEYPAD_ROWS, KEYPAD_COLS)

# ===========================================================================
# 6. 童軍庫房真實器材資料庫與畫面控制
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

KEY_SHORTCUT = {"5": 0, "6": 2, "8": 3, "9": 4, "0": 7}

MODE_BORROW = 0
MODE_RETURN = 1
MODE_ENV    = 2
MODE_NAMES  = ["BORROW", "RETURN", "ENV-DHT"]

current_mode = MODE_BORROW
selected_idx = 0
last_knob_bucket = -1

# 非阻塞訊息提示計時器（顯示完自動切回主畫面）
ui_restore_ms = 0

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
            play_sound([(600, 120)])
        else:
            set_rgb_all(0, 200, 120)
            show_oled("WAREHOUSE ENV", f"Temp: {t} C", f"Humi: {h} %", "Status: DRY OK", "A:Back to Mode")
    except Exception:
        show_oled("WAREHOUSE ENV", "Reading DHT11..", "Please wait", "", "A:Back to Mode")

# ===========================================================================
# 7. 核心借還執行邏輯 (完全非阻塞)
# ===========================================================================
def execute_action(now):
    global ui_restore_ms
    if current_mode == MODE_ENV:
        render_env_ui()
        return
    if servo_state != SERVO_IDLE:
        return  # 馬達正在開關鎖中，避免重複觸發

    it = ITEMS[selected_idx]
    if current_mode == MODE_BORROW:
        if it["stock"] <= 0:
            sound_alert()
            start_red_blink(3)
            show_oled("OUT OF STOCK!", f"[{it['code']}]", it["name"], "Stock: 0", "Cannot Borrow!")
            ui_restore_ms = time.ticks_add(now, 2000)
            return

        it["stock"] -= 1
        sound_ok()
        set_rgb_all(0, 255, 0)
        show_oled("BORROW OK!", f"[{it['code']}]", f"Left: {it['stock']}/{it['total']}", "Door UNLOCKED", "Auto-lock 3s...")
        trigger_unlock_cycle()

    elif current_mode == MODE_RETURN:
        if it["stock"] >= it["total"]:
            sound_alert()
            show_oled("ALREADY FULL!", f"[{it['code']}]", f"Stock: {it['stock']}/{it['total']}", "No need return", "")
            ui_restore_ms = time.ticks_add(now, 1800)
            return

        it["stock"] += 1
        sound_ok()
        set_rgb_all(0, 255, 0)
        show_oled("RETURN OK!", f"[{it['code']}]", f"Now: {it['stock']}/{it['total']}", "Door UNLOCKED", "Auto-lock 3s...")
        trigger_unlock_cycle()

# ===========================================================================
# 8. 主排程迴圈 (零 sleep！全 ticks_ms 非阻塞多工)
# ===========================================================================
def main():
    global current_mode, selected_idx, last_knob_bucket, ui_restore_ms

    servo.duty(0)
    show_oled("SCOUT WAREHOUSE", "Non-Block Mode", "No sleep()!", "Knob / Keypad", "A:Mode B/#:Go")
    sound_ok()

    now = time.ticks_ms()
    ui_restore_ms = time.ticks_add(now, 1200)
    last_env_ms = now
    last_scan_ms = now

    btn_a_prev = 1
    btn_b_prev = 1
    btn_a_ms = 0
    btn_b_ms = 0

    last_knob_bucket = min(len(ITEMS) - 1, knob.read() * len(ITEMS) // 4096)
    selected_idx = last_knob_bucket

    while True:
        now = time.ticks_ms()

        # 持續更新三大非阻塞硬體狀態機
        update_buzzer(now)
        update_blink(now)
        update_servo(now)

        # 提示訊息到期後自動恢復主畫面
        if ui_restore_ms != 0 and time.ticks_diff(now, ui_restore_ms) >= 0:
            ui_restore_ms = 0
            if servo_state == SERVO_IDLE:
                render_main_ui()

        # 每 25ms 掃描一次輸入裝置（非阻塞輪詢節拍）
        if time.ticks_diff(now, last_scan_ms) >= 25:
            last_scan_ms = now

            # 1) 藍色旋鈕切換器材
            if current_mode != MODE_ENV and servo_state == SERVO_IDLE:
                bucket = min(len(ITEMS) - 1, knob.read() * len(ITEMS) // 4096)
                if bucket != last_knob_bucket:
                    last_knob_bucket = bucket
                    selected_idx = bucket
                    ui_restore_ms = 0
                    sound_click()
                    render_main_ui()

            # 2) 板載按鈕 A (邊緣觸發 + 非阻塞除彈跳)
            val_a = btn_a.value()
            if val_a == 0 and btn_a_prev == 1 and time.ticks_diff(now, btn_a_ms) >= DEBOUNCE_MS:
                btn_a_ms = now
                ui_restore_ms = 0
                sound_click()
                current_mode = (current_mode + 1) % 3
                render_main_ui()
            btn_a_prev = val_a

            # 3) 板載按鈕 B (邊緣觸發 + 非阻塞除彈跳)
            val_b = btn_b.value()
            if val_b == 0 and btn_b_prev == 1 and time.ticks_diff(now, btn_b_ms) >= DEBOUNCE_MS:
                btn_b_ms = now
                execute_action(now)
            btn_b_prev = val_b

            # 4) 外接矩陣鍵盤 (5/6/8/9/0 快選器材，# 確認借還)
            k = keypad.scan(now)
            if k is not None:
                print("[Keypad] Pressed:", k)
                sound_click()
                if k == "#":
                    execute_action(now)
                elif k in KEY_SHORTCUT:
                    if current_mode == MODE_ENV:
                        current_mode = MODE_BORROW
                    ui_restore_ms = 0
                    selected_idx = KEY_SHORTCUT[k]
                    render_main_ui()

        # 5) 溫濕度防潮模式每 2.5 秒自動更新一次
        if current_mode == MODE_ENV and time.ticks_diff(now, last_env_ms) >= 2500:
            last_env_ms = now
            render_env_ui()

if __name__ == "__main__":
    main()
