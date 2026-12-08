import json
import math
import time

import rclpy
from rclpy.node import Node
from rclpy.executors import ExternalShutdownException
from std_srvs.srv import Trigger
import serial


class SensorSerialNode(Node):
    def __init__(self):
        super().__init__('sensor_serial_node')
        self.declare_parameter('port', '/dev/ttyACM0')
        self.declare_parameter('baudrate', 115200)
        self.declare_parameter('response_timeout', 5.0)
        self.timeout = float(self.get_parameter('response_timeout').value)
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError('response_timeout must be positive')
        port = self.get_parameter('port').value
        baud = self.get_parameter('baudrate').value
        self.ser = serial.Serial(port, baud, timeout=0.1, write_timeout=1.0, exclusive=True)
        self.fault = False
        try:
            time.sleep(3.0)
            self.ser.reset_input_buffer()
            if self.exchange('PING', 'PONG') != 'PONG':
                raise RuntimeError('Arduino handshake failed')
        except Exception:
            self.ser.close()
            raise
        self.arduino_services = [
            self.create_service(Trigger, 'ping_arduino', self.ping),
            self.create_service(Trigger, 'arduino_status', self.status),
            self.create_service(Trigger, 'read_ultrasonic', self.ultrasonic),
            self.create_service(Trigger, 'read_nir', self.nir),
            self.create_service(Trigger, 'read_inductive', self.inductive),
            self.create_service(Trigger, 'gripper_open', self.gripper_open),
            self.create_service(Trigger, 'gripper_close', self.gripper_close),
            self.create_service(Trigger, 'motor_stop', self.motor_stop),
        ]
        self.get_logger().info(f'Arduino connected: {port} at {baud} baud; measurement services ready')

    def exchange(self, command, expected):
        if self.fault:
            raise RuntimeError('Serial protocol fault; restart node after checking Arduino')
        try:
            self.ser.write((command + '\n').encode('ascii'))
            deadline = time.monotonic() + self.timeout
            pending = bytearray()
            while time.monotonic() < deadline:
                pending.extend(self.ser.read(1))
                if len(pending) > 1024:
                    raise RuntimeError('Serial response too long')
                if not pending.endswith(b'\n'):
                    continue
                line = pending.decode('ascii').strip()
                pending.clear()
                if not line or line == 'READY,BIN_PICKING':
                    continue
                if line.startswith('ERROR,'):
                    return line
                if line in (
                    'OK,GRIPPER_OPEN_DONE',
                    'OK,GRIPPER_CLOSE_DONE'
                ):
                    self.get_logger().info(line)
                    continue

                if line == expected or line.startswith(expected + ','):
                    return line
                raise RuntimeError(f'Unexpected serial reply: {line}')
            raise TimeoutError(f'No response to {command}')
        except Exception:
            self.fault = True
            raise

    def handle_command(self, response, command, expected, parser):
        try:
            line = self.exchange(command, expected)
            if line.startswith('ERROR,'):
                raise ValueError(line.split(',', 1)[1])
            response.message = json.dumps(parser(line), allow_nan=False)
            response.success = True
        except Exception as exc:
            response.success = False
            response.message = json.dumps({'error': str(exc)})
            self.get_logger().warning(f'{command}: {exc}')
        return response

    def ping(self, request, response):
        return self.handle_command(response, 'PING', 'PONG', lambda line: {'reply': line})

    def status(self, request, response):
        return self.handle_command(response, 'STATUS', 'STATUS',
                           lambda line: dict(part.split('=', 1) for part in line.split(',')[1:]))

    def ultrasonic(self, request, response):
        return self.handle_command(response, 'READ_ULTRASONIC', 'ULTRASONIC',
                           lambda line: {'distance_mm': float(line.split(',')[1])})

    def gripper_open(self, request, response):
        return self.handle_command(
            response, 'GRIPPER_CLOSE', 'ACK',
            lambda line: {"reply": line}
        )

    def gripper_close(self, request, response):
        return self.handle_command(
            response, 'GRIPPER_OPEN', 'ACK',
            lambda line: {"reply": line}
        )

    def motor_stop(self, request, response):
        return self.handle_command(
            response, 'MOTOR_STOP', 'OK,MOTOR_STOP',
            lambda line: {"reply": line}
        )

    def inductive(self, request, response):
        def parse(line):
            value = int(line.split(',')[1])
            if value not in (0, 1):
                raise ValueError("Invalid inductive reading")
            return {"metal_detected": bool(value), "value": value}

        return self.handle_command(
            response, 'READ_INDUCTIVE', 'INDUCTIVE', parse
        )

    def nir(self, request, response):
        def parse(line):
            _, model, *raw = line.split(',')
            channels = {'AS7262': ['V', 'B', 'G', 'Y', 'O', 'R'],
                        'AS7263': ['R', 'S', 'T', 'U', 'V', 'W']}[model]
            if len(raw) != 6:
                raise ValueError('Expected six spectral channels')
            return {'model': model, 'channels': dict(zip(channels, map(float, raw)))}
        return self.handle_command(response, 'READ_NIR', 'NIR', parse)

    def destroy_node(self):
        self.ser.close()
        return super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = SensorSerialNode()
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
