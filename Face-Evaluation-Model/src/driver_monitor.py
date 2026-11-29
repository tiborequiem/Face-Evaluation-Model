"""Integrated Phase 1 monitor. Run from the project root."""
import time
import cv2
import mediapipe as mp
from drowsiness_test import (create_landmarker, calculate_ear, draw_ear_indicators,
                             RIGHT_EYE_INDICES, LEFT_EYE_INDICES,
                             DROWSY_CONSECUTIVE_FRAMES)
from head_pose import estimate_head_pose
from calibration import StartupCalibration, DistractionDetector, CALIBRATION_SECONDS


def run_driver_monitor(camera_index=0, width=640, height=480):
    cap = cv2.VideoCapture(camera_index)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    landmarker = None
    calibration = StartupCalibration()
    distraction = DistractionDetector()
    closed_frames = 0
    last_timestamp = -1
    previous = time.monotonic()
    fps = 0.0
    try:
        if not cap.isOpened():
            print('Error: unable to access camera.')
            return
        landmarker = create_landmarker()
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                print('Warning: camera frame unavailable.')
                break
            h, w = frame.shape[:2]
            now = time.monotonic()
            delta = now - previous
            previous = now
            if delta > 0:
                fps = 1 / delta if fps == 0 else 0.9 * fps + 0.1 / delta
            timestamp = max(last_timestamp + 1, int(now * 1000))
            last_timestamp = timestamp
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            result = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), timestamp)
            ear = None
            angles = None
            relative = None
            if result.face_landmarks:
                landmarks = result.face_landmarks[0]
                right, rp = calculate_ear(landmarks, RIGHT_EYE_INDICES, w, h)
                left, lp = calculate_ear(landmarks, LEFT_EYE_INDICES, w, h)
                ear = (right + left) / 2
                pose = estimate_head_pose(landmarks, w, h)
                if pose is not None:
                    angles, nose, tip = pose
                    cv2.line(frame, nose, tip, (255, 180, 0), 2, cv2.LINE_AA)
                color = (0, 0, 255) if calibration.ready and ear < calibration.ear_threshold else (0, 255, 0)
                draw_ear_indicators(frame, rp, color)
                draw_ear_indicators(frame, lp, color)
            if not calibration.ready:
                calibration.update(now, ear if ear is not None else float('nan'), angles)
            drowsy = False
            distracted = False
            if calibration.ready:
                if ear is not None and ear < calibration.ear_threshold:
                    closed_frames += 1
                else:
                    closed_frames = 0
                drowsy = closed_frames >= DROWSY_CONSECUTIVE_FRAMES
                if angles is not None:
                    relative = calibration.relative_angles(angles)
                distracted = distraction.update(now, relative)
            if not calibration.ready:
                status = 'CALIBRATING: look ahead, eyes open'
                color = (0, 130, 190)
            elif drowsy or distracted:
                status = 'ALERT: ' + ' + '.join(s for s, flag in [('DROWSINESS', drowsy), ('DISTRACTION', distracted)] if flag)
                color = (0, 0, 210)
            elif ear is None or angles is None:
                status = 'MONITORING LIMITED: face/pose unavailable'
                color = (0, 130, 190)
            else:
                status = 'STATUS: no alert detected'
                color = (0, 150, 0)
            ear_text = '--' if ear is None else f'{ear:.3f}'
            threshold = '--' if not calibration.ready else f'{calibration.ear_threshold:.3f}'
            lines = [f'FPS: {fps:.1f}', f'EAR: {ear_text} | Threshold: {threshold}',
                     f'Closed frames: {closed_frames}/{DROWSY_CONSECUTIVE_FRAMES}']
            shown = relative if relative is not None else angles
            lines.append('Pose: unavailable' if shown is None else
                         f'Pitch: {shown[0]:.1f}  Yaw: {shown[1]:.1f}  Roll: {shown[2]:.1f}')
            lines.append('Pose relative to baseline' if relative is not None else 'Raw pose (degrees)')
            if not calibration.ready:
                lines.append(f'Calibration: {min(calibration.elapsed, CALIBRATION_SECONDS):.1f}/5 s | {len(calibration.samples)} samples')
            lines.append('Q: quit | R: recalibrate')
            cv2.rectangle(frame, (8, 8), (min(w-1, 470), 15+23*len(lines)), (0, 0, 0), -1)
            for i, line in enumerate(lines):
                cv2.putText(frame, line, (15, 29+23*i), cv2.FONT_HERSHEY_SIMPLEX, .48, (230, 230, 230), 1, cv2.LINE_AA)
            cv2.rectangle(frame, (0, h-36), (w, h), color, -1)
            cv2.putText(frame, status, (10, h-12), cv2.FONT_HERSHEY_SIMPLEX, .55, (255,255,255), 1, cv2.LINE_AA)
            cv2.imshow('DMS - Phase 1', frame)
            key = cv2.waitKey(1) & 0xFF
            if key == ord('q'):
                break
            if key == ord('r'):
                calibration.reset()
                distraction = DistractionDetector()
                closed_frames = 0
    finally:
        if landmarker is not None:
            landmarker.close()
        cap.release()
        cv2.destroyAllWindows()


if __name__ == '__main__':
    run_driver_monitor()
