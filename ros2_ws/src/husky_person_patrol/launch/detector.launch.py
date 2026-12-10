from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node
import os


def generate_launch_description():
    config = os.path.join(
        get_package_share_directory('husky_person_patrol'),
        'config', 'husky_ginasio.yaml',
    )
    return LaunchDescription([
        Node(
            package='husky_person_patrol',
            executable='person_detector',
            name='person_detector',
            parameters=[config],
            output='screen',
        ),
    ])
