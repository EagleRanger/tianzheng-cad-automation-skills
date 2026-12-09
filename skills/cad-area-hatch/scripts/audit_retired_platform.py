"""Audit an explicitly identified retired platform and its direct dependencies.

Inputs are scoped, version-bound DXF exports and engineering areas/objects already
identified by the project.  This read-only check does not infer design intent.
"""
import argparse, hashlib, json, math
from pathlib import Path
import ezdxf
from ezdxf import path, bbox
from shapely.geometry import Polygon, Point
from shapely.ops import unary_union
from shapely import make_valid


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def hatch_geometry(entity, tolerance):
    loops = [make_valid(Polygon([(v.x, v.y) for v in p.flattening(tolerance, segments=8)]))
             for p in path.from_hatch(entity)]
    if not loops or any(g.is_empty or g.geom_type not in ('Polygon', 'MultiPolygon') for g in loops):
        raise ValueError('unreadable hatch boundary: ' + entity.dxf.handle)
    # Even/odd loop topology: callers must explicitly exclude styles where
    # nested-loop semantics do not match parity.
    if entity.dxf.hatch_style not in (0, 1):
        raise ValueError('unsupported hatch style: ' + entity.dxf.handle)
    parents = [sum(1 for j, q in enumerate(loops) if i != j and q.covers(g.representative_point()) and q.area > g.area)
               for i, g in enumerate(loops)]
    if entity.dxf.hatch_style == 1:
        loops = [g for g, depth in zip(loops, parents) if depth < 2]
    result = loops[0]
    for g in loops[1:]:
        result = result.symmetric_difference(g)
    return result


def entity(model, handle, kind):
    e = model.doc.entitydb.get(handle)
    if e is None or e.dxftype() != kind or e not in model:
        raise ValueError('missing or wrong model root: ' + handle)
    return e


def grass_parts(model, polygon, c):
    geoms, checked_hatches = [], []
    # Inventory all declared grass layers; a caller-selected subset could hide
    # existing coverage and falsely claim a missing patch.
    for h in model.query('HATCH'):
        if h.dxf.layer not in c['grass_layers']:
            continue
        ext = bbox.extents([h], fast=True)
        if not ext.has_data:
            raise ValueError('hatch has no readable extents: ' + h.dxf.handle)
        from shapely.geometry import box
        if box(ext.extmin.x,ext.extmin.y,ext.extmax.x,ext.extmax.y).intersects(polygon):
            geoms.append(hatch_geometry(h, c['curve_tolerance']).intersection(polygon))
            checked_hatches.append(h.dxf.handle)
    return dict(zip(checked_hatches, geoms))


def protected_matches(model, ref, c):
    candidates = [e for e in model.query('INSERT') if e.dxf.layer == c['protected_layer']]
    missing_stones, matched = [], []
    used=set()
    for h in c['reference_protected_handles']:
        e = entity(ref, h, 'INSERT')
        if e.dxf.layer != c['protected_layer']:
            raise ValueError('protected source role mismatch: ' + h)
        target = Point(e.dxf.insert.x + c['translation_xy'][0], e.dxf.insert.y + c['translation_xy'][1])
        hits = [x for x in candidates if x.dxf.name == e.dxf.name
                and Point(x.dxf.insert.x, x.dxf.insert.y).distance(target) <= c['coordinate_tolerance']
                and all(abs(x.dxf.get(k,1)-e.dxf.get(k,1))<=c.get('scale_tolerance',1e-9)
                        for k in ('xscale','yscale','zscale'))
                and x.dxf.extrusion.isclose(e.dxf.extrusion,rel_tol=0,abs_tol=1e-9)
                and abs(x.dxf.insert.z - e.dxf.insert.z) <= c['coordinate_tolerance']
                and all(abs(x.dxf.get(k,1)-e.dxf.get(k,1)) <= c['coordinate_tolerance'] for k in ('xscale','yscale','zscale'))
                and abs((x.dxf.get('rotation', 0)-e.dxf.get('rotation', 0)+180)%360-180) <= c['angle_tolerance_degrees']]
        if len(hits)>1 or (hits and hits[0].dxf.handle in used):
            raise ValueError('ambiguous protected-object match: ' + h)
        if hits: used.add(hits[0].dxf.handle)
        (matched if hits else missing_stones).append({'source': h, 'target': hits[0].dxf.handle if hits else None})
    return missing_stones, matched


def transfer_preview(c, polygon, retained_parts, donor):
    """Overlay the actual removed and imported hatch sets on a confirmed post-retirement ground patch."""
    from shapely.affinity import translate
    spec=c['transfer']; job=spec['job']
    if job['input_sha256']!=c['previous']['source_dwg_sha256'] or job['source_sha256']!=c['donor']['source_dwg_sha256']:
        raise ValueError('Transfer drawing identity mismatch')
    dx,dy=spec['translation_xy']
    removed={row['handle'] for row in job['old_targets']}
    incoming=[]
    for row in job['source_targets']:
        if row['type']=='AcDbHatch' and row['layer'] in c['grass_layers']:
            h=entity(donor,row['handle'],'HATCH')
            if h.dxf.layer!=row['layer']:raise ValueError('Transfer donor layer mismatch')
            incoming.append(translate(hatch_geometry(h,c['curve_tolerance']),xoff=dx,yoff=dy))
    before=unary_union(list(retained_parts.values()))
    retained=[geom for key,geom in retained_parts.items() if key not in removed]
    after=unary_union(retained+incoming).intersection(polygon)
    return dict(removed_local_cover=sorted(removed.intersection(retained_parts)),
                lost_cover_area=before.difference(after).area,uncovered_after_area=polygon.difference(after).area)


def audit(c, preview_only=False):
    docs = {}
    if preview_only and 'transfer' not in c:
        raise ValueError('A bound replacement plan is required')
    if not c.get('grass_layers'):
        raise ValueError('Declare the applicable grass layers')
    keys=['baseline','reference'] + ([] if preview_only else ['candidate']) + [k for k in ('previous','donor') if k in c]
    if 'transfer' in c and not {'previous','donor'}<=set(keys):raise ValueError('Transfer needs previous and donor')
    for key in keys:
        p = Path(c[key]['dxf'])
        if sha(p) != c[key]['dxf_sha256']:
            raise ValueError(key + ' DXF fingerprint mismatch')
        docs[key] = ezdxf.readfile(p).modelspace()
    base, ref = docs['baseline'], docs['reference']
    dst = docs['previous'] if preview_only else docs['candidate']
    platform = entity(base, c['platform_handle'], 'LWPOLYLINE')
    if not platform.closed:
        raise ValueError('platform must be an explicit closed root')
    platform_polygon = make_valid(Polygon([(v.x, v.y) for v in path.make_path(platform).flattening(c['curve_tolerance'], segments=8)]))
    for h in c['old_target_handles']:
        if base.doc.entitydb.get(h) is None:
            raise ValueError('old target absent from baseline: ' + h)
    old_remaining = [h for h in c['old_target_handles'] if dst.doc.entitydb.get(h) is not None]
    polygon = make_valid(Polygon(c['required_grass_polygon']))
    if polygon.is_empty or not polygon.is_valid or polygon.difference(platform_polygon.buffer(c['coordinate_tolerance'])).area > c['area_tolerance']:
        raise ValueError('required grass not inside confirmed old platform')
    parts=grass_parts(dst,polygon,c)
    covered=unary_union(list(parts.values()))
    missing=polygon.difference(covered)
    checked_hatches=list(parts)
    missing_stones,matched=protected_matches(dst,ref,c)
    if preview_only:
        planned=transfer_preview(c,polygon,parts,docs['donor'])
        removed={obj['handle'] for obj in c['transfer']['job']['old_targets']}
        protected_removals=[m for m in matched if m['target'] in removed]
        needs_review=(missing_stones or protected_removals or planned['uncovered_after_area']>c['area_tolerance'])
        return dict(status='PLAN_NEEDS_REVIEW' if needs_review else 'PLAN_SCOPE_CLEAR',
                    protected_missing=missing_stones,protected_targets_to_remove=protected_removals,
                    uncovered_area=planned['uncovered_after_area'],transfer_preview=planned,
                    inputs={k:c[k] for k in keys},scope='planned transfer only; no post-save acceptance')
    baseline_missing,_=protected_matches(base,ref,c)
    provenance={'absent_at_baseline':[v['source'] for v in baseline_missing]}
    if 'previous' in docs:
        prev=docs['previous']
        prior_missing,_=protected_matches(prev,ref,c)
        prior={v['source'] for v in prior_missing}
        now={v['source'] for v in missing_stones}
        provenance.update(missing_in_both=sorted(prior & now),lost_since_previous=sorted(now-prior),
                          restored_since_previous=sorted(prior-now))
        prior_parts=grass_parts(prev,polygon,c)
        if c.get('previous_grass_required') is True:
            prior_covered=unary_union(list(prior_parts.values()))
            provenance.update(previous_uncovered_area=polygon.difference(prior_covered).area,
                              newly_lost_area=prior_covered.difference(covered).area,
                              newly_covered_area=covered.difference(prior_covered).area)
        if 'transfer' in c:
            provenance['transfer_preview']=transfer_preview(c,polygon,prior_parts,docs['donor'])
    return {'status': 'PASS' if not old_remaining and not missing_stones and missing.area <= c['area_tolerance'] else 'ISSUES',
            'platform_old_remaining': old_remaining, 'protected_missing': missing_stones, 'protected_matched': matched,
            'required_grass_area': polygon.area, 'uncovered_area': missing.area,'intersecting_grass_hatches':checked_hatches,
            'inputs': {k: c[k] for k in keys}, 'checkpoint_evidence':provenance,
            'scope': 'explicit engineering objects and already-established grass polygon only',
            'limitations': 'DXF offline geometry screening; original DWG native and actual viewport verification remain required'}


def main():
    p=argparse.ArgumentParser();p.add_argument('input');p.add_argument('output');p.add_argument('--preview-transfer',action='store_true');a=p.parse_args()
    c=json.loads(Path(a.input).read_text(encoding='utf-8-sig')); result=audit(c,preview_only=a.preview_transfer)
    out=Path(a.output)
    if out.exists(): raise FileExistsError(out)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'status':result['status'],'output':str(out),'uncovered_area':result['uncovered_area'],
                      'missing_protected':len(result['protected_missing'])},ensure_ascii=False))


if __name__ == '__main__': main()
