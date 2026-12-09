"""Read-only join diagnostics; no CAD/API calls or design acceptance.

Input: objects:[{handle,closed,vertices:[{x,y,bulge}]}], or the existing
rows[].bounds[] / linework[] readback adapter. Coordinates must be finite,
in one declared plane. OCS conversion belongs to the native exporter.
Angles screen candidates; real corners and end caps need semantic review.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path


def turn_deg(a, b, c):
    """Signed tangent change at b; bulge belongs to each starting vertex."""
    if math.hypot(b['x']-a['x'], b['y']-a['y']) < 1e-9:
        return None
    if math.hypot(c['x']-b['x'], c['y']-b['y']) < 1e-9:
        return None
    incoming = math.atan2(b['y']-a['y'], b['x']-a['x']) + 2*math.atan(a.get('bulge', 0))
    outgoing = math.atan2(c['y']-b['y'], c['x']-b['x']) - 2*math.atan(b.get('bulge', 0))
    return math.degrees((outgoing-incoming+math.pi) % (2*math.pi)-math.pi)


def check_formula():
    p = lambda x, y, b=0: dict(x=x, y=y, bulge=b)
    assert abs(turn_deg(p(0, 0), p(1, 0), p(2, 0))) < 1e-10
    assert abs(turn_deg(p(0, 0), p(1, 0), p(1, 1))-90) < 1e-10
    b = math.tan(math.pi/8)
    assert abs(turn_deg(p(0, 0, b), p(1, 1), p(1, 2))) < 1e-10
    assert abs(turn_deg(p(0, 0, -b), p(1, -1), p(1, -2))) < 1e-10
    assert turn_deg(p(0, 0), p(0, 0), p(1, 0)) is None
    assert abs(turn_deg(p(0, 0), p(-1, 0), p(-2, 0))) < 1e-10


def run(source):
    raw = source.read_bytes()
    data = json.loads(raw.decode('utf-8-sig'))
    views = data.get('views', [])
    def node(vs):
        if not vs or not views:
            return 'unknown'
        x = sum(v['x'] for v in vs)/len(vs)
        y = sum(v['y'] for v in vs)/len(vs)
        return min(views, key=lambda v: (x-v['center'][0])**2+(y-v['center'][1])**2)['name']
    objects = {}
    for obj in data.get('objects', []):
        if obj.get('vertices'):
            objects[obj['handle']] = {**obj, 'kind': obj.get('kind', 'polyline')}
    for hatch in data.get('rows', []):
        for bound in hatch.get('bounds', []):
            key = bound['handle']
            if key not in objects:
                objects[key] = {**bound, 'kind': 'hatch_boundary', 'hatches': []}
            objects[key]['hatches'].append(hatch['handle'])
    for line in data.get('linework', []):
        if line.get('type') == 'polyline' and line.get('vertices'):
            objects.setdefault(line['handle'], {**line, 'kind': 'linework'})
    reports = []
    for obj in objects.values():
        vs = obj.get('vertices', [])
        for v in vs:
            if not all(math.isfinite(v[k]) for k in ('x', 'y')) or not math.isfinite(v.get('bulge', 0)):
                raise ValueError('Non-finite coordinate/bulge: ' + obj['handle'])
        if len(vs) < 3:
            continue
        joins = []
        indices = range(len(vs)) if obj.get('closed') else range(1, len(vs)-1)
        for i in indices:
            a, b, c = vs[(i-1) % len(vs)], vs[i], vs[(i+1) % len(vs)]
            angle = turn_deg(a, b, c)
            joins.append({'vertex_index': i, 'x': b['x'], 'y': b['y'],
                          'tangent_jump_deg': angle,
                          'before_bulge': a.get('bulge', 0), 'after_bulge': b.get('bulge', 0)})
        measured = [j for j in joins if j['tangent_jump_deg'] is not None]
        reports.append({'node': obj.get('node_id') or node(vs), 'handle': obj['handle'], 'layer': obj.get('layer'),
                        'kind': obj['kind'], 'vertices': len(vs), 'closed': obj.get('closed', False),
                        'bins_count': {str(d): sum(abs(j['tangent_jump_deg']) > d for j in measured)
                                       for d in (1, 5, 15)},
                        'degenerate_joins': len(joins)-len(measured),
                        'largest_joins': sorted(measured, key=lambda j: abs(j['tangent_jump_deg']), reverse=True)[:8],
                        'joins': joins})
    if not reports:
        raise ValueError('No supported polyline with at least three vertices; no acceptance inferred')
    return {'status': 'CANDIDATE_DIAGNOSTICS_NOT_ACCEPTANCE',
            'source_readback': str(source.resolve()), 'source_sha256': hashlib.sha256(raw).hexdigest(),
            'drawing': data.get('source'), 'formula_checked': True,
            'scope': 'Actual saved readback polylines only; no CAD writes or sampling approximation.',
            'limitations': 'Nearest named-view grouping is navigation only. Angles are screening bins, not design tolerances. End caps, steps, true corners and junctions require explicit roles. No width, rendering or source-shape acceptance is inferred.',
            'objects': reports}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.source.resolve() == args.output.resolve():
        parser.error('Output must not overwrite the source readback')
    check_formula()
    report = run(args.source)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'status': report['status'], 'objects': len(report['objects']),
                      'centerlines': [{k: row[k] for k in ('node', 'handle', 'vertices', 'bins_count')}
                                     for row in report['objects'] if row['layer'] == '01-道路中线'],
                      'output': str(args.output)}, ensure_ascii=False))
