"""
Connects the Pi to the group's Supabase project (SecurityCam).

- events table:        one row per detection (face_label, photo_name, created_at)
- photos bucket:       the snapshot JPEG for each event
- device_status (id 1): the Pi READS camera_on / armed and WRITES last_seen (heartbeat)

Credentials come from ~/.supabase_env:
    SUPABASE_URL=https://xxxx.supabase.co
    SUPABASE_KEY=sb_publishable_...

All network work runs in background threads so the live stream never waits.
Each face label is logged at most once per COOLDOWN_SECONDS.
"""

import queue
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import requests

BUCKET = "photos"
EVENTS_TABLE = "events"
STATUS_TABLE = "device_status"
STATUS_ROW_ID = 1
COOLDOWN_SECONDS = 30
STATUS_POLL_SECONDS = 15
HEARTBEAT_SECONDS = 60


def _load_env(path=Path.home() / ".supabase_env"):
    env = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


class SupabaseLogger:
    def __init__(self):
        env = _load_env()
        self.url = env["SUPABASE_URL"].rstrip("/")
        self.key = env["SUPABASE_KEY"]
        self.queue = queue.Queue(maxsize=20)
        self.last_logged = {}
        # Safe defaults if device_status can't be read: camera on, armed.
        self.camera_on = True
        self.armed = True
        self._warned = set()
        threading.Thread(target=self._event_worker, daemon=True).start()
        threading.Thread(target=self._status_worker, daemon=True).start()
        print(f"Supabase on: events -> '{EVENTS_TABLE}', photos -> '{BUCKET}', status -> '{STATUS_TABLE}'")

    # ---------- helpers ----------
    def _headers(self, extra=None):
        h = {"apikey": self.key, **(extra or {})}
        if not self.key.startswith("sb_"):  # legacy anon / service_role JWT keys
            h["Authorization"] = f"Bearer {self.key}"
        return h

    def _warn_once(self, tag, msg):
        if tag not in self._warned:
            self._warned.add(tag)
            print(msg)

    # ---------- events ----------
    def log(self, face_label, frame):
        """Queue one detection. Cheap to call every frame; cooldown filters repeats."""
        if not self.armed:
            return
        now = time.time()
        if now - self.last_logged.get(face_label, 0) < COOLDOWN_SECONDS:
            return
        self.last_logged[face_label] = now
        ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if not ok:
            return
        try:
            self.queue.put_nowait((face_label, jpg.tobytes(), datetime.now(timezone.utc)))
        except queue.Full:
            print("Supabase queue full - dropping event")

    def _event_worker(self):
        while True:
            label, jpg, ts = self.queue.get()
            safe = "".join(c for c in label if c.isalnum() or c in "-_") or "face"
            photo_name = f"{ts:%Y-%m-%d}/{ts:%H-%M-%S}_{safe}.jpg"
            try:
                r = requests.post(f"{self.url}/storage/v1/object/{BUCKET}/{photo_name}",
                                  headers=self._headers({"Content-Type": "image/jpeg"}),
                                  data=jpg, timeout=15)
                if not r.ok:
                    print(f"Photo upload failed ({r.status_code}): {r.text[:200]}")
                    photo_name = None

                r = requests.post(f"{self.url}/rest/v1/{EVENTS_TABLE}",
                                  headers=self._headers({"Content-Type": "application/json",
                                                         "Prefer": "return=minimal"}),
                                  json={"face_label": label, "photo_name": photo_name,
                                        "created_at": ts.isoformat()},
                                  timeout=10)
                if r.ok:
                    print(f"Logged event: {label}")
                else:
                    print(f"Event insert failed ({r.status_code}): {r.text[:200]}")
            except requests.RequestException as e:
                print(f"Supabase unreachable: {e}")

    # ---------- device_status ----------
    def _status_worker(self):
        last_beat = 0.0
        while True:
            try:
                r = requests.get(f"{self.url}/rest/v1/{STATUS_TABLE}",
                                 headers=self._headers(),
                                 params={"id": f"eq.{STATUS_ROW_ID}", "select": "camera_on,armed"},
                                 timeout=10)
                if r.ok and r.json():
                    row = r.json()[0]
                    if row.get("camera_on") is not None and row["camera_on"] != self.camera_on:
                        self.camera_on = row["camera_on"]
                        print(f"Remote: camera_on = {self.camera_on}")
                    if row.get("armed") is not None and row["armed"] != self.armed:
                        self.armed = row["armed"]
                        print(f"Remote: armed = {self.armed}")
                elif not r.ok:
                    self._warn_once("read", f"Can't read {STATUS_TABLE} ({r.status_code}): {r.text[:200]}")

                if time.time() - last_beat >= HEARTBEAT_SECONDS:
                    r = requests.patch(f"{self.url}/rest/v1/{STATUS_TABLE}",
                                       headers=self._headers({"Content-Type": "application/json",
                                                              "Prefer": "return=minimal"}),
                                       params={"id": f"eq.{STATUS_ROW_ID}"},
                                       json={"last_seen": datetime.now(timezone.utc).isoformat()},
                                       timeout=10)
                    if r.ok:
                        last_beat = time.time()
                    else:
                        self._warn_once("beat", f"Can't update last_seen ({r.status_code}): {r.text[:200]}")
            except requests.RequestException as e:
                self._warn_once("net", f"Supabase unreachable: {e}")
            time.sleep(STATUS_POLL_SECONDS)


def create_logger():
    try:
        return SupabaseLogger()
    except Exception as e:
        print(f"Supabase off: {e}")
        return None
