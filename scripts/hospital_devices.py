"""Forward the Siemens arena's joint targets and report TIAGo's arena pose."""
import json
from pathlib import Path

from geometry_msgs.msg import PoseStamped
from nav_msgs.msg import Odometry
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import JointState
from std_msgs.msg import Float64


class HospitalDevices(Node):
    def __init__(self):
        super().__init__('sti_hospital_devices')
        layout = json.loads(Path('/opt/sti/worlds/hospital/devices.json').read_text())
        self.offset = layout['arena_offset']
        self.mimics = layout['mimics']
        self.commands = {
            name: self.create_publisher(Float64, f'/sti/hospital/joint/{name}/cmd_pos', 1)
            for name in layout['joints']
        }
        self.pose = self.create_publisher(
            PoseStamped, '/hospital/robot_1/pose',
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL),
        )
        self.create_subscription(JointState, '/sti/hospital/target_joints', self.move_devices, 10)
        self.create_subscription(Odometry, '/mobile_base_controller/odom',
                                 self.publish_pose, qos_profile_sensor_data)

    def move_devices(self, message):
        positions = dict(zip(message.name, message.position))
        for name, (driver, multiplier, offset) in self.mimics.items():
            if driver in positions:
                positions[name] = positions[driver] * multiplier + offset
        for name, command in self.commands.items():
            if name in positions:
                command.publish(Float64(data=positions[name]))

    def publish_pose(self, message):
        pose = PoseStamped()
        pose.header = message.header
        pose.header.frame_id = 'world'  # The Hospital Controller's floor-corner frame.
        pose.pose = message.pose.pose
        pose.pose.position.x -= self.offset[0]
        pose.pose.position.y -= self.offset[1]
        pose.pose.position.z -= self.offset[2]
        self.pose.publish(pose)


def main():
    rclpy.init()
    node = HospitalDevices()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
