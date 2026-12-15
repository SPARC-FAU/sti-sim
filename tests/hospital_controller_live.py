"""Exercise the real Hospital Controller and Fortress device joints on a fresh STI Sim."""
import time

from hospital_interfaces.action import AnalyzeBlood, MoveTable, OperateDoor, RunScan
from hospital_interfaces.msg import DoorStateArray
from hospital_interfaces.srv import GetOperatingRoomState, SetCleanliness
import rclpy
from rclpy.action import ActionClient
from rclpy.qos import DurabilityPolicy, QoSProfile
from sensor_msgs.msg import JointState


class HospitalTest:
    def __init__(self, node):
        self.node = node
        self.joints = {}
        self.doors = {}
        self.max_insertion = 0.0
        node.create_subscription(JointState, '/sti/hospital/joint_states', self.read_joints, 10)
        node.create_subscription(DoorStateArray, '/hospital/doors/states', self.read_doors,
                                 QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))

    def read_joints(self, message):
        self.joints.update(zip(message.name, message.position))
        self.max_insertion = max(self.max_insertion, self.joints.get('ct_table_slide', 0.0))

    def read_doors(self, message):
        self.doors.update((door.device_id, door.percentage_open) for door in message.doors)

    def wait(self, ready, description, timeout=30):
        deadline = time.monotonic() + timeout
        while not ready():
            if time.monotonic() >= deadline:
                raise RuntimeError(f'Timed out waiting for {description}: {self.joints}')
            rclpy.spin_once(self.node, timeout_sec=0.1)

    def result(self, future, description, timeout=30):
        self.wait(future.done, description, timeout)
        return future.result()

    def action(self, action_type, path, goal):
        client = ActionClient(self.node, action_type, f'/hospital/{path}')
        try:
            if not client.wait_for_server(timeout_sec=15):
                raise RuntimeError(f'No action server for {path}')
            handle = self.result(client.send_goal_async(goal), f'{path} goal response')
            if not handle.accepted:
                raise RuntimeError(f'{path} rejected a goal')
            result = self.result(handle.get_result_async(), f'{path} result', timeout=60).result
            if not result.success:
                raise RuntimeError(f'{path}: {result.message}')
        finally:
            client.destroy()

    def state(self):
        client = self.node.create_client(GetOperatingRoomState, '/hospital/operating_room/get_state')
        return self.call(client, GetOperatingRoomState.Request()).state

    def call(self, client, request):
        try:
            if not client.wait_for_service(timeout_sec=10):
                raise RuntimeError(f'{client.srv_name} unavailable')
            return self.result(client.call_async(request), client.srv_name)
        finally:
            self.node.destroy_client(client)

    def check_operating_room(self):
        original = self.state()
        for cleanliness in (1 - original.cleanliness, original.cleanliness):
            client = self.node.create_client(SetCleanliness, '/hospital/operating_room/set_cleanliness')
            response = self.call(client, SetCleanliness.Request(target_state=cleanliness))
            current = self.state()
            if not response.accepted or current.cleanliness != cleanliness or current.xray_active:
                raise RuntimeError(f'Unexpected OR state: {current}')
        print('PASS: operating-room state and cleanliness service', flush=True)

    def check_doors(self):
        self.wait(lambda: len(self.joints) == 19 and len(self.doors) == 12, 'all hospital joints and doors')

        def positions():
            return {name: position for name, position in self.joints.items()
                    if not name.startswith('ct_')}

        self.wait(lambda: all(value == 0.0 for value in self.doors.values()), 'controller doors closed')
        self.wait(lambda: all(abs(abs(value) - (1.5708 if name.endswith('_hinge') else 0.0)) < 0.03
                              for name, value in positions().items()), 'closed physics doors')
        closed = positions()
        slide_travel = {'intervention_or_1': 1.2588, 'scanning_room_1': 1.71951}
        for device in self.doors:
            joint = next(name for name in closed if name in (f'{device}_hinge', f'{device}_slide'))
            self.action(OperateDoor, 'doors/operate',
                        OperateDoor.Goal(device_id=device, command=OperateDoor.Goal.COMMAND_OPEN))
            self.wait(lambda: abs(self.joints[joint] - slide_travel.get(device, 0.0)) < 0.03,
                      f'{device} physically open')
            self.action(OperateDoor, 'doors/operate',
                        OperateDoor.Goal(device_id=device, command=OperateDoor.Goal.COMMAND_CLOSE))
            self.wait(lambda: abs(self.joints[joint] - closed[joint]) < 0.03, f'{device} physically closed')
            print(f'PASS: {device} open and close', flush=True)
        print('PASS: all twelve Fortress doors followed the controller', flush=True)

    def check_ct(self):
        self.action(MoveTable, 'ct/table/move', MoveTable.Goal(command=MoveTable.Goal.COMMAND_UP))
        self.wait(lambda: abs(self.joints.get('ct_lift', -1.0)) < 0.02, 'CT lift up')
        self.action(RunScan, 'ct/scan/run', RunScan.Goal(command=RunScan.Goal.COMMAND_START))
        self.wait(lambda: abs(self.joints['ct_table_slide']) < 0.02, 'CT tabletop retracted')
        if abs(self.max_insertion - 1.8) > 0.1:
            raise RuntimeError(f'CT tabletop missed its 1.8 m stroke: {self.max_insertion:.3f} m')
        self.action(MoveTable, 'ct/table/move', MoveTable.Goal(command=MoveTable.Goal.COMMAND_DOWN))
        self.wait(lambda: abs(self.joints['ct_lift'] + 0.479147) < 0.02, 'CT lift down')
        print(f'PASS: CT lift and scan sweep ({self.max_insertion:.3f} m insertion)', flush=True)


def main():
    rclpy.init()
    node = rclpy.create_node('sti_hospital_test')
    test = HospitalTest(node)
    try:
        test.check_operating_room()
        test.check_doors()
        test.check_ct()
        test.action(AnalyzeBlood, 'lab/analyze', AnalyzeBlood.Goal(command='START_BLOODTEST'))
        print('PASS: laboratory analysis', flush=True)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
