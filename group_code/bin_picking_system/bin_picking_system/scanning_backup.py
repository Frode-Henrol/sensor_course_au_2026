import socket
import struct
import threading
import time

import numpy as np
from scipy.spatial.transform import Rotation

from .DFRobot_64x8DTOF import DFRobot_64x8DTOF
from .move_robot import R_USER_BASE, from_base

# ============================================================
# FAST MONTERING MELLEM TCP OG SENSOR
# ============================================================

# Positionen af sensorens origo i TCP-frame, angivet i millimeter.
#
# EKSEMPEL:
# Hvis sensororigo ligger 50 mm langs TCP +Z:
#
# T_TCP_SENSOR_MM = np.array([-84.672663, -31.632867, 59.143535])
#
# I SKAL UDFYLDE DENNE MED JERES FAKTISKE MÅL.


T_TCP_SENSOR_MM = np.array(
    [-31.098, 61.034, 64.0],
    dtype=float,
)


# Rotation from sensor-frame to TCP-frame:
#
#     p_tcp = R_TCP_SENSOR @ p_sensor
#
# This correction recreates the point-cloud orientation from the old,
# working TCP rotation. It is a rotation vector in radians, not Euler angles.
TCP_SENSOR_ROTVEC = np.array(
    [
        0.82072358,
        -1.45688064,
        0.77715170,
    ],
    dtype=float,
)

R_TCP_SENSOR = Rotation.from_rotvec(
    TCP_SENSOR_ROTVEC
).as_matrix()


def transform_sensor_points_to_user(
    points_sensor_mm,
    tcp_pose_base,
):
    """
    Transformerer LiDAR-punkter fra sensor-frame til user-frame.

    Parameters
    ----------
    points_sensor_mm : ndarray, shape (N, 3)
        LiDAR-punkter i sensor-frame i millimeter.

    tcp_pose_base : ndarray, shape (6,)
        [x_mm, y_mm, z_mm, rx, ry, rz]

        Position er i robot-base-frame i millimeter.
        Orientering er Universal Robots rotation vector i radianer.

    Returns
    -------
    points_user_mm : ndarray, shape (N, 3)
        Punkter i user-frame i millimeter.
    """
    points_sensor_mm = np.asarray(
        points_sensor_mm,
        dtype=float,
    )

    tcp_pose_base = np.asarray(
        tcp_pose_base,
        dtype=float,
    )

    if points_sensor_mm.ndim != 2:
        raise ValueError(
            "points_sensor_mm skal være et 2D-array."
        )

    if points_sensor_mm.shape[1] != 3:
        raise ValueError(
            "points_sensor_mm skal have formen (N, 3)."
        )

    if tcp_pose_base.shape != (6,):
        raise ValueError(
            "tcp_pose_base skal have formen (6,)."
        )

    bx_mm, by_mm, bz_mm, rx, ry, rz = tcp_pose_base

    # TCP-origo i user-frame
    tcp_user_mm = np.asarray(
        from_base(
            bx_mm,
            by_mm,
            bz_mm,
        ),
        dtype=float,
    )

    # Rotation fra TCP-frame til robot-base-frame
    R_BASE_TCP = Rotation.from_rotvec(
        [rx, ry, rz]
    ).as_matrix()

    # Rotation fra TCP-frame til user-frame
    R_USER_TCP = R_USER_BASE @ R_BASE_TCP

    # Sensorpunkter roteres først ind i TCP-frame
    points_tcp_relative_mm = (
        R_TCP_SENSOR @ points_sensor_mm.T
    ).T

    # Sensorens faste offset skal også roteres sammen med TCP
    sensor_origin_user_mm = (
        tcp_user_mm
        + R_USER_TCP @ T_TCP_SENSOR_MM
    )

    # Rotér de lokale sensorpunkter til user-frame
    points_user_relative_mm = (
        R_USER_TCP @ points_tcp_relative_mm.T
    ).T

    # Flyt punkterne til sensorens position i user-frame
    points_user_mm = (
        points_user_relative_mm
        + sensor_origin_user_mm
    )


    return points_user_mm


def SCANNING(start_robot_movement):
    # ========================================================
    # KONFIGURATION
    # ========================================================

    PC_IP = "192.168.1.10"
    SOCKET_PORT = 50001

    target_line = 5

    total_points = 20
    start_idx = (64 - total_points) // 2 + 1
    end_idx = start_idx + total_points - 1

    done_event = threading.Event()
    server_ready = threading.Event()

    latest_tcp_lock = threading.Lock()
    latest_tcp_pose_base = None

    server_error = []

    # ========================================================
    # ROBOTSOCKET
    # ========================================================

    def extract_robot_messages(buffer):
        """
        Udtrækker TCPP-pakker og DONE fra byte-bufferen.

        TCPP-pakke:

            4 bytes markør
            4 bytes X
            4 bytes Y
            4 bytes Z
            4 bytes RX
            4 bytes RY
            4 bytes RZ

        Samlet størrelse:
            28 bytes

        Position modtages som µm.
        Rotation modtages som µrad.
        """
        tcp_poses = []
        done_received = False

        TCP_MARKER = b"TCPP"
        DONE_MARKER = b"DONE"

        TCP_PACKET_SIZE = 28

        while buffer:
            tcp_index = buffer.find(TCP_MARKER)
            done_index = buffer.find(DONE_MARKER)

            marker_indices = [
                index
                for index in (tcp_index, done_index)
                if index != -1
            ]

            if not marker_indices:
                # Markørerne er fire bytes. Gem derfor de
                # sidste tre bytes til næste recv().
                buffer = buffer[-3:]
                break

            first_index = min(marker_indices)

            if first_index > 0:
                buffer = buffer[first_index:]
                continue

            if buffer.startswith(DONE_MARKER):
                buffer = buffer[len(DONE_MARKER):]
                done_received = True
                continue

            if buffer.startswith(TCP_MARKER):
                if len(buffer) < TCP_PACKET_SIZE:
                    break

                value_bytes = buffer[4:28]

                (
                    bx_um,
                    by_um,
                    bz_um,
                    rx_urad,
                    ry_urad,
                    rz_urad,
                ) = struct.unpack(
                    ">iiiiii",
                    value_bytes,
                )

                # Position:
                # µm -> mm
                bx_mm = bx_um / 1000.0
                by_mm = by_um / 1000.0
                bz_mm = bz_um / 1000.0

                # Rotation:
                # µrad -> rad
                rx = rx_urad / 1_000_000.0
                ry = ry_urad / 1_000_000.0
                rz = rz_urad / 1_000_000.0

                tcp_pose = np.array(
                    [
                        bx_mm,
                        by_mm,
                        bz_mm,
                        rx,
                        ry,
                        rz,
                    ],
                    dtype=float,
                )

                tcp_poses.append(tcp_pose)

                buffer = buffer[TCP_PACKET_SIZE:]
                continue

        return (
            tcp_poses,
            done_received,
            buffer,
        )

    def listen_to_robot():
        nonlocal latest_tcp_pose_base

        try:
            with socket.socket(
                socket.AF_INET,
                socket.SOCK_STREAM,
            ) as server:
                server.setsockopt(
                    socket.SOL_SOCKET,
                    socket.SO_REUSEADDR,
                    1,
                )

                server.bind(("", SOCKET_PORT))
                server.listen(1)
                server.settimeout(120.0)

                server_ready.set()

                print(
                    f"Venter på robotten på port "
                    f"{SOCKET_PORT}...",
                    flush=True,
                )

                connection, address = server.accept()

                with connection:
                    print(
                        f"Robotten forbandt fra: {address}",
                        flush=True,
                    )

                    connection.settimeout(30.0)

                    receive_buffer = b""

                    while not done_event.is_set():
                        chunk = connection.recv(4096)

                        if not chunk:
                            print(
                                "Robotten lukkede forbindelsen.",
                                flush=True,
                            )
                            break

                        receive_buffer += chunk

                        (
                            tcp_poses,
                            done_received,
                            receive_buffer,
                        ) = extract_robot_messages(
                            receive_buffer
                        )

                        for tcp_pose in tcp_poses:
                            with latest_tcp_lock:
                                latest_tcp_pose_base = (
                                    tcp_pose.copy()
                                )

                        if done_received:
                            print(
                                "\nDONE modtaget. "
                                "Robotbevægelsen er færdig.",
                                flush=True,
                            )
                            done_event.set()
                            break

                    if not done_event.is_set():
                        server_error.append(
                            RuntimeError(
                                "Robotforbindelsen blev lukket, "
                                "før DONE blev modtaget."
                            )
                        )
                        done_event.set()

        except Exception as error:
            server_error.append(error)
            done_event.set()
            server_ready.set()

    # ========================================================
    # START SOCKET-SERVER
    # ========================================================

    listener_thread = threading.Thread(
        target=listen_to_robot,
        daemon=True,
    )

    listener_thread.start()

    if not server_ready.wait(timeout=3.0):
        raise TimeoutError(
            "Socket-serveren nåede ikke at starte."
        )

    if server_error:
        raise server_error[0]

    # ========================================================
    # INITIALISÉR LiDAR
    # ========================================================

    sensor = DFRobot_64x8DTOF(
        port="/dev/ttyUSB0",
        baudrate=921600,
    )

    frames = []
    frame_counter = 0

    try:
        sensor.begin()

        sensor.config_frame_mode(
            sensor.FRAME_MODE_SINGLE
        )

        if hasattr(
            sensor,
            "_config_single_line_mode",
        ):
            sensor._config_single_line_mode(
                target_line,
                start_idx,
                end_idx,
            )

        print("LiDAR er klar.")

        confirmation = input(
            "Type START to initiate robot movement: "
        )

        if confirmation != "START":
            raise RuntimeError("Robot movement cancelled.")

        # Robotten startes først, når server og LiDAR er klar
        start_robot_movement(
            pc_ip=PC_IP,
            done_port=SOCKET_PORT,
        )

        print("Robotbevægelsen er startet.")

        # ====================================================
        # VENT PÅ FØRSTE TCP-POSE
        # ====================================================

        tcp_wait_start = time.monotonic()

        while True:
            with latest_tcp_lock:
                tcp_available = (
                    latest_tcp_pose_base is not None
                )

                if tcp_available:
                    first_tcp_pose = (
                        latest_tcp_pose_base.copy()
                    )

            if tcp_available:
                tcp_user_mm = from_base(
                    first_tcp_pose[0],
                    first_tcp_pose[1],
                    first_tcp_pose[2],
                )

                print(
                    "Første TCP-position i user-frame: "
                    f"[{tcp_user_mm[0]:.1f}, "
                    f"{tcp_user_mm[1]:.1f}, "
                    f"{tcp_user_mm[2]:.1f}] mm"
                )

                break

            if done_event.is_set():
                if server_error:
                    raise RuntimeError(
                        f"Robot socket error: {server_error[0]}"
                    ) from server_error[0]

                raise RuntimeError(
                    "Robotten sendte DONE før en gyldig "
                    "TCP-pose blev modtaget."
                )

            if (time.monotonic() - tcp_wait_start > 15.0):
                raise TimeoutError(
                    "Ingen TCP-pose modtaget inden for "
                    "15 sekunder."
                )

            time.sleep(0.005)

        # ====================================================
        # SCAN INDTIL DONE
        # ====================================================

        while not done_event.is_set():
            # Reading data
            list_x, list_y, list_z, list_i = sensor.get_data(timeout_ms=50)

            # Added to flip data 180deg around Z (x,y *-1)
            x = -np.asarray(list_x, dtype=float)
            y = -np.asarray(list_y, dtype=float)
            z_raw = np.asarray(list_z, dtype=float)
            intensity = np.asarray(list_i, dtype=float)

            radicand = z_raw**2 - x**2 - y**2
            z_cart = np.sqrt(np.maximum(0.0, radicand))

            """
            radicand = z_raw**2 - x**2 - y**2
            z_cart = np.sqrt(np.maximum(0.0, radicand))

            # ================================================
            # FILTRERING af NaN eller inf tal
            # ================================================

            valid = (
                np.isfinite(x)
                & np.isfinite(y)
                & np.isfinite(z_raw)
                & np.isfinite(z_cart)
                & np.isfinite(intensity)
            )

            x = x[valid]
            y = y[valid]
            z_cart = z_cart[valid]
            intensity = intensity[valid]

            if len(x) == 0:
                continue
            """

            # Punkter i sensor-frame, millimeter
            points_sensor_mm = np.column_stack(
                (
                    x,
                    y,
                    z_cart,
                )
            )

            # Kopiér den seneste komplette TCP-pose
            with latest_tcp_lock:
                if latest_tcp_pose_base is None:
                    continue

                tcp_pose_base = (
                    latest_tcp_pose_base.copy()
                )

            # Transformér punktmålingen til user-frame
            points_user_mm = (
                transform_sensor_points_to_user(
                    points_sensor_mm,
                    tcp_pose_base,
                )
            )

            # TCP-position i user-frame til debugging
            tcp_user_mm = np.asarray(
                from_base(
                    tcp_pose_base[0],
                    tcp_pose_base[1],
                    tcp_pose_base[2],
                ),
                dtype=float,
            )

            tcp_for_all_points = np.tile(
                tcp_user_mm,
                (len(points_user_mm), 1),
            )

            frame_ids = np.full(
                (len(points_user_mm), 1),
                frame_counter,
                dtype=float,
            )

            # Outputkolonner:
            #
            # 0: X_user [mm]
            # 1: Y_user [mm]
            # 2: Z_user [mm]
            # 3: intensity
            # 4: frame_id
            # 5: TCP_X_user [mm]
            # 6: TCP_Y_user [mm]
            # 7: TCP_Z_user [mm]
            frame = np.column_stack(
                (
                    points_user_mm,
                    intensity,
                    frame_ids,
                    tcp_for_all_points,
                )
            )

            frames.append(frame)
            frame_counter += 1

            print(
                f"\r\033[KFrames: {frame_counter}, "
                f"punkter: {len(points_user_mm)}, "
                f"TCP user: "
                f"[{tcp_user_mm[0]:.1f}, "
                f"{tcp_user_mm[1]:.1f}, "
                f"{tcp_user_mm[2]:.1f}] mm",
                end="",
                flush=True,
            )

    finally:
        if hasattr(sensor, "close"):
            sensor.close()
        elif hasattr(sensor, "stop"):
            sensor.stop()
        elif hasattr(sensor, "end"):
            sensor.end()

    listener_thread.join(timeout=2.0)

    print()

    if server_error:
        raise server_error[0]

    if not frames:
        raise RuntimeError(
            "Der blev ikke indsamlet gyldige frames."
        )

    # Brug concatenate, fordi valid-filteret kan give
    # forskelligt antal punkter i forskellige frames.
    scan_data = np.concatenate(
        frames,
        axis=0,
    )

    print("Scanning færdig.")
    print("Point cloud shape:", scan_data.shape)

    return scan_data
