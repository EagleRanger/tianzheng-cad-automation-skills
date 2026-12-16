"""Read-only branch station registration. A branch can never replace project approval."""
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re

import paving_links as files
from finite_edge_sections import extract_profiles


def require(ok, reason):
    if not ok:
        raise ValueError("分稿测站："+reason)


def _document(ref, dependencies, *, base=None):
    path=Path(ref['path']).resolve(strict=True)
    require(path.is_file() and (not base or path.is_relative_to(base)), '来源不属于当前项目 '+path.name)
    require(files.digest(path)==ref['sha256'], '证据已变 '+path.name)
    dependencies.append(path)
    return files.filedata(path)


def stamps(paths):
    def tag(p):
        st=Path(p).stat()
        return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns
    return {str(p):tag(p) for p in paths}


def prepare(job, plan, live, manifest):
    """Read only bound evidence. Never take approval fields from the job or the sidecar."""
    require(live and plan.get('_subset_of_scope') and 'road_binding' in plan, '只允许已登记工程的严格分稿子集')
    scope=files.filedata(live['path'])
    codes=[r['code'] for r in plan['sheets']]
    require(bool(codes) and len(set(codes))==len(codes) and set(codes)<set(scope['sheets']), '图幅超界或重复')
    require(plan['road_binding']==scope['bindings']['road_binding'], '祖本约束不一致')
    root=Path(live['path']).resolve().parents[1]
    manifest=Path(manifest).resolve(strict=True)
    spec=files.filedata(manifest)
    require(set(spec)=={'scope_sha256','task','drawing_sha256','job_sha256','manager_binding','source_receipt',
                        'edge_receipt','north','role_receipt','edge_sources'},'索引字段不完整或试图覆盖审批')
    require((spec['scope_sha256'],spec['task'],spec['drawing_sha256'],spec['job_sha256'])==
            (live['sha256'],live['task'],plan['dwg_sha256'],files.digest(job)), '审批、工单、图纸或联查输入不同版')
    deps=[manifest,Path(job),Path(plan['dwg']),Path(plan['survey']),Path(plan['scan'])]
    def get(key):return _document(spec[key],deps,base=root)
    mg=get('manager_binding')
    # The signed branch job is pinned by its original byte content, even in isolated replays.
    require(mg['drawing']==plan['dwg_sha256'] and files.digest(Path(mg['source_ref']))==spec['job_sha256'],
            '管理回核与本版输入不符')
    deps.append(Path(mg['source_ref']))
    origin=_document(scope['bindings']['previous_register'],deps)
    ancestor=_document(dict(path=origin['survey'],sha256=origin['survey_sha256']),deps)
    source=get('source_receipt')
    require(Path(source['north_connections']).resolve()==Path(spec['north']['path']).resolve(), '接口待测记录错配')
    require('cross_sections' in plan,'缺同版有限测站')
    stations=_document(plan['cross_sections'],deps,base=root)
    require(stations['drawing_sha256']==mg['drawing'],'测站不属本版')
    controls={}
    for src in spec['edge_sources']:
        key=Path(src['path']).resolve()
        require(key not in controls, '重复实边来源')
        rows=_document(src,deps,base=root)
        if isinstance(rows,dict):rows=rows['lines']
        controls[key]={r['source']:r for r in rows}
        require(len(controls[key])==len(rows),'来源实边重号')
    require(len(ancestor['rows'])==len({r['h'] for r in ancestor['rows']}),'审批原物重号')
    return dict(manager=mg,source=source,edges=get('edge_receipt'),controls=controls,
                north=get('north')['records'],exclusions=get('role_receipt')['role_exclusions'],
                previous={v['h']:v for v in ancestor['rows']},sections=stations,files=deps,
                manifest_sha256=files.digest(manifest),scope_sha256=live['sha256'])


def actual_vertices(row):
    return [[*v['p'][:2],v['bulge'],v['sw'],v['ew']] for v in row['vertices']]


def _match(a,b):
    return len(a)==len(b) and all(len(x)==len(y) and math.dist(x,y)<1e-6 for x,y in zip(a,b))


def _stations(rows):
    table={(r['axis'],r['segment'],r['sta']):r for r in rows}
    require(len(table)==len(rows), '重复站号')
    return table


def validate(plan,evidence,sources,paths,roots):
    """Recompute signed distances against true finite edges, using current native geometry."""
    mg=evidence['manager']; mapping=mg['axis_map']; source=evidence['source']; previous=evidence['previous']
    approved=plan['road_binding']; widths=approved['widths_m']; measured=evidence['sections']
    red=mg['redline_map']; ref=source['redline']
    require(red=={ref['source']:ref['actual']} and ref['source'] in approved['redlines'],'范围线没有审批来源')
    fence=sources[ref['actual']];old=previous[ref['source']]
    def closed(row):
        pts=row['vertices']
        return row['Closed'] or (len(pts)>2 and math.dist(pts[0]['p'][:2],pts[-1]['p'][:2])<1e-10)
    require(fence['type']==old['type']=='PL' and fence['Visible'] and closed(fence)==closed(old) and
            fence['Layer']==old['Layer'] and
            _match(actual_vertices(fence),actual_vertices(old)), '范围线与审批原形不符')
    require(set(mapping)==set(paths) and len({v['original']for v in mapping.values()})==len(paths),'源轴集合缺失或重复')
    cfg=plan['annotation_check']
    segment_rows=_document(dict(path=cfg['source_segments'],sha256=cfg['source_segments_sha256']),[])
    actual={(r['axis'],r['segment']):r for r in segment_rows}
    prior={(r['handle'],r['segment']):r for r in source['source_segments']}
    require(len(actual)==len(segment_rows) and len(prior)==len(source['source_segments']) and actual.keys()==prior.keys(),
            '有限段或用途清单不一致')
    require({h for h,i in prior}==set(mapping),'原始有限段范围有增减')
    status={}; role_counts=Counter(); resegmented=[]
    for h,b in mapping.items():
        key=b['original'];o=sources[h];verts=o['vertices'];template=previous[key]
        require(key in widths and b['width_rule_original']==widths[key], '不能从分稿新增或修改宽度 '+h)
        require(o['type']==template['type']=='PL' and o['Visible'] and not o['Closed'] and
                all(math.dist(verts[j]['p'][:2],template['vertices'][j]['p'][:2])<1e-6 for j in (0,-1)),
                '原始轴端或角色错配 '+h)
        if not _match(actual_vertices(o),actual_vertices(template)):resegmented.append(h)
        count=len(verts)-1
        require(count>0 and [item[0] for item in b['segments']]==list(range(count)) and
                sum(1 for x in prior if x[0]==h)==count,'轴的原生有限段数不符 '+h)
        for i in range(count):
            r=prior[h,i];a,z=verts[i:i+2]
            require(r['source_axis']==key and r['role']==actual[h,i]['role'] and
                    max(math.dist(a['p'][:2],r['x0']),math.dist(z['p'][:2],r['x1']))<1e-6 and
                    abs(a['bulge']-r['bulge'])<1e-9, '测端、凸度或用途错配 '+h+'/'+str(i))
            role_counts[r['role']]+=1
        notes=[v for v in evidence['exclusions'] if key in re.findall(r'[0-9A-F]+',v)]
        status[h]=dict(original=key,segments=count,role=prior[h,0]['role'],approved_width_m=widths[key],
                       width_role_notes=notes if widths[key] is None else [],measured_width_controls=[])
    edge_map={};boundary={}
    for ref_edge in evidence['edges']['physical_bindings']:
        h=ref_edge['handle'];original=ref_edge['approved_source'];old=previous[original]
        if old['Layer'] not in approved['edge_layers']:continue
        o=sources[h]
        require(h not in boundary and original not in edge_map.values() and o['Visible'] and
                o['type']==old['type']=='PL' and o['Layer']==old['Layer'], '实边角色不符 '+h)
        src=evidence['controls'][Path(ref_edge['source_path']).resolve()][original]
        vertices=src.get('vertices',src.get('after'))
        require(len(vertices)==ref_edge['actual_vertices'] and o['Closed']==src.get('closed',old['Closed'])
                and _match(actual_vertices(o),vertices),'实边有限几何、凸度或线宽不符 '+h)
        boundary[h]=o;edge_map[h]=original
    require(boundary and len(boundary)==len(measured['boundary_handles']) and
            set(boundary)==set(measured['boundary_handles']),'实边集合错配')
    rows,turns=extract_profiles({k:sources[k] for k in mapping},boundary,{ref['actual']:fence})
    canonical=json.loads(json.dumps(rows,allow_nan=False))
    require(_stations(canonical)==_stations(measured['stations']) and turns==measured['turns'],
            '测站、切线、法向、有限命中或缺侧与重算不符')
    require({(x['axis'],x['segment'])for x in rows}==prior.keys(),'未覆盖全部有限段')
    missing=Counter((r['axis'],r['segment'])for r in rows if not r['left'] or not r['right'])
    require(len(rows)==mg['station_candidates'] and sum(missing.values())==mg['missing'],'管理回核统计不同')
    for h,b in mapping.items():
        counts=[missing[h,i] for i in range(status[h]['segments'])]
        require([v[-1] for v in b['segments']]==counts and sum(counts)==b['missing_probes']==measured['gaps'].get(h,0),
                '缺侧统计不符 '+h)
        status[h]['missing_probes']=sum(counts)
    require({h:v['missing_probes']for h,v in status.items() if v['missing_probes']}==measured['gaps'],'缺侧汇总不一致')
    north=[]
    for point in evidence['north']:
        h=point['h'];end=point['station']
        require(h in mapping and end in ('first','last') and point['unresolved'] and
                math.dist(sources[h]['vertices'][0 if end=='first' else -1]['p'][:2],point['xy'])<1e-6,
                '未决端口与现稿不符')
        north.append(dict(axis=h,end=end,xy=point['xy'],unresolved=point['unresolved']))
    width_refs={(r['axis'].split(':')[0],r['h']):r for r in evidence['edges']['true_width']}
    require(len(width_refs)==len(measured['width_controls']) and set(width_refs)==
            {(w['axis'],w['handle'])for w in measured['width_controls']}, '横断控制不符')
    require(len(width_refs)==len(evidence['edges']['true_width']),'横断凭据重号')
    from linked_sheet_audit import model_shape
    from shapely.geometry import Point
    profiles={h:model_shape(b) for h,b in boundary.items()}
    for (axis,handle),item in width_refs.items():
        ends=[v[:2]for v in roots[handle]['grips'][2:4]]
        require(_match(ends,item['ends']) or _match(ends,item['ends'][::-1]),'横断尺测端不同 '+handle)
        require((axis,int(item['axis'].split(':')[1])) in actual and
                abs(math.dist(*ends)-item['width'])<1e-6 and
                all(min(shape.distance(Point(p))for shape in profiles.values())<=.0005 for p in ends),
                '横断宽度或实边锚点不符 '+handle)
        status[axis]['measured_width_controls'].append(dict(handle=handle,width_m=math.dist(*ends)))
    meta=dict(status='BRANCH_EVIDENCE_ONLY',scope_sha256=evidence['scope_sha256'],
              manifest_sha256=evidence['manifest_sha256'],axis_count=len(paths),segment_count=len(actual),
              boundary_count=len(boundary),redline_map=red,axis_map=status,edge_map=edge_map,
              changed_from_ancestor=resegmented,by_role=dict(role_counts),pending_connections=north,
              no_sides=sum(not r['left'] and not r['right'] for r in rows),
              one_side=sum(bool(r['left'])!=bool(r['right']) for r in rows),
              both_sides=len(rows)-sum(missing.values()),full_acceptance=False,remaining='分稿仅登记实测候选。缺侧、转折及未决端口保留，合册按原审批重核。')
    return dict(drawing_sha256=plan['dwg_sha256'],stations=rows,turns=turns,width_controls=measured['width_controls']),meta
