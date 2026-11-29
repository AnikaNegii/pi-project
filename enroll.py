"""
Enroll faces for recognition (Raspberry Pi 5 + OpenCV YuNet/SFace).

Step 1 - take photos of a person with the Pi camera:
    python3 enroll.py capture Anika          # 5 photos, ~1.5 s apart
    python3 enroll.py capture Anika 8        # 8 photos

    (Or copy your own .jpg/.png photos into ~/faces/<Name>/)

Step 2 - build the face database from all folders in ~/faces/:
    python3 enroll.py build

Re-run "build" any time you add or remove photos or people.
Stop the live stream first - only one program can use the camera at a time.
"""

import pickle
import sys
import time
from pathlib import Path

import cv2
import numpy as np

HOME = Path.home()
MODELS = HOME / "models"
FACES = HOME / "faces"
DB_PATH = FACES / "embeddings.pkl"
DET_MODEL = str(MODELS / "face_detection_yunet_2023mar.onnx")
REC_MODEL = str(MODELS / "face_recognition_sface_2021dec.onnx")


def capture(name, count=5, gap=1.5):
    from picamera2 import Picamera2

    folder = FACES / name
    folder.mkdir(parents=True, exist_ok=True)
    cam = Picamera2()
    cam.configure(cam.create_still_configuration(main={"size": (1280, 960)}))
    cam.start()
    time.sleep(2)  # let exposure settle
    try:
        for i in range(1, count + 1):
            print(f"[{i}/{count}] Look at the camera (turn your head slightly each time)...")
            time.sleep(gap)
            path = folder / f"{name}_{int(time.time())}_{i}.jpg"
            cam.capture_file(str(path))
            print(f"    saved {path.name}")
    finally:
        cam.close()
    print(f"\nDone. Now run:  python3 enroll.py build")


def build():
    if not FACES.exists():
        sys.exit(f"No {FACES} folder yet. Run 'python3 enroll.py capture <Name>' first.")

    detector = cv2.FaceDetectorYN.create(DET_MODEL, "", (320, 320), 0.8, 0.3, 5000)
    recognizer = cv2.FaceRecognizerSF.create(REC_MODEL, "")

    db = {}
    for person in sorted(p for p in FACES.iterdir() if p.is_dir()):
        images = sorted(list(person.glob("*.jpg")) + list(person.glob("*.jpeg")) + list(person.glob("*.png")))
        features = []
        for img_path in images:
            img = cv2.imread(str(img_path))
            if img is None:
                print(f"  ! could not read {img_path.name}")
                continue
            h, w = img.shape[:2]
            detector.setInputSize((w, h))
            _, faces = detector.detect(img)
            if faces is None:
                print(f"  ! no face found in {person.name}/{img_path.name} - skipped")
                continue
            face = max(faces, key=lambda f: f[2] * f[3])  # biggest face in the photo
            aligned = recognizer.alignCrop(img, face)
            feat = recognizer.feature(aligned).flatten()
            features.append(feat / np.linalg.norm(feat))
        if features:
            db[person.name] = np.array(features, dtype=np.float32)
            print(f"  {person.name}: {len(features)} face(s) enrolled")
        else:
            print(f"  {person.name}: no usable faces - not enrolled")

    if not db:
        sys.exit("Nobody enrolled. Add photos with clear, front-facing faces and try again.")

    with open(DB_PATH, "wb") as f:
        pickle.dump(db, f)
    print(f"\nSaved {len(db)} people to {DB_PATH}")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "capture":
        n = int(sys.argv[3]) if len(sys.argv) > 3 else 5
        capture(sys.argv[2], n)
    elif len(sys.argv) >= 2 and sys.argv[1] == "build":
        build()
    else:
        print(__doc__)
