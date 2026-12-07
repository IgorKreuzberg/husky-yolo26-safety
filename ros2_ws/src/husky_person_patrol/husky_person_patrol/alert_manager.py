#!/usr/bin/env python3
"""Confirms semantic safety states and publishes meaningful remote alerts."""

import base64
from collections import deque
import json
import math
import time

import rclpy
from builtin_interfaces.msg import Duration
from husky_person_msgs.msg import PersonDetection
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String
from sensor_msgs.msg import CompressedImage
from visualization_msgs.msg import Marker, MarkerArray


STATUS_TEXT = {
    'fallen': 'PESSOA CAÍDA',
    'missing_both': 'SEM CAPACETE E SEM COLETE',
    'missing_helmet': 'SEM CAPACETE',
    'missing_vest': 'SEM COLETE',
    'compliant': 'EPIs OK',
}


class AlertManager(Node):
    def __init__(self) -> None:
        super().__init__('alert_manager')
        defaults = {
            'robot_namespace': '/a200_1077', 'map_frame': 'map',
            'ppe_confirmation_count': 3, 'fallen_confirmation_count': 1,
            'confirmation_window_s': 2.0, 'association_radius_m': 1.0,
            'alert_cooldown_s': 10.0, 'candidate_timeout_s': 4.0,
            'track_timeout_s': 30.0, 'marker_lifetime_s': 0.0,
            'evidence_cache_size': 30, 'evidence_max_age_s': 1.0,
        }
        for name, value in defaults.items():
            self.declare_parameter(name, value)
        p = lambda n: self.get_parameter(n).value
        self.ns = '/' + str(p('robot_namespace')).strip('/')
        self.map_frame = str(p('map_frame'))
        self.ppe_confirmation_count = int(p('ppe_confirmation_count'))
        self.fallen_confirmation_count = int(p('fallen_confirmation_count'))
        self.confirmation_window = float(p('confirmation_window_s'))
        self.association_radius = float(p('association_radius_m'))
        self.cooldown = float(p('alert_cooldown_s'))
        self.candidate_timeout = float(p('candidate_timeout_s'))
        self.track_timeout = float(p('track_timeout_s'))
        self.marker_lifetime = float(p('marker_lifetime_s'))
        self.evidence_max_age_ns = int(float(p('evidence_max_age_s')) * 1e9)
        self.evidence_cache = deque(maxlen=int(p('evidence_cache_size')))
        self.tracks = []
        self.next_id = 1

        qos = QoSProfile(depth=10, reliability=ReliabilityPolicy.RELIABLE,
                         durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.marker_pub = self.create_publisher(MarkerArray, f'{self.ns}/person_markers', qos)
        self.alert_pub = self.create_publisher(String, f'{self.ns}/person_alerts', 10)
        self.create_subscription(PersonDetection, f'{self.ns}/person_detections', self._detection, 10)
        self.create_subscription(
            CompressedImage, f'{self.ns}/person_detector/evidence/compressed',
            self._evidence, 10,
        )
        self.create_timer(1.0, self._expire)

    @staticmethod
    def _stamp_ns(stamp) -> int:
        return int(stamp.sec)*1_000_000_000 + int(stamp.nanosec)

    def _evidence(self, msg: CompressedImage) -> None:
        self.evidence_cache.append((self._stamp_ns(msg.header.stamp), msg))

    def _nearest_evidence(self, stamp):
        if not self.evidence_cache:
            return None
        target = self._stamp_ns(stamp)
        delta, evidence = min(
            ((abs(candidate_stamp-target), candidate) for candidate_stamp, candidate in self.evidence_cache),
            key=lambda item: item[0],
        )
        return evidence if delta <= self.evidence_max_age_ns else None

    def _find_track(self, x: float, y: float):
        nearby = [t for t in self.tracks if math.hypot(t['x']-x, t['y']-y) <= self.association_radius]
        return min(nearby, key=lambda t: math.hypot(t['x']-x, t['y']-y)) if nearby else None

    def _detection(self, msg: PersonDetection) -> None:
        now = time.monotonic()
        x, y = float(msg.position_map.x), float(msg.position_map.y)
        status = msg.safety_status or 'compliant'
        track = self._find_track(x, y)
        if track is None:
            track = {
                'id': self.next_id, 'x': x, 'y': y, 'samples': 0,
                'status': '', 'status_count': 0, 'status_first': now,
                'last': now, 'last_alert': 0.0, 'last_alert_status': '',
            }
            self.next_id += 1
            self.tracks.append(track)

        track['samples'] += 1
        alpha = 1.0 / min(track['samples'], 10)
        track['x'] = (1-alpha)*track['x'] + alpha*x
        track['y'] = (1-alpha)*track['y'] + alpha*y
        track['last'] = now

        if status != track['status'] or now-track['status_first'] > self.confirmation_window:
            track['status'], track['status_count'], track['status_first'] = status, 1, now
        else:
            track['status_count'] += 1

        self._markers(track, msg, status)
        if status == 'compliant':
            return
        required = self.fallen_confirmation_count if status == 'fallen' else self.ppe_confirmation_count
        if track['status_count'] < required:
            return
        status_changed = track['last_alert_status'] != status
        if status_changed or now-track['last_alert'] >= self.cooldown:
            self._alert(track, msg, status)
            track['last_alert'], track['last_alert_status'] = now, status

    def _alert(self, track, msg: PersonDetection, status: str) -> None:
        is_fallen = status == 'fallen'
        level = 'critical' if is_fallen else 'warning'
        event = 'person_fallen' if is_fallen else 'ppe_violation'
        message = (
            f"Pessoa caída detectada a {msg.distance_m:.1f} m"
            if is_fallen else
            f"Pessoa {STATUS_TEXT[status].lower()} a {msg.distance_m:.1f} m"
        )
        payload = {
            'event': event, 'person_id': track['id'], 'level': level,
            'safety_status': status, 'message': message,
            'is_fallen': bool(msg.is_fallen),
            'has_helmet': bool(msg.has_helmet), 'has_vest': bool(msg.has_vest),
            'violations': list(msg.violations),
            'distance_m': round(float(msg.distance_m), 2),
            'confidence': round(float(msg.confidence), 3),
            'map_frame': self.map_frame,
            'x': round(track['x'], 3), 'y': round(track['y'], 3),
            'angle_deg': round(float(msg.angle_deg), 1),
            'position_source': 'intel_realsense_depth',
            'marker': {
                'frame_id': self.map_frame, 'namespace': 'pessoas',
                'id': track['id'], 'x': round(track['x'], 3), 'y': round(track['y'], 3),
                'label': STATUS_TEXT[status], 'color': 'red' if is_fallen else 'orange',
            },
            'stamp': {'sec': msg.header.stamp.sec, 'nanosec': msg.header.stamp.nanosec},
        }
        evidence = self._nearest_evidence(msg.header.stamp)
        if evidence is not None:
            payload['evidence'] = {
                'format': evidence.format or 'jpeg',
                'stamp': {
                    'sec': evidence.header.stamp.sec,
                    'nanosec': evidence.header.stamp.nanosec,
                },
                'image_base64': base64.b64encode(bytes(evidence.data)).decode('ascii'),
            }
        else:
            payload['evidence'] = None
            self.get_logger().warn('Alerta emitido sem print: evidência sincronizada indisponível')
        self.alert_pub.publish(String(data=json.dumps(payload, ensure_ascii=False)))
        self.get_logger().warn(
            f"{level.upper()}: {message}; mapa=({track['x']:.2f}, {track['y']:.2f})"
        )

    def _markers(self, track, msg: PersonDetection, status: str) -> None:
        colors = {
            'fallen': (1.0, 0.0, 0.0), 'missing_both': (1.0, 0.3, 0.0),
            'missing_helmet': (1.0, 0.75, 0.0), 'missing_vest': (1.0, 0.75, 0.0),
            'compliant': (0.1, 0.8, 0.2),
        }
        r, g, b = colors.get(status, colors['compliant'])
        now = self.get_clock().now().to_msg()
        sphere = Marker()
        sphere.header.frame_id, sphere.header.stamp = self.map_frame, now
        sphere.ns, sphere.id = 'pessoas', track['id']*2
        sphere.type, sphere.action = Marker.SPHERE, Marker.ADD
        sphere.pose.position.x, sphere.pose.position.y, sphere.pose.position.z = track['x'], track['y'], 0.6
        sphere.pose.orientation.w = 1.0
        sphere.scale.x = sphere.scale.y = sphere.scale.z = 0.65
        sphere.color.r, sphere.color.g, sphere.color.b, sphere.color.a = r, g, b, 0.95
        text = Marker()
        text.header.frame_id, text.header.stamp = self.map_frame, now
        text.ns, text.id = 'pessoas_texto', track['id']*2+1
        text.type, text.action = Marker.TEXT_VIEW_FACING, Marker.ADD
        text.pose.position.x, text.pose.position.y, text.pose.position.z = track['x'], track['y'], 1.25
        text.pose.orientation.w = 1.0
        text.scale.z = 0.35
        text.color.r = text.color.g = text.color.b = text.color.a = 1.0
        text.text = f"Pessoa {track['id']} | {msg.distance_m:.1f} m | {STATUS_TEXT.get(status, status)}"
        if self.marker_lifetime > 0:
            lifetime = Duration(sec=int(self.marker_lifetime),
                                nanosec=int((self.marker_lifetime % 1)*1e9))
            sphere.lifetime = text.lifetime = lifetime
        self.marker_pub.publish(MarkerArray(markers=[sphere, text]))

    def _delete_markers(self, track_id: int) -> None:
        markers = []
        for namespace, marker_id in (('pessoas', track_id*2), ('pessoas_texto', track_id*2+1)):
            marker = Marker()
            marker.header.frame_id = self.map_frame
            marker.header.stamp = self.get_clock().now().to_msg()
            marker.ns, marker.id, marker.action = namespace, marker_id, Marker.DELETE
            markers.append(marker)
        self.marker_pub.publish(MarkerArray(markers=markers))

    def _expire(self) -> None:
        now = time.monotonic()
        kept = []
        for track in self.tracks:
            timeout = self.track_timeout if track['last_alert_status'] else self.candidate_timeout
            if now-track['last'] <= timeout:
                kept.append(track)
            else:
                self._delete_markers(track['id'])
        self.tracks = kept


def main(args=None) -> None:
    rclpy.init(args=args)
    node = AlertManager()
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
