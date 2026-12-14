"""
=============================================================================
ESP32 實體零件逐項測試與 360° 伺服馬達校正工具 (test_hardware.py)
=============================================================================
【用途】
1. 貨還沒到齊前：可先單獨測試 OLED 與蜂鳴器！
2. ICShop 到貨後：依序測試 WS2812 燈條、SG90 360° 馬達、4x4 矩陣鍵盤，
   每一個零件確定接對、會動，再跑 main.py！
=============================================================================
"""

import time
from machine import Pin, I2C, PWM
import neopixel

PIN_OLED_SDA = 21
PIN_OLED_SCL = 22
PIN_NEOPIXEL = 27
PIN_BUZZER   = 14
PIN_SERVO    = 13
KEYPAD_ROWS  = [32, 33, 25, 26]
KEYPAD_COLS  = [19, 18, 23, 4]


def test_oled():
    print("\n--- [1/5] 測試 I2C OLED (SDA=21, SCL=22) ---")
    i2c = I2C(0, scl=Pin(PIN_OLED_SCL), sda=Pin(PIN_OLED_SDA), freq=400000)
    devs = i2c.scan()
    print("掃描到 I2C 裝置位址:", [hex(d) for d in devs])
    if not devs:
        print("❌ 沒找到 OLED！請檢查 VCC(3V3)、GND、SDA(21)、SCL(22)")
        return
    import ssd1306
    oled = ssd1306.SSD1306_I2C(128, 64, i2c, addr=devs[0])
    oled.fill(0)
    oled.text("OLED TEST OK!", 10, 20)
    oled.text("Addr: " + hex(devs[0]), 10, 38)
    oled.show()
    print("✅ OLED 畫面已顯示文字！")


def test_buzzer():
    print("\n--- [2/5] 測試蜂鳴器 (GPIO 14) ---")
    bz = PWM(Pin(PIN_BUZZER))
    for freq in (880, 1046, 1318):
        bz.freq(freq)
        bz.duty(512)
        time.sleep_ms(120)
        bz.duty(0)
        time.sleep_ms(60)
    print("✅ 蜂鳴器應發出三聲高音嗶聲！")


def test_ws2812():
    print("\n--- [3/5] 測試 8 位 WS2812 RGB 燈條 (GPIO 27) ---")
    np = neopixel.NeoPixel(Pin(PIN_NEOPIXEL, Pin.OUT), 8)
    colors = [(40, 0, 0), (0, 40, 0), (0, 0, 40)]
    for c in colors:
        for i in range(8):
            np[i] = c
            np.write()
            time.sleep_ms(60)
    for i in range(8):
        np[i] = (0, 0, 0)
    np.write()
    print("✅ WS2812 應依序跑完 紅 → 綠 → 藍 流水燈並熄滅！")


def test_servo_360():
    print("\n--- [4/5] 測試 SG90 360° 連續旋轉馬達 (GPIO 13) ---")
    sv = PWM(Pin(PIN_SERVO), freq=50)
    print("▶ 正轉 0.45 秒 (開鎖方向)...")
    sv.duty(98)
    time.sleep_ms(450)
    sv.duty(0)
    time.sleep(1.0)
    print("◀ 反轉 0.45 秒 (上鎖方向)...")
    sv.duty(56)
    time.sleep_ms(450)
    sv.duty(0)
    print("✅ SG90 應正轉停一下再反轉歸位，且最後完全靜止！")


def test_keypad(seconds=10):
    print(f"\n--- [5/5] 測試 4x4 矩陣鍵盤 ({seconds} 秒內請隨意按鍵) ---")
    rows = [Pin(p, Pin.OUT, value=1) for p in KEYPAD_ROWS]
    cols = [Pin(p, Pin.IN, Pin.PULL_UP) for p in KEYPAD_COLS]
    keys = [
        ['1', '2', '3', 'A'],
        ['4', '5', '6', 'B'],
        ['7', '8', '9', 'C'],
        ['*', '0', '#', 'D']
    ]
    end_t = time.ticks_add(time.ticks_ms(), seconds * 1000)
    while time.ticks_diff(end_t, time.ticks_ms()) > 0:
        for r_i, r in enumerate(rows):
            r.value(0)
            time.sleep_us(50)
            for c_i, c in enumerate(cols):
                if c.value() == 0:
                    time.sleep_ms(20)
                    if c.value() == 0:
                        print("👉 按下按鍵:", keys[r_i][c_i])
                        while c.value() == 0:
                            time.sleep_ms(10)
            r.value(1)
        time.sleep_ms(15)
    print("✅ 鍵盤測試結束！")


if __name__ == "__main__":
    print("=== ESP32 實體零件測試開始 ===")
    test_oled()
    test_buzzer()
    test_ws2812()
    test_servo_360()
    test_keypad(10)
    print("\n🎉 所有硬體測試完成！")
