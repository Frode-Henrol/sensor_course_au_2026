"""ROS2 UR5 motion/preview node. Default locked; no automatic motion on startup."""
import csv
import json
import math
from pathlib import Path
import socket
import struct
import time
import uuid
import numpy as np
import yaml
from scipy.spatial.transform import Rotation
from .move_robot import to_base
from .table_calibration import CALIBRATION_ROTATION, inside_calibration_area

DEFAULT_CONFIG = str(Path.home() / 'ros2_ws/src/bin_picking_system/bin_picking_system/sensor_geometry.yaml')


def load_config(path=DEFAULT_CONFIG):
    with Path(path).expanduser().open(encoding='utf-8') as f:
        return yaml.safe_load(f)


def read_objects(path):
    with Path(path).expanduser().open(newline='', encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError('No objects in bounding_boxes.csv')
    seen = set()
    for row in rows:
        if not row['object_id'] or row['object_id'] in seen:
            raise ValueError('Missing or duplicate object ID')
        seen.add(row['object_id'])
        for k in ('center_x_mm', 'center_y_mm', 'top_z_mm', 'grip_angle_deg'):
            row[k] = float(row[k])
            if not math.isfinite(row[k]):
                raise ValueError('Non-finite bounding box value')
    return rows


def geometry(cfg):
    u = cfg['sensors']['ultrasonic']
    t = math.radians(u['theta_deg'] + cfg['housing'].get('cad_to_tcp_rotation_deg', 0.0))
    nominal_axis = np.array([math.cos(t), math.sin(t), 0.])
    nominal_origin = nominal_axis * u['radius_mm'] + [0., 0., u['z_mm']]
    axis = np.asarray(u['verified_beam_axis_tcp'] if u['verified_beam_axis_tcp'] is not None else nominal_axis, float)
    origin = np.asarray(u['verified_origin_tcp_mm'] if u['verified_origin_tcp_mm'] is not None else nominal_origin, float)
    if axis.shape != (3,) or origin.shape != (3,) or not np.isfinite(axis).all() or not np.isfinite(origin).all() or np.linalg.norm(axis) < 1e-9:
        raise ValueError('Invalid sensor geometry')
    rot = Rotation.from_rotvec(u['measurement_rotation_rad'])
    beam = rot.apply(axis / np.linalg.norm(axis))
    offset = rot.apply(origin)
    return rot, beam, offset


# Fixed user-specified limits in BASE mm; configuration cannot widen them.
TCP_POLYGON_MM = np.array([[-700., 20.], [-480., 400.], [-370., 350.], [-320., 215.], [-397., 70.], [-600., -80.]])
TCP_POLYGON_MARGIN_MM = 1.0


def polygon_clearance_mm(xy):
    """Signed minimum perpendicular distance to the six clockwise edges."""
    xy = np.asarray(xy, dtype=float)
    if xy.shape != (2,) or not np.isfinite(xy).all():
        return -math.inf
    edges = np.roll(TCP_POLYGON_MM, -1, axis=0) - TCP_POLYGON_MM
    d = xy - TCP_POLYGON_MM
    return float(np.min((edges[:, 1]*d[:, 0] - edges[:, 0]*d[:, 1]) / np.linalg.norm(edges, axis=1)))


def inside_tcp_polygon(xy):
    return polygon_clearance_mm(xy) >= TCP_POLYGON_MARGIN_MM


def polygon_config_valid(r):
    try:
        return np.array_equal(np.asarray(r['tcp_xy_polygon_mm'], float), TCP_POLYGON_MM)
    except (KeyError, TypeError, ValueError):
        return False


def motion_blockers(cfg):
    r, u = cfg['robot'], cfg['sensors']['ultrasonic']
    rot, beam, _ = geometry(cfg)
    reasons = []
    if not r['motion_enabled']: reasons.append('motion_enabled=false')
    if not r['geometry_verified']: reasons.append('geometry not physically verified')
    if not r['path_and_safety_verified']: reasons.append('workspace, tool envelope and safety not verified')
    if u['verified_beam_axis_tcp'] is None or u['verified_origin_tcp_mm'] is None:
        reasons.append('verified active-TCP beam axis and origin missing')
    if beam[2] > -math.cos(math.radians(1)):
        reasons.append('beam is not vertically downward (within 1 degree)')
    if (rot.inv() * Rotation.from_rotvec(CALIBRATION_ROTATION)).magnitude() > math.radians(0.1):
        reasons.append('rotation differs from table calibration')
    for k, n in [('expected_tcp_offset_m_rad', 6)]:
        v = r[k]
        if v is None or len(v) != n or not np.isfinite(v).all(): reasons.append(k + ' missing or invalid')
    if not polygon_config_valid(r): reasons.append('TCP polygon missing or differs from fixed limits')
    if not (-200 <= u['min_tcp_z_mm'] <= u['start_tcp_z_mm'] <= -50): reasons.append('Z limits outside reviewed range')
    if not (0 < r['velocity_m_s'] <= .02 and 0 < r['acceleration_m_s2'] <= .1): reasons.append('velocity or acceleration outside test range')
    return reasons

def calculate_ultrasonic_pose(center_x_mm, center_y_mm):

    reference_base = np.asarray(
        to_base(-183.9, 14.0, 0.0)
    ) * 1000.0

    object_base = np.asarray(
        to_base(center_x_mm, center_y_mm, 0.0)
    ) * 1000.0

    delta = object_base - reference_base

    lidar_x = -541.0 + delta[0]
    lidar_y = -38.0 + delta[1]

    ultrasonic_x = lidar_x - 7.5
    ultrasonic_y = lidar_y + 4.7

    return [
        ultrasonic_x / 1000.0,
        ultrasonic_y / 1000.0,
        -0.050,
        0.6508,
        1.4616,
        -0.5734
    ]

def preview_pose(row, cfg):
    u = cfg['sensors']['ultrasonic']
    rot, beam, offset = geometry(cfg)
    # Existing LiDAR CSV is user-frame; original to_base returns metres.
    # User Z is ignored: the original transform has no Z->XY coupling.
    base_xy = np.asarray(to_base(row['center_x_mm'], row['center_y_mm'], 0.))[:2] * 1000
    xy = base_xy - offset[:2]
    pose = [*(xy / 1000), u['start_tcp_z_mm'] / 1000, *rot.as_rotvec()]
    return {**row, 'object_base_xy_mm': base_xy.tolist(), 'sensor_offset_base_mm': offset.tolist(),
            'beam_base': beam.tolist(), 'tcp_beam_axis_if_vertical': rot.inv().apply([0.,0.,-1.]).tolist(), 'approach_pose_m_rad': list(map(float, pose)),
            'min_tcp_z_mm': u['min_tcp_z_mm'], 'inside_calibration_area': inside_calibration_area(*xy),
            'inside_tcp_polygon': inside_tcp_polygon(xy), 'tcp_polygon_clearance_mm': polygon_clearance_mm(xy),
            'tcp_polygon_margin_mm': TCP_POLYGON_MARGIN_MM}


def receive_exact(sock, n, deadline):
    out = bytearray()
    while len(out) < n:
        remaining = deadline - time.monotonic()
        if remaining <= 0: raise TimeoutError('Robot socket timeout')
        sock.settimeout(remaining)
        chunk = sock.recv(n - len(out))
        if not chunk: raise ConnectionError('Robot socket closed')
        out.extend(chunk)
    return bytes(out)


def parse_robot_state(body):
    """UR secondary ROBOT_STATE message, Cartesian subpackage type 4."""
    i = 0
    while i + 5 <= len(body):
        size, kind = struct.unpack_from('!IB', body, i)
        if size < 5 or i + size > len(body): raise ValueError('Malformed robot subpackage')
        if kind == 4 and size >= 53:
            # Older controllers send six doubles only; newer ones include the active TCP offset.
            vals = struct.unpack_from('!6d', body, i + 5)
            offset = struct.unpack_from('!6d', body, i + 53) if size >= 101 else None
            if not np.isfinite(vals).all() or (offset is not None and not np.isfinite(offset).all()):
                raise ValueError('Invalid robot pose or TCP offset')
            return {'pose_m_rad': list(vals),
                    'tcp_offset_m_rad': None if offset is None else list(offset),
                    'tcp_offset_available': offset is not None,
                    'cartesian_package_size': size}
        i += size
    return None


def robot_state(cfg):
    r = cfg['robot']; deadline = time.monotonic() + 4
    # Read only; sends no bytes on this socket.
    with socket.create_connection((r['ip'], r['state_port']), timeout=3) as sock:
        while time.monotonic() < deadline:
            size, kind = struct.unpack('!IB', receive_exact(sock, 5, deadline))
            if not 5 <= size <= 1000000: raise ValueError('Invalid robot packet length')
            body = receive_exact(sock, size - 5, deadline)
            if kind == 16:
                state = parse_robot_state(body)
                if state: return state
    raise TimeoutError('No Cartesian state')


def orientation_error(a, b):
    return math.degrees((Rotation.from_rotvec(a).inv() * Rotation.from_rotvec(b)).magnitude())


def check_pose(cfg, state, target):
    r, u = cfg['robot'], cfg['sensors']['ultrasonic']
    p = state['pose_m_rad']; off = state['tcp_offset_m_rad']; expected = r['expected_tcp_offset_m_rad']
    if off is None:
        raise RuntimeError('Live TCP offset unavailable on secondary interface; motion remains locked pending independent verification')
    if np.linalg.norm(np.asarray(off[:3]) - expected[:3]) > .0005 or orientation_error(off[3:], expected[3:]) > .2:
        raise RuntimeError('Active TCP offset differs from verified configuration')
    for q in (p, target):
        x,y,z = np.asarray(q[:3])*1000
        if not (inside_tcp_polygon([x,y]) and z >= u['min_tcp_z_mm']):
            raise RuntimeError('TCP outside verified workspace or Z limit')
        if orientation_error(q[3:], u['measurement_rotation_rad']) > r['orientation_tolerance_deg']:
            raise RuntimeError('Manually establish calibrated orientation first; no automatic rotation')
    horizontal = np.linalg.norm(np.asarray(p[:2])-target[:2])*1000 > .5
    if horizontal and (min(p[2], target[2])*1000 < u['start_tcp_z_mm']):
        raise RuntimeError('Horizontal movement below transit height')


def polygon_urscript_guard(name):
    clauses = []
    for a,b in zip(TCP_POLYGON_MM, np.roll(TCP_POLYGON_MM,-1,axis=0)):
        dx,dy = b-a
        norm = math.hypot(dx,dy)
        clauses.append(f'(({dy/norm:.12f})*({name}[0]-({a[0]/1000:.9f}))-({dx/norm:.12f})*({name}[1]-({a[1]/1000:.9f})) >= {TCP_POLYGON_MARGIN_MM/1000:.9f})')
    return ' and '.join(clauses)


def format_pose(p):
    return 'p[' + ','.join(f'{v:.9f}' for v in p) + ']'


def move_and_confirm(cfg, target):
    blockers = motion_blockers(cfg)
    if blockers: raise RuntimeError('; '.join(blockers))
    r = cfg['robot']; state = robot_state(cfg); check_pose(cfg, state, target)
    # Robot-side checks use current actual pose, then one unblended linear move.
    nonce = uuid.uuid4().hex
    expected = state['pose_m_rad']
    script = f'''def ultrasonic_step():
  if socket_open("{r['callback_ip']}", {r['callback_port']}, "sync"):
    q = get_actual_tcp_pose()
    target = {format_pose(target)}
    if pose_dist(q, {format_pose(expected)}) < 0.001 and is_steady() and is_within_safety_limits(target) and {polygon_urscript_guard("q")} and {polygon_urscript_guard("target")}:
      movel(target, a={r['acceleration_m_s2']}, v={r['velocity_m_s']}, r=0)
      socket_send_string("DONE:{nonce}", "sync")
    else:
      socket_send_string("REJECT:{nonce}", "sync")
    end
    socket_close("sync")
  end
end
'''
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(('0.0.0.0', r['callback_port'])); server.listen(1)
        deadline = time.monotonic() + r['feedback_timeout_s']
        server.settimeout(r['feedback_timeout_s'])
        with socket.create_connection((r['ip'], r['script_port']), timeout=3) as sock:
            sock.sendall(script.encode('ascii'))
        conn, _ = server.accept()
        with conn:
            reply = receive_exact(conn, len('DONE:') + len(nonce), deadline).decode('ascii')
        if reply != 'DONE:' + nonce: raise RuntimeError('Motion rejected or unknown; inspect robot before restart')
    actual = robot_state(cfg)
    check_pose(cfg, actual, actual['pose_m_rad'])
    p = actual['pose_m_rad']
    if np.linalg.norm(np.asarray(p[:3])-target[:3])*1000 > r['position_tolerance_mm'] or orientation_error(p[3:],target[3:]) > r['orientation_tolerance_deg']:
        raise RuntimeError('Actual pose differs from target')
    return actual


def main(args=None):
    import rclpy
    from rclpy.node import Node
    from std_srvs.srv import Trigger
    class Sender(Node):
        def __init__(self):
            super().__init__('ur5_script_sender')
            self.declare_parameter('config_path', DEFAULT_CONFIG)
            self.cfg = load_config(self.get_parameter('config_path').value)
            self.declare_parameter('csv_path', self.cfg['paths']['bounding_boxes_csv'])
            self.declare_parameter('object_id', '')
            self.declare_parameter('step_mm', 0.)
            self._active = None
            self._fault = False
            self._armed = False
            self._srv = []
            for name, func in [('preview_ultrasonic',self.preview),('robot_pose',lambda:robot_state(self.cfg)),('robot_status',self.status),('arm_ultrasonic',self.arm),('disarm_ultrasonic',self.disarm),('move_to_approach',self.approach),('step_down',self.down),('move_to_retract',self.retract)]:
                self._srv.append(self.create_service(Trigger,name,self.wrap(func)))
            self.get_logger().info('V3.4 ready; motion locked until configuration verified and explicitly armed.')
        def wrap(self, func):
            def cb(req, res):
                try:
                    res.message=json.dumps(func(),allow_nan=False); res.success=True
                except Exception as exc:
                    res.success=False; res.message=json.dumps({'error':str(exc)})
                    self.get_logger().error(str(exc))
                return res
            return cb
        def preview(self):
            return {'mode':'preview_only','blockers':motion_blockers(self.cfg),'objects':[preview_pose(row,self.cfg) for row in read_objects(self.get_parameter('csv_path').value)]}
        def status(self):
            return {'armed':self._armed,'fault':self._fault,'active_object':None if self._active is None else self._active['object_id'],'blockers':motion_blockers(self.cfg)}
        def arm(self):
            if self._fault: raise RuntimeError('Latched motion fault; inspect robot and restart node')
            reasons=motion_blockers(self.cfg)
            if reasons: raise RuntimeError('; '.join(reasons))
            state = robot_state(self.cfg)
            check_pose(self.cfg, state, state['pose_m_rad'])
            self._armed=True; return self.status()
        def disarm(self):
            self._armed=False; return self.status()
        def require(self):
            if self._fault or not self._armed: raise RuntimeError('Motion not armed or fault latched')
        def move(self,target):
            self.require()
            try: return move_and_confirm(self.cfg,target)
            except Exception:
                self._fault=True; self._armed=False; raise
        def approach(self):
            self.require()
            if self._active is not None: raise RuntimeError('Retract previous object first')
            obj=self.get_parameter('object_id').value
            matches=[p for p in self.preview()['objects'] if p['object_id']==obj]
            if len(matches)!=1: raise ValueError('Select valid object_id')
            p=matches[0]; target=p['approach_pose_m_rad'].copy()
            if not p['inside_tcp_polygon']: raise RuntimeError('Target outside fixed TCP polygon or margin')
            if not p['inside_calibration_area']: raise RuntimeError('Target outside table calibration area')
            state=robot_state(self.cfg); start=self.cfg['sensors']['ultrasonic']['start_tcp_z_mm']/1000
            # No automatic lift/rotation from unknown starting pose. Manually establish transit pose.
            if not start <= state['pose_m_rad'][2] <= start + .002: raise RuntimeError('Manually position at verified transit Z (0 to 2 mm above) before approach')
            # Keep horizontal travel at current height, then descend vertically to transit Z.
            target[2]=state['pose_m_rad'][2]
            self.move(target)
            result=self.move(p['approach_pose_m_rad'])
            self._active=p; return result
        def down(self):
            self.require()
            if self._active is None: raise RuntimeError('No active object')
            step=float(self.get_parameter('step_mm').value)
            if not 0 < step <= 20: raise ValueError('step_mm must be in (0,20]')
            p=robot_state(self.cfg)['pose_m_rad']; target=self._active['approach_pose_m_rad'].copy()
            if np.linalg.norm(np.asarray(p[:2])-target[:2])>.001: raise RuntimeError('Robot moved away from object')
            # 1 mm buffer for tracking tolerance; never command below the limit.
            lower=(self.cfg['sensors']['ultrasonic']['min_tcp_z_mm']+self.cfg['robot']['position_tolerance_mm'])/1000
            target[:2]=p[:2]  # strictly vertical from actual measured XY
            target[2]=max(lower,p[2]-step/1000)
            if target[2]>=p[2]: raise RuntimeError('Z_LIMIT_REACHED')
            return self.move(target)
        def retract(self):
            self.require()
            if self._active is None: raise RuntimeError('No active object')
            target=self._active['approach_pose_m_rad'].copy()
            p=robot_state(self.cfg)['pose_m_rad']
            if np.linalg.norm(np.asarray(p[:2])-target[:2])>.001: raise RuntimeError('Unexpected XY; inspect robot')
            target[:2]=p[:2]  # strictly vertical retract
            result=self.move(target); self._active=None; return result
    rclpy.init(args=args); node=None
    try:
        node=Sender(); rclpy.spin(node)
    except KeyboardInterrupt: pass
    finally:
        if node is not None: node.destroy_node()
        if rclpy.ok(): rclpy.shutdown()


if __name__=='__main__': main()
