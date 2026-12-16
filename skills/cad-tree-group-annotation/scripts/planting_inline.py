"""One-line planting label. Preserve the verified displayed value; never derive the quantity from label geometry."""
import math
import re


def one_line(name,value):
    if not isinstance(name,str) or not name.strip() or any(c in name for c in ('\r','\n','\t')):
        raise ValueError('无有效品名')
    q=re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)\s*(?:㎡|m²|m2|m\^U2\^U)',str(value).strip())
    if not q:raise ValueError('需传入已核实的平方米显示值及单位')
    return name.strip()+' '+q.group(1)+'m^U2^U'


def inline_measure(tt):
    """Estimate from the actual label's native glyph boxes. Re-open to validate exact advances."""
    if len(tt)!=3 or tt[2]['s']!='2' or any(abs(t['Rotation'])>1e-6 for t in tt):
        raise ValueError('仅处理已核水平三片品名、量值和上标')
    h=tt[0]['Height']
    if not math.isfinite(h) or h<=0 or abs(tt[1]['Height']-h)>1e-6 or abs(tt[2]['Height']-.5*h)>1e-6:
        raise ValueError('高度比例未核')
    text=one_line(tt[0]['s'],tt[1]['s']+tt[2]['s'])
    w=sum(t['b'][2]-t['b'][0]for t in tt)
    if not w>0 or not math.isfinite(w):raise ValueError('缺字形边界')
    # The full native row includes a space and the raised suffix gap.
    ink=w+.655*h
    width=math.ceil((ink+.74*h)*100)/100
    return dict(content=text,estimated_width=ink,shelf=width,height=h)


def check_row(tt,old,grips):
    """Native DBText may split on script runs. Verify squared symbol and one shared baseline."""
    spec=inline_measure(old)
    if len(tt)!=3 or len(grips)!=4:raise ValueError('草地应为原生单行引出')
    knee,edge,root=grips[:3]
    if abs(knee[1]-edge[1])>1e-6 or math.dist(knee,edge)<1e-6 or math.dist(knee,root)<1e-6:
        raise ValueError('横托或引出线退化')
    if (edge[0]-knee[0])*(root[0]-knee[0])>1e-6:raise ValueError('引线与横托成锐角')
    if any(a['s']!=b['s'] or abs(a['Height']-b['Height'])>1e-6 or abs(a['Rotation']-b['Rotation'])>1e-6 for a,b in zip(tt,old)):
        raise ValueError('文字、单位、字高或读向改变')
    a,b,c=[x['b']for x in tt]
    lo,hi=sorted((knee[0],edge[0]))
    if not (lo<a[0]<a[2]<b[0]<b[2]<c[0]<c[2]<hi and min(a[1],b[1],c[1])>knee[1]
            and abs(a[1]-b[1])<.18*spec['height'] and c[1]>b[1]+.2*spec['height']):
        raise ValueError('单行顺序、上标位置或横托范围不合')
    return dict(text=spec['content'].replace('m^U2^U','m²'),margins=[a[0]-lo,hi-c[2]],gap=b[0]-a[2],clearance=min(a[1],b[1])-knee[1])

def inline_shelf(group, tt, scene, occupied=(), barriers=()):
    """Try the old shelf first. Keep the root and avoid sweeping a longer shelf across a neighbour."""
    from shapely.geometry import LineString,Polygon,box
    from shapely.strtree import STRtree
    info=inline_measure(tt)
    if len(group['leader'])!=3:raise ValueError('未确认单点引线结构')
    tip,knee,free=group['leader']
    z=info['height']; width=info['shelf']
    orig=1 if free[0]>knee[0] else -1
    obstacles=list(occupied)
    view=set(group['views'])
    for p in scene['groups']:
        if p['id']==group['id'] or not view.intersection(p['views']): continue
        obstacles.extend(Polygon(a) for a in p['body'])
        for f in ('chain','leader'):
            if len(p.get(f,[]))>1:obstacles.append(LineString(p[f]))
    obstacles.extend(Polygon(t['crown']) for t in scene['trees'].values() if view.intersection(t['views']) and t.get('crown'))
    fixed=STRtree(obstacles)
    edges=STRtree(list(barriers))
    for d in (orig,-orig):
        if (tip[0]-knee[0])*d>1e-7:continue
        end=[knee[0]+d*width,knee[1]]
        x0,x1=sorted([knee[0],end[0]])
        txt=box(x0+.24*z,knee[1]+.28*z,x1-.24*z,knee[1]+1.32*z)
        if len(fixed.query(LineString([knee,end]),predicate='dwithin',distance=.21*z)):continue
        if len(fixed.query(txt,predicate='dwithin',distance=.21*z)):continue
        if len(edges.query(txt,predicate='dwithin',distance=.18*z)):continue
        return dict(tip=tip,bend=knee,end=end,side='right' if d==1 else 'left',body_bounds=list(txt.bounds),content=info['content'],provisional=True)
    return None
