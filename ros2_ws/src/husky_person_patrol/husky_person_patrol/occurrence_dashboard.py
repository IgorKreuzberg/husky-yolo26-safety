#!/usr/bin/env python3
"""Local MQTT-backed occurrence dashboard for the remote computer."""

import argparse
import base64
import json
from pathlib import Path
import queue
import sqlite3
import threading
import time
import uuid

from flask import Flask, Response, jsonify, request, send_from_directory, stream_with_context
try:
    import paho.mqtt.client as mqtt
except ImportError:
    mqtt = None
import yaml
try:
    from ament_index_python.packages import get_package_share_directory
except ImportError:
    get_package_share_directory = None
try:
    from waitress import serve
except ImportError:
    serve = None


class EventHub:
    def __init__(self):
        self._clients = set()
        self._lock = threading.Lock()

    def subscribe(self):
        client = queue.Queue(maxsize=50)
        with self._lock:
            self._clients.add(client)
        return client

    def unsubscribe(self, client):
        with self._lock:
            self._clients.discard(client)

    def publish(self, event):
        with self._lock:
            clients = list(self._clients)
        for client in clients:
            try:
                client.put_nowait(event)
            except queue.Full:
                try:
                    client.get_nowait()
                    client.put_nowait(event)
                except (queue.Empty, queue.Full):
                    pass


class OccurrenceStore:
    def __init__(self, database_path):
        path = Path(database_path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(path), check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.connection:
            self.connection.execute('PRAGMA journal_mode=WAL')
            self.connection.execute('''
                CREATE TABLE IF NOT EXISTS incidents (
                    delivery_id TEXT PRIMARY KEY,
                    received_at REAL NOT NULL,
                    event TEXT,
                    person_id INTEGER,
                    level TEXT,
                    safety_status TEXT,
                    message TEXT,
                    distance_m REAL,
                    x REAL,
                    y REAL,
                    angle_deg REAL,
                    confidence REAL,
                    map_frame TEXT,
                    violations TEXT,
                    evidence BLOB,
                    evidence_format TEXT,
                    acknowledged INTEGER NOT NULL DEFAULT 0,
                    acknowledged_at REAL,
                    metadata TEXT
                )
            ''')
            self.connection.execute('''
                CREATE TABLE IF NOT EXISTS patrol_events (
                    delivery_id TEXT PRIMARY KEY,
                    received_at REAL NOT NULL,
                    event TEXT,
                    cycle INTEGER,
                    returned_to_start INTEGER,
                    metadata TEXT
                )
            ''')

    @staticmethod
    def _id(payload):
        return str(payload.get('delivery_id') or uuid.uuid4())

    def save_incident(self, payload):
        evidence = payload.get('evidence') or {}
        encoded = evidence.get('image_base64')
        image = None
        if encoded:
            try:
                image = base64.b64decode(encoded, validate=True)
            except (ValueError, TypeError):
                image = None
        metadata = dict(payload)
        if metadata.get('evidence'):
            metadata['evidence'] = {k: v for k, v in metadata['evidence'].items() if k != 'image_base64'}
        delivery_id = self._id(payload)
        received_at = time.time()
        values = (
            delivery_id, received_at, payload.get('event'), payload.get('person_id'),
            payload.get('level'), payload.get('safety_status'), payload.get('message'),
            payload.get('distance_m'), payload.get('x'), payload.get('y'),
            payload.get('angle_deg'), payload.get('confidence'), payload.get('map_frame', 'map'),
            json.dumps(payload.get('violations', []), ensure_ascii=False), image,
            evidence.get('format', 'jpeg'), json.dumps(metadata, ensure_ascii=False),
        )
        with self.lock, self.connection:
            self.connection.execute('''
                INSERT OR IGNORE INTO incidents (
                    delivery_id, received_at, event, person_id, level, safety_status, message,
                    distance_m, x, y, angle_deg, confidence, map_frame, violations,
                    evidence, evidence_format, metadata
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', values)
            inserted = self.connection.execute('SELECT changes()').fetchone()[0] > 0
        return delivery_id, inserted

    def save_patrol(self, payload):
        delivery_id = self._id(payload)
        with self.lock, self.connection:
            self.connection.execute('''
                INSERT OR IGNORE INTO patrol_events
                (delivery_id, received_at, event, cycle, returned_to_start, metadata)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (
                delivery_id, time.time(), payload.get('event'), payload.get('cycle'),
                int(bool(payload.get('returned_to_start'))), json.dumps(payload, ensure_ascii=False),
            ))
        return delivery_id

    @staticmethod
    def _incident(row):
        metadata = json.loads(row['metadata'] or '{}')
        return {
            'delivery_id': row['delivery_id'], 'received_at': row['received_at'],
            'event': row['event'], 'person_id': row['person_id'], 'level': row['level'],
            'safety_status': row['safety_status'], 'message': row['message'],
            'distance_m': row['distance_m'], 'x': row['x'], 'y': row['y'],
            'angle_deg': row['angle_deg'], 'confidence': row['confidence'],
            'map_frame': row['map_frame'], 'violations': json.loads(row['violations'] or '[]'),
            'has_helmet': metadata.get('has_helmet'), 'has_vest': metadata.get('has_vest'),
            'is_fallen': metadata.get('is_fallen'),
            'has_evidence': row['evidence'] is not None,
            'acknowledged': bool(row['acknowledged']),
            'acknowledged_at': row['acknowledged_at'],
        }

    def incidents(self, limit=100):
        with self.lock:
            rows = self.connection.execute(
                'SELECT * FROM incidents ORDER BY received_at DESC LIMIT ?', (limit,)
            ).fetchall()
        return [self._incident(row) for row in rows]

    def incident(self, delivery_id):
        with self.lock:
            row = self.connection.execute(
                'SELECT * FROM incidents WHERE delivery_id = ?', (delivery_id,)
            ).fetchone()
        return self._incident(row) if row else None

    def image(self, delivery_id):
        with self.lock:
            row = self.connection.execute(
                'SELECT evidence, evidence_format FROM incidents WHERE delivery_id = ?',
                (delivery_id,),
            ).fetchone()
        return (row['evidence'], row['evidence_format']) if row and row['evidence'] else (None, None)

    def acknowledge(self, delivery_id):
        now = time.time()
        with self.lock, self.connection:
            self.connection.execute(
                'UPDATE incidents SET acknowledged = 1, acknowledged_at = ? WHERE delivery_id = ?',
                (now, delivery_id),
            )
            changed = self.connection.execute('SELECT changes()').fetchone()[0] > 0
        return changed

    def stats(self):
        with self.lock:
            total, pending, critical = self.connection.execute('''
                SELECT COUNT(*),
                    SUM(CASE WHEN acknowledged = 0 THEN 1 ELSE 0 END),
                    SUM(CASE WHEN level = 'critical' THEN 1 ELSE 0 END)
                FROM incidents
            ''').fetchone()
            patrol = self.connection.execute(
                "SELECT metadata FROM patrol_events WHERE event = 'patrol_cycle_completed' "
                'ORDER BY received_at DESC LIMIT 1'
            ).fetchone()
        return {
            'total': int(total or 0), 'pending': int(pending or 0),
            'critical': int(critical or 0),
            'last_patrol': json.loads(patrol['metadata']) if patrol else None,
        }


class DashboardRuntime:
    def __init__(self, config):
        self.config = config
        self.store = OccurrenceStore(config['database_path'])
        self.events = EventHub()
        self.broker_connected = False
        self.husky_online = False
        if mqtt is None:
            self.client = None
            return
        self.client = mqtt.Client(client_id=config['client_id'])
        if config.get('username'):
            self.client.username_pw_set(config['username'], config.get('password', ''))
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=10)

    def start(self):
        if self.client is None:
            print('AVISO: paho-mqtt não instalado; painel iniciado sem conexão MQTT.')
            return
        self.client.connect_async(self.config['broker_host'], int(self.config['broker_port']), 20)
        self.client.loop_start()

    def _status_event(self):
        return {
            'kind': 'connection', 'connected': self.husky_online,
            'broker_connected': self.broker_connected, **self.store.stats(),
        }

    def _on_connect(self, client, userdata, flags, rc):
        self.broker_connected = rc == 0
        if self.broker_connected:
            client.subscribe([
                (self.config['person_mqtt_topic'], 1),
                (self.config['patrol_mqtt_topic'], 1),
                (self.config['status_mqtt_topic'], 1),
            ])
        self.events.publish(self._status_event())

    def _on_disconnect(self, client, userdata, rc):
        self.broker_connected = False
        self.husky_online = False
        self.events.publish(self._status_event())

    def _on_message(self, client, userdata, message):
        try:
            payload = json.loads(message.payload.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        if message.topic == self.config['status_mqtt_topic']:
            self.husky_online = bool(payload.get('online'))
            self.events.publish(self._status_event())
        elif message.topic == self.config['person_mqtt_topic']:
            delivery_id, inserted = self.store.save_incident(payload)
            if inserted:
                incident = self.store.incident(delivery_id)
                self.events.publish({'kind': 'incident', 'incident': incident, **self.store.stats()})
        elif message.topic == self.config['patrol_mqtt_topic']:
            self.store.save_patrol(payload)
            self.events.publish({'kind': 'patrol', 'patrol': payload, **self.store.stats()})


def load_config(path):
    raw = yaml.safe_load(Path(path).expanduser().read_text(encoding='utf-8')) or {}
    return raw.get('dashboard', raw)


def package_share():
    if get_package_share_directory is not None:
        try:
            return Path(get_package_share_directory('husky_person_patrol'))
        except Exception:
            pass
    return Path(__file__).resolve().parents[1]


def build_app(runtime, assets):
    app = Flask(__name__, static_folder=None)

    @app.get('/')
    def index():
        return send_from_directory(assets, 'index.html')

    @app.get('/assets/<path:filename>')
    def asset(filename):
        return send_from_directory(assets, filename)

    @app.get('/api/status')
    def status():
        return jsonify({
            'connected': runtime.husky_online,
            'broker_connected': runtime.broker_connected,
            **runtime.store.stats(),
        })

    @app.get('/api/incidents')
    def incidents():
        limit = max(1, min(int(request.args.get('limit', 100)), 500))
        return jsonify(runtime.store.incidents(limit))

    @app.get('/api/incidents/<delivery_id>/image')
    def image(delivery_id):
        data, image_format = runtime.store.image(delivery_id)
        if data is None:
            return Response(status=404)
        mime = 'image/png' if 'png' in (image_format or '').lower() else 'image/jpeg'
        return Response(data, mimetype=mime, headers={'Cache-Control': 'private, max-age=86400'})

    @app.post('/api/incidents/<delivery_id>/ack')
    def acknowledge(delivery_id):
        if not runtime.store.acknowledge(delivery_id):
            return jsonify({'ok': False}), 404
        incident = runtime.store.incident(delivery_id)
        runtime.events.publish({'kind': 'acknowledged', 'incident': incident, **runtime.store.stats()})
        return jsonify({'ok': True, 'incident': incident})

    @app.get('/api/events')
    def events():
        client = runtime.events.subscribe()

        @stream_with_context
        def stream():
            try:
                yield f"data: {json.dumps(runtime._status_event())}\n\n"
                while True:
                    try:
                        event = client.get(timeout=15)
                        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                    except queue.Empty:
                        yield ': heartbeat\n\n'
            finally:
                runtime.events.unsubscribe(client)

        return Response(stream(), mimetype='text/event-stream', headers={
            'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no',
        })

    return app


def main():
    parser = argparse.ArgumentParser(description='Painel local de ocorrências do Husky')
    share = package_share()
    default_config = share / 'config' / 'dashboard.yaml'
    parser.add_argument('--config', default=str(default_config))
    args = parser.parse_args()
    config = load_config(args.config)
    assets = share / 'dashboard'
    runtime = DashboardRuntime(config)
    runtime.start()
    print(f"Painel Husky: http://{config['host']}:{config['port']}")
    app = build_app(runtime, assets)
    if serve is not None:
        serve(app, host=config['host'], port=int(config['port']), threads=8)
    else:
        app.run(host=config['host'], port=int(config['port']), threaded=True, use_reloader=False)


if __name__ == '__main__':
    main()

