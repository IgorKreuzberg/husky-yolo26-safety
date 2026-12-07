#!/usr/bin/env python3
"""YOLO RGB-D detector with explicit input-rate and output-bandwidth limits."""

import math
import time
from typing import Iterable

import cv2
import numpy as np
import rclpy
from cv_bridge import CvBridge
from husky_person_msgs.msg import PersonDetection
from message_filters import ApproximateTimeSynchronizer, Subscriber
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, CompressedImage, Image
from std_msgs.msg import String
from tf2_ros import Buffer, TransformException, TransformListener
from ultralytics import YOLO
from .safety_logic import combine_safety


def _normalise_namespace(value: str) -> str:
    value = value.strip()
    if not value:
        return ''
    return '/' + value.strip('/')


def _transform_point(point: np.ndarray, transform) -> np.ndarray:
    q = transform.transform.rotation
    x, y, z, w = q.x, q.y, q.z, q.w
    rotation = np.array([
        [1 - 2*y*y - 2*z*z, 2*x*y - 2*z*w, 2*x*z + 2*y*w],
        [2*x*y + 2*z*w, 1 - 2*x*x - 2*z*z, 2*y*z - 2*x*w],
        [2*x*z - 2*y*w, 2*y*z + 2*x*w, 1 - 2*x*x - 2*y*y],
    ])
    t = transform.transform.translation
    return rotation.dot(point) + np.array([t.x, t.y, t.z])


class PersonDetector(Node):
    def __init__(self) -> None:
        super().__init__('person_detector')
        defaults = {
            'robot_namespace': '/a200_1077',
            # Modelo YOLO26n exportado para OpenVINO FP16. O diretório precisa
            # conter best.xml, best.bin e metadata.yaml.
            'model_path': '/home/robot/models/best_openvino_model',
            'person_classes': ['person', 'pessoa'],
            'fallen_person_classes': ['fallen_person', 'person_fallen', 'pessoa_caida', 'pessoa caída'],
            'helmet_classes': ['helmet', 'capacete'],
            'vest_classes': ['vest', 'colete'],
            'confidence': 0.70,
            'inference_rate_hz': 5.0,
            'input_size': 640,
            'device': 'cpu',
            'max_detection_distance_m': 8.0,
            'depth_percentile': 30.0,
            'depth_roi_scale': 0.65,
            'ppe_min_containment': 0.50,
            'sync_slop_s': 0.08,
            'camera_frame': 'camera_0_link',
            'base_frame': 'base_link',
            'map_frame': 'map',
            'rgb_topic': 'sensors/camera_0/color/image',
            'depth_topic': 'sensors/camera_0/depth/image',
            'camera_info_topic': 'sensors/camera_0/color/camera_info',
            'debug_rate_hz': 2.0,
            'debug_width': 320,
            'debug_jpeg_quality': 40,
            'evidence_width': 640,
            'evidence_jpeg_quality': 70,
        }
        for name, value in defaults.items():
            self.declare_parameter(name, value)

        p = lambda name: self.get_parameter(name).value
        self.ns = _normalise_namespace(str(p('robot_namespace')))
        self.inference_period = 1.0 / max(float(p('inference_rate_hz')), 0.1)
        self.debug_period = 1.0 / max(float(p('debug_rate_hz')), 0.1)
        self.input_size = int(p('input_size'))
        self.confidence = float(p('confidence'))
        self.max_distance = float(p('max_detection_distance_m'))
        self.depth_percentile = float(p('depth_percentile'))
        self.depth_roi_scale = min(max(float(p('depth_roi_scale')), 0.1), 1.0)
        self.ppe_min_containment = min(max(float(p('ppe_min_containment')), 0.1), 1.0)
        self.camera_frame = str(p('camera_frame'))
        self.base_frame = str(p('base_frame'))
        self.map_frame = str(p('map_frame'))
        self.debug_width = int(p('debug_width'))
        self.debug_quality = int(p('debug_jpeg_quality'))
        self.evidence_width = int(p('evidence_width'))
        self.evidence_quality = int(p('evidence_jpeg_quality'))
        self.last_inference = 0.0
        self.last_debug = 0.0
        self.camera_info = None
        self.bridge = CvBridge()

        model_path = str(p('model_path'))
        self.get_logger().info(f'Carregando o modelo configurado: {model_path}')
        self.model = YOLO(model_path)
        names = self.model.names
        name_items = list(names.items() if hasattr(names, 'items') else enumerate(names))
        aliases = {
            'person': {str(n).lower() for n in p('person_classes')},
            'fallen': {str(n).lower() for n in p('fallen_person_classes')},
            'helmet': {str(n).lower() for n in p('helmet_classes')},
            'vest': {str(n).lower() for n in p('vest_classes')},
        }
        self.semantic_by_id = {}
        for class_id, class_name in name_items:
            normalised = str(class_name).lower().strip().replace(' ', '_')
            for semantic, options in aliases.items():
                normalised_options = {o.strip().replace(' ', '_') for o in options}
                if normalised in normalised_options:
                    self.semantic_by_id[int(class_id)] = semantic
                    break
        missing = [name for name in aliases if name not in self.semantic_by_id.values()]
        if missing:
            available = [str(name) for _, name in name_items]
            raise RuntimeError(
                f'Classes sem mapeamento no modelo: {missing}. Classes disponíveis: {available}. '
                'Ajuste os parâmetros *_classes no YAML.'
            )
        self.class_ids = sorted(self.semantic_by_id)

        def topic(name: str) -> str:
            value = str(p(name))
            return value if value.startswith('/') else f'{self.ns}/{value}'

        self.create_subscription(CameraInfo, topic('camera_info_topic'), self._camera_info, qos_profile_sensor_data)
        rgb = Subscriber(self, Image, topic('rgb_topic'), qos_profile=qos_profile_sensor_data)
        depth = Subscriber(self, Image, topic('depth_topic'), qos_profile=qos_profile_sensor_data)
        self.sync = ApproximateTimeSynchronizer(
            [rgb, depth], queue_size=3, slop=float(p('sync_slop_s'))
        )
        self.sync.registerCallback(self._images)

        self.tf_buffer = Buffer(cache_time=Duration(seconds=5.0))
        self.tf_listener = TransformListener(self.tf_buffer, self)
        self.detection_pub = self.create_publisher(
            PersonDetection, f'{self.ns}/person_detections', 10
        )
        self.debug_pub = self.create_publisher(
            CompressedImage, f'{self.ns}/person_detector/debug/compressed', 1
        )
        self.evidence_pub = self.create_publisher(
            CompressedImage, f'{self.ns}/person_detector/evidence/compressed', 10
        )
        self.stats_pub = self.create_publisher(String, f'{self.ns}/person_detector/stats', 10)
        self.device = str(p('device')).strip() or None
        self.frames_received = 0
        self.frames_processed = 0
        self.create_timer(5.0, self._publish_stats)

    def _camera_info(self, msg: CameraInfo) -> None:
        self.camera_info = msg

    def _publish_stats(self) -> None:
        msg = String()
        msg.data = (
            f'received={self.frames_received},processed={self.frames_processed},'
            f'target_hz={1.0 / self.inference_period:.2f},imgsz={self.input_size}'
        )
        self.stats_pub.publish(msg)
        self.frames_received = 0
        self.frames_processed = 0

    def _valid_depth(self, depth: np.ndarray, encoding: str, box: Iterable[float]):
        x1, y1, x2, y2 = box
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        half_w = max((x2 - x1) * self.depth_roi_scale / 2.0, 1.0)
        half_h = max((y2 - y1) * self.depth_roi_scale / 2.0, 1.0)
        xa, xb = max(0, int(cx-half_w)), min(depth.shape[1], int(cx+half_w))
        ya, yb = max(0, int(cy-half_h)), min(depth.shape[0], int(cy+half_h))
        roi = depth[ya:yb, xa:xb].astype(np.float32)
        if encoding.upper() in ('16UC1', 'MONO16'):
            roi *= 0.001
        valid = roi[np.isfinite(roi) & (roi > 0.15) & (roi <= self.max_distance)]
        if valid.size < 10:
            return None
        return float(np.percentile(valid, self.depth_percentile))

    def _semantic_detections(self, result):
        detections = []
        for box in result.boxes:
            class_id = int(box.cls[0])
            detections.append({
                'box': box.xyxy[0].cpu().tolist(),
                'confidence': float(box.conf[0]),
                'class_id': class_id,
                'class_name': str(self.model.names[class_id]),
                'semantic': self.semantic_by_id[class_id],
            })
        return combine_safety(detections, self.ppe_min_containment)

    def _images(self, rgb_msg: Image, depth_msg: Image) -> None:
        self.frames_received += 1
        now = time.monotonic()
        if self.camera_info is None or now - self.last_inference < self.inference_period:
            return
        self.last_inference = now
        self.frames_processed += 1
        try:
            rgb = self.bridge.imgmsg_to_cv2(rgb_msg, 'bgr8')
            depth = self.bridge.imgmsg_to_cv2(depth_msg, 'passthrough')
            kwargs = dict(source=rgb, conf=self.confidence, classes=self.class_ids,
                          imgsz=self.input_size, verbose=False)
            if self.device:
                kwargs['device'] = self.device
            result = self.model.predict(**kwargs)[0]
            subjects = self._semantic_detections(result)
            annotated = self._annotate_evidence(result.plot(), subjects)
            if subjects:
                self._publish_compressed(
                    annotated, rgb_msg, self.evidence_pub,
                    self.evidence_width, self.evidence_quality,
                )
            self._publish_detections(subjects, depth, depth_msg.encoding, rgb_msg)
            if now - self.last_debug >= self.debug_period:
                self.last_debug = now
                self._publish_compressed(
                    annotated, rgb_msg, self.debug_pub,
                    self.debug_width, self.debug_quality,
                )
        except Exception as exc:
            self.get_logger().error(f'Falha no frame RGB-D: {exc}', throttle_duration_sec=2.0)

    def _publish_detections(self, subjects, depth: np.ndarray, encoding: str, rgb_msg: Image) -> None:
        info = self.camera_info
        fx, fy, cx, cy = info.k[0], info.k[4], info.k[2], info.k[5]
        camera_frame = rgb_msg.header.frame_id or self.camera_frame
        try:
            tf_base = self.tf_buffer.lookup_transform(
                self.base_frame, camera_frame, rgb_msg.header.stamp, timeout=Duration(seconds=0.08)
            )
            tf_map = self.tf_buffer.lookup_transform(
                self.map_frame, camera_frame, rgb_msg.header.stamp, timeout=Duration(seconds=0.08)
            )
        except TransformException as exc:
            self.get_logger().warn(f'TF indisponível: {exc}', throttle_duration_sec=2.0)
            return

        for subject in subjects:
            xyxy = subject['box']
            z = self._valid_depth(depth, encoding, xyxy)
            if z is None:
                continue
            u = (xyxy[0] + xyxy[2]) / 2.0
            v = (xyxy[1] + xyxy[3]) / 2.0
            # Coordinates in the optical frame carried by sensor_msgs/Image: right, down, forward.
            point_camera = np.array([(u-cx)*z/fx, (v-cy)*z/fy, z])
            point_base = _transform_point(point_camera, tf_base)
            distance = float(math.hypot(point_base[0], point_base[1]))
            if distance > self.max_distance:
                continue
            point_map = _transform_point(point_camera, tf_map)
            msg = PersonDetection()
            msg.header = rgb_msg.header
            msg.header.frame_id = self.map_frame
            msg.confidence = subject['confidence']
            msg.distance_m = distance
            msg.angle_deg = float(math.degrees(math.atan2(point_base[1], point_base[0])))
            msg.position_base.x, msg.position_base.y, msg.position_base.z = map(float, point_base)
            msg.position_map.x, msg.position_map.y, msg.position_map.z = map(float, point_map)
            msg.class_name = subject['class_name']
            msg.is_fallen = subject['is_fallen']
            msg.has_helmet = subject['has_helmet']
            msg.has_vest = subject['has_vest']
            msg.safety_status = subject['safety_status']
            msg.violations = subject['violations']
            self.detection_pub.publish(msg)

    @staticmethod
    def _annotate_evidence(annotated: np.ndarray, subjects) -> np.ndarray:
        labels = {
            'fallen': 'ALERTA: PESSOA CAIDA',
            'missing_both': 'ALERTA: SEM CAPACETE E COLETE',
            'missing_helmet': 'ALERTA: SEM CAPACETE',
            'missing_vest': 'ALERTA: SEM COLETE',
            'compliant': 'EPIs OK',
        }
        colors = {
            'fallen': (0, 0, 255), 'missing_both': (0, 80, 255),
            'missing_helmet': (0, 220, 255), 'missing_vest': (0, 220, 255),
            'compliant': (0, 190, 0),
        }
        for subject in subjects:
            x1, y1, x2, y2 = (int(v) for v in subject['box'])
            status = subject['safety_status']
            color = colors[status]
            text = labels[status]
            cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 4)
            (text_w, text_h), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.65, 2)
            text_y = max(text_h + 8, y1 - 8)
            cv2.rectangle(annotated, (x1, text_y-text_h-8), (x1+text_w+8, text_y+4), color, -1)
            cv2.putText(annotated, text, (x1+4, text_y), cv2.FONT_HERSHEY_SIMPLEX,
                        0.65, (255, 255, 255), 2, cv2.LINE_AA)
        return annotated

    @staticmethod
    def _publish_compressed(annotated: np.ndarray, source: Image, publisher,
                            target_width: int, quality: int) -> None:
        h, w = annotated.shape[:2]
        if target_width > 0 and w > target_width:
            annotated = cv2.resize(
                annotated, (target_width, int(h*target_width/w)), interpolation=cv2.INTER_AREA
            )
        ok, encoded = cv2.imencode(
            '.jpg', annotated, [int(cv2.IMWRITE_JPEG_QUALITY), quality]
        )
        if ok:
            msg = CompressedImage()
            msg.header = source.header
            msg.format = 'jpeg'
            msg.data = encoded.tobytes()
            publisher.publish(msg)


def main(args=None) -> None:
    rclpy.init(args=args)
    node = PersonDetector()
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
