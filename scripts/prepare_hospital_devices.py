"""Generate Fortress links and command topics from the Siemens hospital description."""
import argparse
import copy
import json
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

import yaml

from prepare_hospital import ExternalGLTF, convert, write_meshes


MODEL = 'hospital_devices'
# The course GLB contains the same doors and CT scanner baked into its static
# mesh. Remove those subtrees before adding the articulated Siemens geometry.
BAKED_DEVICES = {*(f'Door_{i:02}' for i in range(1, 11)),
                 'SlidingDoor_01', 'SlidingDoor_02', 'NAEOTOM_Alpha'}


def add(parent, tag, value=None, **attributes):
    element = ET.SubElement(parent, tag, attributes)
    if value is not None:
        element.text = str(value)
    return element


def pose(parent, origin, **attributes):
    xyz = origin.get('xyz', '0 0 0')
    rpy = origin.get('rpy', '0 0 0')
    return add(parent, 'pose', f'{xyz} {rpy}', **attributes)


def make_link(model, source, placement, parent, assets, output):
    name = source.get('name')
    link = add(model, 'link', name=name)
    pose(link, placement, relative_to=parent)
    add(link, 'gravity', 'false')
    inertial = add(link, 'inertial')
    add(inertial, 'mass', 10)
    inertia = add(inertial, 'inertia')
    for axis in ('ixx', 'iyy', 'izz'):
        add(inertia, axis, 5)

    for kind in ('visual', 'collision'):
        geometry = source.find(kind)
        filename = Path(geometry.find('geometry/mesh').get('filename')).name
        relative = Path('devices') / name
        directory = output / relative
        if kind == 'visual':
            mesh = ExternalGLTF(assets / 'visual' / filename)
            write_meshes(mesh, mesh.primitives(), (0, 0, 0), directory)
            filename = 'hospital.obj'
        else:
            shutil.copyfile(assets / 'collision' / filename, directory / filename)
        element = add(link, kind, name=kind)
        pose(element, geometry.find('origin'))
        add(add(add(element, 'geometry'), 'mesh'), 'uri', f'hospital/{relative / filename}')
        if kind == 'collision':
            add(add(add(element, 'surface'), 'contact'), 'collide_bitmask', '0x02')


def prepare(glb, world, sensors, description):
    output = world.parent / 'hospital'
    report = convert(glb, output, excluded=BAKED_DEVICES)

    # The origin in Siemens' model is the corner of the floor. STI keeps its
    # established centre-origin and the existing robot and furniture placement.
    width, length = report['floor_size_m']
    offset = [-width / 2, -length / 2, 0]
    urdf = ET.fromstring(subprocess.check_output(
        ['xacro', str(description / 'urdf/hospital.urdf.xacro')]))
    links = {element.get('name'): element for element in urdf.findall('link')}
    tree = ET.parse(world)
    # One collision per tile of the static arena (see write_collision_tiles),
    # each a copy of the world's walls_and_equipment template.
    arena = tree.find(".//model[@name='hospital_arena']/link")
    template = arena.find("collision[@name='walls_and_equipment']")
    tiles = []
    for tile in report['collision_tiles']:
        collision = copy.deepcopy(template)
        collision.set('name', Path(tile).stem)
        collision.find('geometry/mesh/uri').text = f'hospital/{tile}'
        tiles.append(collision)
    position = list(arena).index(template)
    arena[position:position + 1] = tiles
    # Motor-driven fixtures overlap their frames and guide rails by design.
    # TIAGo and ordinary movable objects use the default mask and hit both.
    for collision in tree.findall(".//model[@name='hospital_arena']/link/collision"):
        surface = collision.find('surface')
        if surface is None:
            surface = add(collision, 'surface')
        add(add(surface, 'contact'), 'collide_bitmask', '0x01')
    model = add(tree.find('world'), 'model', name=MODEL)
    add(model, 'pose', f'{offset[0]} {offset[1]} {offset[2]} 0 0 0')
    add(model, 'link', name='base')
    anchor = add(model, 'joint', name='arena_anchor', type='fixed')
    add(anchor, 'parent', 'world')
    add(anchor, 'child', 'base')

    channels = yaml.safe_load(sensors.read_text())
    mimics = {}
    commanded = []
    for source in urdf.findall('joint'):
        name = source.get('name')
        child = source.find('child').get('link')
        if not (name.endswith(('_hinge', '_slide')) or child.startswith('ct_scanner_')):
            continue
        parent = source.find('parent').get('link')
        parent = 'base' if parent == 'world' else parent
        make_link(model, links[child], source.find('origin'), parent, description / 'meshes', output)
        kind = source.get('type')
        joint = add(model, 'joint', name=name, type=kind)
        add(joint, 'parent', parent)
        add(joint, 'child', child)
        if kind == 'fixed':
            continue
        limit = source.find('limit')
        axis = add(joint, 'axis')
        add(axis, 'xyz', source.find('axis').get('xyz'))
        bounds = add(axis, 'limit')
        # Leave clearance outside the commanded interval so tracking the
        # fully open/closed pose does not engage DART's hard-limit constraint.
        add(bounds, 'lower', float(limit.get('lower')) - 0.005)
        add(bounds, 'upper', float(limit.get('upper')) + 0.005)
        add(bounds, 'effort', '2000')
        mimic = source.find('mimic')
        if mimic is not None:
            mimics[name] = [mimic.get('joint'), float(mimic.get('multiplier')), float(mimic.get('offset'))]

        topic = f'/sti/hospital/joint/{name}/cmd_pos'
        commanded.append(name)
        plugin = add(model, 'plugin', filename='libignition-gazebo-joint-position-controller-system.so',
                     name='ignition::gazebo::systems::JointPositionController')
        add(plugin, 'joint_name', name)
        add(plugin, 'topic', topic)
        # Use force feedback. Fortress/DART velocity control can leave a
        # fixture pinned at its travel limit even after the target reverses.
        # The CT table reverses mid-scan without a dwell. Give the slide a
        # faster response to the wall-time targets when physics runs slowly.
        if name == 'ct_table_slide':
            proportional, derivative = 16000, 650
        elif kind == 'revolute':
            proportional, derivative = 2500, 225
        else:
            proportional, derivative = 2500, 400
        add(plugin, 'p_gain', proportional)
        add(plugin, 'i_gain', 0)
        add(plugin, 'd_gain', derivative)
        add(plugin, 'cmd_max', 2000)
        add(plugin, 'cmd_min', -2000)
        channels.append(dict(ros_topic_name=topic, gz_topic_name=topic,
                             ros_type_name='std_msgs/msg/Float64',
                             gz_type_name='ignition.msgs.Double', direction='ROS_TO_GZ'))

    states = add(model, 'plugin', filename='libignition-gazebo-joint-state-publisher-system.so',
                 name='ignition::gazebo::systems::JointStatePublisher')
    for name in commanded:
        add(states, 'joint_name', name)
    channels.append(dict(ros_topic_name='/sti/hospital/joint_states',
                         gz_topic_name=f'/world/hospital/model/{MODEL}/joint_state',
                         ros_type_name='sensor_msgs/msg/JointState',
                         gz_type_name='ignition.msgs.Model', direction='GZ_TO_ROS'))
    ET.indent(tree, space='  ')
    tree.write(world, encoding='utf-8', xml_declaration=True)
    (output / 'bridge.yaml').write_text(yaml.safe_dump(channels, sort_keys=False))
    (output / 'devices.json').write_text(json.dumps(
        dict(arena_offset=offset, joints=commanded, mimics=mimics), indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('glb', type=Path)
    parser.add_argument('world', type=Path)
    parser.add_argument('sensors', type=Path)
    parser.add_argument('description', type=Path)
    args = parser.parse_args()
    prepare(args.glb, args.world, args.sensors, args.description)
