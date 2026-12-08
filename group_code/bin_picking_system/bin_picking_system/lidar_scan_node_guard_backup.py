"""Scan and explicitly armed, single-object ultrasonic approach for UR5 CB2.

Default: scan and preview only. --last-scan: supervised commissioning test.
This does not arm or modify the separate ur5_script_sender motion services.
The TCP polygon is not a collision model. Operator must verify full tool path.
"""
import sys
import socket
import time
import uuid
from pathlib import Path

import numpy as np
import rclpy
from rclpy.node import Node

from .move_robot import move_rectangle
from .Main import save_scan_data, plot_pointcloud
from .scanning import SCANNING
from .bounding_boxes import save_boxes_to_csv
from .ur5_script_sender import (
    calculate_ultrasonic_pose, inside_tcp_polygon, polygon_clearance_mm,
    polygon_config_valid, polygon_urscript_guard, format_pose,
    load_config, robot_state, orientation_error, receive_exact, read_objects,
)

HOME = np.array([-0.660, 0.020, -0.165, 1.60437818, 0.18939288, 1.01184446])
US_ROT = np.array([0.6508, 1.4616, -0.5734])
TRANSIT_Z = -0.050
CALLBACK_PORT = 50001  # known working scan callback; scan must have finished
OUTPUT = Path.home() / 'ros2_ws' / 'output'


def verify_config(cfg):
    r = cfg['robot']
    u = cfg['sensors']['ultrasonic']
    if not polygon_config_valid(r):
        raise RuntimeError('Unexpected TCP polygon')
    if r['ip'] != '192.168.1.254' or r['script_port'] != 30002 or r['state_port'] != 30002:
        raise RuntimeError('Unexpected robot address/port')
    if r['callback_ip'] != '192.168.1.10':
        raise RuntimeError('Unexpected callback address')
    if not np.allclose(r['expected_tcp_offset_m_rad'], np.zeros(6), atol=1e-9, rtol=0):
        raise RuntimeError('Expected TCP must be the verified zero-offset flange')
    if orientation_error(u['measurement_rotation_rad'], US_ROT) > 0.1:
        raise RuntimeError('Ultrasonic rotation changed')
    if abs(float(u['start_tcp_z_mm']) + 50) > 1e-6:
        raise RuntimeError('Transit height changed')
    if not (0 < r['velocity_m_s'] <= 0.015 and 0 < r['acceleration_m_s2'] <= 0.05):
        raise RuntimeError('Velocity/acceleration exceed commissioning limits')
    if not (0 < r['position_tolerance_mm'] <= 1 and 0 < r['orientation_tolerance_deg'] <= 1):
        raise RuntimeError('Invalid pose tolerances')
    if not (0 < r['feedback_timeout_s'] <= 120):
        raise RuntimeError('Invalid timeout')


def check_endpoint(p):
    p = np.asarray(p, dtype=float)
    if p.shape != (6,) or not np.isfinite(p).all():
        raise RuntimeError('Invalid TCP pose')
    if not inside_tcp_polygon(p[:2] * 1000):
        raise RuntimeError('TCP outside fixed polygon or 1 mm margin')
    return p


def check_target(p):
    p = check_endpoint(p)
    if abs(p[2] - TRANSIT_Z) > 1e-9 or orientation_error(p[3:], US_ROT) > 0.01:
        raise RuntimeError('Unexpected ultrasonic target height/orientation')
    return p


def get_pose(cfg):
    state = robot_state(cfg)
    off = state['tcp_offset_m_rad']
    if off is not None:
        if np.linalg.norm(np.asarray(off[:3])) > 0.0005 or orientation_error(off[3:], [0., 0., 0.]) > 0.2:
            raise RuntimeError('Active TCP offset is not zero')
    # CB2 53-byte packet cannot provide live offset: explicit operator check
    # is mandatory before enabling this narrow transition.
    return check_endpoint(state['pose_m_rad'])


def verify_pose(actual, expected, cfg):
    r = cfg['robot']
    if (np.linalg.norm(actual[:3] - expected[:3])*1000 > r['position_tolerance_mm']
            or orientation_error(actual[3:], expected[3:]) > r['orientation_tolerance_deg']):
        raise RuntimeError(f'Unexpected actual pose: {actual.tolist()}, expected {expected.tolist()}')


def build_path(start, target, cfg):
    start = check_endpoint(start)
    target = check_target(target)
    verify_pose(start, HOME, cfg)
    lift = start.copy(); lift[2] = TRANSIT_Z
    rotate = lift.copy(); rotate[3:] = US_ROT
    for p in (lift, rotate, target):
        check_endpoint(p)
    # Linear TCP segments remain within the convex XY polygon.
    # This does NOT establish clearance for the robot links or sensor housing.
    return [lift, rotate, target]


def pose_guard(expected):
    # Use only elementary comparisons, avoiding newer URScript functions.
    tolerances = [0.0005]*3 + [0.005]*3
    clauses = []
    for i, (v, tol) in enumerate(zip(expected, tolerances)):
        clauses.append(f'(q[{i}] >= {v-tol:.9f} and q[{i}] <= {v+tol:.9f})')
    return ' and '.join(clauses)


def move_step(cfg, expected, target, label):
    r = cfg['robot']
    current = get_pose(cfg)
    verify_pose(current, expected, cfg)
    target = check_endpoint(target)
    # Host check before every command. Guard against unexpected pose changes
    # between host read and robot execution. No motion if callback cannot open.
    nonce = uuid.uuid4().hex
    guard = ' and '.join((pose_guard(current), polygon_urscript_guard('q'), polygon_urscript_guard('target')))
    script = f'''def scan_ultrasonic_step():
  if socket_open("{r['callback_ip']}", {CALLBACK_PORT}, "sync"):
    q = get_actual_tcp_pose()
    target = {format_pose(target)}
    if not ({pose_guard(current)}):
      socket_send_string("POS1:{nonce}", "sync")
    elif not ({polygon_urscript_guard('q')}):
      socket_send_string("POL1:{nonce}", "sync")
    elif not ({polygon_urscript_guard('target')}):
      socket_send_string("POL2:{nonce}", "sync")
    elif {guard}:
      movel(target, a={r['acceleration_m_s2']:.6f}, v={r['velocity_m_s']:.6f}, r=0)
      socket_send_string("DONE:{nonce}", "sync")
    else:
      socket_send_string("FAIL:{nonce}", "sync")
    end
    socket_close("sync")
  end
end
'''
    print(f'{label}: target {target.tolist()}', flush=True)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(('', CALLBACK_PORT))
        server.listen(1)
        deadline = time.monotonic() + float(r['feedback_timeout_s'])
        server.settimeout(float(r['feedback_timeout_s']))
        with socket.create_connection((r['ip'], r['script_port']), timeout=3) as sock:
            sock.sendall(script.encode('ascii'))
        conn, _ = server.accept()
        with conn:
            reply = receive_exact(conn, len('DONE:') + len(nonce), deadline).decode('ascii')
        if reply != 'DONE:' + nonce:
            raise RuntimeError(f'Robot callback: {repr(reply)}; expected DONE:{nonce}')
    # The acknowledged unblended move is complete; allow script to finish.
    time.sleep(0.25)
    actual = get_pose(cfg)
    verify_pose(actual, target, cfg)
    print(f'{label}: confirmed {actual.tolist()}', flush=True)
    return actual


def operator_confirm():
    print('\nUltrasonic transfer only: no automatic descent or gripper motion.')
    print('Confirm active TCP is zero-offset flange, no other motion program is running,')
    print('and the entire lift, rotation and transit path is clear for tool and robot.')
    print('For CB2, active TCP offset cannot be read in the available state packet.')
    print('Use reduced speed on teach pendant; remain at the robot with stop available.')
    return input('Type ARM_TRANSFER to authorize this cycle: ').strip() == 'ARM_TRANSFER'


def transfer_to_ultrasonic(target, cfg, authorized=False):
    if not authorized:
        raise RuntimeError('Transfer not authorized')
    verify_config(cfg)
    start = get_pose(cfg)
    path = build_path(start, target, cfg)
    for p in path:
        print('Planned pose:', p.tolist(), flush=True)
    expected = start
    for p, label in zip(path, ('LIFT', 'ROTATE', 'APPROACH')):
        try:
            move_step(cfg, expected, p, label)
        except Exception as exc:
            raise RuntimeError(f'{label} failed; motion state may be unknown. Inspect robot; do not retry automatically.') from exc
        expected = p
    print('Ultrasonic positioned above object at Z=-50 mm.', flush=True)


def target_from_center(cx, cy):
    p = calculate_ultrasonic_pose(float(cx), float(cy))
    return check_target(p)


def print_target(p):
    print('Ultrasonic TCP mm:', [round(v*1000, 3) for v in p[:3]], flush=True)
    print('Rotation rad:', p[3:].tolist(), flush=True)
    print(f'XY clearance: {polygon_clearance_mm(p[:2]*1000):.2f} mm', flush=True)


class LidarScanNode(Node):
    def __init__(self):
        super().__init__('lidar_scan_node')
        self.declare_parameter('auto_ultrasonic', False)

    def run_scan(self):
        auto = bool(self.get_parameter('auto_ultrasonic').value)
        cfg = None
        authorized = False
        if auto:
            cfg = load_config()
            verify_config(cfg)
            # This also confirms the entire scan-to-transfer path is clear.
            authorized = operator_confirm()
            if not authorized:
                self.get_logger().warning('Cycle cancelled before scan')
                return
        self.get_logger().info('Starting LIDAR scan...')
        OUTPUT.mkdir(parents=True, exist_ok=True)
        scan_data = SCANNING(start_robot_movement=move_rectangle)
        self.get_logger().info(f'Raw scan shape: {scan_data.shape}')
        save_scan_data(scan_data, OUTPUT / 'lidar_user_frame.csv')
        boxes = plot_pointcloud(scan_data, OUTPUT / 'lidar_user_frame.png', show_tcp=True)
        save_boxes_to_csv(boxes, OUTPUT / 'bounding_boxes.csv')
        self.get_logger().info('Scan completed')
        if not boxes:
            self.get_logger().warning('No objects detected; no transfer')
            return
        targets = []
        for idx, box in enumerate(boxes):
            try:
                p = target_from_center(*box['center_xy_mm'])
            except (ValueError, RuntimeError) as exc:
                self.get_logger().error(f'Object {idx}: {exc}')
                continue
            targets.append(p)
            print_target(p)
        if not auto:
            self.get_logger().info('Preview only; auto_ultrasonic=false')
            return
        if len(boxes) != 1 or len(targets) != 1:
            self.get_logger().error('Transfer requires exactly one detected and valid object')
            return
        transfer_to_ultrasonic(targets[0], cfg, authorized=authorized)


def run_last_scan():
    cfg = load_config()
    verify_config(cfg)
    rows = read_objects(OUTPUT / 'bounding_boxes.csv')
    if len(rows) != 1:
        raise RuntimeError('Saved scan must contain exactly one object')
    target = target_from_center(rows[0]['center_x_mm'], rows[0]['center_y_mm'])
    print_target(target)
    start = get_pose(cfg)
    for p in build_path(start, target, cfg):
        print('Planned pose:', p.tolist())
    print('Using previous CSV: verify object has not moved since that scan.')
    if operator_confirm():
        transfer_to_ultrasonic(target, cfg, authorized=True)
    else:
        print('Cancelled; no movement sent.')


def main(args=None):
    if args is None and sys.argv[1:] == ['--last-scan']:
        run_last_scan()
        return
    rclpy.init(args=args)
    node = None
    try:
        node = LidarScanNode()
        node.run_scan()
    except KeyboardInterrupt:
        pass
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
