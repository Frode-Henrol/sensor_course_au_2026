"""One-shot ROS2 coordinator. Default is dry run, never starts LiDAR or other sensors."""
import csv
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import statistics
import time
import uuid
import numpy as np
from .table_calibration import height_mm, reference_z
from .ur5_script_sender import DEFAULT_CONFIG, load_config, orientation_error, inside_tcp_polygon

FIELDS = ['run_id','timestamp_utc','object_id','n_points','center_x_mm','center_y_mm','top_z_mm',
          'shortest_side_mm','grip_angle_deg','object_base_x_mm','object_base_y_mm',
          'tcp_x_mm','tcp_y_mm','tcp_z_mm','tcp_rx_rad','tcp_ry_rad','tcp_rz_rad',
          'ultrasonic_distance_mm','ultrasonic_samples_mm','table_reference_z_mm','height_mm',
          'measurement_status','error','nir_r','nir_s','nir_t','nir_u','nir_v','nir_w','inductive','material']


def append_result(path, row):
    p=Path(path).expanduser(); p.parent.mkdir(parents=True,exist_ok=True)
    existing=p.exists() and p.stat().st_size>0
    if existing:
        with p.open(newline='',encoding='utf-8-sig') as f:
            if next(csv.reader(f),None)!=FIELDS: raise ValueError('Existing database has different header; back up or choose a new path')
    with p.open('a',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=FIELDS,extrasaction='ignore')
        if not existing: w.writeheader()
        w.writerow(row); f.flush(); os.fsync(f.fileno())


def step_size(distance_mm, target=50., margin=3.):
    # Smaller steps near target, never deliberately cross conservative stopping band.
    nominal=20. if distance_mm>200 else 10. if distance_mm>100 else 5. if distance_mm>70 else 2.
    return max(0., min(nominal,distance_mm-target-margin))


def main(args=None):
    import rclpy
    from rclpy.node import Node
    from rcl_interfaces.srv import SetParametersAtomically
    from rclpy.parameter import Parameter
    from std_srvs.srv import Trigger
    class Coordinator(Node):
        def __init__(self):
            super().__init__('robot_coordinator')
            self.declare_parameter('config_path',DEFAULT_CONFIG)
            self.cfg=load_config(self.get_parameter('config_path').value)
            self.declare_parameter('execute',False)
            self.declare_parameter('object_id','0')
            self.declare_parameter('test_mode','simulate')
            self.declare_parameter('simulated_height_mm',80.0)
            self.declare_parameter('database_path',self.cfg['paths']['object_database_csv'])
            self._service_clients={s:self.create_client(Trigger,'/'+s) for s in ('preview_ultrasonic','robot_status','robot_pose','move_to_approach','step_down','move_to_retract','read_ultrasonic','disarm_ultrasonic')}
            self._params=self.create_client(SetParametersAtomically,'/ur5_script_sender/set_parameters_atomically')
        def wait_call(self,client,req,timeout=60.):
            if not client.wait_for_service(timeout_sec=5.): raise TimeoutError('ROS2 service unavailable')
            future=client.call_async(req)
            rclpy.spin_until_future_complete(self,future,timeout_sec=timeout)
            if not future.done(): raise TimeoutError('ROS2 service timeout; motion state may be unknown')
            return future.result()
        def call(self,name):
            timeout=max(15.,float(self.cfg['robot']['feedback_timeout_s'])*2+20) if name=='move_to_approach' else max(15.,float(self.cfg['robot']['feedback_timeout_s'])+15)
            res=self.wait_call(self._service_clients[name],Trigger.Request(),timeout)
            data=json.loads(res.message)
            if not res.success: raise RuntimeError(f'{name}: {data.get("error",res.message)}')
            return data
        def set_sender(self,name,value):
            p=Parameter(name,value=value).to_parameter_msg()
            result=self.wait_call(self._params,SetParametersAtomically.Request(parameters=[p]),10.)
            if not result.result.successful: raise RuntimeError(result.result.reason)
        def measure(self):
            u=self.cfg['sensors']['ultrasonic']; values=[]
            lo,hi=u['valid_distance_mm']
            for i in range(u['samples_per_position']):
                d=float(self.call('read_ultrasonic')['distance_mm'])
                if not math.isfinite(d) or not lo<=d<=hi: raise ValueError('Invalid ultrasonic distance')
                values.append(d); time.sleep(.07)
            if max(values)-min(values)>u['max_sample_spread_mm']: raise ValueError('Unstable ultrasonic readings')
            return statistics.median(values),values
        def test_cycle(self, obj, mode):
            u=self.cfg['sensors']['ultrasonic']; r=self.cfg['robot']
            target=np.asarray(obj['approach_pose_m_rad'],float)
            if not obj['inside_tcp_polygon'] or not obj['inside_calibration_area']:
                raise RuntimeError('Target outside allowed polygon or calibration area')
            if mode=='simulate':
                h=float(self.get_parameter('simulated_height_mm').value)
                if not math.isfinite(h) or h<0: raise ValueError('Invalid simulated height')
                x,y,z=target[:3]*1000
                ref=reference_z(x,y); lower=u['min_tcp_z_mm']+r['position_tolerance_mm']
                for i in range(100):
                    d=z-ref-h
                    if not u['valid_distance_mm'][0]<=d<=u['valid_distance_mm'][1]:
                        raise ValueError('Simulated distance outside valid range')
                    step=min(step_size(d,u['target_distance_mm'],u['distance_margin_mm']),max(0.,z-lower))
                    status='TARGET_BAND' if d<=u['target_distance_mm']+u['distance_margin_mm'] else 'Z_LIMIT' if z<=lower+r['position_tolerance_mm'] else 'STEP' if step>=.5 else 'STOP_SMALL_STEP'
                    self.get_logger().info(f'SIM {i+1}: Z={z:.2f} mm, d={d:.2f} mm, status={status}, next_step={step if status=="STEP" else 0:.2f} mm')
                    if status!='STEP': break
                    z-=step
                else: raise RuntimeError('Simulation iteration limit')
                self.get_logger().info(f'SIM height={z-d-ref:.2f} mm; simulated retract to {target[2]*1000:.2f} mm. No motion or database writes.')
                return
            if mode!='stationary': raise ValueError('test_mode must be simulate or stationary')
            status=self.call('robot_status')
            if status['armed'] or status['fault'] or status['active_object'] is not None:
                raise RuntimeError('Stationary test requires disarmed idle sender')
            before=self.call('robot_pose')['pose_m_rad']
            def validate(p):
                q=np.asarray(p,float)
                if not np.isfinite(q).all() or not inside_tcp_polygon(q[:2]*1000): raise RuntimeError('Actual pose outside polygon')
                if np.linalg.norm(q[:2]-target[:2])*1000>.5 or orientation_error(q[3:],target[3:])>.2: raise RuntimeError('Actual XY or orientation differs from preview')
                if not u['min_tcp_z_mm']<=q[2]*1000<=u['start_tcp_z_mm']+1: raise RuntimeError('Actual Z outside test range')
            validate(before)
            d,values=self.measure()
            after=self.call('robot_pose')['pose_m_rad']; validate(after)
            if np.linalg.norm(np.asarray(before[:3])-after[:3])*1000>.5 or orientation_error(before[3:],after[3:])>.2: raise RuntimeError('Robot moved during measurement')
            x,y,z=np.asarray(after[:3])*1000; ref=reference_z(x,y); h=height_mm(after,d)
            self.get_logger().info(json.dumps({'mode':'stationary','object_id':obj['object_id'],'tcp_z_mm':z,'samples_mm':values,'median_mm':d,'expected_table_distance_mm':z-ref,'estimated_height_mm':h,'tcp_offset_live_verified':False,'note':'Reflecting surface height only; verify echo is from object. No motion or database writes.'}))

        def run(self):
            u=self.cfg['sensors']['ultrasonic']; r=self.cfg['robot']
            preview=self.call('preview_ultrasonic'); objects=preview['objects']
            select=self.get_parameter('object_id').value
            if select: objects=[p for p in objects if p['object_id']==select]
            if not objects: raise ValueError('No matching objects')
            self.get_logger().info(json.dumps({'objects':objects,'blockers':preview['blockers']},allow_nan=False))
            if not self.get_parameter('execute').value:
                if len(objects)!=1: raise ValueError('Select exactly one object for first test')
                self.test_cycle(objects[0],self.get_parameter('test_mode').value); return
            raise RuntimeError('V3.5 first-test coordinator: physical automatic execution is not released')
    rclpy.init(args=args); node=None
    try:
        node=Coordinator(); node.run()
    except KeyboardInterrupt:
        if node: node.get_logger().warning('Interrupted. Ctrl+C is not a robot stop; inspect robot before restart.')
    except Exception as exc:
        if node: node.get_logger().error(str(exc))
        raise
    finally:
        # Best effort software disarm, not a physical stop. No motion command here.
        if node is not None:
            node.destroy_node()
        if rclpy.ok(): rclpy.shutdown()


if __name__=='__main__': main()
