"""Straight 3->2->3 corridor; two through-lane centerlines stay continuous."""
import random
import subprocess
from xml.etree import ElementTree as ET

from experiments import native_sumo as n
from policy import RoadView

EDGES = (('up', 0, 1450, 3), ('neck', 1450, 2250, 2), ('out', 2250, 3250, 3))


def visible_road(edge_name, x):
    i = next(i for i, edge in enumerate(EDGES) if edge[0] == edge_name)
    _, _, end, lanes = EDGES[i]
    if i + 1 < len(EDGES) and 0 <= end-x <= 200:
        following = EDGES[i+1][3]
        return RoadView(lanes, end if following < lanes else None, end-x if following > lanes else None)
    return RoadView(lanes, None, None)


def build(directory):
    nodes, edges, links = (ET.Element(tag) for tag in ('nodes', 'edges', 'connections'))
    for i, x in enumerate([e[1] for e in EDGES] + [EDGES[-1][2]]):
        ET.SubElement(nodes, 'node', id=f'n{i}', x=str(x), y='0', type='priority', radius='0')
    for i, (name, x0, x1, count) in enumerate(EDGES):
        e = ET.SubElement(edges, 'edge', {'id': name, 'from': f'n{i}', 'to': f'n{i+1}',
                          'speed':'33.3', 'width':'3.3', 'spreadType':'center', 'numLanes':str(count),
                          'length':str(x1-x0)})
        for lane in range(count):
            y = (lane+.5)*n.LANE_WIDTH
            ET.SubElement(e, 'lane', index=str(lane), shape=f'{x0},{y} {x1},{y}', width='3.3')
        if i:
            for j in range(min(count, EDGES[i-1][3])):
                ET.SubElement(links, 'connection', {'from':EDGES[i-1][0], 'to':name,
                              'fromLane':str(j), 'toLane':str(j)})
    for name, root in [('nodes', nodes), ('edges', edges), ('connections', links)]:
        n._write_xml(directory / (name+'.xml'), root)
    output = directory / 'corridor.net.xml'
    cmd = [n.binary('netconvert'), '-n', 'nodes.xml', '-e', 'edges.xml', '-x', 'connections.xml',
           '-o', output.name, '--no-internal-links', '--offset.disable-normalization',
           '--junctions.corner-detail', '0']
    subprocess.run(cmd, cwd=directory, capture_output=True, check=True, timeout=60, env=n.tool_env())
    root = ET.parse(output)
    # Reject netconvert's auto-generated branching or invisible coordinate jumps.
    actual = {(v.get('from'),v.get('to'),int(v.get('fromLane')),int(v.get('toLane')))
              for v in root.findall('connection')}
    expected = {(a,b,j,j) for a,b in [('up','neck'),('neck','out')] for j in range(2)}
    if actual != expected:
        raise ValueError(f'unexpected physical connectors: {actual}')
    for name, x0, x1, count in EDGES:
        lanes = root.findall(f"./edge[@id='{name}']/lane")
        assert len(lanes) == count
        for lane in lanes:
            y = (int(lane.get('index')) + .5) * n.LANE_WIDTH
            points = [tuple(map(float, pos.split(','))) for pos in lane.get('shape').split()]
            assert abs(float(lane.get('length'))-(x1-x0)) < .02
            assert abs(points[0][0]-x0) < .02 and abs(points[-1][0]-x1) < .02
            assert all(abs(p[1]-y) < .02 for p in points), points
    return output


def demand(case, seed):
    rng = random.Random(seed)
    rows = []
    offset = 1170. if case.startswith('late') else 0.
    for lane, count in enumerate(map(int, case.removeprefix('late'))):
        for j in range(count):
            d = 17 if count > 3 else 30
            x = offset + 180 - d*j - (14 if lane == 1 else 0) + rng.uniform(-2.5, 2.5)
            rows.append(dict(vehicle_id=f'car{len(rows)}', lane=lane, x=round(x,4),
                             requested_s=0., speed=round(27.8 + rng.uniform(-.5,.5),4)))
    return sorted(rows, key=lambda r:-r['x'])


def routes(directory, rows):
    path = n.write_routes(directory, rows)
    root = ET.parse(path).getroot()
    root.find('route').set('edges','up neck out')
    return n._write_xml(path, root)
