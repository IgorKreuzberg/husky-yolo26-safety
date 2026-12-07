from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory
import os


def generate_launch_description():
    share = get_package_share_directory('husky_person_patrol')
    config_default = os.path.join(share, 'config', 'husky_ginasio.yaml')
    waypoint_default = os.path.join(share, 'config', 'ginasio_waypoints.yaml')
    rviz_default = os.path.join(share, 'rviz', 'ginasio.rviz')
    config = LaunchConfiguration('config_file')
    use_sim_time = LaunchConfiguration('use_sim_time')
    model = LaunchConfiguration('model_path')
    waypoints = LaunchConfiguration('waypoints_file')
    map_yaml = LaunchConfiguration('map_yaml')
    start_patrol = LaunchConfiguration('start_patrol')

    common = {'use_sim_time': use_sim_time}
    return LaunchDescription([
        DeclareLaunchArgument('config_file', default_value=config_default),
        DeclareLaunchArgument('use_sim_time', default_value='false'),
        DeclareLaunchArgument(
            'model_path', default_value='/home/robot/models/best_openvino_model'
        ),
        DeclareLaunchArgument('waypoints_file', default_value=waypoint_default),
        DeclareLaunchArgument('enable_mqtt', default_value='true'),
        DeclareLaunchArgument('start_patrol', default_value='false'),
        DeclareLaunchArgument('start_rviz', default_value='false'),
        DeclareLaunchArgument('start_map_server', default_value='false'),
        DeclareLaunchArgument(
            'map_yaml', default_value='/home/robot/maps/mapa_ginasio.yaml'
        ),
        Node(package='nav2_map_server', executable='map_server', name='map_server',
             condition=IfCondition(LaunchConfiguration('start_map_server')),
             parameters=[common, {'yaml_filename': map_yaml}]),
        Node(package='nav2_lifecycle_manager', executable='lifecycle_manager',
             name='lifecycle_manager_ginasio_map',
             condition=IfCondition(LaunchConfiguration('start_map_server')),
             parameters=[common, {'autostart': True, 'node_names': ['map_server']}]),
        Node(package='husky_person_patrol', executable='person_detector', name='person_detector',
             output='screen', respawn=True, respawn_delay=2.0,
             parameters=[config, common, {'model_path': model}]),
        Node(package='husky_person_patrol', executable='alert_manager', name='alert_manager',
             output='screen', respawn=True, respawn_delay=2.0, parameters=[config, common]),
        Node(package='husky_person_patrol', executable='waypoint_patrol', name='waypoint_patrol',
             output='screen', respawn=True, respawn_delay=2.0,
             parameters=[config, common, {
                 'waypoints_file': waypoints, 'autostart': start_patrol,
             }]),
        Node(package='husky_person_patrol', executable='mqtt_notifier', name='mqtt_notifier',
             output='screen', respawn=True, respawn_delay=2.0,
             condition=IfCondition(LaunchConfiguration('enable_mqtt')),
             parameters=[config, common]),
        Node(package='rviz2', executable='rviz2', name='rviz2_ginasio', output='screen',
             condition=IfCondition(LaunchConfiguration('start_rviz')),
             arguments=['-d', rviz_default], parameters=[common]),
    ])
