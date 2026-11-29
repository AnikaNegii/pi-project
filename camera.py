"""
Raspberry Pi 5 camera script (Picamera2).

Usage:
    python3 camera.py photo            # take one photo
    python3 camera.py video 10         # record a 10-second video
    python3 camera.py timelapse 5 20   # 20 photos, one every 5 seconds

Files are saved to ~/camera/ with a timestamp in the name.
No preview window is opened, so this works over SSH with no monitor.
"""

import sys
import time
from datetime import datetime
from pathlib import Path

from picamera2 import Picamera2
from picamera2.encoders import H264Encoder
from picamera2.outputs import FfmpegOutput

OUTPUT_DIR = Path.home() / "camera"
OUTPUT_DIR.mkdir(exist_ok=True)


def stamp():
    return datetime.now().strftime("%Y-%m-%d_%H-%M-%S")


def take_photo(cam):
    cam.configure(cam.create_still_configuration())
    cam.start()
    time.sleep(2)  # let auto-exposure and white balance settle
    path = OUTPUT_DIR / f"photo_{stamp()}.jpg"
    cam.capture_file(str(path))
    cam.stop()
    print(f"Saved photo: {path}")


def record_video(cam, seconds):
    cam.configure(cam.create_video_configuration(main={"size": (1920, 1080)}))
    path = OUTPUT_DIR / f"video_{stamp()}.mp4"
    encoder = H264Encoder(bitrate=10_000_000)
    cam.start_recording(encoder, FfmpegOutput(str(path)))
    print(f"Recording {seconds}s...")
    time.sleep(seconds)
    cam.stop_recording()
    print(f"Saved video: {path}")


def timelapse(cam, interval, count):
    cam.configure(cam.create_still_configuration())
    cam.start()
    time.sleep(2)
    for i in range(1, count + 1):
        path = OUTPUT_DIR / f"lapse_{stamp()}_{i:03d}.jpg"
        cam.capture_file(str(path))
        print(f"[{i}/{count}] {path.name}")
        if i < count:
            time.sleep(interval)
    cam.stop()
    print(f"Done. Photos are in {OUTPUT_DIR}")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "photo"
    cam = Picamera2()
    try:
        if mode == "photo":
            take_photo(cam)
        elif mode == "video":
            seconds = int(sys.argv[2]) if len(sys.argv) > 2 else 10
            record_video(cam, seconds)
        elif mode == "timelapse":
            interval = float(sys.argv[2]) if len(sys.argv) > 2 else 5
            count = int(sys.argv[3]) if len(sys.argv) > 3 else 20
            timelapse(cam, interval, count)
        else:
            print(__doc__)
    finally:
        cam.close()


if __name__ == "__main__":
    main()
