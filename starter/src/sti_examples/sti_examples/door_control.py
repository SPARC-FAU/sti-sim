"""Open or close a simulated hospital door and report its progress."""

import argparse

import rclpy
from hospital_interfaces.action import OperateDoor
from rclpy.action import ActionClient
from rclpy.executors import ExternalShutdownException
from rclpy.utilities import remove_ros_args


def operate_door(node, door, command):
    action = ActionClient(node, OperateDoor, '/hospital/doors/operate')

    def report_progress(feedback):
        state = feedback.feedback.telemetry
        print(f'{state.device_id}: {state.percentage_open:.0f}% open', flush=True)

    if not action.wait_for_server(timeout_sec=5.0):
        node.get_logger().error('Door action server unavailable. Start the hospital scene.')
        return 1

    goal = OperateDoor.Goal(device_id=door)
    goal.command = (OperateDoor.Goal.COMMAND_OPEN if command == 'open'
                    else OperateDoor.Goal.COMMAND_CLOSE)
    reply = action.send_goal_async(goal, feedback_callback=report_progress)
    rclpy.spin_until_future_complete(node, reply, timeout_sec=5.0)
    if not reply.done():
        node.get_logger().error(f'No goal acknowledgement for {door}. Check its state in RViz.')
        return 1
    handle = reply.result()
    if not handle.accepted:
        node.get_logger().error(f'Goal rejected for {door}. Check the door ID and current state.')
        return 1

    result = handle.get_result_async()
    rclpy.spin_until_future_complete(node, result, timeout_sec=20.0)
    if not result.done():
        cancel = handle.cancel_goal_async()
        rclpy.spin_until_future_complete(node, cancel, timeout_sec=5.0)
        node.get_logger().error(f'No result for {door} before timeout. Check its state in RViz.')
        return 1

    outcome = result.result().result
    if not outcome.success:
        node.get_logger().error(outcome.message)
        return 1
    print(f'{door}: {outcome.final_percentage:.0f}% open ({outcome.message})')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('open', 'close'), default='open', nargs='?')
    parser.add_argument('--door', default='intervention_or_1', help='Hospital Controller device ID')
    args = parser.parse_args(remove_ros_args()[1:])

    rclpy.init()
    node = rclpy.create_node('sti_door_control')
    try:
        return operate_door(node, args.door, args.command)
    except (KeyboardInterrupt, ExternalShutdownException):
        return 130
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    raise SystemExit(main())
