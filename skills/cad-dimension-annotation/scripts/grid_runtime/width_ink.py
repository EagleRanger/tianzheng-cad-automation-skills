"""Recover the plotted digit group of native tangent cross-width objects.
Only inspect black vector strokes. Incomplete evidence is reported separately.
"""
import math
import numpy as np
import fitz
from radius_text_spacing import width_text_above_line
from dimension_line_support import _segments
from road_ink_screen import _text_paths, _gap, _leaders, paths_mm

def width_ink(native,proof,paper_height):
    groups=[]
    for v,plot,paper in zip(native['view'],native['plots'],proof['pages']):
        if plot['code']!=paper['code'] or native['sha256']!=proof['sha256']:
            raise ValueError("不同版本或图幅")
        x,y,X,Y=plot['window']
        import grid_projection
        project=grid_projection.pdf(v,plot['window'])
        offset=np.array([v['paper'][0]-x,v['paper'][1]-Y])
        def xy(pt):return project(pt)*[1,-1]
        with fitz.open(paper['file']) as doc:
            objects=doc[0].get_drawings()
        all_strokes=paths_mm(objects,_segments)
        centers=np.asarray([(v.min(axis=(0,1))+v.max(axis=(0,1)))/2 for _,v,_ in all_strokes])
        visible={q['h']for q in native['annotations'] if q.get('tt') and q['Visible'] and q['IsPlottable']
                 and not q['IsOff'] and not q['IsFrozen'] and q['Layer'] not in v['frozen']}
        leaders=_leaders(native,visible,project)
        paths={}
        for i,item in enumerate(objects):
            if (item['type']!='s' or not item['color'] or max(item['color'])>.2
                    or (item.get('width') or 0)<.18 or len(item['items'])<2):continue
            paths[i]=(np.array([[list(a),list(b)]for raw in item['items']for a,b in _segments(raw)])*[25.4/72,-25.4/72],
                      item['width']*25.4/72)
        for ob in native['annotations']:
            if not ob.get('tlinear') or not ob['Visible'] or ob['Layer'] in v['frozen']:continue
            a,b=xy(ob['g'][2]),xy(ob['g'][3])
            center=(a+b)/2
            if np.any(abs(center-offset)>np.array([v['Width'],v['Height']])/2):continue
            if (b[0]-a[0])< -1e-8 or (abs(b[0]-a[0])<1e-8 and b[1]<a[1]):a,b=b,a
            u=(b-a)/np.linalg.norm(b-a);n=np.array([-u[1],u[0]])
            text=xy(ob['g'][4])
            # Use the measured native child for new output. A historical run
            # may only carry its donor height. Never substitute today's target.
            child=ob['tlinear'].get('childHeight')
            if child is not None:
                if len(child)!=2 or not all(math.isfinite(t) and t>0 for t in child):
                    raise ValueError('unreadable native width height '+ob['h'])
                observed=child[0]*child[1]*v['CustomScale']
            else:
                observed=paper_height*v['CustomScale']*ob['tlinear']['scale']
            H=observed
            cnt=len(str(round(math.dist(a,b)/v['CustomScale']*1000)))
            local={}
            for k,(p,w) in paths.items():
                if not len(p) or math.dist(p[0,0],text)>H*2.8:continue
                line=(p.reshape(-1,2)-text)@np.column_stack((u,n))
                if max(abs(line[:,1]))<=.65*H and .78*H<np.ptp(line[:,1])<1.22*H and max(abs(line[:,0]))<2*H:
                    local[k]=line
            candidates=[list(range(k,k+cnt)) for k in local if all(i in local for i in range(k,k+cnt))]
            row=dict(handle=ob["h"],sheet=plot["code"],distance_mm=round(float((text-center)@n),4),H=H,height_source="native_child" if child is not None else "legacy_donor",
                     center_error_mm=round(float((text-center)@u),4),printed=False,pass_check=False)
            groups.append(row)
            if len(candidates)!=1:continue
            ids=candidates[0]
            ink=dict(handle=ob['h'],ink_source="plotted_strokes",paths_mm=np.concatenate([paths[k][0]for k in ids]).tolist(),stroke_width_mm=paths[ids[0]][1])
            near=width_text_above_line(ink,a,b,(H*.3,H*.68))['signed_near_mm']
            cloud=np.concatenate([local[k]for k in ids])
            w=abs(float(.5*(max(cloud[:,0])+min(cloud[:,0]))))
            real=float(np.ptp(cloud[:,1]))
            row.update(printed=True,ids=ids,advance_mm=round(float(np.ptp(cloud[:,0])),4),near_gap_mm=round(float(near),4),real_height_mm=round(real,4),ink_offset_mm=round(w,4),
                       pass_check=bool(abs(row['center_error_mm'])<.08 and H*.30<=near<=H*.68 and w<.4 and abs(real-H)<.2 and abs(H-paper_height)<.001))
            pts=np.concatenate([paths[k][0] for k in ids])*[1,-1]
            mid=pts.mean(axis=(0,1))
            pen=paths[ids[0]][1]/2
            contacts=[]
            for key,(kind,seg,low,high) in leaders.items():
                if np.any(low>mid+10) or np.any(high<mid-10):continue
                if _gap(pts,seg)<=pen+.127:contacts.append([key,kind])
            for note in native['annotations']:
                if note['h'] not in visible:continue
                for tx in note['tt']:
                    if math.dist(mid,project(np.array(tx['b']).reshape(2,2).mean(axis=0)))>26:continue
                    part=_text_paths(tx,project,v['CustomScale'],all_strokes,centers)
                    if not part:continue
                    if _gap(pts,part[0])<=pen+part[1]:contacts.append([note['h'],'text'])
            row['contacts']=contacts
            row['pass_check']=row['pass_check'] and not contacts
    return groups
