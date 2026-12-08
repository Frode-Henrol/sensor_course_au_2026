import rclpy
from rclpy.node import Node
from pathlib import Path

from .move_robot import move_rectangle
from .Main import save_scan_data, plot_pointcloud
from .scanning import SCANNING
from .bounding_boxes import save_boxes_to_csv

from .ur5_script_sender import (
    calculate_ultrasonic_pose,
    inside_tcp_polygon,
    polygon_clearance_mm,
)


class LidarScanNode(Node):

    def __init__(self):
        super().__init__("lidar_scan_node")

    def run_scan(self):

        self.get_logger().info("Starting LIDAR scan...")

        output_directory = Path.home() / "ros2_ws" / "output"
        output_directory.mkdir(parents=True, exist_ok=True)

        scan_data = SCANNING(
            start_robot_movement=move_rectangle
        )

        self.get_logger().info(
            f"Raw scan shape: {scan_data.shape}"
        )

        save_scan_data(
            scan_data,
            output_directory / "lidar_user_frame.csv",
        )

        boxes = plot_pointcloud(
            scan_data,
            output_directory / "lidar_user_frame.png",
            show_tcp=True,
        )

        save_boxes_to_csv(
            boxes,
            output_directory / "bounding_boxes.csv",
        )

        self.get_logger().info("Scan completed")

        if not boxes:
            self.get_logger().warning("No objects detected")
            return

        for index, box in enumerate(boxes):

            pose = calculate_ultrasonic_pose(
                box["center_xy_mm"][0],
                box["center_xy_mm"][1]
            )

            xy_mm = [
                pose[0] * 1000,
                pose[1] * 1000
            ]

            if not inside_tcp_polygon(xy_mm):
                self.get_logger().error(
                    "Ultrasonic target outside workspace"
                )
                continue

            clearance = polygon_clearance_mm(xy_mm)

            self.get_logger().info(
                f"Object {index}: Ultrasonic TCP: {pose}"
            )

            self.get_logger().info(
                f"TCP XY: {xy_mm} mm"
            )

            self.get_logger().info(
                f"Workspace clearance: {clearance:.2f} mm"
            )


def main(args=None):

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


if __name__ == "__main__":
    main()
