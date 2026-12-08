from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from .move_robot import move_rectangle
from .scanning import SCANNING
from .bounding_boxes import (
    compute_oriented_xy_boxes,
    plot_oriented_xy_boxes,
)

def set_axes_equal(ax):
    """
    Gør X-, Y- og Z-skalaerne ens i et Matplotlib 3D-plot.

    Det er vigtigt, fordi en skæv skalering ellers kan få
    plane flader til at se geometrisk forvrængede ud.
    """
    x_limits = ax.get_xlim3d()
    y_limits = ax.get_ylim3d()
    z_limits = ax.get_zlim3d()

    x_range = abs(x_limits[1] - x_limits[0])
    y_range = abs(y_limits[1] - y_limits[0])
    z_range = abs(z_limits[1] - z_limits[0])

    x_middle = np.mean(x_limits)
    y_middle = np.mean(y_limits)
    z_middle = np.mean(z_limits)

    plot_radius = 0.5 * max(
        x_range,
        y_range,
        z_range,
    )

    if plot_radius == 0:
        plot_radius = 1.0

    ax.set_xlim3d(
        x_middle - plot_radius,
        x_middle + plot_radius,
    )

    ax.set_ylim3d(
        y_middle - plot_radius,
        y_middle + plot_radius,
    )

    ax.set_zlim3d(
        z_middle - plot_radius,
        z_middle + plot_radius,
    )


def extract_tcp_path(data):
    """
    Udtrækker én TCP-position for hvert frame.

    Dataformat:
        kolonne 4 = frame_id
        kolonne 5 = TCP X user
        kolonne 6 = TCP Y user
        kolonne 7 = TCP Z user
    """
    if data.shape[1] < 8:
        return None

    frame_ids = data[:, 4].astype(int)

    unique_frame_ids, first_indices = np.unique(
        frame_ids,
        return_index=True,
    )

    sort_order = np.argsort(unique_frame_ids)
    first_indices = first_indices[sort_order]

    return data[first_indices, 5:8]


def plot_pointcloud(scan_data, output_path, show_tcp=True):
    data = np.asarray(
        scan_data,
        dtype=float,
    )

    if data.ndim != 2:
        raise ValueError(
            "scan_data skal være et 2D-array."
        )

    if data.shape[1] < 4:
        raise ValueError(
            "scan_data skal mindst indeholde "
            "X, Y, Z og intensity."
        )

    # ========================================================
    # LIDAR OBJECT DETECTION PARAMETERS
    # ========================================================

    GRID_SIZE_MM = 10.0
    MIN_POINTS_PER_CELL = 5

    Z_THRESHOLD_MM = 50.0

    TABLE_A = -0.00371067
    TABLE_B = -0.00379986
    TABLE_C = 226.516539

    # Data is already transformed to user-frame.
    # No additional rotation or offset correction.

    valid = np.all(
        np.isfinite(data[:, :4]),
        axis=1,
    )

    points = data[valid, :4]

    # Height relative to ultrasonic reference plane
    x = points[:, 0]
    y = points[:, 1]
    z = points[:, 2]

    z_table = TABLE_A*x + TABLE_B*y + TABLE_C
    height = z_table - z

    # Group measurements into XY grid cells
    cells = np.floor(
        points[:, :2] / GRID_SIZE_MM
    ).astype(int)

    unique_cells, inverse, counts = np.unique(
        cells,
        axis=0,
        return_inverse=True,
        return_counts=True,
    )

    filtered = []

    for idx, count in enumerate(counts):

        if count < MIN_POINTS_PER_CELL:
            continue

        mask = inverse == idx

        cell_points = points[mask]
        cell_height = height[mask]

        median_height = np.median(cell_height)

        if np.median(cell_points[:, 2]) > Z_THRESHOLD_MM:
            continue

        median_point = np.median(
            cell_points,
            axis=0,
        )

        filtered.append(median_point)

    filtered = np.asarray(
        filtered,
        dtype=float,
    ).reshape(-1, 4)

    x_user_mm = filtered[:, 0]
    y_user_mm = filtered[:, 1]
    z_user_mm = filtered[:, 2]
    intensity = filtered[:, 3]

    print("Raw point count:", len(data))
    print("Finite point count:", len(points))
    print("XY grid cells:", len(unique_cells))
    print("Object candidate cells:", len(filtered))
    print("Z threshold:", Z_THRESHOLD_MM)

    if len(filtered) == 0:
        print("No objects detected.")

    fig = plt.figure(
        figsize=(12, 9)
    )

    ax = fig.add_subplot(
        111,
        projection="3d",
    )

    scatter = ax.scatter(
        x_user_mm,
        y_user_mm,
        z_user_mm,
        c=intensity,
        cmap="plasma",
        vmin=0,
        vmax=1100,
        s=12,
        alpha=0.85,
        label="LiDAR-punkter",
    )


    # Inserting bounding_boxes
    if len(x_user_mm) >= 8:

        boxes = compute_oriented_xy_boxes(
            x_mm=x_user_mm,
            y_mm=y_user_mm,
            z_mm=z_user_mm,
            eps_mm=20.0,
            min_samples=8,
        )

        # User-frame Z increases downwards.
        # The upper surface therefore has the lowest Z.
        for b in boxes:
            b["top_z_mm"], b["bottom_z_mm"] = (
                b["bottom_z_mm"],
                b["top_z_mm"],
            )

    else:
        boxes = []

    print("Detected objects:", len(boxes))

    plot_oriented_xy_boxes(
        ax=ax,
        boxes=boxes,
        z_plane=None,  # bruger objektets gennemsnitlige Z; sæt f.eks. 0.0 for fast Z-plan
    )

    for b in boxes:
        cx, cy = b["center_xy_mm"]
        print(
            f"Objekt #{b['label']}: center=({cx:.1f}, {cy:.1f}) mm, "
            f"top_z={b['top_z_mm']:.1f} mm, "
            f"smalleste side={b['shortest_side_mm']:.1f} mm, "
            f"klo-vinkel={b['grip_angle_deg']:.1f}°"
        )


    fig.colorbar(
        scatter,
        ax=ax,
        shrink=0.7,
        pad=0.1,
        label="Intensity",
    )

    if show_tcp and data.shape[1] >= 8:
        tcp_path = extract_tcp_path(data)

        if tcp_path is not None and len(tcp_path) > 0:
            tcp_valid = np.all(
                np.isfinite(tcp_path),
                axis=1,
            )

            tcp_path = tcp_path[tcp_valid]

            if len(tcp_path) > 0:
                ax.plot(
                    tcp_path[:, 0],
                    tcp_path[:, 1],
                    tcp_path[:, 2],
                    color="black",
                    linewidth=2.0,
                    alpha=0.9,
                    label="TCP-bane",
                )

                ax.scatter(
                    tcp_path[0, 0],
                    tcp_path[0, 1],
                    tcp_path[0, 2],
                    color="green",
                    s=60,
                    label="TCP start",
                )

                ax.scatter(
                    tcp_path[-1, 0],
                    tcp_path[-1, 1],
                    tcp_path[-1, 2],
                    color="red",
                    s=60,
                    label="TCP slut",
                )

    # User-frame origo
    ax.scatter(
        0.0,
        0.0,
        0.0,
        color="black",
        marker="x",
        s=80,
        label="User-frame origo",
    )

    ax.set_xlabel("User X [mm]")
    ax.set_ylabel("User Y [mm]")
    ax.set_zlabel("User Z [mm]")

    ax.set_title(
        f"LiDAR point cloud i user-frame "
        f"({len(x_user_mm)} punkter)"
    )

    ax.legend()

    set_axes_equal(ax)

    fig.savefig(
        output_path,
        dpi=300,
        bbox_inches="tight",
    )

    print(
        "3D-plot gemt i:",
        output_path,
    )

    plt.show()

    return boxes


def save_scan_data(scan_data, output_path):
    """
    Gemmer den samlede point cloud som CSV.
    """
    header = (
        "x_user_mm,"
        "y_user_mm,"
        "z_user_mm,"
        "intensity,"
        "frame_id,"
        "tcp_x_user_mm,"
        "tcp_y_user_mm,"
        "tcp_z_user_mm"
    )

    np.savetxt(
        output_path,
        scan_data,
        delimiter=",",
        header=header,
        comments="",
        fmt="%.6f",
    )

    print(
        "Point cloud gemt i:",
        output_path,
    )
