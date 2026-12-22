"""Display requirements by drawing role. Layout, native creation and audit use the same policy."""
from pathlib import Path
import json
def policy():
    return json.loads((Path(__file__).resolve().parent/'viewport-materials.json').read_bytes())
def role(title,family=''):
    if any(w in title for w in ('断面','详图','苗木表','工程量','尺寸定位')):return 'other'
    if '种植' in title or '绿化平面' in title or family in ('planting','plant'):return 'planting'
    if '竖向' in title:return 'vertical'
    if '总平面' in title or family in ('site_plan','general_plan'):return 'plan'
    return family or 'other'
def views_for_paving(bindings):
    roles=policy()['paving_visible']
    return list(dict.fromkeys(v['vp'] for v in bindings if role(v['title'],v.get('family','')) in roles))
def requirements(bindings,hatches,hidden):
    expected=views_for_paving(bindings)
    if not set(expected)<=set(hidden):raise ValueError('viewport display information missing')
    return [dict(viewport=v,layer=name,from_frozen=True,to_frozen=False)
            for v in expected for name in sorted(set(hatches)&set(hidden[v]))]
def edits_for_sheet(data,edits):
    if not data:return edits
    names=set(data['paving_layers'])
    changes=requirements(data['views'],names,data['frozen'])
    required=set(views_for_paving(data['views']));seen=set()
    for e in edits:
        if e['viewport'] in required and e['layer'] in names and e['to_frozen']:
            raise ValueError('cannot hide paving on required sheet')
        seen.add((e['viewport'],e['layer']))
    return edits+[x for x in changes if (x['viewport'],x['layer'])not in seen]

def audit_visible(plan,records,paper,rows,shapes):
    """Audit even one window or an entire series frozen identically."""
    import shapely as sh
    views={r['h']:r['camera'] for r in paper['rows']if r.get('camera')}
    layers={x['Name']:x for x in paper['layers']}
    declared=set(plan.get('paving_layers',[]))|set((plan.get('material_display')or{}).get('paving_layers',[]))
    req=policy()['paving_visible']
    issues=[];checked=0
    for code,q in records.items():
        if q.get('separate_source')or role(q['title'],q['family'])not in req:continue
        for window in q['viewports']:
            v=window['handle'];outline=sh.Polygon(window['outline'])
            for rec in rows:
                if rec.get('type')!='HATCH':continue
                name=rec['Layer']
                if name not in declared and not (('铺装'in name or '广场'in name)and rec.get('PatternName')=='ANSI31'):continue
                k=rec['h']
                if k not in shapes or v not in views:
                    issues.append(dict(code=code,handle=k,viewport=v,issue='missing_evidence'));continue
                if not outline.intersects(shapes[k]):continue
                checked+=1
                layer=layers.get(name,{})
                if not rec.get('Visible')or name in views[v]['frozen']or layer.get('IsOff')or layer.get('IsFrozen')or not layer.get('IsPlottable'):
                    issues.append(dict(code=code,handle=k,viewport=v,layer=name,issue='paving_hidden'))
    return dict(visible_checks=checked,issues=issues)
