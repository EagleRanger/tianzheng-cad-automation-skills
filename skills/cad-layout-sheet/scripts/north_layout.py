"""Place original TCH north symbols as assemblies after viewport and angle creation."""
from pathlib import Path
import math,json,sys,hashlib,argparse
from collections import Counter
runtime=Path(__file__).resolve().parents[2]/'cad-dimension-annotation/scripts/grid_runtime'
if not (runtime/'grid_host.py').is_file():runtime=Path.home()/'.codex/skills/cad-dimension-annotation/scripts/grid_runtime'
sys.path[:0]=[str(runtime),str(runtime/'deps')]
import numpy as np
import fitz
from shapely.geometry import LineString,box as rect
from shapely.affinity import translate
from shapely.ops import unary_union
MM=72/25.4
HERE=Path(__file__).resolve().parent
def check(v,msg):
    if not v:raise ValueError(msg)
def load(p):return json.loads(Path(p).read_bytes())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,data):Path(p).write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
def line_ext(w):
    x,y,u,v=w['box'];return np.array([x,y,u,v])
def bearing(v):return np.array([-math.sin(v),math.cos(v)])
def in_sheet(z,w):
    return z['layout']==w['layout'] and z['box'] and w['x']<(z['box'][0]+z['box'][2])/2<w['right'] and w['y']<(z['box'][1]+z['box'][3])/2<w['top']
def view_window(pg):
    import re
    a,b,c,d=map(float,re.findall(r'-?\d+(?:\.\d+)?',pg['window']))
    check(pg['units']=='Millimeters' and pg['ratio']==1 and pg['useStyles'] and pg['ctb'],'require approved 1:1 paper plot')
    return dict(layout=pg['layout'],x=a,y=b,top=d,right=c)
def children(rows,sheet):
    window=view_window(sheet)
    ins=[z for z in rows if in_sheet(z,window) and z['Visible']and not z['IsOff']and not z['IsFrozen']]
    vp=[z for z in ins if z.get('vp')and z['vp']['Width']>.45*(window['right']-window['x'])]
    check(len(vp)==1,'ambiguous sheet main viewport '+sheet['code'])
    v=vp[0]['vp'];check(v['dir']==[0,0,1] and v['On'] and v['Locked']and not v['PerspectiveOn']and not v['NonRectClipOn'],'unsupported projection')
    candidates=[z for z in ins if z['rx']=='TDbSymbNorthThumb' and z['IsPlottable']]
    check(len(candidates)==1,'missing or duplicated native north '+sheet['code'])
    north=candidates[0]
    g=np.asarray(north['g'])
    check(g.shape==(3,2),'unknown grip topology')
    cen,tip,word=g
    r=np.linalg.norm(tip-cen);ray=bearing(v['TwistAngle'])
    check(r>0 and np.linalg.norm((tip-cen)/r-ray)<1e-6,'needle disagrees with actual viewport')
    text=[z for z in north['parts']if z['kind']=='text'and z['text'].strip()=='北']
    check(len(text)==1,'native north character is missing')
    ax=[];ang=[]
    for o in ins:
        if not o['IsPlottable']or not o.get('g'):continue
        gg=np.array(o['g'])
        if o['rx']=='AcDbLine' and np.min(np.linalg.norm(gg-cen,axis=1))<.0001:
            a=gg[np.argmax(np.linalg.norm(gg-cen,axis=1))]-cen
            if r<a[1]<2.3*r and abs(a[0])<.001:ax.append(o)
        if o['rx']=='TDbDimension2'and len(gg)==5 and all(np.linalg.norm(gg-cen,axis=1)<r*2.65):
            legs=(gg[2:4]-cen);legs/=np.linalg.norm(legs,axis=1)[:,None]
            if any(np.linalg.norm(s-ray)<1.e-5 and np.linalg.norm(t-[0,1])<1.e-5 for s,t in (legs,legs[::-1])):ang.append(o)
    rotated=np.linalg.norm(ray-[0,1])>1e-6
    if rotated:
        pairs=[(o,t)for o in ax for t in ang if o['layer']==t['layer']]
        check(len(pairs)==1,'need original north angle and reference ray: '+sheet['code'])
        axis,dim=pairs[0]
    else:
        check(not ang,'unexpected angle on upright sheet')
        axis=dim=None
    return vp[0],north,axis,dim,text[0],r,window
def ink_bounds(page,cad_xy,r,word_box,rot):
    # Use the inside face of the printed border, not the A3 sheet edge or viewport.
    w,h=page.rect.width/MM,page.rect.height/MM
    boxes=[];xb=[];yb=[];circles=[];paths={}
    for part in page.get_drawings():
        color=part.get('color')or part.get('fill')
        if not color or max(color)>.20:continue
        b=np.array(tuple(part['rect']))/MM
        if b[2]-b[0]>w*.7 or b[3]-b[1]>h*.7:
            for edge in part['items']:
                if edge[0]!='l':continue
                x,y=np.array(tuple(edge[1]))/MM;u,v=np.array(tuple(edge[2]))/MM
                if abs(x-u)<.03 and x>w*.8 and abs(v-y)>h*.65:xb.append(x)
                if abs(y-v)<.03 and y<h*.2 and abs(x-u)>w*.65:yb.append(y)
            continue
        if abs((b[0]+b[2])*.5-cad_xy[0])>r*3 or abs((b[1]+b[3])*.5-cad_xy[1])>r*3:continue
        width=(part.get('width')or 0)/MM
        if max(abs(b[2:]-b[:2]-2*r))<.2 and math.dist((b[2:]+b[:2])*.5,cad_xy)<.5:circles.append(b)
        boxes.append(b+np.array([-1,-1,1,1])*width/2)
        wires=[]
        for s in part['items']:
            if s[0]=='l':wires.append(LineString([np.asarray(tuple(p))/MM for p in s[1:3]]))
            if s[0]=='c':
                a,c1,c2,z=np.array([tuple(p)for p in s[1:]])/MM
                u=np.linspace(0,1,21)[:,None]
                wires.append(LineString((1-u)**3*a+3*(1-u)**2*u*c1+3*(1-u)*u*u*c2+u**3*z))
        paths[id(boxes[-1])]=unary_union(wires).buffer(max(.002,width*.5))if wires else rect(*boxes[-1])
    check(xb and yb and len(circles)==1,'missing printed border or circle')
    center=(circles[0][:2]+circles[0][2:])*.5
    right=min(xb);top=max(yb)
    pred=word_box+np.tile(center-cad_xy,2)
    glyphs=[];rest=[]
    for b in boxes:
        if all(b[:2]>=pred[:2]-.25) and all(b[2:]<=pred[2:]+.25):glyphs.append(b)
        else:rest.append(b)
    check(len(glyphs)>=2,'missing north word strokes')
    north=np.array([*np.min(np.array(glyphs)[:,:2],axis=0),*np.max(np.array(glyphs)[:,2:],axis=0)])
    check(max(abs(north-pred))<.49,'unexpected north glyph bounds')
    other=[b for b in rest if min(b[0],b[2])>center[0]-r*1.9 and max(b[0],b[2])<center[0]+r*1.9 and center[1]-r*2.25<b[1]<center[1]-.45*r and b[3]<center[1]+.2*r]
    if rot:check(len(other)>=4,'unreadable angular annotation')
    group=other if rot else []
    word_shape=unary_union([paths[id(b)]for b in glyphs])
    obstacle_shape=unary_union([paths[id(b)]for b in group])if group else None
    measured=(word_shape,obstacle_shape) if group else None
    outside=[b for b in boxes if np.max(np.abs((b[:2]+b[2:])*.5-center))<.3]
    check(outside,'no printed compass circle')
    bounds=outside+group
    return center,north,np.array([*np.min(np.array(bounds)[:,:2],axis=0),*np.max(np.array(bounds)[:,2:],axis=0)]),[float(right),float(top)],measured
def place_word(ray,radial,north,obstacles):
    # Do not apply the tilted prototype's sideways adjustment to a zero-bearing sheet.
    if np.linalg.norm(ray-[0,1])<1.e-6:
        return np.array([-radial[0],0.]) if abs(radial[0])>.05 else np.zeros(2)
    if not obstacles or obstacles[0].distance(obstacles[1])>=.35:return np.zeros(2)
    # Same radius, smallest angular change away from the obstruction.
    # In paper coordinates north is +Y. NE is clockwise; NW is counterclockwise.
    # Select the outside of the angle wedge before comparing angular distances.
    side=1 if ray[0]>1e-8 else (-1 if ray[0]<-1e-8 else 0)
    for sign in ([-side] if side else [1,-1]):
        for i in range(1,46):
            v=math.radians(i*sign);c,s=math.cos(v),math.sin(v)
            d=np.array([[c,-s],[s,c]])@radial-radial
            if side and (side*d[0]<=0 or side*(radial[0]+d[0])<=0):continue
            if translate(obstacles[0],xoff=d[0],yoff=-d[1]).distance(obstacles[1])>=.65:return d
    raise ValueError('no free word position on original radius')
def read_sheet(data,pg):
    viewport,arrow,axis,dim,text,r,w=children(data['rows'],pg)
    c,t,loc=np.array(arrow['g'])
    offset=[w['x'],w['top']];center=(c-offset)*[1,-1]
    bb=(line_ext(text)-np.tile(offset,2))*[1,-1,1,-1];bb=bb[[0,3,2,1]]
    with fitz.open(pg['file'])as doc:
        check(len(doc)==1 and Path(pg['file']).stat().st_size==pg['bytes'],'print page changed')
        c0,north,rest,frame,obstacles=ink_bounds(doc[0],center,r,bb,dim is not None)
    up=bearing(viewport['vp']['TwistAngle'])
    return viewport,arrow,axis,dim,r,c0,north,rest,frame,obstacles,up
def plan(data,proof):
    check(data['sha256']==proof['sha256']and not data['errors'],'incomplete or mixed source')
    choices=[];binding=[]
    for pg in proof['pages']:
        vp,arrow,axis,dim,r,c0,north,body,frame,near,ray=read_sheet(data,pg)
        cen,tip,loc=np.asarray(arrow['g'])
        delta=place_word(ray,loc-cen,north,near)
        txt=north+np.tile(delta*[1,-1],2)
        top=min(body[1],txt[1]);right=max(body[2],txt[2])
        old_gap=frame[0]-right
        check(0<old_gap<=4*r and c0[1]<.35*view_window(pg)['top']-.35*view_window(pg)['y'],'review a non-top-right template')
        gap=max(old_gap, .5*r)
        x=old_gap-gap;y=top-frame[1]-gap
        if abs(x)<.09:x=0.
        if abs(y)<.09:y=0.
        selected=dict(code=pg['code'],h=arrow['h'],vp=vp['h'],axis=axis['h']if axis else None,angle=dim['h']if dim else None,
          before=arrow['g'],word=(loc+delta).tolist() if np.linalg.norm(delta)>1.e-5 else None,dx=round(float(x),2),dy=round(float(y),2))
        choices.append(selected)
        binding.append(dict(code=pg['code'],before_top=round(float(min(north[1],body[1])-frame[1]),3),right=round(float(old_gap),3),target=round(float(gap),3),angle=round(math.degrees(vp['vp']['TwistAngle']),5),gap_to_angle=round(near[0].distance(near[1]),3)if near else None))
    check(len(choices)==len({x['h']for x in choices})==len({x['code']for x in choices}),'reused compass or sheet')
    return choices,binding
def unchanged(before,after,marks):
    old={x['h']:x for x in before['rows']};new={x['h']:x for x in after['rows']}
    check(not after['errors'] and not after['lwdisplay'],'readback or LWDISPLAY')
    check(old.keys()==new.keys() and before['model']==after['model'],'objects changed')
    selected=set()
    for cmd in marks:
        h=cmd['h'];shift=np.array([cmd['dx'],cmd['dy']])
        for key in (h,cmd['angle'],cmd['axis']):
            if not key:continue
            check(key not in selected and key in old,'missing or shared symbol')
            selected.add(key)
            a=old[key];b=new[key]
            for prop in ('rx','layer','layout','Visible','IsOff','IsFrozen','IsPlottable','ColorIndex'):
                check(a[prop]==b[prop],'style or visibility changed '+key)
            g=np.array(a['g'],float)
            if key==h and cmd['word'] is not None:
                g[2]=cmd['word']
            check(np.allclose(np.asarray(b['g']),g+shift,rtol=0,atol=.00001),'north, angle or reference changed '+key)
            check([(v['kind'],v.get('ColorIndex'),v.get('ht'),v.get('text'),v.get('r'))for v in a['parts']]==
                  [(v['kind'],v.get('ColorIndex'),v.get('ht'),v.get('text'),v.get('r'))for v in b['parts']],'symbol construction changed')
    for key in old.keys()-selected:
        a,b=old[key],new[key]
        # Paper-space overall display VP 1 tracks the editor zoom; it is not a sheet viewport.
        if a['rx']=='AcDbViewport'and not a.get('vp') and not a['Visible']:
            check(dict(a,box=b['box'])==b,'background viewport changed')
        else:check(a==b,'unrelated paper object changed '+key)
    return len(selected)
def clip_print(proof,ids):
    pages=[p for p in proof['pages']if p['code'] in ids]
    check(len(pages)==len(set(ids))==len(ids) and {p['code']for p in pages}==set(ids),'need all named sheets exactly once')
    return dict(proof,pages=sorted(pages,key=lambda z:z['code']))
def native_ok(folder):
    r=load(folder/'host.json')['result']
    return r['exited'] and r['exit_code']==0 and not r['timed_out']and not r['private_cad_observed_foreground']
def audit(pre,proof,post,final,expected):
    check(pre['sha256']==proof['sha256'] and post['sha256']==final['sha256'],'print mismatch')
    count=unchanged(pre,post,expected)
    source={p['code']:p for p in proof['pages']};after={p['code']:p for p in final['pages']}
    check(set(source)==set(after)=={m['code']for m in expected},'print scope changed')
    for c,p in source.items():
        check(all(p[k]==after[c][k]for k in ('ctb','device','layout','window','useStyles','units','ratio','media')),'plot setting changed '+c)
    again,metrics=plan(post,final)
    check(all(not m['word']and abs(m['dx'])<1.e-6 and abs(m['dy'])<1.e-6 for m in again),'not stable on replay')
    check(all(abs(r['right']-r['before_top'])<=.10 for r in metrics),'unbalanced ink clearance')
    return dict(sha256=post['sha256'],count=len(metrics),native_objects=count,verified=True,after=metrics)
def perform(job,dest,apply=False):
    import grid_host as gh
    src=Path(job['drawing']);refs=Path(job['references']);proof=load(job['proof'])
    check(sha(src)==job['sha256']==proof['sha256'],'stale input')
    ids=sorted(job['sheets']);basis=clip_print(proof,ids)
    check(ids,'empty scope')
    engine=HERE/'north'
    gh.ROOT=engine
    manifest=load(engine/'build.json')
    check(sha(engine/'GridNative.dll')==manifest['sha'] and sha(engine/'NorthSheet.cs')==manifest['source'],'native adapter mismatch')
    dest.mkdir(parents=True,exist_ok=False)
    def stage(path,sub,rs,codes,**opts):
        return gh.run_stage(path,dest/sub,'图幅指北针',references=gh.Dependencies(path,sha(path),rs),existing=dict(sheets=codes),**opts)
    if job.get('survey'):
        raw=load(job['survey'])
    else:raw=stage(src,'scan',refs,ids)
    marks,prior=plan(raw,basis)
    write(dest/'positions.json',marks);write(dest/'before.json',prior)
    if not apply:return dict(status='PLAN',sheets=len(marks))
    if not any(x['word']or x['dx']or x['dy']for x in marks):
        return dict(status='UNCHANGED',sheets=len(marks))
    def send(fresh,folder):
        check(fresh['sha256']==raw['sha256'] and fresh['rows']==raw['rows'] and fresh['model']==raw['model'],'independent read disagrees')
        return marks
    output=stage(src,'write',refs,ids,plan=send)
    write(dest/'references.json',dict(load(refs),source_sha256=sha(output)))
    post=stage(output,'reopen',dest/'references.json',sorted(p['code']for p in proof['pages']),plot=True)
    check(sha(output)==post['sha256'] and sha(src)==raw['sha256'],'version drift')
    check(all(native_ok(dest/x) for x in ['write','reopen']),'check native host')
    report=audit(raw,basis,post,clip_print(load(dest/'reopen/proof.json'),ids),marks)
    write(dest/'verified.json',report)
    return dict(status='REOPENED_CHECKED',sheets=len(marks),sha256=post['sha256'])
def main():
    parser=argparse.ArgumentParser(description='原生指北针定位。默认只计算，--apply 另存 DWG、重开并实印。')
    parser.add_argument('--job',type=Path,required=True);parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--apply',action='store_true')
    a=parser.parse_args()
    print(json.dumps(perform(load(a.job),a.out.resolve(),a.apply),ensure_ascii=False))
if __name__=='__main__':main()
