"""
Quick LED wiring test. Blinks green, then red, 3 times each.
    python3 led_test.py
"""
from time import sleep

from gpiozero import LED

green = LED(17)  # physical pin 11
red = LED(27)    # physical pin 13

for _ in range(3):
    print("green")
    green.on(); sleep(0.5); green.off(); sleep(0.3)
for _ in range(3):
    print("red")
    red.on(); sleep(0.5); red.off(); sleep(0.3)
print("Done - if both blinked, wiring is good.")
