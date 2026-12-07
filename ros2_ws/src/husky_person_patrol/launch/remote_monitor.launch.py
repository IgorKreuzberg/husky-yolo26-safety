from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory
import os


def generate_launch_description():
    share = get_package_share_directory('husky_person_patrol')
    config = LaunchConfiguration('config_file')
    dashboard_config = LaunchConfiguration('dashboard_config')
    map_yaml = LaunchConfiguration('map_yaml')
    rviz_config = os.path.join(share, 'rviz', 'remote_monitor.rviz')
    return LaunchDescription([
        DeclareLaunchArgument(
            'config_file', default_value=os.path.join(share, 'config', 'remote_monitor.yaml')
        ),
        DeclareLaunchArgument('start_rviz', default_value='true'),
        DeclareLaunchArgument('start_dashboard', default_value='true'),
        DeclareLaunchArgument(
            'dashboard_config', default_value=os.path.join(share, 'config', 'dashboard.yaml')
        ),
        DeclareLaunchArgument('start_map_server', default_value='false'),
        DeclareLaunchArgument(
            'map_yaml', default_value='/home/robot/maps/mapa_ginasio.yaml'
        ),
        Node(package='nav2_map_server', executable='map_server', name='remote_map_server',
             condition=IfCondition(LaunchConfiguration('start_map_server')),
             parameters=[{'yaml_filename': map_yaml}]),
        Node(package='nav2_lifecycle_manager', executable='lifecycle_manager',
             name='remote_map_lifecycle',
             condition=IfCondition(LaunchConfiguration('start_map_server')),
             parameters=[{'autostart': True, 'node_names': ['remote_map_server']}]),
        Node(package='husky_person_patrol', executable='remote_monitor', name='remote_monitor',
             output='screen', respawn=True, respawn_delay=2.0, parameters=[config]),
        Node(package='rviz2', executable='rviz2', name='rviz2_remote', output='screen',
             condition=IfCondition(LaunchConfiguration('start_rviz')),
             arguments=['-d', rviz_config]),
        ExecuteProcess(
            cmd=['ros2', 'run', 'husky_person_patrol', 'occurrence_dashboard',
                 '--config', dashboard_config],
            condition=IfCondition(LaunchConfiguration('start_dashboard')),
            output='screen', respawn=True, respawn_delay=2.0,
        ),
    ])
