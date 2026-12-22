"""Bound readback checks. The project supplies design facts, never a success flag."""
from pathlib import Path
import math, hashlib, json, cmath, sys


def read(p):
    return json.loads(Path(p).read_bytes())


def digest(p):
    with Path(p).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def index(rows):
    items={r["h"]:r for r in rows}
    if len(items)!=len(rows):raise ValueError("重复原生对象句柄")
    return items


def xy(p):return complex(*p[:2])


def project(v,p,reverse=False):
    if (v.get('direction',[0,0,1])!=[0,0,1] or v.get('PerspectiveOn')
            or v.get('NonRectClipOn') or v['CustomScale']<=0):
        raise ValueError("缺可用正投影矩阵")
    vector=v['CustomScale']*cmath.exp(1j*v['TwistAngle'])
    c=xy(v['target'])+xy(v['model'])*cmath.exp(-1j*v['TwistAngle'])
    return c+(p-xy(v['paper']))/vector if reverse else xy(v['paper'])+(p-c)*vector


def texts(row):
    return [x for x in row['parts'] if x['type'] in ('text','mtext')]


def segment_distance(p,a,b):
    d=b-a
    if abs(d)<1e-9:raise ValueError("零长实线")
    return abs(p-(a+max(0,min(1,((p-a)/d).real))*d))


def detached_radius(rows):
    findings=[]
    for row in rows:
        if row.get("rx")!="TDbRadiusDim" or row.get("IsOff") or row.get("IsFrozen") or not row.get('Visible',True):continue
        g=row.get("grips",[])
        tx=texts(row)
        if len(g)!=4 or len(tx)!=1 or not tx[0].get('Height'):continue
        a,b=xy(g[2]),xy(g[1])
        if abs(a-b)<1e-7:continue
        distance=segment_distance(xy(g[3]),a,b)/tx[0]["Height"]
        if distance>2.:findings.append(dict(h=row["h"],distance_h=round(distance,3),text=tx[0]["text"]))
    return findings


def ink_height(page,roi):
    import fitz,numpy as np
    rect=fitz.Rect(roi)
    if rect.is_empty or not page.rect.contains(rect):raise ValueError("墨高取样越界")
    scale=24
    pix=page.get_pixmap(matrix=fitz.Matrix(scale,scale),clip=rect,colorspace=fitz.csGRAY,alpha=False)
    y,x=np.where(np.frombuffer(pix.samples,np.uint8).reshape(pix.height,pix.width)<128)
    if not len(y) or min(y.min(),pix.height-1-y.max())<=0:return None
    return round(float(np.ptp(y)+1)*25.4/(72*scale),3)


def controls(profile,version=None):
    import fitz
    root=Path(profile['readback'])
    version=version or profile['sha256']
    if profile['sha256']!=version or digest(root/'input.bak')!=version:raise ValueError('独立重开与指定版本不符')
    def bound(key):
        ent=profile['files'][key];f=root/ent['file']
        if digest(f)!=ent['sha256']:raise ValueError('证据已变化 '+key)
        return read(f)
    findings=[];values={}
    from index_paper import label as paper_label
    def sheet_label(item):
        return paper_label(item['sheet'],profile.get('sheet_codes',()),item.get('source_sheet'))
    def check(key,ok,observed):
        if key in values:raise ValueError("核查项重复 "+key)
        values[key]=observed
        if not ok:findings.append(key)
    if 'survey' in profile['files']:
        geo=bound('survey');native=bound('anchors');scan=bound('scan')
        if scan['sha256']!=version or scan.get('status')!='READ_ONLY' or native['failed'] or geo['errors']:raise ValueError('普查不完整或图纸版本变化')
        m=index(native['rows']);v=index(geo['vw']);g=index(geo['rows']);l=index(scan['rows'])
        for entry in detached_radius(native['rows']):
            check("radius_attached/"+entry['h'],False,entry)
        for rule in profile.get('aligned_rows',[]):
            rows=rule['views'];ref=None
            for group in rows:
                if len(group)<3 or len(set(group))!=len(group):raise ValueError('同排图窗缺失或重复')
                windows=[v[h] for h in group];base=windows[0]
                centres=[project(w,xy(w['paper']),True) for w in windows]
                local=[(z-centres[0])*cmath.exp(1j*base['TwistAngle'])*base['CustomScale'] for z in centres]
                steps=[(b-a).real for a,b in zip(local,local[1:])]
                exact=all(all(abs(base[f]-z[f])<1e-6 for f in ('Width','Height','CustomScale','TwistAngle')) for z in windows)
                check("row/"+group[0],exact and min(steps)>0 and max(steps)<base['Width'] and max(steps)-min(steps)<.01 and
                      max(abs(z.imag) for z in local)<.01,dict(step_mm=steps,overlap_mm=[base['Width']-i for i in steps]))
                if ref is None:ref=centres
                else:check('paired/'+group[0],len(ref)==len(centres) and all(abs(a-b)<.001 for a,b in zip(ref,centres)),group)
            for outline in rule.get('indices',[]):
                overview=v[outline['view']]
                if len(outline['targets'])!=len(ref):raise ValueError('分幅框记录不齐')
                for centre,(frame,idx) in zip(ref,outline['targets']):
                    a,b,c,d=l[frame]['bounds'];tip=xy(l[idx]['grips'][2]);pt=project(overview,centre)
                    check('index_frame/'+frame,abs(pt-complex((a+c)/2,(b+d)/2))<.01 and
                          a-.01<=tip.real<=c+.01 and min(abs(tip.imag-b),abs(tip.imag-d))<.01,idx)
        for h,ref in profile.get('plan_elevations',{}).items():
            r=m[h];p=xy(r['grips'][0]);lines=[e for e in r['parts'] if e['type']=='line']
            ts=texts(r);ok=False
            if len(ts)==1 and len(lines)==3 and len(r['grips'])==3:
                tx=ts[0];a,b=map(xy,tx['bbox']);corners=[xy(k)for e in lines for k in (e['first'],e['last'])]
                upper=max(k.imag for k in corners)
                ok=(r['rx']=='TDbSymbElevation' and abs(p-xy(ref['tip']))<1e-5 and tx['text']==ref['text']
                    and abs((a.real+b.real)/2-p.real)<.02*tx['Height'] and upper<=a.imag+1e-5
                    and a.imag-upper<tx['Height']*.65 and abs(math.remainder(tx['Rotation'],math.tau))<1e-6
                    and sum(abs(k-p)<1e-6 for k in corners)==2 and all(k.imag>=p.imag-1e-6 for k in corners)
                    and any(e['type']=='AcDbHatch' for e in r['parts']))
            check('elevation/'+h,ok,dict(grips=len(r['grips']),lines=len(lines)))
        for h,item in profile.get('sections',{}).items():
            s=m[h];ptr=l[item['index']];w=v[item['view']]
            ok=s['rx']=='TDbSymbSection' and [e['text'] for e in texts(s)]==item['numbers'] and len(item['numbers'])==2
            ok=ok and len(s['grips'])==len(item['grips']) and all(math.dist(a,b)<1e-5 for a,b in zip(s['grips'],item['grips']))
            for p in s['grips'][:2]:
                d=project(w,xy(p))-xy(w['paper'])
                ok=ok and abs(d.real)<=w['Width']/2 and abs(d.imag)<=w['Height']/2 and s['Layer'] not in w['frozen']
            ok=ok and item['numbers'][0]==item['numbers'][1] and bool(str(item['numbers'][0]).strip())
            if item['items']>1 and item['numbers'] and str(ptr['indexNo'])==str(item['numbers'][0]) and (item.get('independent') or not str(ptr['indexNo']).isdigit()):
                check('section_mixed_number/'+h,False,ptr['indexNo'])
            check('section_ends/'+h,ok,item['view'])
            check('section_index/'+item['index'],ptr['indexDrawing']==sheet_label(item) and
                  str(ptr['indexNo']) in (['-','—','－','–'] if item['items']==1 else [str(item['number'])]),ptr['indexNo'])
        for h,spec in profile.get('feature_index',{}).items():
            i=l[h];w=v[spec['view']];pt=project(w,xy(i['grips'][2]),True)
            a,b=xy(g[spec['line']]['vertices'][0]['p']),xy(g[spec['line']]['vertices'][1]['p'])
            if abs(g[spec['line']]['vertices'][0]['bulge'])>1e-9:raise ValueError('踏步不是有限直线')
            d=segment_distance(pt,a,b)
            check('feature_tip/'+h,d<.001 and g[spec['line']]['Layer'] not in w['frozen'] and
                  str(i['indexNo'])==spec['number'] and i['indexDrawing']==sheet_label(spec),round(d,5))
        for rule in profile.get("same_height",[]):
            ref=next(t for t in texts(m[rule['sample']]) if t['text']==rule['sample_text'])
            for h,text in rule['labels'].items():
                tx=texts(m[h])
                check('leader_height/'+h,len(tx)==1 and tx[0]['text']==text and abs(tx[0]['Height']-ref['Height'])<.001,
                      [t['Height']for t in tx])
        for r in profile.get('joins',[]):
            vs=g[r['line']]['vertices'];changes=[]
            for i in r['at']:
                def arc(j):
                    a=vs[j];b=vs[(j+1)%len(vs)]
                    z=xy(b['p'])-xy(a['p'])
                    if abs(z)<1e-7:raise ValueError('零长段')
                    return cmath.phase(z),2*math.atan(a['bulge'])
                u,x=arc(i-1);w,y=arc(i)
                changes.append(math.degrees(math.remainder((w-y)-(u+x),math.tau)))
            check('tangent/'+r['line'],max(map(abs,changes))<=r['tolerance_degrees'],changes)
            if r.get('linked'):
                w=g[r['linked']]['vertices']
                check('linked_edge/'+r['line'],all(abs(xy(vs[i]['p'])-xy(w[i]['p']))<1e-5 and
                      abs(vs[i]['bulge']-w[i]['bulge'])<1e-7 for i in r['at']),r['linked'])
        for name,edge in profile.get('edge_sets',{}).items():
            lines=[]
            for h in edge['lines']:
                if h not in g:continue
                obj=g[h];vs=obj['vertices']
                if not obj.get('Visible') or obj['Layer'] in v[edge['view']]['frozen']:continue
                for i,a in enumerate(vs if obj['Closed'] else vs[:-1]):
                    if abs(a['bulge'])>1e-9:continue
                    start=xy(a['p']);end=xy(vs[(i+1)%len(vs)]['p'])
                    if abs(start-end)>1e-5:lines.append((h,i,start,end))
            dup=[]
            for j,(h,i,a,b) in enumerate(lines):
                for k,n,x,y in lines[:j]:
                    u=(b-a)/abs(b-a);r,s=(x-a)/u,(y-a)/u
                    if max(abs(r.imag),abs(s.imag))>1e-5:continue
                    overlap=min(abs(b-a),max(r.real,s.real))-max(0,min(r.real,s.real))
                    if overlap>.01:dup.append([h,i,k,n,round(overlap,5)])
            check('printed_edges/'+name,{k[0]for k in lines}==set(edge['lines']) and bool(lines) and not dup,dict(lines=len(lines),duplicates=dup))
    if 'fills' in profile['files']:
        snapshot=bound('fills')
        if snapshot.get('status') not in ('OK','READ_ONLY'):raise ValueError('填充实物未读完整')
        rows=[t for t in snapshot['rec'] if 'key' in t or 'removed' in t or t.get('source')==profile.get('fill_source')]
        for h,req in profile['fill_roles'].items():
            actual=[e for e in rows if e.get('h',e.get('key'))==h]
            if not actual and req['role']=='road' and req.get('require_removed'):
                # The project may remove a hatch after recovering its closed source rings.
                # An empty list or an omitted layer never proves a removal.
                recovered=next((x for x in rows if x.get('removed')==h),None)
                value=None
                if recovered and recovered.get('absent_on_reopen') is True and recovered.get('rings'):
                    def area(ring):
                        if not ring.get('closed') or len(ring['vertices'])<2:raise ValueError("道路计量闭环缺失")
                        vv=ring['vertices'];o=xy(vv[0]['p']);total=0.
                        for a,b in zip(vv,vv[1:]+vv[:1]):
                            p,q=xy(a['p'])-o,xy(b['p'])-o
                            total+=(p.conjugate()*q).imag/2
                            bulge=a['bulge']
                            if abs(bulge)>1e-9:
                                radius=abs(q-p)*(1+bulge**2)/(4*abs(bulge));turn=4*math.atan(bulge)
                                total+=radius**2*(turn-math.sin(turn))/2
                        return abs(total)
                    rings=recovered['rings']
                    if [r['h'] for r in rings]!=req['rings']:raise ValueError("道路闭环归属变化")
                    value=area(rings[0])-sum(area(o)for o in rings[1:])
                check('fill_role/'+h,value is not None and abs(value-req['area'])<=req['area_tolerance'],value)
                continue
            if len(actual)!=1:
                check('fill_role/'+h,False,'缺唯一实物或独立计量凭据')
                continue
            r=actual[0];plot=r.get('plot',r.get('IsPlottable'))
            pattern=r.get('PatternName',r.get('pattern'));scale=r.get('PatternScale',r.get('scale'))
            area=r.get('area')
            ok=area is not None and abs(area-req['area'])<=req['area_tolerance']
            if req['role']=='road' and req.get('require_removed'):
                ok=False
            elif req['role']=='road':
                # Hiding every hatch or drawing a white cover is not an acceptable repair.
                ok=ok and plot is False and r.get('off') is True
            elif req['role']=='plaza':
                ok=ok and plot is True and not r.get('off') and pattern==req['pattern'] and scale is not None and abs(scale-req['scale'])<1e-5
            else:raise ValueError('需按实际用途选择道路或广场')
            check('fill_role/'+h,ok,dict(area=area,pattern=pattern,scale=scale,plottable=plot))
    if 'inventory' in profile['files']:
        record=bound('inventory')
        if record.get('status')!='OK':raise ValueError('实物清单不是完整回读')
        parts=record['rec']
        views={v['h']:v for v in parts if v['kind']=='view'}
        for h,flags in profile.get('fill_frozen',{}).items():
            got=[views[h]['gray'],views[h]['platform']]
            check('fill_visibility/'+h,all(a==b or b is None for a,b in zip(got,flags)) and len(flags)==2,got)
        for h in profile.get('axis_above_fill',[]):
            orders=[e for e in parts if e['kind']=='order' and e['h']==h]
            check('draw_order/'+h,len(orders)==1 and orders[0]['axis']>orders[0]['shade']>=0 and orders[0].get('LinetypeScale',0)>0,orders)
        for rule in profile.get('radius_bands',[]):
            row,=[z for z in parts if z['kind']=='TDbRadiusDim' and z['h']==rule['handle']]
            gg=row['g']
            shift=segment_distance(xy(gg[3]),xy(gg[1]),xy(gg[2]))*views[rule['view']]['scale']
            check("radius_band/"+row['h'],abs(shift-rule['reference_mm'])<=rule['tolerance_mm'],round(shift,4))
        for key,kind in profile.get('arc_roles',{}).items():
            a,=[e for e in parts if e['kind']=='arc' and e['h']+':'+str(e['i'])==key]
            if not 0<a['deg']<180 or a['r']<=0:raise ValueError('非小弧应另核扫角方向')
            if kind!='dimension':raise ValueError('仅对负责的独立控制核标注，不可用备注自动豁免')
            close=lambda p,q:abs(xy(p)-xy(q))<1e-5
            dim=[e['h']for e in parts if e['kind']=='dim' and close(e['c'],a['c']) and abs(e['value']-a['deg'])<1e-5
                and ((close(e['a'],a['a']) and close(e['z'],a['z'])) or (close(e['z'],a['a']) and close(e['a'],a['z'])))]
            u,w=xy(a['a'])-xy(a['c']),xy(a['z'])-xy(a['c'])
            def on_arc(p):
                x=xy(p)-xy(a['c'])
                return min(abs(u),abs(w),abs(x))>1e-7 and abs(abs(x)-a['r'])<1e-5 and abs(cmath.phase(x/u))+abs(cmath.phase(w/x))<=abs(cmath.phase(w/u))+1e-6
            rr=[e['h'] for e in parts if e['kind']=='TDbRadiusDim' and e['text']=='R'+str(round(a['r']*1000))
                and close(e['g'][0],a['c']) and on_arc(e['g'][2])]
            check('finite_arc/'+key,len(rr)==len(dim)==1,dict(angles=dim,radii=rr))
    for sheet in profile.get('prints',[]):
        pdf=Path(sheet['pdf'])
        if digest(pdf)!=sheet['sha256']:raise ValueError('实印文件变化')
        proof=read(sheet['proof'])
        if not proof['status'].startswith('PLOTTED') or proof['sha256']!=version or not any((x['code']==sheet['code'] or x['code'].endswith('-'+sheet['code'])) and
                Path(x['file']).resolve()==pdf.resolve() and x['bytes']==pdf.stat().st_size for x in proof['pages']):
            raise ValueError('实印与原生稿版本或图号不符')
        with fitz.open(pdf)as doc:
            page=doc[sheet['page']-1]
            for seg in sheet.get('captions',[]):
                num=ink_height(page,seg['number']);ink=ink_height(page,seg['caption'])
                check('caption/'+sheet['code']+'/'+str(seg['id']),bool(ink and num and
                      abs(ink-num)<=sheet['tolerance_mm'] and min(ink,num)>=sheet['minimum_mm']),[num,ink])
    if not values:raise ValueError('缺图种对象和校核范围')
    return dict(status='REVIEW_REQUIRED' if findings else 'CONTROLS_CHECKED',sha256=version,
                tested=len(values),findings=findings,measurements=values,formal_pass=False)
