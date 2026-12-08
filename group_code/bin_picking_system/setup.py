from setuptools import find_packages, setup

package_name = 'bin_picking_system'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='troel',
    maintainer_email='troel@todo.todo',
    description='TODO: Package description',
    license='TODO: License declaration',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
        'lidar_scan_node = bin_picking_system.lidar_scan_node:main',
        'sensor_serial_node = bin_picking_system.sensor_serial_node:main',
        'ur5_script_sender = bin_picking_system.ur5_script_sender:main',
        'robot_coordinator = bin_picking_system.robot_coordinator:main',
        ],
    },
)
