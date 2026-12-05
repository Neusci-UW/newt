# Raspberry Pi Pico firmware (MicroPython): one hobby servo + four LED channels.
#
# Wiring
#   GP15  -> servo signal wire (servo power comes from the 5 V rail, not the Pico)
#   GP26  <- servo position voltage: 6003 AO through 22k (top) / 10k (to GND),
#            so 0-10 V at the AO gives 0-3.1 V here
#   GP16..GP19 -> LED channel inputs 1..4 (top of each 22k / 10k divider)
#   GND   -> common ground with the 5 V rail and the 6003
#
# An LED input must have ONE driver: either its Pico pin or a 6003 line.
# Leave the Pico pin unconnected on any channel the 6003 drives directly.
#
# USB serial commands (one per line):
#   led <1-4> <0-100>   set an LED channel, in percent of full current
#   servo <0-180>       hold the servo at an angle, ignoring the analog input
#   servo auto          follow the analog input again (the default)
#   ?                   print the current state

import sys
import select
import time
from machine import ADC, PWM, Pin

# ---- settings -------------------------------------------------------------
SERVO_PIN = 15
SERVO_ADC_PIN = 26
LED_PINS = (16, 17, 18, 19)

SERVO_MIN_NS = 1_000_000   # pulse width at 0 degrees; try 750_000 for more travel
SERVO_MAX_NS = 2_000_000   # pulse width at 180 degrees; try 2_250_000
ADC_FULL_SCALE = 62060     # read_u16() value at 10 V on the AO (3.125 V at the pin)
DEADBAND = 0.004           # ignore input changes smaller than this (fraction of travel)
SMOOTHING = 0.3            # 0-1; lower is smoother but slower
LED_PWM_HZ = 100_000       # smoothed by the 0.1 uF capacitor on each LED input
LOOP_MS = 20               # one servo frame

# ---- hardware -------------------------------------------------------------
servo = PWM(Pin(SERVO_PIN))
servo.freq(50)
adc = ADC(SERVO_ADC_PIN)

leds = []
for pin in LED_PINS:
    pwm = PWM(Pin(pin))
    pwm.freq(LED_PWM_HZ)
    pwm.duty_u16(0)
    leds.append(pwm)
led_percent = [0.0] * len(leds)

poller = select.poll()
poller.register(sys.stdin, select.POLLIN)

servo_auto = True
servo_frac = 0.5           # position as a fraction of travel, 0-1
filtered = None


def set_servo(frac):
    global servo_frac
    servo_frac = min(1.0, max(0.0, frac))
    servo.duty_ns(int(SERVO_MIN_NS + servo_frac * (SERVO_MAX_NS - SERVO_MIN_NS)))


def read_input():
    """Analog input as a fraction of full scale, averaged over 16 readings."""
    total = 0
    for _ in range(16):
        total += adc.read_u16()
    return min(1.0, total / 16 / ADC_FULL_SCALE)


def set_led(index, percent):
    percent = min(100.0, max(0.0, percent))
    led_percent[index] = percent
    leds[index].duty_u16(int(percent / 100 * 65535))


def report():
    mode = "auto" if servo_auto else "held"
    print("servo %s %.1f deg" % (mode, servo_frac * 180))
    for i, percent in enumerate(led_percent):
        print("led %d %.1f %%" % (i + 1, percent))


def handle(line):
    global servo_auto
    parts = line.strip().lower().split()
    if not parts:
        return
    try:
        if parts[0] == "?":
            report()
        elif parts[0] == "led" and len(parts) == 3:
            channel = int(parts[1])
            if not 1 <= channel <= len(leds):
                raise ValueError
            set_led(channel - 1, float(parts[2]))
            print("ok")
        elif parts[0] == "servo" and len(parts) == 2:
            if parts[1] == "auto":
                servo_auto = True
            else:
                servo_auto = False
                set_servo(float(parts[1]) / 180)
            print("ok")
        else:
            raise ValueError
    except ValueError:
        print("error: led <1-%d> <0-100> | servo <0-180> | servo auto | ?" % len(leds))


set_servo(servo_frac)

while True:
    if poller.poll(0):
        handle(sys.stdin.readline())

    if servo_auto:
        reading = read_input()
        if filtered is None:
            filtered = reading
        else:
            filtered += SMOOTHING * (reading - filtered)
        if abs(filtered - servo_frac) > DEADBAND:
            set_servo(filtered)

    time.sleep_ms(LOOP_MS)
