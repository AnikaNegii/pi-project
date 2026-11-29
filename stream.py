"""
Live camera feed in a web browser (Raspberry Pi 5 + Picamera2).

Run:
    python3 stream.py
Then open in a browser on the same network:
    http://Nhuika.local:8000

Optional password (HTTP Basic Auth):
    STREAM_USER=admin STREAM_PASSWORD=yourpassword python3 stream.py

Stop with Ctrl+C.

No extra packages needed: uses only Python's built-in web server and Picamera2.
NOTE: this is plain HTTP, so the video (and password) are NOT encrypted.
"""

import base64
import io
import logging
import os
import socketserver
from http import server
from threading import Condition

from picamera2 import Picamera2
from picamera2.encoders import JpegEncoder
from picamera2.outputs import FileOutput

PORT = 8000
RESOLUTION = (1280, 720)
USER = os.environ.get("STREAM_USER", "admin")
PASSWORD = os.environ.get("STREAM_PASSWORD")  # None = no login required

PAGE = """\
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Pi Camera Live</title>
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
  <h1><span class="dot"></span>Live: Nhuika camera</h1>
  <img src="stream.mjpg" alt="Live camera feed">
</body>
</html>
"""


class StreamingOutput(io.BufferedIOBase):
    """Holds the latest JPEG frame and wakes up clients when a new one arrives."""

    def __init__(self):
        self.frame = None
        self.condition = Condition()

    def write(self, buf):
        with self.condition:
            self.frame = buf
            self.condition.notify_all()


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
    picam2.configure(picam2.create_video_configuration(main={"size": RESOLUTION}))
    output = StreamingOutput()
    picam2.start_recording(JpegEncoder(), FileOutput(output))

    print(f"Streaming at http://Nhuika.local:{PORT}  (Ctrl+C to stop)")
    if PASSWORD:
        print(f"Login required: user '{USER}'")
    try:
        StreamingServer(("", PORT), StreamingHandler).serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        picam2.stop_recording()
        print("Stopped.")
