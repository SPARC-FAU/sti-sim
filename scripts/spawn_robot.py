"""Wait for the actual hospital create service before spawning the PAL robot."""
from pathlib import Path
import subprocess
import time
import yaml


STALLED = Path('/tmp/sti/startup-stalled')
READY = Path('/tmp/sti/tiago-controllers-ready')
CONTROLLERS = {
    'joint_state_broadcaster', 'torso_controller', 'head_controller',
    'arm_left_controller', 'arm_right_controller',
    'gripper_left_controller', 'gripper_right_controller',
}


def controllers_started():
    """Wait for PAL startup, then recover controllers left behind by a slow switch."""
    import rclpy
    from controller_manager_msgs.srv import ConfigureController, ListControllers, SwitchController

    rclpy.init()
    node = rclpy.create_node('sti_startup_check')
    listing = node.create_client(ListControllers, '/controller_manager/list_controllers')
    configure = node.create_client(ConfigureController, '/controller_manager/configure_controller')
    switch = node.create_client(SwitchController, '/controller_manager/switch_controller')

    def request(client, message, timeout):
        future = client.call_async(message)
        rclpy.spin_until_future_complete(node, future, timeout_sec=timeout)
        if future.done():
            return future.result()
        future.cancel()
        return None

    try:
        # A missing manager can mean the Gazebo plugin is frozen waiting for
        # robot_description. Keep the existing fast restart for that case.
        if not listing.wait_for_service(timeout_sec=20):
            return False

        # PAL's spawners try activation up to three times. Normally all seven
        # controllers are already active before the grace period expires.
        grace = time.monotonic() + 35
        deadline = grace + 75
        states = {}
        while time.monotonic() < deadline:
            response = request(listing, ListControllers.Request(), 3)
            if response is not None:
                states = {item.name: item.state for item in response.controller}
                pending = sorted(name for name in CONTROLLERS if states.get(name) != 'active')
                if not pending:
                    return True
                if time.monotonic() >= grace:
                    for name in pending:
                        if states.get(name) == 'unconfigured':
                            request(configure, ConfigureController.Request(name=name), 5)
                    inactive = [name for name in pending if states.get(name) == 'inactive']
                    if inactive:
                        print('Retrying TIAGo controller activation: ' + ', '.join(inactive), flush=True)
                        command = SwitchController.Request(activate_controllers=inactive, activate_asap=True,
                                                           strictness=SwitchController.Request.BEST_EFFORT)
                        command.timeout.sec = 30
                        request(switch, command, 35)
            time.sleep(0.5)

        pending = sorted(f'{name} ({states.get(name, "missing")})'
                         for name in CONTROLLERS if states.get(name) != 'active')
        print('TIAGo controllers still pending: ' + ', '.join(pending), flush=True)
        return False
    finally:
        node.destroy_node()
        rclpy.shutdown()


def main():
    from initial_pose import configure_robot_description
    READY.unlink(missing_ok=True)
    configure_robot_description()
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        try:
            result = subprocess.run(['ign', 'service', '-l'], capture_output=True, text=True, timeout=5)
            if '/world/hospital/create' in result.stdout.splitlines():
                break
        except subprocess.TimeoutExpired:
            pass
        time.sleep(0.5)
    else:
        raise SystemExit('Hospital create service was not available within 180 seconds')
    pose = yaml.safe_load(Path('/opt/sti/config/hospital.yaml').read_text())['spawn']
    command = ['ros2', 'run', 'ros_gz_sim', 'create', '-world', 'hospital',
               '-name', 'tiago_pro', '-topic', '/robot_description',
               '-x', str(pose['x']), '-y', str(pose['y']), '-z', str(pose['z']), '-Y', str(pose['yaw'])]
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    output = result.stdout + result.stderr
    print(output, flush=True)
    # Some Humble versions return zero even for a failed create request.
    if result.returncode or 'Requested creation of entity' not in output:
        raise SystemExit('TIAGo creation was not acknowledged by Gazebo')
    if not controllers_started():
        # demo.sh restarts the launch when it finds this marker.
        STALLED.write_text('TIAGo controllers did not activate\n')
        raise SystemExit('Robot controllers did not start; the simulation will be restarted')
    READY.touch()


if __name__ == '__main__':
    main()
