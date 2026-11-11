"""Quaternion / rotation helpers. ABB quaternion order is [q1, q2, q3, q4] = [w, x, y, z]."""

from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation


def quat_to_matrix(q_wxyz) -> np.ndarray:
    w, x, y, z = q_wxyz
    return Rotation.from_quat([x, y, z, w]).as_matrix()


def matrix_to_quat(m: np.ndarray) -> np.ndarray:
    x, y, z, w = Rotation.from_matrix(m).as_quat()
    q = np.array([w, x, y, z])
    return q if q[0] >= 0 else -q


def quat_mul(a, b) -> np.ndarray:
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return np.array([
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
    ])


def quat_conj(q) -> np.ndarray:
    return np.array([q[0], -q[1], -q[2], -q[3]])


def quat_angle_deg(a, b) -> float:
    """Angle between two orientations in degrees."""
    d = abs(float(np.dot(np.asarray(a) / np.linalg.norm(a), np.asarray(b) / np.linalg.norm(b))))
    return float(np.degrees(2 * np.arccos(min(1.0, d))))


def matrix_to_euler_zyx_deg(m: np.ndarray) -> np.ndarray:
    """Euler angles (EulerZYX as in RobotStudio: rx, ry, rz) in degrees."""
    rz, ry, rx = Rotation.from_matrix(m).as_euler("ZYX", degrees=True)
    return np.array([rx, ry, rz])
