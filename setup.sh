#!/usr/bin/env bash
# One-shot setup for a freshly flashed Pi (Raspberry Pi OS Lite 64-bit).
# Run from the folder with the project files:   bash setup.sh
set -e

echo "== Updating system (takes a few minutes) =="
sudo apt update
sudo apt full-upgrade -y

echo "== Installing camera, vision, GPIO and network libraries =="
sudo apt install -y --no-install-recommends \
  python3-picamera2 python3-opencv python3-gpiozero python3-lgpio python3-requests ffmpeg

echo "== Folders =="
mkdir -p ~/models ~/faces ~/camera

echo "== Face models =="
cd ~/models
[ -f face_detection_yunet_2023mar.onnx ] || wget -q --show-progress \
  https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx
[ -f face_recognition_sface_2021dec.onnx ] || wget -q --show-progress \
  https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx
cd - > /dev/null

echo "== Supabase credentials file =="
if [ ! -f ~/.supabase_env ]; then
  printf 'SUPABASE_URL=\nSUPABASE_KEY=\n' > ~/.supabase_env
fi
chmod 600 ~/.supabase_env

echo
echo "Done. Next:"
echo "  1. code ~/.supabase_env   (fill in URL and key, save)"
echo "  2. sudo reboot"
echo "  3. python3 led_test.py, python3 pir_test.py, then enroll faces"
df -h /
