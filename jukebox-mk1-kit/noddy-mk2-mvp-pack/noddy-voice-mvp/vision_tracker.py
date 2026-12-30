"""NODDY MK2 vision tracker & motion recorder (MediaPipe + OpenCV).

1. Tracks the closest person's head pose (yaw, pitch, roll) and optional arm lift
   from a webcam in real time.
2. Sends smoothed gaze targets (Y/P) via SerialBridge (--mk2 enables Y/P output).
3. Press 'r' to start/stop recording a motion clip saved in the EXACT
   `noddy-groove-reference.json` version 1 schema so it loads directly inside
   `jukebox-mk1-kit/viewer/noddy-viewer.html` -> 모션 JSON 미리보기.

Install:
    pip install opencv-python mediapipe numpy pyserial

Run (preview + record, no ESP32 needed):
    python vision_tracker.py --dry-run

Run (with ESP32-S3 MK2 firmware on COM5):
    python vision_tracker.py --port COM5 --mk2

Controls in preview window:
    r  Start / stop recording a motion JSON clip
    q  Quit
"""
from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from serial_bridge import SerialBridge


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def estimate_head_angles(face_landmarks) -> tuple[float, float, float]:
    """Estimate rough (yaw, pitch, roll) in degrees from MediaPipe FaceMesh."""
    # Landmark indices (FaceMesh 468):
    # 1 = nose tip, 33 = left eye outer, 263 = right eye outer, 152 = chin, 10 = forehead
    nose = face_landmarks[1]
    left_eye = face_landmarks[33]
    right_eye = face_landmarks[263]
    forehead = face_landmarks[10]
    chin = face_landmarks[152]

    eye_cx = (left_eye.x + right_eye.x) * 0.5
    eye_cy = (left_eye.y + right_eye.y) * 0.5
    eye_w = max(1e-4, abs(right_eye.x - left_eye.x))
    face_h = max(1e-4, abs(chin.y - forehead.y))

    # Nose horizontal offset relative to eyes -> yaw
    yaw_deg = clamp(((nose.x - eye_cx) / eye_w) * 110.0, -60.0, 60.0)
    # Nose vertical offset relative to eye-chin span -> pitch
    pitch_deg = clamp(((nose.y - eye_cy) / face_h - 0.32) * 120.0, -30.0, 30.0)
    # Eye line tilt -> roll
    roll_deg = clamp(math.degrees(math.atan2(right_eye.y - left_eye.y, right_eye.x - left_eye.x)), -25.0, 25.0)
    return yaw_deg, pitch_deg, roll_deg


def estimate_arm_and_torso(pose_landmarks) -> tuple[float, float, float]:
    """Estimate rough (torsoPitch, armLift, elbowFlex) in degrees from MediaPipe Pose."""
    # Pose landmarks: 11/12 shoulders, 13/14 elbows, 15/16 wrists, 23/24 hips
    r_sh = pose_landmarks[12]
    r_el = pose_landmarks[14]
    r_wr = pose_landmarks[16]
    r_hip = pose_landmarks[24]

    # Torso forward lean proxy using shoulder-to-hip z difference
    torso_pitch = clamp((r_hip.z - r_sh.z) * 60.0, -10.0, 20.0)

    # Right arm lift relative to vertical downward axis
    dx_u = r_el.x - r_sh.x
    dy_u = r_el.y - r_sh.y
    arm_lift = clamp(math.degrees(math.atan2(abs(dx_u), max(1e-4, dy_u))), 0.0, 90.0)

    # Elbow flexion angle (0 = straight, higher = bent)
    v1 = np.array([r_sh.x - r_el.x, r_sh.y - r_el.y], dtype=np.float32)
    v2 = np.array([r_wr.x - r_el.x, r_wr.y - r_el.y], dtype=np.float32)
    denom = max(1e-5, float(np.linalg.norm(v1) * np.linalg.norm(v2)))
    cos_a = float(np.clip(np.dot(v1, v2) / denom, -1.0, 1.0))
    interior = math.degrees(math.acos(cos_a))
    elbow_flex = clamp(180.0 - interior, 0.0, 120.0)
    return torso_pitch, arm_lift, elbow_flex


def save_motion_clip(frames: list[dict], out_dir: Path, label: str) -> Path:
    """Save recorded frames using the exact noddy-groove-reference.json v1 schema."""
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = out_dir / f"noddy-motion-{ts}.json"
    clip = {
        "version": 1,
        "label": label,
        "source": {
            "method": "vision_tracker.py 웹캠 실시간 관절 기록",
            "recordedAt": datetime.now().isoformat(timespec="seconds"),
            "beatAlignment": "unverified",
        },
        "frames": frames,
    }
    out_path.write_text(json.dumps(clip, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="NODDY MK2 vision tracker & motion recorder")
    parser.add_argument("--camera", type=int, default=0, help="Webcam index (default: 0)")
    parser.add_argument("--port", default=None, help="ESP32-S3 serial port (e.g. COM5)")
    parser.add_argument("--dry-run", action="store_true", help="Run without ESP32 hardware")
    parser.add_argument("--mk2", action="store_true", help="Emit MK2 Y/P gaze commands")
    parser.add_argument("--out-dir", default="recorded_motions", help="Directory for saved JSON clips")
    parser.add_argument("--label", default="웹캠 학습 동작", help="Label written inside motion JSON")
    parser.add_argument("--record-interval", type=float, default=0.15, help="Seconds between saved frames")
    args = parser.parse_args()

    try:
        import mediapipe as mp  # type: ignore
    except ImportError as exc:
        raise SystemExit("mediapipe 없음: pip install mediapipe opencv-python") from exc

    bridge = SerialBridge(port=args.port, dry_run=args.dry_run, enable_mk2_cmds=args.mk2)
    bridge.start()

    cap = cv2.VideoCapture(args.camera)
    if not cap.isOpened():
        bridge.close()
        raise SystemExit(f"카메라({args.camera})를 열 수 없습니다.")

    mp_face = mp.solutions.face_mesh.FaceMesh(
        max_num_faces=1,
        refine_landmarks=False,
        min_detection_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    mp_pose = mp.solutions.pose.Pose(
        model_complexity=0,
        min_detection_confidence=0.5,
        min_tracking_confidence=0.5,
    )

    smooth_yaw = 0.0
    smooth_pitch = 0.0
    smooth_roll = 0.0
    smooth_torso = 0.0
    smooth_arm = 0.0
    smooth_elbow = 0.0
    alpha = 0.25  # smoothing factor

    last_send_t = 0.0
    recording = False
    rec_start_t = 0.0
    last_rec_t = -1.0
    recorded_frames: list[dict] = []

    print("[VISION] 실행 중 · 'r': 동작 녹화 시작/저장 · 'q': 종료")
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                continue
            frame = cv2.flip(frame, 1)
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            now = time.monotonic()

            face_res = mp_face.process(rgb)
            pose_res = mp_pose.process(rgb)

            tracked = False
            if face_res.multi_face_landmarks:
                yaw, pitch, roll = estimate_head_angles(face_res.multi_face_landmarks[0].landmark)
                smooth_yaw += (yaw - smooth_yaw) * alpha
                smooth_pitch += (pitch - smooth_pitch) * alpha
                smooth_roll += (roll - smooth_roll) * alpha
                tracked = True

                # Mirror face position across frame center so robot turns toward the person
                if now - last_send_t >= 0.08:
                    bridge.send_gaze(round(smooth_yaw), round(smooth_pitch))
                    last_send_t = now

            if pose_res.pose_landmarks:
                torso, arm, elbow = estimate_arm_and_torso(pose_res.pose_landmarks.landmark)
                smooth_torso += (torso - smooth_torso) * alpha
                smooth_arm += (arm - smooth_arm) * alpha
                smooth_elbow += (elbow - smooth_elbow) * alpha

            if recording and (now - last_rec_t >= args.record_interval):
                t_val = 0.0 if not recorded_frames else round(now - rec_start_t, 2)
                if not recorded_frames or t_val > recorded_frames[-1]["t"]:
                    recorded_frames.append(
                        {
                            "t": t_val,
                            "neckPitch": round(smooth_pitch, 1),
                            "neckRoll": round(smooth_roll, 1),
                            "torsoPitch": round(smooth_torso, 1),
                            "armLift": round(smooth_arm, 1),
                            "elbowFlex": round(smooth_elbow, 1),
                        }
                    )
                    last_rec_t = now

            status_color = (0, 0, 255) if recording else (0, 220, 120) if tracked else (160, 160, 160)
            status_text = (
                f"REC ({len(recorded_frames)} frames)"
                if recording
                else f"TRACK yaw={smooth_yaw:.0f} pitch={smooth_pitch:.0f} roll={smooth_roll:.0f}"
                if tracked
                else "NO FACE"
            )
            cv2.putText(frame, status_text, (16, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.75, status_color, 2)
            cv2.putText(
                frame,
                "r: record JSON  |  q: quit",
                (16, frame.shape[0] - 18),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (230, 230, 230),
                1,
            )
            cv2.imshow("NODDY MK2 Vision Tracker", frame)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            if key == ord("r"):
                if not recording:
                    recording = True
                    rec_start_t = now
                    last_rec_t = -1.0
                    recorded_frames = []
                    print("[VISION] 녹화 시작...")
                else:
                    recording = False
                    if len(recorded_frames) >= 2:
                        path = save_motion_clip(recorded_frames, Path(args.out_dir), args.label)
                        print(f"[VISION] 저장 완료: {path}")
                    else:
                        print("[VISION] 프레임이 2개 미만이라 저장하지 않았습니다.")
    finally:
        cap.release()
        cv2.destroyAllWindows()
        mp_face.close()
        mp_pose.close()
        bridge.close()


if __name__ == "__main__":
    main()
