#!/usr/bin/env python3
"""Persistent store-and-forward bridge for alerts and patrol reports."""

import json
from pathlib import Path
import sqlite3
import time
import uuid

import paho.mqtt.client as mqtt
import rclpy
from rclpy.node import Node
from std_msgs.msg import String, UInt32


class MqttNotifier(Node):
    def __init__(self) -> None:
        super().__init__('mqtt_notifier')
        defaults = {
            'robot_namespace': '/a200_1077', 'broker_host': '127.0.0.1',
            'broker_port': 1883, 'person_mqtt_topic': 'husky/alerts/person',
            'patrol_mqtt_topic': 'husky/events/patrol',
            'status_mqtt_topic': 'husky/status',
            'client_id': 'husky-store-forward', 'qos': 1, 'retain': False,
            'username': '', 'password': '',
            'queue_db_path': '~/.ros/husky_person_patrol/outbox.sqlite3',
            'max_queue_messages': 2000, 'max_queue_bytes': 209715200,
            'flush_period_s': 0.5,
        }
        for name, value in defaults.items():
            self.declare_parameter(name, value)
        p = lambda n: self.get_parameter(n).value
        self.ns = '/' + str(p('robot_namespace')).strip('/')
        self.person_topic = str(p('person_mqtt_topic'))
        self.patrol_topic = str(p('patrol_mqtt_topic'))
        self.status_topic = str(p('status_mqtt_topic'))
        self.qos = int(p('qos'))
        self.retain = bool(p('retain'))
        self.max_queue = int(p('max_queue_messages'))
        self.max_queue_bytes = int(p('max_queue_bytes'))
        self.connected = False

        database_path = Path(str(p('queue_db_path'))).expanduser()
        database_path.parent.mkdir(parents=True, exist_ok=True)
        self.database = sqlite3.connect(str(database_path))
        self.database.execute('PRAGMA journal_mode=WAL')
        self.database.execute(
            'CREATE TABLE IF NOT EXISTS outbox ('
            'id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL, '
            'payload TEXT NOT NULL, created REAL NOT NULL)'
        )
        self.database.commit()

        self.queue_pub = self.create_publisher(UInt32, f'{self.ns}/mqtt_queue_depth', 10)
        self.create_subscription(String, f'{self.ns}/person_alerts', self._person_alert, 50)
        self.create_subscription(String, f'{self.ns}/patrol_events', self._patrol_event, 50)
        self.create_timer(float(p('flush_period_s')), self._flush_one)
        self.create_timer(2.0, self._publish_queue_depth)

        self.client = mqtt.Client(client_id=str(p('client_id')))
        username = str(p('username'))
        if username:
            self.client.username_pw_set(username, str(p('password')))
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.reconnect_delay_set(min_delay=1, max_delay=10)
        self.client.will_set(
            self.status_topic, json.dumps({'online': False}), qos=1, retain=True
        )
        self.client.connect_async(str(p('broker_host')), int(p('broker_port')), keepalive=20)
        self.client.loop_start()
        self.get_logger().info(f'Fila MQTT persistente: {database_path}')

    def _on_connect(self, client, userdata, flags, rc) -> None:
        self.connected = rc == 0
        if self.connected:
            self.client.publish(
                self.status_topic,
                json.dumps({'online': True, 'stamp_unix_s': round(time.time(), 3)}),
                qos=1, retain=True,
            )
            self.get_logger().info('Computador remoto/MQTT conectado; enviando fila acumulada')
        else:
            self.get_logger().error(f'Falha MQTT rc={rc}')

    def _on_disconnect(self, client, userdata, rc) -> None:
        self.connected = False
        self.get_logger().warn('Computador remoto offline; mensagens continuarão salvas no Husky')

    def _person_alert(self, msg: String) -> None:
        self._enqueue(self.person_topic, msg.data)

    def _patrol_event(self, msg: String) -> None:
        self._enqueue(self.patrol_topic, msg.data)

    def _enqueue(self, topic: str, raw_payload: str) -> None:
        try:
            payload = json.loads(raw_payload)
        except json.JSONDecodeError:
            payload = {'message': raw_payload}
        payload.setdefault('delivery_id', str(uuid.uuid4()))
        payload.setdefault('queued_at_unix_s', round(time.time(), 3))
        encoded = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
        self.database.execute(
            'INSERT INTO outbox(topic, payload, created) VALUES (?, ?, ?)',
            (topic, encoded, time.time()),
        )
        while True:
            count, size = self.database.execute(
                'SELECT COUNT(*), COALESCE(SUM(LENGTH(payload)), 0) FROM outbox'
            ).fetchone()
            if count <= self.max_queue and size <= self.max_queue_bytes:
                break
            self.database.execute('DELETE FROM outbox WHERE id = (SELECT MIN(id) FROM outbox)')
        self.database.commit()
        self._publish_queue_depth()

    def _flush_one(self) -> None:
        if not self.connected:
            return
        row = self.database.execute(
            'SELECT id, topic, payload FROM outbox ORDER BY id ASC LIMIT 1'
        ).fetchone()
        if row is None:
            return
        row_id, topic, payload = row
        try:
            result = self.client.publish(topic, payload.encode('utf-8'), qos=self.qos, retain=self.retain)
            if result.rc != mqtt.MQTT_ERR_SUCCESS:
                self.connected = False
                return
            result.wait_for_publish(timeout=1.0)
            if not result.is_published():
                return
        except (RuntimeError, ValueError, OSError) as exc:
            self.connected = False
            self.get_logger().warn(f'Envio adiado: {exc}', throttle_duration_sec=5.0)
            return
        self.database.execute('DELETE FROM outbox WHERE id = ?', (row_id,))
        self.database.commit()
        self._publish_queue_depth()

    def _publish_queue_depth(self) -> None:
        count = self.database.execute('SELECT COUNT(*) FROM outbox').fetchone()[0]
        self.queue_pub.publish(UInt32(data=int(count)))

    def destroy_node(self):
        if self.connected:
            try:
                self.client.publish(
                    self.status_topic, json.dumps({'online': False}), qos=1, retain=True
                ).wait_for_publish(timeout=1.0)
            except (RuntimeError, ValueError, OSError):
                pass
        self.client.loop_stop()
        self.client.disconnect()
        self.database.commit()
        self.database.close()
        return super().destroy_node()


def main(args=None) -> None:
    rclpy.init(args=args)
    node = MqttNotifier()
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
