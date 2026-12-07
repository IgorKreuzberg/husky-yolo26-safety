import os
from glob import glob
from setuptools import find_packages, setup

package_name = 'husky_person_patrol'

setup(
    name=package_name,
    version='0.1.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'launch'), glob('launch/*')),
        (os.path.join('share', package_name, 'config'), glob('config/*')),
        (os.path.join('share', package_name, 'maps'), glob('maps/*')),
        (os.path.join('share', package_name, 'rviz'), glob('rviz/*')),
        (os.path.join('share', package_name, 'scripts'), glob('scripts/*')),
        (os.path.join('share', package_name, 'dashboard'), glob('dashboard/*')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Equipe Husky',
    maintainer_email='robotica@example.com',
    description='Detecção, alerta remoto, markers e ronda por waypoints no Husky.',
    license='Apache-2.0',
    extras_require={'test': ['pytest']},
    entry_points={'console_scripts': [
        'person_detector = husky_person_patrol.person_detector:main',
        'alert_manager = husky_person_patrol.alert_manager:main',
        'mqtt_notifier = husky_person_patrol.mqtt_notifier:main',
        'waypoint_patrol = husky_person_patrol.waypoint_patrol:main',
        'remote_monitor = husky_person_patrol.remote_monitor:main',
        'occurrence_dashboard = husky_person_patrol.occurrence_dashboard:main',
    ]},
)

