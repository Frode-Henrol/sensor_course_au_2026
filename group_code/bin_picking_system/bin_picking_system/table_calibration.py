"""Four-point, TCP-relative table reference. Units: BASE mm; orientation: rotvec rad."""
import numpy as np
from scipy.spatial.transform import Rotation

CALIBRATION_ROTATION = np.array([0.6508, 1.4616, -0.5734])
POINTS = [
    (-710., 70., -200., [126.91, 126.4, 126.4, 127.08, 126.4]),
    (-540., -80., -200., [127.77, 131.37, 131.03, 131.03, 127.25]),
    (-470., 360., -200., [131.54, 132.05, 127.42, 131.20, 131.20, 131.54]),
    (-400., 170., -200., [126.40, 126.91, 126.91, 130.17, 126.40, 126.40]),
]
A = np.array([[x, y, 1.] for x, y, z, d in POINTS])
Z = np.array([z - np.median(d) for x, y, z, d in POINTS])
COEFFICIENTS = np.linalg.lstsq(A, Z, rcond=None)[0]
RESIDUALS_MM = Z - A @ COEFFICIENTS


def reference_z(x_mm, y_mm):
    return float(np.dot(COEFFICIENTS, [x_mm, y_mm, 1.]))


def height_mm(tcp_pose_m_rad, distance_mm):
    """Fixed calibration orientation, downward beam, unchanged TCP; no offset double count."""
    pose = np.asarray(tcp_pose_m_rad, dtype=float)
    if pose.shape != (6,) or not np.isfinite(pose).all() or not np.isfinite(distance_mm) or distance_mm <= 0:
        raise ValueError('Invalid pose or distance')
    if (Rotation.from_rotvec(CALIBRATION_ROTATION).inv() * Rotation.from_rotvec(pose[3:])).magnitude() > np.deg2rad(1):
        raise ValueError('TCP orientation differs from table calibration')
    x, y, z = pose[:3] * 1000
    return float(z - distance_mm - reference_z(x, y))


def inside_calibration_area(x_mm, y_mm):
    # Convex hull of the four calibration positions (TCP XY, not beam XY).
    from scipy.spatial import Delaunay
    return bool(Delaunay(A[:, :2]).find_simplex([x_mm, y_mm]) >= 0)


if __name__ == '__main__':
    print('a,b,c:', COEFFICIENTS)
    print('Residuals (mm):', RESIDUALS_MM)
