#!/usr/bin/env python3
"""Detect people and protective equipment in the Husky camera image."""

import time

import cv2
import rclpy
from cv_bridge import CvBridge
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CompressedImage, Image
from ultralytics import YOLO

from .safety_logic import combine_safety


class PersonDetector(Node):
    def __init__(self) -> None:
        super().__init__('person_detector')
        defaults = {
            'robot_namespace': '/a200_1077',
            'model_path': '/home/robot/models/best_openvino_model',
            'rgb_topic': 'sensors/camera_0/color/image',
            'confidence': 0.70,
            'input_size': 640,
            'device': 'cpu',
            'inference_rate_hz': 5.0,
            'output_rate_hz': 2.0,
            'output_width': 640,
            'jpeg_quality': 70,
            'ppe_min_containment': 0.50,
        }
        for name, value in defaults.items():
            self.declare_parameter(name, value)
        param = lambda name: self.get_parameter(name).value

        self.namespace = '/' + str(param('robot_namespace')).strip('/')
        self.confidence = float(param('confidence'))
        self.input_size = int(param('input_size'))
        self.device = str(param('device'))
        self.inference_period = 1.0 / max(float(param('inference_rate_hz')), 0.1)
        self.output_period = 1.0 / max(float(param('output_rate_hz')), 0.1)
        self.output_width = int(param('output_width'))
        self.jpeg_quality = int(param('jpeg_quality'))
        self.ppe_min_containment = float(param('ppe_min_containment'))
        self.last_inference = 0.0
        self.last_output = 0.0
        self.bridge = CvBridge()

        self.model = YOLO(str(param('model_path')))
        aliases = {
            'person': 'person', 'pessoa': 'person',
            'fallen_person': 'fallen', 'person_fallen': 'fallen',
            'helmet': 'helmet', 'capacete': 'helmet',
            'vest': 'vest', 'colete': 'vest',
        }
        names = self.model.names
        name_items = names.items() if hasattr(names, 'items') else enumerate(names)
        self.semantic_by_id = {
            int(class_id): aliases[str(name).strip().lower().replace(' ', '_')]
            for class_id, name in name_items
            if str(name).strip().lower().replace(' ', '_') in aliases
        }
        if set(self.semantic_by_id.values()) != {'person', 'fallen', 'helmet', 'vest'}:
            raise RuntimeError(f'O modelo não contém as quatro classes esperadas: {names}')

        rgb_topic = str(param('rgb_topic'))
        if not rgb_topic.startswith('/'):
            rgb_topic = f'{self.namespace}/{rgb_topic}'
        self.create_subscription(Image, rgb_topic, self._image, qos_profile_sensor_data)
        self.image_pub = self.create_publisher(
            CompressedImage, f'{self.namespace}/person_detector/debug/compressed', 10
        )

    def _image(self, msg: Image) -> None:
        now = time.monotonic()
        if now - self.last_inference < self.inference_period:
            return
        self.last_inference = now
        try:
            frame = self.bridge.imgmsg_to_cv2(msg, 'bgr8')
            result = self.model.predict(
                source=frame, conf=self.confidence, classes=list(self.semantic_by_id),
                imgsz=self.input_size, device=self.device, verbose=False,
            )[0]
            detections = [
                {
                    'box': box.xyxy[0].cpu().tolist(),
                    'semantic': self.semantic_by_id[int(box.cls[0])],
                }
                for box in result.boxes
            ]
            subjects = combine_safety(detections, self.ppe_min_containment)
            if now - self.last_output < self.output_period:
                return
            self.last_output = now
            annotated = self._annotate(result.plot(), subjects)
            self._publish_image(annotated, msg)
        except Exception as exc:
            self.get_logger().error(f'Falha ao processar a imagem: {exc}', throttle_duration_sec=2.0)

    @staticmethod
    def _annotate(frame, subjects):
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
            x1, y1, x2, y2 = (int(value) for value in subject['box'])
            status = subject['safety_status']
            color, label = colors[status], labels[status]
            cv2.rectangle(frame, (x1, y1), (x2, y2), color, 4)
            (width, height), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.65, 2)
            text_y = max(height + 8, y1 - 8)
            cv2.rectangle(frame, (x1, text_y-height-8), (x1+width+8, text_y+4), color, -1)
            cv2.putText(frame, label, (x1+4, text_y), cv2.FONT_HERSHEY_SIMPLEX,
                        0.65, (255, 255, 255), 2, cv2.LINE_AA)
        return frame

    def _publish_image(self, frame, source: Image) -> None:
        height, width = frame.shape[:2]
        if self.output_width > 0 and width > self.output_width:
            frame = cv2.resize(
                frame, (self.output_width, int(height*self.output_width/width)),
                interpolation=cv2.INTER_AREA,
            )
        ok, encoded = cv2.imencode(
            '.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), self.jpeg_quality]
        )
        if ok:
            output = CompressedImage()
            output.header = source.header
            output.format = 'jpeg'
            output.data = encoded.tobytes()
            self.image_pub.publish(output)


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
