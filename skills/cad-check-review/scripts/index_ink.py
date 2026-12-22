"""Screen plotted Tianzheng index captions against their own stem and background ink.
Coordinates are measured from the actual printed viewport. No sheet approval here.
"""
import json,math,hashlib
from pathlib import Path
from index_paper import label, require
MM=72/25.4

def load(p):return json.loads(Path(p).read_bytes())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def measure(paths,start,elbow,tip,info,clearance):
    # Support horizontal native shelves. Text may project past the elbow.
    from math import hypot
    x,y=start
    if abs(elbow[1]-y)>.25:return dict(review=['nonhorizontal'],issues=[])
    s=1 if elbow[0]>x else -1
    length=abs(elbow[0]-x)
    report=dict(issues=[],review=[],bands={},bearing_mm=round(length/MM,3))
    for side,fields in [('up',info['UpText']),('down',info['DownText'])]:
        if not fields:continue
        segments=[];grey=[]
        # A text stroke must sit on the named side of the bearing. Don't crop it
        # at the bend: that loses exactly the part extending into the stem.
        for box,color,seq in paths:
            x0,y0,x1,y1=box
            if x1-x0>8*MM or y1-y0>6*MM:continue
            if side=='up' and not (y-8*MM<y0 and y1<y-.35):continue
            if side=='down' and not (y+.35<y0 and y1<y+8*MM):continue
            a,b=sorted(((x0-x)*s,(x1-x)*s))
            if b<0 or a>length+3*MM:continue
            if color==(0.,0.,0.) and a>.1 and b<length+3*MM:
                segments.append((x0,y0,x1,y1,a,b))
        if not segments:
            report['issues'].append(side+'_missing_ink');continue
        # Select the continuous run adjoining the circle. A native lower line
        # can occupy a fraction of the upper shelf.
        segments.sort(key=lambda r:r[4])
        run=[];end=0
        for r in segments:
            if r[4]>end+3.8*MM:break
            run.append(r);end=max(end,r[5])
        if not run:
            report['review'].append(side+'_unresolved');continue
        ix=min(r[0] for r in run);iy=min(r[1] for r in run)
        ax=max(r[2] for r in run);ay=max(r[3] for r in run)
        near=(length-end)/MM
        if near<clearance:report['issues'].append(side+'_own_leg')
        for box,color,seq in paths:
            if color is None or max(color)<.06:continue
            x0,y0,x1,y1=box
            if x1<ix or x0>ax or y1<iy or y0>ay:continue
            if max(x1-x0,y1-y0)>5*MM:continue
            if any(not (x1<r[0] or x0>r[2] or y1<r[1] or y0>r[3]) for r in run):grey.append(seq)
        if len(set(grey))>=3:report['issues'].append(side+'_background_text')
        elif grey:report['review'].append(side+'_fine_ink')
        report['bands'][side]=dict(ink_box=[round(v,3)for v in (ix,iy,ax,ay)],
            net_to_elbow_mm=round(near,3),background_strokes=len(set(grey)))
    return report

def inspect(data):
    import fitz
    native=load(data['native']);proof=load(data['plot_receipt'])
    require(native['source_sha256']==data['sha256']==proof['source_sha256'] and
            proof['status']=='PLOTTED' and proof['saved_source_unchanged'],'different native and print')
    rows=proof['rows'];codes=[p['code'] for p in rows];objects={x['handle']:x for x in native['entities'] if x['type']=='TDbSymbIndexPointer'}
    require(set(objects)==set(data['views']) and objects,'incomplete printed pointer inventory')
    checks=[];cache={}
    for h,v in data['views'].items():
        o=objects[h];p=rows[v['page']-1];code=p['code']
        require(p['paper_scale']=='1:1' and code==v['code'],'sheet mismatch')
        if code not in cache:
            require(Path(p['output']).stat().st_size==p['bytes'],'print file changed')
            with fitz.open(p['output']) as pdf:
                require(len(pdf)==1,'one sheet per PDF required')
                cache[code]=[(it['rect'],it.get('color'),it['seqno']) for it in pdf[0].get_cdrawings()]
        def project(pt):
            a=math.radians(v['angle']);cx,cy=v['anchor'];X,Y=v['from']
            u,w=(pt[0]-X)*v['scale']*MM,(pt[1]-Y)*v['scale']*MM
            return [cx+math.cos(a)*u-math.sin(a)*w,cy-math.sin(a)*u-math.cos(a)*w]
        start,bend,tip=map(project,o['grips'][:3])
        row=measure(cache[code],start,bend,tip,o['properties'],data.get('min_gap_mm',1))
        top,bottom=[z['text'] for z in o['display']['pieces'][0]['pieces'][2:4]]
        want=label(v['target'],codes,code)
        if bottom!=want or top!=v['top']:row['issues'].append('sheet_reference')
        if math.dist(o['grips'][2][:2],v['tip'])>1.e-5:row['issues'].append('anchor')
        row.update(handle=h,code=code,upper=top,lower=bottom,expected=want,target=v['target'])
        checks.append(row)
    return dict(status='REVIEW_REQUIRED' if any(x['issues'] or x['review'] for x in checks) else 'SCREENED',
                sha256=data['sha256'],approved=False,checks=checks)

def main():
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('--index-ink',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    result=inspect(load(args.index_ink))
    with args.out.open('x',encoding='utf8') as f:json.dump(result,f,ensure_ascii=False,indent=2)
    print(result['status'],len(result['checks']))
    return 2 if result['status']=='REVIEW_REQUIRED' else 0
