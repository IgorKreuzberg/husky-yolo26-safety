#!/usr/bin/env python3
"""Nav2 FollowWaypoints client with persistent RViz markers and pause/resume."""

import json
import math
from pathlib import Path

import rclpy
import yaml
from action_msgs.msg import GoalStatus
from nav2_msgs.action import FollowWaypoints
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String
from visualization_msgs.msg import Marker, MarkerArray
from geometry_msgs.msg import Point, PoseStamped


class WaypointPatrol(Node):
    def __init__(self) -> None:
        super().__init__('waypoint_patrol')
        defaults = {
            'robot_namespace': '/a200_1077', 'map_frame': 'map',
            'waypoints_file': '/home/robot/husky_ws/src/husky_person_patrol/config/ginasio_waypoints.yaml',
            'autostart': True, 'loop': True, 'pause_on_alert': False,
            'return_to_start': True,
            'action_name': 'follow_waypoints', 'server_timeout_s': 10.0,
        }
        for name, value in defaults.items():
            self.declare_parameter(name, value)
        p = lambda n: self.get_parameter(n).value
        self.ns = '/' + str(p('robot_namespace')).strip('/')
        self.map_frame = str(p('map_frame'))
        self.loop = bool(p('loop'))
        self.pause_on_alert = bool(p('pause_on_alert'))
        self.return_to_start = bool(p('return_to_start'))
        self.server_timeout = float(p('server_timeout_s'))
        self.waypoints = self._load_waypoints(str(p('waypoints_file')))
        self.current_index = 0
        self.goal_start_index = 0
        self.goal_handle = None
        self.running = False
        self.paused = False
        self.desired_running = bool(p('autostart'))
        self.cycle_count = 0
        self.goal_route = []

        action_name = str(p('action_name'))
        if not action_name.startswith('/'):
            action_name = f'{self.ns}/{action_name}'
        self.action_client = ActionClient(self, FollowWaypoints, action_name)
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                         durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.marker_pub = self.create_publisher(MarkerArray, f'{self.ns}/patrol_markers', qos)
        self.event_pub = self.create_publisher(String, f'{self.ns}/patrol_events', 20)
        self.create_subscription(String, f'{self.ns}/patrol_command', self._command, 10)
        self.create_subscription(String, f'{self.ns}/person_alerts', self._alert, 10)
        self.create_timer(1.0, self._publish_markers)
        if self.desired_running:
            self.autostart_timer = self.create_timer(2.0, self._autostart_once)
        else:
            self.autostart_timer = None
        self.create_timer(2.0, self._supervise)

    def _load_waypoints(self, filename: str):
        path = Path(filename).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f'Arquivo de waypoints não encontrado: {path}')
        data = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
        frame = str(data.get('frame_id', self.map_frame))
        if frame != self.map_frame:
            raise ValueError(f'frame_id dos waypoints ({frame}) difere de map_frame ({self.map_frame})')
        points = []
        for index, raw in enumerate(data.get('waypoints', []), start=1):
            if not raw.get('enabled', True):
                continue
            for key in ('x', 'y'):
                if key not in raw:
                    raise ValueError(f'Waypoint {index} sem campo {key}')
            points.append({
                'name': str(raw.get('name', f'WP{index}')),
                'x': float(raw['x']), 'y': float(raw['y']),
                'yaw': float(raw.get('yaw', 0.0)),
            })
        if not points:
            raise ValueError('O arquivo não contém waypoints habilitados')
        self.get_logger().info(f'{len(points)} waypoints carregados de {path}')
        return points

    def _pose(self, wp) -> PoseStamped:
        pose = PoseStamped()
        pose.header.frame_id = self.map_frame
        pose.header.stamp = self.get_clock().now().to_msg()
        pose.pose.position.x, pose.pose.position.y = wp['x'], wp['y']
        pose.pose.orientation.z = math.sin(wp['yaw']/2.0)
        pose.pose.orientation.w = math.cos(wp['yaw']/2.0)
        return pose

    def _autostart_once(self) -> None:
        if self.autostart_timer is not None:
            self.autostart_timer.cancel()
        self.start()

    def _supervise(self) -> None:
        if self.desired_running and not self.running and not self.paused:
            self.get_logger().warn('Ronda parada; supervisor tentando retomá-la')
            self.start()

    def start(self) -> None:
        if self.running:
            return
        if not self.action_client.wait_for_server(timeout_sec=self.server_timeout):
            self.get_logger().error('Servidor Nav2 FollowWaypoints indisponível')
            return
        remaining = self.waypoints[self.current_index:]
        if not remaining:
            self.current_index = 0
            remaining = self.waypoints
        self.goal_route = list(remaining)
        if self.return_to_start and self.goal_route[-1] is not self.waypoints[0]:
            self.goal_route.append(self.waypoints[0])
        goal = FollowWaypoints.Goal()
        goal.poses = [self._pose(wp) for wp in self.goal_route]
        self.goal_start_index = self.current_index
        self.running, self.paused = True, False
        future = self.action_client.send_goal_async(goal, feedback_callback=self._feedback)
        future.add_done_callback(self._goal_response)
        self.get_logger().info(f'Ronda iniciada a partir do waypoint {self.current_index + 1}')

    def _goal_response(self, future) -> None:
        self.goal_handle = future.result()
        if not self.goal_handle.accepted:
            self.running = False
            self.get_logger().error('Nav2 rejeitou a ronda')
            return
        self.goal_handle.get_result_async().add_done_callback(self._result)

    def _feedback(self, feedback) -> None:
        route_index = int(feedback.feedback.current_waypoint)
        absolute_index = self.goal_start_index + route_index
        self.current_index = 0 if absolute_index >= len(self.waypoints) else absolute_index

    def _result(self, future) -> None:
        self.running = False
        if self.paused:
            return
        status = future.result().status
        missed = list(future.result().result.missed_waypoints)
        returned_home = status == GoalStatus.STATUS_SUCCEEDED and not missed and self.return_to_start
        if status == GoalStatus.STATUS_SUCCEEDED and not missed:
            self.cycle_count += 1
            self.get_logger().info('Ciclo de ronda concluído; Husky retornou ao ponto inicial')
            self.current_index = 0
            self._publish_event('patrol_cycle_completed', {
                'cycle': self.cycle_count, 'returned_to_start': returned_home,
                'start_waypoint': self.waypoints[0]['name'], 'missed_waypoints': [],
            })
            if not self.loop:
                self.desired_running = False
        else:
            self.get_logger().warn(f'Ronda encerrada com status={status}; não alcançados={missed}')
            self._publish_event('patrol_cycle_incomplete', {
                'cycle': self.cycle_count + 1, 'returned_to_start': False,
                'status': int(status), 'missed_waypoints': missed,
            })

    def _publish_event(self, event: str, details: dict) -> None:
        now = self.get_clock().now().to_msg()
        payload = {
            'event': event,
            'stamp': {'sec': now.sec, 'nanosec': now.nanosec},
            **details,
        }
        self.event_pub.publish(String(data=json.dumps(payload, ensure_ascii=False)))

    def pause(self, reason: str = 'comando') -> None:
        self.desired_running = False
        self.paused = True
        if self.goal_handle is not None and self.running:
            self.goal_handle.cancel_goal_async()
        self.running = False
        self.get_logger().warn(f'Ronda pausada: {reason}')

    def _alert(self, msg: String) -> None:
        if not self.pause_on_alert or not self.running:
            return
        try:
            payload = json.loads(msg.data)
        except json.JSONDecodeError:
            return
        if payload.get('level') in ('warning', 'critical'):
            self.pause(f"alerta {payload.get('level')} de pessoa")

    def _command(self, msg: String) -> None:
        command = msg.data.strip().lower()
        try:
            parsed = json.loads(msg.data)
            command = str(parsed.get('command', parsed.get('acao', command))).lower()
        except json.JSONDecodeError:
            pass
        if command in ('start', 'iniciar', 'resume', 'retomar'):
            self.desired_running = True
            self.paused = False
            self.start()
        elif command in ('pause', 'pausar', 'stop', 'parar'):
            self.pause('comando remoto')
        elif command in ('restart', 'reiniciar'):
            self.pause('reinício solicitado')
            self.current_index = 0
            self.desired_running = True
            self.paused = False
            self.start()

    def _publish_markers(self) -> None:
        stamp = self.get_clock().now().to_msg()
        markers = []
        line = Marker()
        line.header.frame_id, line.header.stamp = self.map_frame, stamp
        line.ns, line.id, line.type, line.action = 'rota_ronda', 0, Marker.LINE_STRIP, Marker.ADD
        line.scale.x = 0.08
        line.color.r, line.color.g, line.color.b, line.color.a = 0.1, 0.6, 1.0, 0.9
        for index, wp in enumerate(self.waypoints):
            line.points.append(Point(x=wp['x'], y=wp['y'], z=0.05))
            arrow = Marker()
            arrow.header.frame_id, arrow.header.stamp = self.map_frame, stamp
            arrow.ns, arrow.id, arrow.type, arrow.action = 'waypoints', index, Marker.ARROW, Marker.ADD
            arrow.pose = self._pose(wp).pose
            arrow.pose.position.z = 0.1
            arrow.scale.x, arrow.scale.y, arrow.scale.z = 0.65, 0.16, 0.16
            active = index == self.current_index
            arrow.color.r, arrow.color.g, arrow.color.b, arrow.color.a = \
                ((1.0, 0.8, 0.0, 1.0) if active else (0.1, 0.6, 1.0, 0.9))
            label = Marker()
            label.header.frame_id, label.header.stamp = self.map_frame, stamp
            label.ns, label.id, label.type, label.action = 'waypoint_labels', 1000+index, Marker.TEXT_VIEW_FACING, Marker.ADD
            label.pose.position.x, label.pose.position.y, label.pose.position.z = wp['x'], wp['y'], 0.7
            label.pose.orientation.w = 1.0
            label.scale.z = 0.28
            label.color.r = label.color.g = label.color.b = label.color.a = 1.0
            label.text = f"{index+1}: {wp['name']}"
            markers.extend([arrow, label])
        if self.loop and line.points:
            line.points.append(line.points[0])
        markers.append(line)
        self.marker_pub.publish(MarkerArray(markers=markers))


def main(args=None) -> None:
    rclpy.init(args=args)
    node = WaypointPatrol()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
