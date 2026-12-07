#!/usr/bin/env python3
"""MQTT receiver for the remote computer: alert, evidence image and RViz marker."""

import base64
import json
from pathlib import Path
import re

import paho.mqtt.client as mqtt
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import String
from visualization_msgs.msg import Marker, MarkerArray


class RemoteMonitor(Node):
    def __init__(self) -> None:
        super().__init__('remote_monitor')
        defaults = {
            'broker_host': '127.0.0.1', 'broker_port': 1883,
            'person_mqtt_topic': 'husky/alerts/person',
            'patrol_mqtt_topic': 'husky/events/patrol',
            'client_id': 'husky-remote-monitor', 'username': '', 'password': '',
            'map_frame': 'map', 'save_directory': '~/husky_incidents',
        }
        for name, value in defaults.items():
            self.declare_parameter(name, value)
        p = lambda n: self.get_parameter(n).value
        self.person_topic = str(p('person_mqtt_topic'))
        self.patrol_topic = str(p('patrol_mqtt_topic'))
        self.map_frame = str(p('map_frame'))
        self.save_directory = Path(str(p('save_directory'))).expanduser()
        self.save_directory.mkdir(parents=True, exist_ok=True)

        qos = QoSProfile(depth=20, reliability=ReliabilityPolicy.RELIABLE,
                         durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.alert_pub = self.create_publisher(String, '/husky_remote/alerts', qos)
        self.patrol_pub = self.create_publisher(String, '/husky_remote/patrol_events', qos)
        self.marker_pub = self.create_publisher(MarkerArray, '/husky_remote/person_markers', qos)
        self.image_pub = self.create_publisher(
            CompressedImage, '/husky_remote/incident_image/compressed', 10
        )

        self.client = mqtt.Client(client_id=str(p('client_id')))
        username = str(p('username'))
        if username:
            self.client.username_pw_set(username, str(p('password')))
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.on_disconnect = self._on_disconnect
        self.client.reconnect_delay_set(min_delay=1, max_delay=10)
        self.client.connect_async(str(p('broker_host')), int(p('broker_port')), keepalive=20)
        self.client.loop_start()
        self.get_logger().info(f'Prints serão salvos em: {self.save_directory}')

    def _on_connect(self, client, userdata, flags, rc) -> None:
        if rc == 0:
            client.subscribe([(self.person_topic, 1), (self.patrol_topic, 1)])
            self.get_logger().info('Monitor remoto conectado ao MQTT')
        else:
            self.get_logger().error(f'Falha MQTT no monitor remoto: rc={rc}')

    def _on_disconnect(self, client, userdata, rc) -> None:
        self.get_logger().warn(f'Monitor remoto desconectado: rc={rc}')

    def _on_message(self, client, userdata, mqtt_msg) -> None:
        try:
            raw = mqtt_msg.payload.decode('utf-8')
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self.get_logger().error(f'Mensagem MQTT inválida: {exc}')
            return
        if mqtt_msg.topic == self.person_topic:
            self._person_alert(raw, payload)
        elif mqtt_msg.topic == self.patrol_topic:
            self.patrol_pub.publish(String(data=raw))
            self.get_logger().info(
                f"Ronda: {payload.get('event')} | ciclo={payload.get('cycle', '?')} | "
                f"retornou={payload.get('returned_to_start', False)}"
            )

    def _person_alert(self, raw: str, payload: dict) -> None:
        self.alert_pub.publish(String(data=raw))
        self._publish_marker(payload)
        saved = self._publish_and_save_evidence(payload)
        self.get_logger().warn(
            f"ALERTA REMOTO: {payload.get('message', payload.get('safety_status'))} | "
            f"map=({payload.get('x')}, {payload.get('y')}) | print={saved or 'indisponível'}"
        )
        print('\a', end='', flush=True)

    def _publish_marker(self, payload: dict) -> None:
        marker_data = payload.get('marker') or {}
        track_id = int(marker_data.get('id', payload.get('person_id', 0)))
        status = str(payload.get('safety_status', 'alert'))
        stamp = self.get_clock().now().to_msg()
        sphere = Marker()
        sphere.header.frame_id = str(marker_data.get('frame_id', self.map_frame))
        sphere.header.stamp = stamp
        sphere.ns, sphere.id = 'remote_incidents', track_id*2
        sphere.type, sphere.action = Marker.SPHERE, Marker.ADD
        sphere.pose.position.x = float(payload.get('x', 0.0))
        sphere.pose.position.y = float(payload.get('y', 0.0))
        sphere.pose.position.z = 0.6
        sphere.pose.orientation.w = 1.0
        sphere.scale.x = sphere.scale.y = sphere.scale.z = 0.75
        if status == 'fallen':
            sphere.color.r, sphere.color.g, sphere.color.b = 1.0, 0.0, 0.0
        else:
            sphere.color.r, sphere.color.g, sphere.color.b = 1.0, 0.45, 0.0
        sphere.color.a = 1.0
        label = Marker()
        label.header.frame_id, label.header.stamp = sphere.header.frame_id, stamp
        label.ns, label.id = 'remote_incident_labels', track_id*2+1
        label.type, label.action = Marker.TEXT_VIEW_FACING, Marker.ADD
        label.pose.position.x, label.pose.position.y = sphere.pose.position.x, sphere.pose.position.y
        label.pose.position.z, label.pose.orientation.w = 1.3, 1.0
        label.scale.z = 0.4
        label.color.r = label.color.g = label.color.b = label.color.a = 1.0
        label.text = f"Pessoa {track_id}: {marker_data.get('label', status)} | {payload.get('distance_m')} m"
        self.marker_pub.publish(MarkerArray(markers=[sphere, label]))

    def _publish_and_save_evidence(self, payload: dict):
        evidence = payload.get('evidence')
        if not evidence or not evidence.get('image_base64'):
            return None
        try:
            image_bytes = base64.b64decode(evidence['image_base64'], validate=True)
        except (ValueError, TypeError):
            return None
        msg = CompressedImage()
        stamp_data = evidence.get('stamp') or payload.get('stamp') or {}
        msg.header.stamp.sec = int(stamp_data.get('sec', 0))
        msg.header.stamp.nanosec = int(stamp_data.get('nanosec', 0))
        msg.format = str(evidence.get('format', 'jpeg'))
        msg.data = image_bytes
        self.image_pub.publish(msg)
        safe_status = re.sub(r'[^a-zA-Z0-9_-]+', '_', str(payload.get('safety_status', 'alert')))
        filename = (
            f"{int(stamp_data.get('sec', 0))}_pessoa_{payload.get('person_id', 0)}_"
            f"{safe_status}.jpg"
        )
        path = self.save_directory / filename
        path.write_bytes(image_bytes)
        return str(path)

    def destroy_node(self):
        self.client.loop_stop()
        self.client.disconnect()
        return super().destroy_node()


def main(args=None) -> None:
    rclpy.init(args=args)
    node = RemoteMonitor()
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

