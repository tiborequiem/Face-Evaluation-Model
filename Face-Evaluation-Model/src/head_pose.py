"""Estimate head orientation from six MediaPipe facial landmarks."""
import cv2
import numpy as np

# Generic 3D face in camera-aligned coordinates: x right, y down, z away.
POSE_INDICES = [1, 152, 33, 263, 61, 291]
MODEL_POINTS = np.array([
    (0, 0, 0), (0, 63.6, 12.5), (-43.3, -32.7, 26),
    (43.3, -32.7, 26), (-28.9, 28.9, 24.1), (28.9, 28.9, 24.1)
], dtype=np.float64)


def camera_matrix(width, height):
    return np.array([[width, 0, width / 2], [0, width, height / 2],
                     [0, 0, 1]], dtype=np.float64)


def estimate_head_pose(landmarks, width, height):
    points = np.array([(landmarks[i].x * width, landmarks[i].y * height)
                       for i in POSE_INDICES], dtype=np.float64)
    if not np.isfinite(points).all():
        return None
    matrix = camera_matrix(width, height)
    distortion = np.zeros((4, 1))
    try:
        success, rotation, translation = cv2.solvePnP(
            MODEL_POINTS, points, matrix, distortion, flags=cv2.SOLVEPNP_ITERATIVE)
        if not success or translation[2, 0] <= 0:
            return None
        projected, _ = cv2.projectPoints(MODEL_POINTS, rotation, translation, matrix, distortion)
        error = np.sqrt(np.mean(np.sum((projected.reshape(-1, 2) - points) ** 2, axis=1)))
        if error > width * 0.035:
            return None
        rotation_matrix, _ = cv2.Rodrigues(rotation)
        pitch, yaw, roll = cv2.RQDecomp3x3(rotation_matrix)[0]
        if not np.isfinite([pitch, yaw, roll]).all():
            return None
        axis, _ = cv2.projectPoints(np.array([(0., 0., -55.)]), rotation, translation, matrix, distortion)
        return (pitch, yaw, roll), tuple(points[0].astype(int)), tuple(axis.reshape(2).astype(int))
    except cv2.error:
        return None


def angle_difference(angle, baseline):
    return (angle - baseline + 180) % 360 - 180
