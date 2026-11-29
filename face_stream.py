"""
Live face detection + recognition on a web page (Raspberry Pi 5).

Draws a box around every face. Enrolled people get a green box with their
name; everyone else gets a red "Unknown" box. If no one is enrolled yet,
it just draws boxes (detection only).

Run:
    python3 face_stream.py
Open in a browser on the same network:
    http://Nhuika.local:8000

Optional password (HTTP Basic Auth):
    STREAM_USER=admin STREAM_PASSWORD=yourpassword python3 face_stream.py

Stop with Ctrl+C.
NOTE: plain HTTP - video and password are NOT encrypted.
"""

import base64
import io
import logging
import os
import pickle
import socketserver
import threading
import time
from http import server
from pathlib import Path
from threading import Condition

import cv2
import numpy as np
from picamera2 import Picamera2

from supabase_logger import create_logger

PORT = 8000
RESOLUTION = (640, 360)  # kept low to reduce power draw; try (960, 540) on the official 27W supply
MATCH_THRESHOLD = 0.363  # cosine similarity; OpenCV's recommended value for SFace.
                         # Higher = stricter (fewer false accepts, more "Unknown").
GREEN_PIN = 17          # GPIO17 = physical pin 11
RED_PIN = 27            # GPIO27 = physical pin 13
LIGHT_HOLD_SECONDS = 1.0  # keep a light on this long after the last sighting (stops flicker)
PIR_PIN = 23            # GPIO23 = physical pin 16
MOTION_GRACE_SECONDS = 10  # keep recognizing this long after the last motion
USER = os.environ.get("STREAM_USER", "admin")
PASSWORD = os.environ.get("STREAM_PASSWORD")

HOME = Path.home()
DET_MODEL = str(HOME / "models" / "face_detection_yunet_2023mar.onnx")
REC_MODEL = str(HOME / "models" / "face_recognition_sface_2021dec.onnx")
DB_PATH = HOME / "faces" / "embeddings.pkl"

PAGE = """\
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Pi Face Recognition</title>
  <style>
    body { margin: 0; background: #111; color: #eee; font-family: system-ui, sans-serif;
           display: flex; flex-direction: column; align-items: center; }
    h1 { font-size: 1.2rem; font-weight: 500; margin: 16px 0 8px; }
    .dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%;
           background: #e33; margin-right: 6px; animation: blink 1.2s infinite; }
    @keyframes blink { 50% { opacity: 0.2; } }
    img { max-width: 95vw; max-height: 85vh; border-radius: 8px; background: #000; }
  </style>
</head>
<body>
  <h1><span class="dot"></span>Live: face recognition</h1>
  <img src="stream.mjpg" alt="Live camera feed">
</body>
</html>
"""


class StreamingOutput(io.BufferedIOBase):
    def __init__(self):
        self.frame = None
        self.condition = Condition()

    def write(self, buf):
        with self.condition:
            self.frame = buf
            self.condition.notify_all()


output = StreamingOutput()


def load_db():
    if DB_PATH.exists():
        with open(DB_PATH, "rb") as f:
            db = pickle.load(f)
        print(f"Loaded {len(db)} enrolled people: {', '.join(db)}")
        return db
    print("No enrolled faces found - running detection only (boxes, no names).")
    return {}


def identify(recognizer, db, frame, face):
    """Return (name, score) for one detected face."""
    if not db:
        return "Face", float(face[-1])  # detection confidence
    aligned = recognizer.alignCrop(frame, face)
    feat = recognizer.feature(aligned).flatten()
    feat /= np.linalg.norm(feat)
    best_name, best_score = "Unknown", -1.0
    for name, feats in db.items():
        score = float(np.max(feats @ feat))
        if score > best_score:
            best_name, best_score = name, score
    if best_score < MATCH_THRESHOLD:
        best_name = "Unknown"
    return best_name, best_score


def setup_lights():
    try:
        from gpiozero import LED
        return LED(GREEN_PIN), LED(RED_PIN)
    except Exception as e:
        print(f"LEDs disabled: {e}")
        return None, None


def setup_pir():
    try:
        from gpiozero import MotionSensor
        return MotionSensor(PIR_PIN)
    except Exception as e:
        print(f"Motion sensor disabled (recognition always on): {e}")
        return None


def update_lights(green, red, last_authorized, last_unauthorized):
    """Red if an unauthorized face was seen recently, green if only authorized, else off."""
    if green is None:
        return
    now = time.time()
    if now - last_unauthorized < LIGHT_HOLD_SECONDS:
        green.off()
        red.on()
    elif now - last_authorized < LIGHT_HOLD_SECONDS:
        red.off()
        green.on()
    else:
        green.off()
        red.off()


def camera_loop(picam2):
    detector = cv2.FaceDetectorYN.create(DET_MODEL, "", RESOLUTION, 0.8, 0.3, 5000)
    recognizer = cv2.FaceRecognizerSF.create(REC_MODEL, "")
    db = load_db()
    green_led, red_led = setup_lights()
    pir = setup_pir()
    cloud = create_logger()
    last_authorized = last_unauthorized = 0.0
    last_motion = time.time()  # start active so you see it working right away

    fps, last = 0.0, time.time()
    while True:
        frame = picam2.capture_array()  # BGR, ready for OpenCV

        if pir is None or pir.motion_detected:
            last_motion = time.time()
        active = time.time() - last_motion < MOTION_GRACE_SECONDS
        remote_off = cloud is not None and not cloud.camera_on

        if remote_off or not active:
            # Turned off from Supabase, or nobody around: skip recognition, lights off.
            update_lights(green_led, red_led, 0.0, 0.0)
            msg = "Camera off (remote)" if remote_off else "Idle - no motion"
            cv2.putText(frame, msg, (10, 25),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (200, 200, 200), 2)
            ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
            if ok:
                output.write(jpg.tobytes())
            time.sleep(0.2)
            last = time.time()
            continue

        _, faces = detector.detect(frame)
        seen = []

        if faces is not None:
            for face in faces:
                name, score = identify(recognizer, db, frame, face)
                seen.append((name, name in db, score))
                if name in db:
                    last_authorized = time.time()
                else:
                    last_unauthorized = time.time()
                x, y, w, h = face[:4].astype(int)
                color = (60, 60, 230) if name == "Unknown" else (60, 200, 60)  # BGR
                cv2.rectangle(frame, (x, y), (x + w, y + h), color, 2)
                label = f"{name} {score:.2f}"
                (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
                cv2.rectangle(frame, (x, y - th - 10), (x + tw + 8, y), color, -1)
                cv2.putText(frame, label, (x + 4, y - 6),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)

        update_lights(green_led, red_led, last_authorized, last_unauthorized)

        if cloud:
            for name, authorized, score in seen:
                cloud.log(name, frame)  # frame already has the boxes drawn

        now = time.time()
        fps =0.9 * fps + 0.1 * (1.0 / max(now - last, 1e-6))
        last = now
        armed_txt = "" if cloud is None else (" - ARMED" if cloud.armed else " - disarmed")
        cv2.putText(frame, f"Active{armed_txt} - {fps:.1f} fps", (10, 25),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)

        ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if ok:
            output.write(jpg.tobytes())


class StreamingHandler(server.BaseHTTPRequestHandler):
    def authorized(self):
        if not PASSWORD:
            return True
        expected = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
        if self.headers.get("Authorization") == expected:
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Pi Camera"')
        self.end_headers()
        return False

    def do_GET(self):
        if not self.authorized():
            return
        if self.path == "/":
            self.send_response(301)
            self.send_header("Location", "/index.html")
            self.end_headers()
        elif self.path == "/index.html":
            content = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", len(content))
            self.end_headers()
            self.wfile.write(content)
        elif self.path == "/stream.mjpg":
            self.send_response(200)
            self.send_header("Age", 0)
            self.send_header("Cache-Control", "no-cache, private")
            self.send_header("Pragma", "no-cache")
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
            self.end_headers()
            try:
                while True:
                    with output.condition:
                        output.condition.wait()
                        frame = output.frame
                    self.wfile.write(b"--FRAME\r\n")
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", len(frame))
                    self.end_headers()
                    self.wfile.write(frame)
                    self.wfile.write(b"\r\n")
            except Exception as e:
                logging.info("Client %s disconnected: %s", self.client_address, e)
        else:
            self.send_error(404)
            self.end_headers()


class StreamingServer(socketserver.ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    picam2 = Picamera2()
    picam2.configure(picam2.create_video_configuration(
        main={"size": RESOLUTION, "format": "RGB888"}))
    picam2.start()
    time.sleep(1)

    threading.Thread(target=camera_loop, args=(picam2,), daemon=True).start()

    print(f"Streaming at http://Nhuika.local:{PORT}  (Ctrl+C to stop)")
    if PASSWORD:
        print(f"Login required: user '{USER}'")
    try:
        StreamingServer(("", PORT), StreamingHandler).serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        picam2.stop()
        print("Stopped.")
