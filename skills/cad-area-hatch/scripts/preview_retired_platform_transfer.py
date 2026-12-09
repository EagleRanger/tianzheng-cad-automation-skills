"""Read-only simulation of explicit transfer selections in a confirmed zone."""
import argparse,json
from pathlib import Path
import ezdxf
from ezdxf import bbox
from shapely.geometry import Polygon,Point,box
from shapely.ops import unary_union
from audit_retired_platform import sha,hatch_geometry,entity

def read_model(item):
    if sha(item['dxf']) != item['dxf_sha256'] or sha(item['dwg']) != item['source_dwg_sha256']:
        raise ValueError('DXF or DWG fingerprint mismatch')
    return ezdxf.readfile(item['dxf']).modelspace()

def validate_target(model,t,scope):
    e=model.doc.entitydb.get(t['handle'])
    if e is None or e.dxf.layer != t['layer'] or e not in model:
        raise ValueError('selected source/old root mismatch: '+t['handle'])
    kind={'HATCH':'AcDbHatch','INSERT':'AcDbBlockReference'}.get(e.dxftype())
    if kind and kind != t['type']: raise ValueError('selected root type mismatch: '+t['handle'])
    if kind and box(*t['bounds']).intersects(scope):
        ext=bbox.extents([e],fast=True)
        if not ext.has_data: raise ValueError('selected root missing extents: '+t['handle'])
        actual=[ext.extmin.x,ext.extmin.y,ext.extmax.x,ext.extmax.y]
        if max(abs(a-b) for a,b in zip(actual,t['bounds'])) > .01:
            raise ValueError('selected root bounds mismatch: '+t['handle'])
    return e

def simulate(c):
    params=Path(c['transfer_params'])
    if sha(params)!=c['request_params_sha256']: raise ValueError('transfer parameters fingerprint mismatch')
    job=json.loads(params.read_text(encoding='utf-8-sig'))
    if c['input']['source_dwg_sha256']!=c['input_dwg_sha256'] or c['source']['source_dwg_sha256']!=c['source_dwg_sha256']:
        raise ValueError('input/source version mismatch')
    scope=Polygon(c['required_grass_polygon'])
    if not scope.is_valid or scope.is_empty: raise ValueError('invalid scope polygon')
    a,s,r=(read_model(c[k]) for k in ('input','source','reference'))
    old=[validate_target(a,t,scope) for t in job['old_targets']]
    new=[validate_target(s,t,scope) for t in job['source_targets']]
    removed={e.dxf.handle for e in old}
    def relevant(e):
        ext=bbox.extents([e],fast=True)
        if not ext.has_data: raise ValueError('hatch has no extents: '+e.dxf.handle)
        return box(ext.extmin.x,ext.extmin.y,ext.extmax.x,ext.extmax.y).intersects(scope)
    current=[e for e in a.query('HATCH') if e.dxf.layer in c['grass_layers'] and relevant(e)]
    added=[e for e in new if e.dxftype()=='HATCH' and e.dxf.layer in c['grass_layers'] and relevant(e)]
    before=unary_union([hatch_geometry(e,c['curve_tolerance']) for e in current])
    after=unary_union([hatch_geometry(e,c['curve_tolerance']) for e in current if e.dxf.handle not in removed]+[hatch_geometry(e,c['curve_tolerance']) for e in added])
    protected=[e for e in a.query('INSERT') if e.dxf.layer==c['protected_layer'] and e.dxf.handle not in removed]+[e for e in new if e.dxftype()=='INSERT' and e.dxf.layer==c['protected_layer']]
    missing=[];matched=[]
    for h in c['reference_protected_handles']:
        e=entity(r,h,'INSERT'); pt=Point(e.dxf.insert.x+c['translation_xy'][0],e.dxf.insert.y+c['translation_xy'][1])
        hits=[x for x in protected if x.dxf.name==e.dxf.name and Point(x.dxf.insert.x,x.dxf.insert.y).distance(pt)<=c['coordinate_tolerance'] and abs(x.dxf.insert.z-e.dxf.insert.z)<=c['coordinate_tolerance'] and all(abs(x.dxf.get(k,1)-e.dxf.get(k,1))<=c['coordinate_tolerance'] for k in ('xscale','yscale','zscale')) and abs((x.dxf.get('rotation',0)-e.dxf.get('rotation',0)+180)%360-180)<=c['angle_tolerance_degrees']]
        if len(hits)>1: raise ValueError('ambiguous protected match '+h)
        (matched if hits else missing).append({'source':h,'target':hits[0].dxf.handle if hits else None})
    uncovered=scope.difference(after).area; lost=scope.intersection(before).difference(after).area
    return {'status':'PASS' if not missing and uncovered<=c['area_tolerance'] and lost<=c['area_tolerance'] else 'ISSUES',
      'protected_missing':missing,'protected_matched':matched,'uncovered_area':uncovered,'lost_cover_area':lost,
      'before_covered_area':scope.intersection(before).area,'removed_grass':[e.dxf.handle for e in current if e.dxf.handle in removed],
      'added_grass':[e.dxf.handle for e in added], 'request_params_sha256':c['request_params_sha256'],
      'scope':'actual selected old and source entities; read-only prediction, not a CAD transaction',
      'limitations':'DXF export must be bound to matching original DWG; exact native output and actual viewport still require verification'}

def main():
    p=argparse.ArgumentParser();p.add_argument('input');p.add_argument('output');a=p.parse_args()
    result=simulate(json.loads(Path(a.input).read_text(encoding='utf-8-sig')));out=Path(a.output)
    if out.exists(): raise FileExistsError(out)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'status':result['status'],'uncovered_area':result['uncovered_area'],'lost_cover_area':result['lost_cover_area'],'protected_missing':len(result['protected_missing'])},ensure_ascii=False))
if __name__=='__main__':main()
