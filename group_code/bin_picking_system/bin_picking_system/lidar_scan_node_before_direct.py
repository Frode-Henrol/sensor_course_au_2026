"""Scan and explicitly armed, multi-object ultrasonic approach for UR5 CB2.

Default: scan and preview only. --last-scan: supervised commissioning test.
This does not arm or modify the separate ur5_script_sender motion services.
The TCP polygon is not a collision model. Operator must verify full tool path.
"""
import sys
import socket
import time
import uuid
import csv
import json
import math
import os
import struct
from std_srvs.srv import Trigger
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
MIN_Z = -0.200
STOP_DISTANCE = 70.0
MAX_STEP_MM = 20.0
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
    if abs(float(u['min_tcp_z_mm']) + 200) > 1e-6:
        raise RuntimeError('Minimum Z configuration changed')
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
    lift_rotate = start.copy()
    lift_rotate[2] = TRANSIT_Z
    lift_rotate[3:] = US_ROT
    for p in (lift_rotate, target):
        check_endpoint(p)
    # Linear TCP segments remain within the convex XY polygon.
    # This does NOT establish clearance for the robot links or sensor housing.
    return [lift_rotate, target]


def move_step(cfg, expected, target, label, vertical=False):
    r = cfg['robot']
    current = get_pose(cfg)
    verify_pose(current, expected, cfg)
    target = check_endpoint(target)
    velocity = r['velocity_m_s']
    if vertical:
        if (not MIN_Z <= target[2] <= TRANSIT_Z
                or not MIN_Z-0.0001 <= current[2] <= TRANSIT_Z+0.001
                or np.linalg.norm(target[:2]-current[:2]) > 0.0001
                or orientation_error(target[3:], US_ROT) > 0.01
                or orientation_error(current[3:], US_ROT) > 1):
            raise RuntimeError('Invalid vertical ultrasonic movement')
        velocity = min(velocity, 0.010)
    # Use short independent integer comparisons, avoiding the long CB2
    # boolean expression. The scan already uses floor and socket_send_int.
    # Host validates both endpoints; the XY polygon is convex.
    # Bound actual start to within 0.1 mm per axis of host sample and
    # require extra polygon clearance for that uncertainty.
    if polygon_clearance_mm(current[:2]*1000) < 1.2:
        raise RuntimeError('Insufficient start clearance for pose guard')
    nonce = uuid.uuid4().hex
    lines = [
        'def object_move():',
        f'  if socket_open("{r["callback_ip"]}", {CALLBACK_PORT}, "scan_socket"):',
        '    q = get_actual_tcp_pose()',
        '    valid = 1',
    ]
    for i, v in enumerate(current):
        n = math.floor(v*1000000)
        tol = 100 if i < 3 else 5000
        lines += [f'    qval = floor(q[{i}]*1000000)',
                  f'    if qval < {n-tol}:', '      valid = 0', '    end',
                  f'    if qval > {n+tol}:', '      valid = 0', '    end']
    lines += ['    if valid == 1:',
              f'      socket_send_string("GO!!:{nonce}", "scan_socket")',
              f'      movel({format_pose(target)}, a={r["acceleration_m_s2"]:.6f}, v={velocity:.6f}, r=0)',
              '      final_pose = get_actual_tcp_pose()',
              '      socket_send_string("TCPP", "scan_socket")']
    for i in range(6):
        lines.append(f'      socket_send_int(floor(final_pose[{i}]*1000000), "scan_socket")')
    lines += [f'      socket_send_string("DONE:{nonce}", "scan_socket")',
              '    else:', f'      socket_send_string("FAIL:{nonce}", "scan_socket")',
              '    end', '    socket_close("scan_socket")', '  end', 'end']
    script = '\n'.join(lines)+'\n'
    print(f'{label}: target {target.tolist()}', flush=True)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(('', CALLBACK_PORT)); server.listen(1)
        server.settimeout(10)
        with socket.create_connection((r['ip'], r['script_port']), timeout=3) as sock:
            sock.sendall(script.encode('ascii'))
        conn, _ = server.accept()
        with conn:
            reply = receive_exact(conn, 37, time.monotonic()+10).decode('ascii')
            if reply != 'GO!!:'+nonce:
                raise RuntimeError(f'Robot start rejected: {reply!r}')
            print(f'{label}: robot accepted move', flush=True)
            deadline = time.monotonic()+120
            data = receive_exact(conn, 28, deadline)
            if data[:4] != b'TCPP':
                raise RuntimeError('Invalid final pose message')
            actual = np.array(struct.unpack('>iiiiii', data[4:]))/1000000
            reply = receive_exact(conn, 37, deadline).decode('ascii')
            if reply != 'DONE:'+nonce:
                raise RuntimeError(f'Invalid completion: {reply!r}')
    verify_pose(actual, target, cfg)
    time.sleep(0.25)
    actual = get_pose(cfg)
    verify_pose(actual, target, cfg)
    print(f'{label}: confirmed {actual.tolist()}', flush=True)
    return actual


def operator_confirm():
    print('\nUltrasonic transfer and stepped descent to at most Z=-200 mm; no gripper motion.')
    print('Confirm active TCP is zero-offset flange, no other motion program is running,')
    print('and the entire simultaneous lift/rotation, transit and vertical descent paths are clear for tool and robot.')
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
    for p, label in zip(path, ('LIFT_ROTATE', 'APPROACH')):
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


def save_database(rows, path):
    fields = ['object_id','center_x_mm','center_y_mm','top_z_mm',
              'grip_angle_deg','ultrasonic_mm','ultrasonic_initial_distance_mm',
              'ultrasonic_final_distance_mm','ultrasonic_final_tcp_z_mm',
              'ultrasonic_descent_mm','ultrasonic_stop_reason','nir','inductive','status']
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        writer.writeheader(); writer.writerows(rows)
        f.flush(); os.fsync(f.fileno())
    tmp.replace(path)


class LidarScanNode(Node):
    def __init__(self):
        super().__init__('lidar_scan_node')
        self.declare_parameter('auto_ultrasonic', False)
        self.client = self.create_client(Trigger, '/read_ultrasonic')

    def read_ultrasonic(self, cfg):
        future = self.client.call_async(Trigger.Request())
        rclpy.spin_until_future_complete(self, future, timeout_sec=15)
        if not future.done() or future.result() is None:
            raise RuntimeError('Ultrasonic service timeout')
        result = future.result()
        if not result.success:
            raise RuntimeError(result.message)
        distance = float(json.loads(result.message)['distance_mm'])
        lo, hi = cfg['sensors']['ultrasonic']['valid_distance_mm']
        if not math.isfinite(distance) or not lo <= distance <= hi:
            raise RuntimeError(f'Invalid ultrasonic measurement: {distance}')
        return distance

    def stable_distance(self, cfg):
        values = []
        for i in range(5):
            values.append(self.read_ultrasonic(cfg))
            time.sleep(0.1)
        if max(values)-min(values) > 12.0:
            raise RuntimeError(f'Unstable ultrasonic readings: {values}')
        return float(np.median(values))

    def descend(self, cfg, expected, row, rows, path):
        previous = None
        previous_z = None
        initial_z = float(expected[2])
        # Hold the measured XY and the verified ultrasonic orientation.
        for iteration in range(12):
            verify_pose(get_pose(cfg), expected, cfg)
            distance = self.stable_distance(cfg)
            actual = get_pose(cfg)
            verify_pose(actual, expected, cfg)
            z = float(actual[2])
            if z < MIN_Z-0.0001:
                raise RuntimeError('Actual TCP below minimum Z tolerance')
            if previous is not None:
                drop = (previous_z-z)*1000
                if abs((previous-distance)-drop) > max(8.0, 0.5*drop):
                    raise RuntimeError('Distance change inconsistent with vertical motion')
            if iteration == 0:
                row['ultrasonic_initial_distance_mm'] = distance
            row.update(ultrasonic_mm=distance,
                       ultrasonic_final_distance_mm=distance,
                       ultrasonic_final_tcp_z_mm=z*1000,
                       ultrasonic_descent_mm=max(0.0, (initial_z-z)*1000))
            save_database(rows, path)
            print(f'Ultrasonic: {distance:.2f} mm at TCP Z={z*1000:.2f} mm', flush=True)
            if distance <= STOP_DISTANCE:
                row['ultrasonic_stop_reason'] = 'DISTANCE_REACHED'
                break
            if z <= MIN_Z+0.0005:
                row['ultrasonic_stop_reason'] = 'Z_LIMIT'
                break
            # Aim slightly inside the 70 mm threshold, without a large final step.
            step = min(MAX_STEP_MM, max(3.0, distance-67.0))
            target = actual.copy()
            target[2] = max(MIN_Z, z-step/1000)
            target[3:] = US_ROT
            previous, previous_z = distance, z
            expected = move_step(cfg, actual, target, 'DESCEND', vertical=True)
        else:
            raise RuntimeError('Descent iteration limit reached')
        save_database(rows, path)
        # Return vertically before any horizontal movement.
        target = actual.copy()
        target[2] = TRANSIT_Z
        target[3:] = US_ROT
        return move_step(cfg, actual, target, 'RETRACT', vertical=True)

    def sequence(self, rows, cfg):
        verify_config(cfg)
        start = get_pose(cfg)
        verify_pose(start, HOME, cfg)
        targets = [target_from_center(o['center_x_mm'], o['center_y_mm']) for o in rows]
        if not targets:
            raise RuntimeError('No detected objects')
        for o, target in zip(rows, targets):
            print('Object', o['object_id']); print_target(target)
        first = build_path(start, targets[0], cfg)
        print('Combined lift and rotation:', first[0].tolist())
        print('Object transfers are horizontal at Z=-50 mm; descent stops at 70 mm or Z=-200 mm.')
        print('NIR and inductive are disabled pending physical verification.')
        if not self.client.wait_for_service(timeout_sec=5):
            raise RuntimeError('Start sensor_serial_node before running sequence')
        if not operator_confirm():
            return
        path = OUTPUT / ('object_database_' + time.strftime('%Y%m%d_%H%M%S') + '_' + uuid.uuid4().hex[:8] + '.csv')
        for o in rows:
            o.update(ultrasonic_mm='', nir='', inductive='', status='PENDING')
        save_database(rows, path)
        expected = start
        for i, (o, target) in enumerate(zip(rows, targets)):
            try:
                o['status'] = 'MOVING'; save_database(rows, path)
                steps = list(zip(first, ('LIFT_ROTATE','APPROACH'))) if i == 0 else [(target,'APPROACH')]
                for pose, label in steps:
                    expected = move_step(cfg, expected, pose, label)
                o['status'] = 'MEASURING'; save_database(rows, path)
                expected = self.descend(cfg, expected, o, rows, path)
                o['status'] = 'ULTRASONIC_DONE'
                save_database(rows, path)
                print(f"Object {o['object_id']}: ultrasonic {o['ultrasonic_mm']} mm", flush=True)
            except BaseException:
                o['status'] = 'FAILED_STOPPED'
                if not o.get('ultrasonic_stop_reason'):
                    o['ultrasonic_stop_reason'] = 'ERROR'
                save_database(rows, path)
                print('Sequence stopped. Inspect robot; no automatic retry.', flush=True)
                raise
        print('All ultrasonic measurements saved:', path, flush=True)

    def run_scan(self):
        auto = bool(self.get_parameter('auto_ultrasonic').value)
        cfg = load_config() if auto else None
        if auto:
            verify_config(cfg); verify_pose(get_pose(cfg), HOME, cfg)
        OUTPUT.mkdir(parents=True, exist_ok=True)
        scan_data = SCANNING(start_robot_movement=move_rectangle)
        save_scan_data(scan_data, OUTPUT / 'lidar_user_frame.csv')
        boxes = plot_pointcloud(scan_data, OUTPUT / 'lidar_user_frame.png', show_tcp=True)
        save_boxes_to_csv(boxes, OUTPUT / 'bounding_boxes.csv')
        if not boxes:
            print('No objects detected'); return
        if auto:
            self.sequence(read_objects(OUTPUT / 'bounding_boxes.csv'), cfg)
        else:
            for box in boxes:
                print_target(target_from_center(*box['center_xy_mm']))


def main(args=None):
    last = args is None and sys.argv[1:] == ['--last-scan']
    rclpy.init(args=[] if last else args)
    node = None
    try:
        node = LidarScanNode()
        if last:
            print('Previous CSV: confirm objects have not moved since scan.')
            node.sequence(read_objects(OUTPUT / 'bounding_boxes.csv'), load_config())
        else:
            node.run_scan()
    finally:
        if node is not None: node.destroy_node()
        if rclpy.ok(): rclpy.shutdown()


if __name__ == '__main__':
    main()
