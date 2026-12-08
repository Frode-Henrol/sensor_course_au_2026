import socket
import numpy as np
from scipy.spatial.transform import Rotation


# ============================================================
# USER-FRAME
# Angives i robot-base-frame og i millimeter
# ============================================================

ORIGO = np.array(
    [-660.0, 20.0, -165.0],
    dtype=float,
)

DIR = np.array(
    [-400.0, 285.0, -165.0],
    dtype=float,
)


def get_user_frame_rotation():
    """
    Returnerer rotationsmatricen R_user_base.

    Matricen konverterer en vektor fra robot-base-frame
    til det roterede user-frame:

        v_user = R_user_base @ v_base

    User-framet roteres 180 grader omkring sin oprindelige
    lokale Y-akse. Det giver:

        X_new = -X_old
        Y_new =  Y_old
        Z_new = -Z_old
    """
    direction_xy = ORIGO[:2] - DIR[:2]
    direction_length = np.linalg.norm(direction_xy)

    if direction_length == 0:
        raise ValueError(
            "ORIGO og DIR må ikke have samme X- og Y-position."
        )

    # Oprindelig user Y-akse udtrykt i robot-base-frame
    uy_base_old = np.array(
        [
            direction_xy[0] / direction_length,
            direction_xy[1] / direction_length,
            0.0,
        ],
        dtype=float,
    )

    # Oprindelig user X-akse udtrykt i robot-base-frame
    ux_base_old = np.array(
        [
            -uy_base_old[1],
            uy_base_old[0],
            0.0,
        ],
        dtype=float,
    )

    # Oprindelig user Z følger robot-base-frame Z
    uz_base_old = np.array(
        [0.0, 0.0, 1.0],
        dtype=float,
    )

    # Rotation 180 grader omkring den oprindelige lokale Y-akse:
    #
    # X_new = -X_old
    # Y_new =  Y_old
    # Z_new = -Z_old
    ux_base_new = -ux_base_old
    uy_base_new = uy_base_old
    uz_base_new = -uz_base_old

    # Rækkerne er de nye user-akser udtrykt i base-frame
    R_user_base = np.vstack(
        (
            ux_base_new,
            uy_base_new,
            uz_base_new,
        )
    )

    return R_user_base


R_USER_BASE = get_user_frame_rotation()


def to_base(x_u_mm, y_u_mm, z_u_mm):
    """
    Konverterer en position fra user-frame til robot-base-frame.

    Input:
        millimeter i user-frame.

    Output:
        meter i robot-base-frame, som URScript forventer.
    """
    point_user_mm = np.array(
        [x_u_mm, y_u_mm, z_u_mm],
        dtype=float,
    )

    # Invers rotation:
    # R_base_user = R_user_base.T
    point_base_mm = (
        ORIGO
        + R_USER_BASE.T @ point_user_mm
    )

    return tuple(point_base_mm / 1000.0)


def from_base(bx_mm, by_mm, bz_mm):
    """
    Konverterer en position fra robot-base-frame til user-frame.

    Input:
        millimeter i robot-base-frame.

    Output:
        millimeter i user-frame.
    """
    point_base_mm = np.array(
        [bx_mm, by_mm, bz_mm],
        dtype=float,
    )

    point_relative_base_mm = point_base_mm - ORIGO

    point_user_mm = (
        R_USER_BASE @ point_relative_base_mm
    )

    return tuple(point_user_mm)


def rotation_base_tcp_to_user(rx, ry, rz):
    """
    Konverterer TCP-orienteringen fra robot-base-frame til
    user-frame.

    Universal Robots bruger en rotation vector [rx, ry, rz],
    ikke XYZ Euler-vinkler.

    Returnerer:
        R_user_tcp, shape (3, 3)
    """
    R_base_tcp = Rotation.from_rotvec(
        [rx, ry, rz]
    ).as_matrix()

    return R_USER_BASE @ R_base_tcp


def move_rectangle(pc_ip, done_port=50001):
    # ========================================================
    # ROBOTFORBINDELSE
    # ========================================================

    ROBOT_IP = "192.168.1.254"
    ROBOT_PORT = 30002

    # ========================================================
    # BEVÆGELSESPARAMETRE
    # ========================================================

    VELOCITY = 0.1
    ACCELERATION = 0.1

    RX = 1.60437818
    RY = 0.18939288
    RZ = 1.01184446
    
    def make_pose(x_u_mm, y_u_mm, z_u_mm):
        bx_m, by_m, bz_m = to_base(
            x_u_mm,
            y_u_mm,
            z_u_mm,
        )

        return (
            bx_m,
            by_m,
            bz_m,
            RX,
            RY,
            RZ,
        )

    def pose_to_urscript(pose):
        return (
            f"p[{pose[0]:.9f}, "
            f"{pose[1]:.9f}, "
            f"{pose[2]:.9f}, "
            f"{pose[3]:.9f}, "
            f"{pose[4]:.9f}, "
            f"{pose[5]:.9f}]"
        )

    # Alle værdier er i millimeter i user-frame
    sweep_distance_mm = -250.0
    side_distance_mm = -50.0
  

    def build_rectangle_user_points(
        side_distance_mm,
        sweep_distance_mm,
        num_passes=1,
        z_mm=0.0,
        ):
        """
            Genererer scan-punkter i user-frame for et givet antal passes.

            Med num_passes=2 genskabes det oprindelige mønster:
            pass 0: x = 0 -> side_distance_mm -> 2*side_distance_mm
            pass 1: x = 2*side_distance_mm -> 3*side_distance_mm -> 4*side_distance_mm (eller retur til 0)
            """
        if num_passes < 1:
            raise ValueError("num_passes skal være mindst 1.")

        origin = (0.0, 0.0, float(z_mm))
        points = [origin, origin]

        for p in range(num_passes):
            x_start = (2 * p) * side_distance_mm
            x_mid = (2 * p + 1) * side_distance_mm
            x_next = (2 * (p + 1)) * side_distance_mm

            points.extend([
                (float(x_start), float(sweep_distance_mm), float(z_mm)),
                (float(x_mid), float(sweep_distance_mm), float(z_mm)),
                (float(x_mid), 0.0, float(z_mm)),
                (float(x_next), 0.0, float(z_mm)),
            ])

        points.extend([origin, origin])
        return points

    NUM_PASSES = 2

    rectangle_user_points = build_rectangle_user_points(
        side_distance_mm=side_distance_mm,
        sweep_distance_mm=sweep_distance_mm,
        num_passes=NUM_PASSES,
        z_mm=0.0,
    )

    rectangle_base_poses = [
        make_pose(x_u, y_u, z_u)
        for x_u, y_u, z_u in rectangle_user_points
    ]

    movement_commands = []

    blend_radius_m = abs(side_distance_mm / 1000 / 3)
    target_poses = rectangle_base_poses[1:]

    # Robotten forventes at stå ved første position inden start
    for i, pose in enumerate(target_poses):
        is_last = i == len(target_poses) - 1
        r_value = 0 if is_last else blend_radius_m

        movement_commands.append(
            "  movel("
            f"{pose_to_urscript(pose)}, "
            f"a={ACCELERATION}, "
            f"v={VELOCITY}, "
            f"r=0"
            ")\n"
        )

    # ========================================================
    # URSCRIPT
    #
    # Position sendes som:
    #     meter * 1.000.000
    #
    # Det modtagne heltal repræsenterer derfor mikrometer.
    #
    # Orientering sendes som:
    #     radian * 1.000.000
    # ========================================================

    robot_program = (
        "def move_rectangle():\n"
        f'  socket_open("{pc_ip}", {done_port}, "scan_socket")\n'

        "  thread send_tcp_poses():\n"
        "    while True:\n"
        "      tcp_pose = get_actual_tcp_pose()\n"

        '      socket_send_string("TCPP", "scan_socket")\n'

        # Position: m -> µm
        "      socket_send_int("
        "floor(tcp_pose[0] * 1000000), "
        '"scan_socket")\n'

        "      socket_send_int("
        "floor(tcp_pose[1] * 1000000), "
        '"scan_socket")\n'

        "      socket_send_int("
        "floor(tcp_pose[2] * 1000000), "
        '"scan_socket")\n'

        # Rotation vector: rad -> µrad
        "      socket_send_int("
        "floor(tcp_pose[3] * 1000000), "
        '"scan_socket")\n'

        "      socket_send_int("
        "floor(tcp_pose[4] * 1000000), "
        '"scan_socket")\n'

        "      socket_send_int("
        "floor(tcp_pose[5] * 1000000), "
        '"scan_socket")\n'

        # 50 TCP-poser pr. sekund
        "      sleep(0.02)\n"
        "    end\n"
        "  end\n"

        "  tcp_thread = run send_tcp_poses()\n"

        + "".join(movement_commands)

        + "  kill tcp_thread\n"

        # Send den afsluttende pose
        + "  final_pose = get_actual_tcp_pose()\n"
        + '  socket_send_string("TCPP", "scan_socket")\n'

        + "  socket_send_int("
        + "floor(final_pose[0] * 1000000), "
        + '"scan_socket")\n'

        + "  socket_send_int("
        + "floor(final_pose[1] * 1000000), "
        + '"scan_socket")\n'

        + "  socket_send_int("
        + "floor(final_pose[2] * 1000000), "
        + '"scan_socket")\n'

        + "  socket_send_int("
        + "floor(final_pose[3] * 1000000), "
        + '"scan_socket")\n'

        + "  socket_send_int("
        + "floor(final_pose[4] * 1000000), "
        + '"scan_socket")\n'

        + "  socket_send_int("
        + "floor(final_pose[5] * 1000000), "
        + '"scan_socket")\n'

        + '  socket_send_string("DONE", "scan_socket")\n'
        + '  socket_close("scan_socket")\n'
        + "end\n"
    )

    with socket.create_connection(
        (ROBOT_IP, ROBOT_PORT),
        timeout=3.0,
    ) as connection:
        connection.sendall(
            robot_program.encode("ascii")
        )

    print("URScript-programmet er sendt.")