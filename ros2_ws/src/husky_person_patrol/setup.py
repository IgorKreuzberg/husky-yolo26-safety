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
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Igor Felipe Kreuzberg',
    maintainer_email='IgorKreuzberg@users.noreply.github.com',
    description='Detecção visual de pessoas e equipamentos de proteção no Husky A200.',
    license='Apache-2.0',
    extras_require={'test': ['pytest']},
    entry_points={'console_scripts': [
        'person_detector = husky_person_patrol.person_detector:main',
    ]},
)

