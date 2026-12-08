import csv

from mpl_toolkits.mplot3d.art3d import Line3DCollection
import numpy as np
from scipy.spatial import ConvexHull
from sklearn.cluster import DBSCAN


def _normalize_symmetrical_angle_deg(angle_deg):
    """
    Folder en vinkel ind i [-90, 90) grader til en symmetrisk gribeklo.
    """
    ang = (angle_deg + 90.0) % 180.0 - 90.0
    return float(ang)


def _minimum_area_rect_2d(points_xy):
    """
    Beregner minimum-area 2D oriented bounding box (OBB) i X-Y-planet
    og udleder klo-vinklen langs den smalleste side.
    """
    pts = np.asarray(points_xy, dtype=float)
    if len(pts) < 3:
        mins = pts.min(axis=0)
        maxs = pts.max(axis=0)
        dx, dy = maxs - mins
        center = 0.5 * (mins + maxs)
        corners = np.array(
            [
                [mins[0], mins[1]],
                [maxs[0], mins[1]],
                [maxs[0], maxs[1]],
                [mins[0], maxs[1]],
            ],
            dtype=float,
        )

        if dx <= dy:
            short_len = float(dx)
            long_len = float(dy)
            short_vec = np.array([1.0, 0.0], dtype=float)
            long_vec = np.array([0.0, 1.0], dtype=float)
            angle_rad = 0.0
        else:
            short_len = float(dy)
            long_len = float(dx)
            short_vec = np.array([0.0, 1.0], dtype=float)
            long_vec = np.array([1.0, 0.0], dtype=float)
            angle_rad = float(np.pi / 2.0)

        grip_deg = _normalize_symmetrical_angle_deg(np.degrees(angle_rad))

        return {
            "corners_xy": corners,
            "center_xy": center,
            "longest_side_mm": long_len,
            "shortest_side_mm": short_len,
            "shortest_vec_xy": short_vec,
            "longest_vec_xy": long_vec,
            "grip_angle_deg": grip_deg,
            "grip_angle_rad": float(np.radians(grip_deg)),
        }

    hull = ConvexHull(pts)
    hull_pts = pts[hull.vertices]

    best_area = np.inf
    best_result = None

    n_hull = len(hull_pts)
    for i in range(n_hull):
        p1 = hull_pts[i]
        p2 = hull_pts[(i + 1) % n_hull]
        edge = p2 - p1
        edge_len = np.hypot(edge[0], edge[1])
        if edge_len == 0:
            continue

        u = edge / edge_len
        v = np.array([-u[1], u[0]], dtype=float)
        R = np.vstack((u, v))

        local = pts @ R.T
        min_u, min_v = local.min(axis=0)
        max_u, max_v = local.max(axis=0)

        len_u = float(max_u - min_u)
        len_v = float(max_v - min_v)
        area = len_u * len_v

        if area < best_area:
            best_area = area

            local_corners = np.array(
                [
                    [min_u, min_v],
                    [max_u, min_v],
                    [max_u, max_v],
                    [min_u, max_v],
                ],
                dtype=float,
            )
            corners_xy = local_corners @ R
            center_xy = corners_xy.mean(axis=0)

            if len_u <= len_v:
                short_len = len_u
                long_len = len_v
                short_vec = u
                long_vec = v
            else:
                short_len = len_v
                long_len = len_u
                short_vec = v
                long_vec = u

            raw_angle_rad = float(np.arctan2(short_vec[1], short_vec[0]))
            grip_deg = _normalize_symmetrical_angle_deg(
                np.degrees(raw_angle_rad)
            )

            best_result = {
                "corners_xy": corners_xy,
                "center_xy": center_xy,
                "longest_side_mm": long_len,
                "shortest_side_mm": short_len,
                "shortest_vec_xy": short_vec,
                "longest_vec_xy": long_vec,
                "grip_angle_deg": grip_deg,
                "grip_angle_rad": float(np.radians(grip_deg)),
            }

    return best_result


def compute_oriented_xy_boxes(
    x_mm,
    y_mm,
    z_mm=None,
    eps_mm=20.0,
    min_samples=8,
):
    """
    Beregner 2D oriented bounding boxes (OBB) i X-Y-planet med DBSCAN
    og returnerer centerkoordinater, top_z_mm, smalleste side og klo-vinkel.
    """
    x_arr = np.asarray(x_mm, dtype=float)
    y_arr = np.asarray(y_mm, dtype=float)

    if z_mm is not None:
        z_arr = np.asarray(z_mm, dtype=float)
        mask = np.isfinite(x_arr) & np.isfinite(y_arr) & np.isfinite(z_arr)
        z_arr = z_arr[mask]
    else:
        mask = np.isfinite(x_arr) & np.isfinite(y_arr)
        z_arr = None

    pts_xy = np.column_stack((x_arr[mask], y_arr[mask]))
    if len(pts_xy) == 0:
        return []

    labels = DBSCAN(eps=eps_mm, min_samples=min_samples).fit_predict(pts_xy)
    boxes = []

    for label in sorted(set(labels)):
        if label == -1:
            continue

        idx = labels == label
        cluster_xy = pts_xy[idx]
        obb = _minimum_area_rect_2d(cluster_xy)

        if z_arr is not None and len(z_arr[idx]) > 0:
            top_z = float(np.max(z_arr[idx]))
            bottom_z = float(np.min(z_arr[idx]))
        else:
            top_z = 0.0
            bottom_z = 0.0

        cx, cy = obb["center_xy"]

        boxes.append(
            {
                "label": int(label),
                "n_points": int(len(cluster_xy)),
                "center_xy_mm": (float(cx), float(cy)),
                "top_z_mm": top_z,
                "bottom_z_mm": bottom_z,
                "longest_side_mm": obb["longest_side_mm"],
                "shortest_side_mm": obb["shortest_side_mm"],
                "shortest_vec_xy": tuple(
                    float(v) for v in obb["shortest_vec_xy"]
                ),
                "longest_vec_xy": tuple(
                    float(v) for v in obb["longest_vec_xy"]
                ),
                "grip_angle_deg": obb["grip_angle_deg"],
                "grip_angle_rad": obb["grip_angle_rad"],
                "corners_xy_mm": obb["corners_xy"],
            }
        )

    return boxes


def plot_oriented_xy_boxes(
    ax,
    boxes,
    z_plane=None,
    box_color="lime",
    angle_line_color="red",
    center_color="cyan",
):
    """
    Plotter topfladen (top_z_mm) af 2D oriented bounding boxes i X-Y-planet
    samt klo-retningen gennem centeret langs den smalleste side.
    """
    if not boxes:
        return

    segments = []
    angle_segments = []
    centers = []

    for b in boxes:
        corners = b["corners_xy_mm"]
        z_val = float(z_plane) if z_plane is not None else b["top_z_mm"]
        cx, cy = b["center_xy_mm"]

        poly_3d = np.column_stack((corners, np.full(len(corners), z_val)))
        for i in range(4):
            segments.append([poly_3d[i], poly_3d[(i + 1) % 4]])

        vx, vy = b["shortest_vec_xy"]
        half_len = 0.5 * b["shortest_side_mm"]
        angle_segments.append(
            [
                [cx - half_len * vx, cy - half_len * vy, z_val],
                [cx + half_len * vx, cy + half_len * vy, z_val],
            ]
        )

        centers.append([cx, cy, z_val])

        ax.text(
            cx,
            cy,
            z_val,
            f"#{b['label']} ({b['grip_angle_deg']:.1f}°)",
            color=box_color,
            fontsize=8,
        )

    ax.add_collection3d(
        Line3DCollection(
            segments,
            colors=box_color,
            linewidths=2.0,
            label="OBB topflade (top_z)",
        )
    )

    ax.add_collection3d(
        Line3DCollection(
            angle_segments,
            colors=angle_line_color,
            linewidths=3.0,
            label="Klo-retning (smalleste side)",
        )
    )

    centers_arr = np.asarray(centers, dtype=float)
    ax.scatter(
        centers_arr[:, 0],
        centers_arr[:, 1],
        centers_arr[:, 2],
        color=center_color,
        marker="o",
        s=45,
        label="OBB center (top_z)",
    )


def save_boxes_to_csv(boxes, output_path):
    """
    Gemmer bounding boxes med center_x_mm, center_y_mm, top_z_mm,
    shortest_side_mm og grip_angle_deg i en CSV-fil.
    """
    fieldnames = [
        "object_id",
        "n_points",
        "center_x_mm",
        "center_y_mm",
        "top_z_mm",
        "shortest_side_mm",
        "grip_angle_deg",
    ]

    with open(output_path, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for b in boxes:
            cx, cy = b["center_xy_mm"]

            writer.writerow(
                {
                    "object_id": b["label"],
                    "n_points": b["n_points"],
                    "center_x_mm": f"{cx:.3f}",
                    "center_y_mm": f"{cy:.3f}",
                    "top_z_mm": f"{b['top_z_mm']:.3f}",
                    "shortest_side_mm": f"{b['shortest_side_mm']:.3f}",
                    "grip_angle_deg": f"{b['grip_angle_deg']:.2f}",
                }
            )

    print("Bounding boxes gemt i:", output_path)