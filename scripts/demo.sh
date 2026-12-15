#!/usr/bin/env bash
set -eo pipefail
source /opt/ros/humble/setup.bash
if [[ "${STI_SCENE:-hospital}" == hospital ]]; then
  source /opt/sti-hospital-controller/local_setup.bash
  # spawn_robot.py leaves a marker when the controllers never start (a rare
  # start-up race that freezes Gazebo). Only that case is retried.
  for attempt in 1 2 3; do
    rm -f /tmp/sti/startup-stalled /tmp/sti/tiago-controllers-ready
    /opt/sti/scripts/windows.sh
    /opt/sti/scripts/render.sh ros2 launch /opt/sti/scripts/hospital.launch.py > /tmp/sti/gazebo.log 2>&1 || true
    [[ -e /tmp/sti/startup-stalled ]] || break
    pkill -KILL -f 'ign gazebo' || true
    cp /tmp/sti/gazebo.log "/tmp/sti/gazebo.stalled-$attempt.log"
    echo "Start-up stalled (attempt $attempt); restarting the simulation." >&2
  done
  # ROS launch can return zero when an essential child requested shutdown.
  # A disappearing simulation is not a successful long-running desktop service.
  echo 'Hospital launch stopped unexpectedly; inspect /tmp/sti/gazebo.log.' >&2
  python3 /opt/sti/scripts/diagnose_render.py /tmp/sti/gazebo.log >&2 || true
  exit 1
elif [[ "$STI_SCENE" != demo ]]; then
  echo "Unknown STI_SCENE: $STI_SCENE (expected hospital or demo)"
  exit 2
fi
children=()
cleanup() {
  trap - EXIT TERM INT
  if ((${#children[@]})); then kill "${children[@]}" 2>/dev/null || true; fi
  wait || true
}
trap cleanup EXIT
trap 'exit 0' TERM INT
# Server only: the windows are separate (windows.sh) and may be closed.
/opt/sti/scripts/render.sh ign gazebo -s -r /opt/sti/worlds/demo.sdf > /tmp/sti/gazebo.log 2>&1 &
children+=("$!")
/opt/sti/scripts/windows.sh
ros2 run ros_gz_bridge parameter_bridge --ros-args -p config_file:=/opt/sti/config/bridge.yaml > /tmp/sti/bridge.log 2>&1 &
children+=("$!")
ros2 run tf2_ros static_transform_publisher --x 0.23 --y 0 --z 0.18 --roll 0 --pitch 0 --yaw 0 --frame-id base_link --child-frame-id robot/base_link/lidar > /tmp/sti/tf.log 2>&1 &
children+=("$!")
# Exit visibly if any essential application exits; don't silently loop a broken simulation.
set +e
wait -n "${children[@]}"
status=$?
echo "A demo process exited (status $status). Inspect /tmp/sti/*.log." >&2
python3 /opt/sti/scripts/diagnose_render.py /tmp/sti/gazebo.log /tmp/sti/gazebo-gui.log /tmp/sti/rviz.log >&2 || true
exit 1
