from gpiozero import MotionSensor

pir = MotionSensor(23)  # pin 16
print("Warming up... wave your hand")
while True:
    pir.wait_for_motion()
    print("Motion!")
    pir.wait_for_no_motion()
    print("Still")
