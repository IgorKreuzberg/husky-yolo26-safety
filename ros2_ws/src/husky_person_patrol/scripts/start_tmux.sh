#!/usr/bin/env bash
set -euo pipefail

SESSION="${HUSKY_TMUX_SESSION:-husky_ginasio}"
WORKSPACE="${HUSKY_WS:-$HOME/husky_person_patrol_ws}"
MODEL="${HUSKY_MODEL:-/home/robot/models/best_openvino_model}"
MAP="${HUSKY_MAP:-/home/robot/maps/mapa_ginasio.yaml}"
WAYPOINTS="${HUSKY_WAYPOINTS:-$WORKSPACE/src/husky_person_patrol/config/ginasio_waypoints.yaml}"
NAMESPACE="${HUSKY_NAMESPACE:-/a200_1077}"
SCAN_TOPIC="${HUSKY_SCAN_TOPIC:-$NAMESPACE/sensors/lidar3d_0/scan}"
AMCL_POSE_TOPIC="${HUSKY_AMCL_POSE_TOPIC:-$NAMESPACE/amcl_pose}"
# Os waypoints fornecidos ainda são exemplos. Habilite somente após validá-los no RViz.
AUTO_PATROL="${HUSKY_AUTO_PATROL:-false}"

if tmux has-session -t "$SESSION" 2>/dev/null; then
  exec tmux attach-session -t "$SESSION"
fi

tmux new-session -d -s "$SESSION" -n nav2
tmux send-keys -t "$SESSION:nav2" \
  "source /opt/ros/\${ROS_DISTRO}/setup.bash && source '$WORKSPACE/install/setup.bash'; while true; do ros2 launch clearpath_nav2_demos nav2.launch.py scan_topic:='$SCAN_TOPIC'; rc=\$?; echo \"Nav2 terminou (rc=\$rc). Reiniciando...\"; sleep 2; done" C-m

tmux new-window -t "$SESSION" -n localization
tmux send-keys -t "$SESSION:localization" \
  "source /opt/ros/\${ROS_DISTRO}/setup.bash && source '$WORKSPACE/install/setup.bash'; while true; do ros2 launch clearpath_nav2_demos localization.launch.py scan_topic:='$SCAN_TOPIC' map:='$MAP'; rc=\$?; echo \"Localization terminou (rc=\$rc). Reiniciando...\"; sleep 2; done" C-m

tmux new-window -t "$SESSION" -n system
tmux send-keys -t "$SESSION:system" \
  "source /opt/ros/\${ROS_DISTRO}/setup.bash && source '$WORKSPACE/install/setup.bash'; if [ '$AUTO_PATROL' = 'true' ]; then echo 'Aguardando pose AMCL em $AMCL_POSE_TOPIC...'; until timeout 5 ros2 topic echo --once '$AMCL_POSE_TOPIC' >/dev/null 2>&1; do sleep 2; done; fi; while true; do ros2 launch husky_person_patrol ginasio_patrol.launch.py model_path:='$MODEL' waypoints_file:='$WAYPOINTS' start_patrol:='$AUTO_PATROL'; rc=\$?; echo \"Aplicação terminou (rc=\$rc). Reiniciando...\"; sleep 2; done" C-m

tmux new-window -t "$SESSION" -n status
tmux send-keys -t "$SESSION:status" \
  "source /opt/ros/\${ROS_DISTRO}/setup.bash && source '$WORKSPACE/install/setup.bash' && ros2 topic echo '$NAMESPACE/person_alerts'" C-m
tmux split-window -v -t "$SESSION:status"
tmux send-keys -t "$SESSION:status.1" \
  "source /opt/ros/\${ROS_DISTRO}/setup.bash && source '$WORKSPACE/install/setup.bash' && ros2 topic echo '$NAMESPACE/patrol_events'" C-m
tmux split-window -h -t "$SESSION:status.1"
tmux send-keys -t "$SESSION:status.2" \
  "source /opt/ros/\${ROS_DISTRO}/setup.bash && source '$WORKSPACE/install/setup.bash' && ros2 topic echo '$NAMESPACE/mqtt_queue_depth'" C-m
tmux select-layout -t "$SESSION:status" tiled

tmux new-window -t "$SESSION" -n camera
tmux send-keys -t "$SESSION:camera" \
  "source /opt/ros/\${ROS_DISTRO}/setup.bash && source '$WORKSPACE/install/setup.bash' && ros2 topic hz '$NAMESPACE/person_detector/debug/compressed' --window 10" C-m

tmux new-window -t "$SESSION" -n control
tmux send-keys -t "$SESSION:control" \
  "source /opt/ros/\${ROS_DISTRO}/setup.bash && source '$WORKSPACE/install/setup.bash'; echo 'pause: ros2 topic pub --once $NAMESPACE/patrol_command std_msgs/msg/String \"{data: pause}\"'; echo 'resume: ros2 topic pub --once $NAMESPACE/patrol_command std_msgs/msg/String \"{data: resume}\"'" C-m

tmux select-window -t "$SESSION:nav2"
exec tmux attach-session -t "$SESSION"
