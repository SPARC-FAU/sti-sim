from setuptools import setup

package_name = 'sti_examples'

setup(
    name=package_name,
    version='0.1.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    entry_points={
        'console_scripts': [
            'door_control = sti_examples.door_control:main',
            'keyboard_teleop = sti_examples.keyboard_teleop:main',
        ],
    },
)
