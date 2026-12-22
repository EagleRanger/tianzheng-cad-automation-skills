"""Independent audit of post-save native records. Does not import the placement algorithm."""
import sys,math,itertools,json,hashlib
from pathlib import Path
import numpy as np
import shapely as sh
from shapely.geometry import Point,LineString,Polygon,box
def read(p):return json.loads(Path(p).read_bytes())
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def degrees(a,b,c):
    u=a-b;v=c-b
    return math.degrees(math.acos(np.clip(u@v/(np.linalg.norm(u)*np.linalg.norm(v)),-1,1)))
def verts(q):return np.array([pt['p'][:2]for pt in q['v']])
def local_crown_contact(leg, zone, contacts, centres, body_height):
    """Independently verify a short groundcover exit. No contact needs no exception."""
    from shapely.geometry import Point, LineString
    if not contacts:
        return True
    if len(contacts)!=1 or zone is None or body_height<=0:
        return False
    handle,crown=next(iter(contacts.items()))
    centre=Point(centres[handle]["center"][:2])
    if not zone.covers(centre) or not zone.covers(Point(leg.coords[0])):
        return False
    if crown.covers(Point(leg.coords[0])) or leg.distance(centre)<.63*body_height:
        return False
    start=leg.interpolate(2.6*body_height)
    end=Point(leg.coords[-1])
    return not crown.intersects(end if start.equals(end) else LineString([start,end]))


def audit(root,cfg):
    d=read(root/'reopen/native.json');before=read(root/'write/native.json')
    assert d['sha256']==digest(root/'write/saved.dwg')==read(root/'reopen/proof.json')['sha256']
    assert before['sha256']==cfg['sha256']==digest(cfg['drawing'])
    pro={z['h']:z for z in before['rows']};now={z['h']:z for z in d['rows']}
    # Derive the expected union from the original plants, independently of the proposed route.
    import copy
    cfg=copy.deepcopy(cfg)
    original=read(root/'write/write.json')
    assert original['sha256']==d['sha256']
    made={x['text']:x for x in original['rows'] if x.get('text')}
    deleted=set();created=set();combined={};retained=set()
    for node in cfg['nodes']:
        old={g['text']:g for g in node['groups']}
        keep=[]
        # New chain vertices must resolve to known true centres, never inferred from the printed quantity.
        coords={h:np.asarray(rec['center'][:2])for h,rec in node['trees'].items()}
        owner={h:g['text']for g in node['groups']for h in g['trees']}
        for key,g in old.items():
            if key not in now:continue
            if key not in made or not made[key].get('newName'):
                keep.append(g);continue
            ch=made[key]['chain']
            if g['chain']:assert ch==g['chain']
            else:created.add(ch)
            seq=[]
            for pt in verts(now[ch]):
                got=[h for h,t in coords.items() if math.dist(t,pt)<1e-5]
                assert len(got)==1
                seq.append(got[0])
            sources={owner[h] for h in seq}
            assert key in sources and len(sources)>=2 and not sources.intersection(retained)
            retained.update(sources)
            assert sorted(seq)==sorted(h for src in sources for h in old[src]['trees'])
            assert len({(node['trees'][h]['species'],node['trees'][h]['spec'])for h in seq})==1
            total=0
            for src in sources:
                row=old[src]
                assert pro[src]['tt'][0]['s']==pro[key]['tt'][0]['s']
                assert int(pro[src]['tt'][1]['s'])==len(row['trees'])
                total+=int(pro[src]['tt'][1]['s'])
                if src!=key:deleted.update(q for q in (src,row['chain'],row['lead'])if q)
            assert int(now[key]['tt'][1]['s'])==total
            combined[key]=dict(sources=sorted(sources),count=total,order=seq)
            keep.append(dict(g,trees=seq,chain=ch))
        node['groups']=keep
    assert set(pro)-set(now)==deleted and set(now)-set(pro)==created

    from plant_materials import verify_views
    verify_views(cfg,before,d)
    results={}
    for node in cfg['nodes']:
        owners={};labels={};errors=[];stats={};lines={};corners=[];ink=[];texts=[];chain_ids={};tracks=[]
        vv=next(x for x in d['views']if x['h']==node['views'][0]);sc=vv['CustomScale']
        def check(ok,issue):
            if not ok:errors.append(issue)
        def addlabel(k,path,label,role):
            old=pro[k]
            assert now[k]['rx']==old['rx'] and now[k]['Layer']==old['Layer']
            glyphs=[t['s']for t in old['tt']]
            if k in combined:glyphs[1]=str(combined[k]['count'])
            assert glyphs==[t['s']for t in label['tt']]
            for t,t0 in zip(label['tt'],old['tt']):
                assert abs(t['Height']-t0['Height'])<1e-5 and abs(math.remainder(t['Rotation']-t0['Rotation'],2*math.pi))<1e-5
            a,b,c=path;ud=c-b;axis=ud/np.linalg.norm(ud)
            if axis[0]<0:axis=-axis
            normal=np.array([-axis[1],axis[0]]);length=np.linalg.norm(ud)
            left=min(0,axis@ud)
            low=1000;high=-1000;bottom=1000
            parts=[]
            for t in label['tt']:
                r=t['b'];b0=np.array(r[:2]);b1=np.array(r[2:])
                dx=abs(math.cos(t['Rotation']));dy=abs(math.sin(t['Rotation']))
                width,hgt=np.linalg.solve([[dx,dy],[dy,dx]],b1-b0)
                mid=(b1+b0)*.5-b
                x=mid@axis;y=mid@normal
                local=[x-width/2,y-hgt/2,x+width/2,y+hgt/2]
                poly=Polygon(np.array(box(*local).exterior.coords)@np.vstack([axis,normal])+b)
                ink.append((k,poly));parts.append(local)
                low=min(low,local[0]-left);high=max(high,local[2]-left);bottom=min(bottom,local[1])
            letters=''.join(t['s']for t in label['tt'])
            check(low>-.0001 and high<=length+.0001,k+'文字伸出')
            check(abs(math.remainder(math.atan2(axis[1],axis[0])+vv['TwistAngle'],math.pi))<.0001,k+'字向')
            if role!='dual':
                check(bottom>0 and bottom*sc<2,k+'文字脱托')
                check(all(i[2]<j[0]+.0001 for i,j in zip(parts,parts[1:])),k+'字序')
            if role=='lawn':
                check(len(label['gg'])==4 and parts[2][1]>parts[1][1]+.1 and (parts[1][0]-parts[0][2])*sc>.4,k+'面积未同行')
            if role=='dual':check(len(label['gg'])==5 and parts[0][1]>0 and max(z[3]for z in parts[1:])<0,k+'双行超界')
            angles=[degrees(a,b,c)]
            stats[k]=dict(kind=role,word=letters,leg=round(float(np.linalg.norm(a-b)*sc),2),angle=round(angles[0],5),margin_mm=round(float(min(low,length-high)*sc),3),height_mm=round(label['tt'][0]['Height']*sc,4),path=path.tolist(),glyphs=parts)
            check(angles[0]>=89.9999,k+'折角')
            lines[k]=LineString(path)
        population=[]
        for g in node['groups']:
            k=g['text'];lead=verts(now[g['lead']]);chain=g['chain'];path=np.array([node['trees'][h]['center']for h in g['trees']])
            for h in g['trees']:
                assert pro[h]['pt']==now[h]['pt'] and pro[h]['scale']==now[h]['scale']
                population.append(h)
            assert math.dist(lead[0],path[0])<1e-5 or math.dist(lead[0],path[-1])<1e-5
            addlabel(k,lead,now[k],'tree')
            if chain:
                if k not in combined:assert now[chain]['v']==pro[chain]['v']
                observed=verts(now[chain])
                assert any(np.max(np.abs(j-path))<.00001 for j in (observed,observed[::-1]))
                partner=path[1]if math.dist(lead[0],path[0])<1e-5 else path[-2]
                theta=degrees(partner,lead[0],lead[1]);check(theta>=89.9999,k+'组端')
                stats[k]['join']=round(theta,4)
                lines[chain]=LineString(observed);chain_ids[k]=chain
                if k in combined:stats[k]['group']=combined[k]
        assert len(population)==len(set(population))==len(node['trees'])
        from fit_source_edges import dense
        regions={}
        for reg in node['areas']:
            k=reg['label'];note=now[k];xyz=np.array(note['gg'])[[2,0,1],:2]
            ring=None
            for id0 in reg['rings']:
                assert now[id0]['v']==pro[id0]['v']
                pp=[]
                for pt in now[id0]['v']:
                    if not pp or math.dist(pp[-1][:2],pt['p'][:2])>1e-8:pp.append([*pt['p'][:2],pt['b']])
                if math.dist(pp[-1][:2],pp[0][:2])>1e-7:pp.append(pp[0])
                zone=sh.make_valid(Polygon(dense(pp,.05)))
                ring=zone if ring is None else ring.symmetric_difference(zone)
            check(ring.contains(Point(xyz[0])),k+'跨地块')
            regions[k]=ring
            addlabel(k,xyz,note,'lawn'if reg['plant']in cfg['grass']else'dual')
        for (h,l),(k,m)in itertools.combinations(lines.items(),2):
            cut=l.intersection(m)
            if cut.is_empty:continue
            if chain_ids.get(h)==k or chain_ids.get(k)==h:
                own=l if h in chain_ids else m
                if cut.geom_type=='Point' and cut.distance(Point(own.coords[0]))<.00001:continue
            errors.append('交叉 '+h+' '+k)
        # Independently reconstruct actual non-text areas and glyph collisions. No solver scores.
        hard=[]
        for rings in cfg.get('paving',[]):
            face=None
            for hid in rings:
                r=now[hid];pp=[]
                for t in r['v']:
                    if not pp or math.dist(pp[-1][:2],t['p'][:2])>1e-7:pp.append([*t['p'][:2],t['b']])
                if math.dist(pp[0][:2],pp[-1][:2])>1e-7:pp.append(pp[0])
                bound=sh.make_valid(Polygon(dense(pp,.045)))
                face=bound if face is None else face.symmetric_difference(bound)
            hard.append(face)
        crowns={}
        for h,obj in node['trees'].items():
            r=now[h]['b'];cen=Point(obj['center'])
            crowns[h]=Polygon(obj['crown']) if obj.get('crown') else cen.buffer(min(r[2]-r[0],r[3]-r[1])/2,quad_segs=32)
        names=list(crowns)
        cindex=sh.STRtree(list(crowns.values()));hindex=sh.STRtree(hard)
        touched=[]
        for h,st in stats.items():
            poly=LineString(st['path'][:2])
            shelf=LineString(st['path'][1:])
            if len(hindex.query(shelf,predicate='intersects')):errors.append('横托压铺装 '+h)
            if len(cindex.query(shelf,predicate='intersects')):errors.append('横托压树冠 '+h)
            hits=cindex.query(poly,predicate='intersects')
            if st['kind']!='tree' and len(hits):
                contacts={names[i]:crowns[names[i]] for i in hits}
                height=now[h]['tt'][0]['Height']
                if not local_crown_contact(poly,regions[h],contacts,node['trees'],height):
                    errors.append('地被触冠超出本区单冠范围 '+h+'/'+','.join(sorted(contacts)))
            for cid in hits:
                target=names[cid]
                if st['kind']=='tree' and math.dist(st['path'][0],node['trees'][target]['center'])<1e-6:continue
                if st['kind']=='tree' or crowns[target].contains(Point(st['path'][0])):errors.append('引线穿冠或落点被遮挡 '+h+'/'+target)
                touched.append((h,target))
        for h,poly in ink:
            if len(hindex.query(poly,predicate='intersects')):errors.append('文字压铺装 '+h)
            if len(cindex.query(poly,predicate='intersects')):errors.append('文字压树冠 '+h)
        D=sh.STRtree(list(lines.values()));keys=list(lines)
        for ii,(h,poly) in enumerate(ink):
            for i in D.query(poly,predicate='intersects'):
                errors.append('压线 '+h+' '+keys[i])
        for (h,a),(k,b) in itertools.combinations(ink,2):
            if h!=k and a.intersects(b):errors.append('叠字 '+h+' '+k)
        results[node['name']]=dict(labels=stats,trees=len(population),errors=errors,crown_contacts=touched)
    return results

def bypage(root,cfg,report):
    """Recover the model-to-PDF translation from actual black vector line segments.
    Both leg endpoints and both shelf endpoints must agree on at least one print.
    """
    import fitz
    from collections import Counter
    import re
    native=read(root/'reopen/native.json')
    pages=read(root/'reopen/proof.json')['pages']
    bound=[(nd,v)for nd in cfg['nodes']for v in nd['views']]
    if len(pages)!=len(bound):raise ValueError('Missing plot/view binding')
    checks=[];seen=set();allkeys=set()
    for (nd,h),pdf in zip(bound,pages):
        name=nd['name'];v=next(x for x in native['views']if x['h']==h)
        th=v['TwistAngle'];c,s=math.cos(th),math.sin(th)
        matrix=np.array([[c,-s],[-s,-c]])*(72/25.4*v['CustomScale'])
        O=np.array(v['target'][:2])
        labels=report[name]['labels'];doc=fitz.open(root/'reopen/proof_pdf'/Path(pdf['file']).name)
        page=doc[0]
        assert len(doc)==1 and abs(page.rect.width-1191)<3 and abs(page.rect.height-842)<3
        seg=np.array([[[p[1].x,p[1].y],[p[2].x,p[2].y]] for q in page.get_drawings() if q['color']==(0.,0.,0.) for p in q['items'] if p[0]=='l'and abs(p[1]-p[2])>1])
        seg=np.vstack([seg,seg[:,::-1]])
        dv=seg[:,1]-seg[:,0];delta=[]
        lines={k:(np.array(q['path'])-O)@matrix for k,q in labels.items()}
        length=lambda x: np.linalg.norm(x,axis=-1)
        for k,line in lines.items():
            allkeys.add((name,k))
            for a,b in zip(line,line[1:]):
                ix=np.flatnonzero(length(dv-(b-a))<.32)
                if 0<len(ix)<80:delta.extend((seg[ix,0]-a).tolist())
        d0=np.array(delta)
        if not len(d0):raise ValueError('No printed guides for '+h)
        point,n=Counter(map(tuple,np.round(d0))).most_common(1)[0]
        offset=np.median(d0[length(d0-point)<1.45],axis=0)
        found={};digitized={}
        for k,line in lines.items():
            hits=[]
            for a,b in zip(line,line[1:]):
                ix=np.flatnonzero((length(seg[:,0]-a-offset)<.38)&(length(seg[:,1]-b-offset)<.38))
                if len(ix):hits.append(int(ix[0]))
            if len(hits)!=2:continue
            found[k]=(line+offset).round(2).tolist()
            digitized[k]=[LineString(seg[i]) for i in hits]
            seen.add((name,k))
        pairs=[(a,b)for a,b in itertools.combinations(digitized,2)if any(g.intersects(z)for g in digitized[a]for z in digitized[b])]
        # Check titles in every visible repeat, even if another sheet contains a full copy.
        # Cutting a count chain at a sheet boundary does not split the tree group.
        win=np.array(v['target'][:2])-O
        centre=win@matrix+offset+np.asarray(v['view'])*np.array([1,-1])*v['CustomScale']*72/25.4
        half=np.array([v['Width'],v['Height']])*(36/25.4)
        frame=box(*(centre-half),*(centre+half))
        edge_issues=[]
        for owner_id,label in labels.items():
            x,y=lines[owner_id][1]+offset
            z=v['CustomScale']*72/25.4
            glyphs=sh.union_all([box(x+lo*z,y-top*z,x+hi*z,y-bottom*z)for lo,bottom,hi,top in label['glyphs']])
            if not frame.intersects(glyphs):continue
            if not frame.covers(glyphs):edge_issues.append([owner_id,'clipped_text'])
            elif owner_id not in found:edge_issues.append([owner_id,'visible_text_without_full_leader'])
        assert len(found)>0,'unrecognized page '+h
        checks.append(dict(code=pdf['code'],node=name,view=h,sha=digest(root/'reopen/proof_pdf'/Path(pdf['file']).name),count=len(found),locations=found,pairs=pairs,edge_issues=edge_issues,origin=O.tolist(),matrix=matrix.tolist(),offset=offset.tolist()))
    return dict(prints=checks,missing=sorted(allkeys-seen),total=len(seen))
def read_plant_heights(native, prints, labels):
    """Measure each actual occurrence. The separate area exponent is not body text."""
    import sys
    suite = str(Path(__file__).resolve().parents[1])
    if suite not in sys.path:
        sys.path.insert(0, suite)
    from river_notes.viewport_text import FLOOR, NORMAL, paper_height, nominal
    by_handle = {r["h"]: r for r in native["rows"]}
    views = {r["h"]: r for r in native["views"]}
    issues, seen, low = [], set(), set()
    occurrences = 0
    for page in prints:
        node, view, code = page["node"], page["view"], page["code"]
        for handle in page["locations"]:
            occurrences += 1
            seen.add((node, handle))
            try:
                parts = by_handle[handle]["tt"]
                scale = views[view]["CustomScale"]
                kind = labels[node]["labels"][handle]["kind"]
                if not parts or not all(isinstance(t.get("s"), str) for t in parts):
                    raise ValueError("missing text")
                # Only a distinct final 2 after the metre unit is an exponent.
                if (kind in ("dual","lawn") and len(parts) >= 3
                        and parts[-1]["s"].strip() in ("2","²")
                        and parts[-2]["s"].strip().lower().endswith("m")):
                    parts = parts[:-1]
                height = min(paper_height(t["Height"],scale) for t in parts)
                if height < FLOOR-1e-7:
                    low.add((node,handle))
                    issues.append(dict(code=code,view=view,handle=handle,reason="LOW",
                                       body_mm=round(height,5),preferred_model=nominal(scale),
                                       minimum_model=nominal(scale,dense=True)))
            except (KeyError, TypeError, ValueError, IndexError):
                issues.append(dict(code=code,view=view,handle=handle,reason="MISSING_EVIDENCE"))
    required={(node,h) for node,values in labels.items() for h in values["labels"]}
    for node,handle in sorted(required-seen):
        issues.append(dict(node=node,handle=handle,reason="NOT_PRINTED"))
    return dict(status="REVIEW_REQUIRED" if issues or not seen else "HEIGHT_ONLY_OK",
                minimum_mm=FLOOR,preferred_mm=NORMAL,checked_occurrences=occurrences,
                labels=len(seen),low_labels=len(low),issues=issues,
                basis="reopened native body * actual viewport scale, A3 at 1:1",
                visual_acceptance=False)


def complete(root,cfg):
    rows=audit(root,cfg)
    native={k:r['errors'] for k,r in rows.items() if r['errors']}
    pg=bypage(root,cfg,rows)
    ok=not native and not pg['missing'] and not any(p['pairs'] for p in pg['prints'])
    edges=[[page['code'],*issue] for page in pg['prints'] for issue in page['edge_issues']]
    height_check=read_plant_heights(read(root/'reopen/native.json'),pg['prints'],rows)
    return dict(status='REVIEW_PRINTS' if ok else 'FAIL',errors=native,details=rows,
                edge_issues=edges,body_heights=height_check,**pg)
