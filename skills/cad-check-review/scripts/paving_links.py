"""Resolve same-revision pavement dependencies with the existing CAD relation graph."""
import argparse,sys
from contextlib import closing
import hashlib,json,sqlite3
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[2]/"cad-dimension-annotation/scripts/grid_runtime/deps"))
import numpy as np
import cad_object_relations as rel
from road_endpoint_contacts import same_primitive_contact
import paving_shared_boundary as edge

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def filedata(path):
    return json.loads(Path(path).read_bytes())

def read_objects(receipt):
    rows=receipt['items']
    objects={}
    for item in rows:
        if 'verts' not in item:continue
        v=np.array(item['verts'],float)
        # Some independent readers omit the implicit last-to-first hatch edge.
        if (item['closed'] or item['type']=='HATCH') and np.linalg.norm(v[0,:2]-v[-1,:2])>1.e-7:
            v=np.vstack([v,v[0]])
        k=item['h']
        if k in objects:raise ValueError('duplicate handle')
        objects[k]=edge.chain(v)
    return objects

def checked(dwg,source):
    r=filedata(source)
    if r['sha'].lower()!=digest(dwg) or r['units']!='Meters':raise ValueError('wrong source revision or units')
    return r

def register(dbfile,lib,dwg,source,definition):
    r=checked(dwg,source)
    version=r['sha'].lower()
    cfg=filedata(definition)
    project=cfg['project_id']
    if cfg['sha'].lower()!=version:raise ValueError('stale relationship proposal')
    tag=project+'-'+version
    rows=r['items'];byid={item['h']:i for i,item in enumerate(rows)}
    if not cfg['rings'] or len(byid)!=len(rows):raise ValueError('empty or ambiguous graph')
    with closing(sqlite3.connect(dbfile)) as db, db:
        db.execute('PRAGMA foreign_keys=ON')
        if not db.execute("select 1 from sqlite_master where name='revisions'").fetchone():
            if db.execute("select 1 from sqlite_master where type='table'").fetchone():raise ValueError('not a new CAD graph')
            rel.create_graph(db,lib)
        db.execute('INSERT OR IGNORE INTO projects VALUES (?,?,?)',(project,project,'paving boundaries'))
        src=digest(source)
        prev=db.execute('SELECT evidence_source FROM revisions WHERE revision_id=?',(tag,)).fetchone()
        if prev:
            stored={k:json.loads(v)['paving'] for k,v in db.execute(
                'SELECT handle,attributes_json FROM nodes WHERE revision_id=?',(tag,)) if 'paving' in json.loads(v)}
            if prev[0]!=src or stored!=cfg['rings']:raise ValueError('revision already bound to different evidence')
            return dict(revision_id=tag,bound=list(stored),existing=True)
        db.execute('INSERT OR IGNORE INTO sources VALUES (?,?,?,?,?,?)',(src,str(source.resolve()),src,'json','native_readback','plan and verification only'))
        db.execute('INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?)',(tag,project,str(dwg),str(dwg.resolve()),'saved_native',version,1,src))
        for k,i in byid.items():
            o=rows[i]
            db.execute('INSERT INTO nodes VALUES (?,?,?,?,?,?,?,?,?,?)',(tag+k,project,tag,'native_entity',k,o['layer'],None,src,'/items/'+str(i),'{}'))
        for dest,definition in cfg['rings'].items():
            if rows[byid[dest]]['type']!='HATCH':raise ValueError('wrong hatch type')
            hatch=rows[byid[dest]]
            if hatch.get('associative') or hatch.get('loops',1)!=1 or hatch.get('loop_count',1)!=1:
                raise ValueError('preserve native dependencies and island loops')
            if not np.isfinite(definition['max_change_m']) or definition['max_change_m']<=0:raise ValueError('need local reach')
            links=definition['links']
            if not links or all(t.startswith('curb') for t,k in links):raise ValueError('missing free edge')
            db.execute('UPDATE nodes SET attributes_json=? WHERE node_id=?',
                       (json.dumps(dict(paving=definition),ensure_ascii=False),tag+dest))
            for i,(kind,k) in enumerate(links):
                if rows[byid[k]]['type']!='LWPOLYLINE' or kind not in ('free','free-','curb-','curb+'):
                    raise ValueError('unsupported boundary role')
                if kind.startswith('curb') and (not links[i-1][0].startswith('free') or not links[(i+1)%len(links)][0].startswith('free')):
                    raise ValueError('need confirmed connected free limits')
                db.execute('INSERT INTO edges VALUES (?,?,?,?,?,?,?,?,?)',
                    (tag+dest+':'+str(i),tag+k,tag+dest,'bounds_pavement','source_bound','["geometry"]',
                     src,'/items/'+str(byid[k]),json.dumps(dict(position=i,role=kind))))
    return dict(revision_id=tag,bound=list(cfg['rings']))

def reconnect(links,objects,reach):
    """Recompute finite material endpoints, keeping both adjacent roles and their true circles."""
    reverse={k for kind,k in links if kind=='free-'}
    if any(k in reverse and kind!='free-' for kind,k in links):raise ValueError('conflicting edge orientations')
    curves={k:edge.reversed_chain(objects[k]) if k in reverse else objects[k].copy() for kind,k in links}
    for i,(kind,k) in enumerate(links):
        if kind.startswith('free'):continue
        for name,start in ((links[i-1][1],False),(links[(i+1)%len(links)][1],True)):
            line,detail=same_primitive_contact(curves[name],curves[k],at_start=start,max_change=reach)
            curves[name]=np.asarray(line,float)
    parts=[]
    for i,(kind,k) in enumerate(links):
        if kind.startswith('free'):
            segment=curves[k]
        else:
            v=curves[k];first=curves[links[i-1][1]][-1,:2];last=curves[links[(i+1)%len(links)][1]][0,:2]
            s=edge.position(v,first,1.e-6);t=edge.position(v,last,1.e-6)
            if kind=='curb-':s,t=t,s
            if t<s and np.linalg.norm(v[0,:2]-v[-1,:2])>1.e-6:
                raise ValueError('wrong side of open curb')
            segment=edge.clockwise_run(v,s,t)
            if kind=='curb-':segment=edge.reversed_chain(segment)
        if parts and np.linalg.norm(parts[-1][-1,:2]-segment[0,:2])>1.e-6:raise ValueError('unjoined material boundary')
        parts.append(segment)
    ring=edge.chain(np.vstack([*[v[:-1]for v in parts],parts[0][0]]),True)
    for k in reverse:curves[k]=edge.reversed_chain(curves[k])
    return curves,ring

def equal(a,b):
    # The final explicit vertex owns no segment. Readers may repeat
    # the first bulge there or use zero. Compare every real outgoing arc.
    return (a.shape==b.shape and np.allclose(a[:,:2],b[:,:2],rtol=0.,atol=1.e-7)
            and np.allclose(a[:-1,2],b[:-1,2],rtol=0.,atol=1.e-9))

def compare_fill(a,b):
    from shapely.geometry import Polygon
    x,y=[Polygon(edge.dense(v,.012,.000002)) for v in (a,b)]
    if not x.is_valid or not y.is_valid or min(x.area,y.area)<=0:raise ValueError('invalid fill ring')
    missing=x.difference(y).area;extra=y.difference(x).area
    return dict(missing_m2=missing,excess_m2=extra,expected_m2=edge.area(a),observed_m2=edge.area(b),
                equal=max(missing,extra,abs(edge.area(a)-edge.area(b)))<=1.e-4)

def sync(dbfile,lib,dwg,source,project,edits,selected=()):
    r=checked(dwg,source);ver=r['sha'].lower()
    ids=list(dict.fromkeys([*edits,*selected]))
    if not ids:raise ValueError('specify changed native handles')
    request=dict(db=str(Path(dbfile).resolve()),project_id=project,drawing_sha256=ver,
                 change='geometry',selectors=[dict(handle=k)for k in ids])
    with closing(sqlite3.connect(Path(dbfile).resolve().as_uri()+'?mode=ro',uri=True))as db:
        db.execute('BEGIN')
        g=rel.object_change(request,lib,_connection=db)
        reg={}
        for obj in g['related']+g['roots']:
            info=db.execute('SELECT attributes_json FROM nodes WHERE node_id=?',(obj['node_id'],)).fetchone()
            config=json.loads(info[0]).get('paving')
            if config:reg[obj['handle']]=config
        read=db.execute('select evidence_source from revisions where revision_id=?',(g['revision_id'],)).fetchone()
        if not read or read[0]!=digest(source):raise ValueError('readback evidence mismatch')
    if not reg:raise ValueError('no registered paving in this scope')
    orig=read_objects(r);work=dict(orig);bound={}
    rows={o['h']:o for o in r['items']}
    for k,v in edits.items():
        if k not in orig or rows[k]['type']!='LWPOLYLINE':raise ValueError('edit a confirmed source polyline')
        work[k]=edge.chain(v,rows[k]['closed'])
        if not rows[k]['closed'] and np.linalg.norm(work[k][0,:2]-work[k][-1,:2])<1.e-7:
            raise ValueError('would close open polyline')

    for k,config in reg.items():
        if k in edits:raise ValueError('supply source edges, not a replacement hatch')
        native=rows[k]
        if native.get('associative') or native.get('loops',1)!=1 or native.get('loop_count',1)!=1:
            raise ValueError('inspect native dependencies and islands')
        curves,ring=reconnect(config['links'],work,config['max_change_m'])
        mismatched=[s for typ,s in config['links']if typ.startswith('free') and not equal(curves[s],work[s])]
        for s in mismatched:work[s]=curves[s]
        result=compare_fill(ring,orig[k])
        result['adjusted_tips']=mismatched
        result['closed_on_readback']=bool(native['closed'] or np.linalg.norm(np.subtract(native['verts'][0][:2],native['verts'][-1][:2]))<=1.e-7)
        result['rewrite']=not result['equal'] or bool(mismatched) or not result['closed_on_readback']
        if result['rewrite']:work[k]=ring
        bound[k]=result
    # Recheck every affected ring after all endpoint moves.
    for k,config in reg.items():
        curves,ring=reconnect(config['links'],work,config['max_change_m'])
        if any(not equal(curves[s],work[s])for _,s in config['links']) or not compare_fill(ring,work[k])['equal']:
            raise ValueError('inconsistent final shared geometry')
    updated={k:v.tolist() for k,v in work.items()if not equal(v,orig[k])}
    # A mathematically closed area alone may print only a subset of its lines.
    # Pass explicit returning point to the CAD polyline-loop writer.
    hatch_payloads={k:np.vstack([work[k][:-1],[*work[k][0,:2],0.]]).tolist() for k in bound if bound[k]['rewrite']}
    updates=[]
    for k in dict.fromkeys([*updated,*hatch_payloads]):
        o=rows[k]
        if k in hatch_payloads:
            # Polyline hatches must return to their start. Compare only unique
            # vertices on readback, since readers encode closure differently.
            vertices=hatch_payloads[k]
        else:
            vertices=(work[k][:-1] if o['closed'] else work[k]).tolist()
        updates.append(dict(handle=k,kind=o['type'],layer=o['layer'],closed=o['closed'],
                            before=o['verts'],vertices=vertices))
    return dict(status='UPDATE_REQUIRED' if updated or hatch_payloads else 'COVERED',drawing_sha256=ver,related=bound,
                updates=updates,hatch_write_vertices=hatch_payloads,
                changes=updated,edge_ids=g['edge_ids'],mode='offline_no_native_writes')

def main():
    if '--native'in sys.argv[1:]:
        import paving_native
        return paving_native.main([a for a in sys.argv[1:] if a!='--native'])
    parser=argparse.ArgumentParser(description='由已登记实边规划同批铺装联动，或按重开实物核缺口。米制单环，不写 DWG。')
    parser.add_argument('action',choices=('register','plan','verify'))
    for name in ('db','dwg','source','request','out'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists():raise FileExistsError(args.out)
    from resolve_cad_method import library_root
    lib=library_root(filedata(Path(__file__).resolve().parents[1]/'references/cad-method-index.json'))
    if args.action=='register':res=register(args.db,lib,args.dwg,args.source,args.request)
    else:
        req=filedata(args.request)
        if req.get('sha') and req['sha'].lower()!=digest(args.dwg):raise ValueError('stale boundary edit')
        if args.action=='verify' and (req.get('edits') or req.get('trend')):raise ValueError('verify requires actual readback')
        if req.get('trend'):
            op=req['trend'];key=op['handle']
            edits=req.setdefault('edits',{})
            if key in edits:raise ValueError('conflicting edit')
            original=read_objects(checked(args.dwg,args.source))[key]
            found=edge.fit_tangent_trend(original,op['guide'],op['radii'],op['turn_sign'],
                                         op.get('protected',[]),op.get('max_tip_gap'))
            edits[key]=found.pop('vertices').tolist()
        res=sync(args.db,lib,args.dwg,args.source,req['project_id'],req.get('edits',{}),req.get('selected',[]))
    if args.action=='plan' and req.get('trend'):res['trend']=found
    args.out.write_text(json.dumps(res,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf8')
    print(json.dumps({k:v for k,v in res.items()if k not in ('changes','updates','edge_ids','hatch_write_vertices')},ensure_ascii=False))
    return 2 if args.action=='verify' and res['status']!='COVERED' else 0
if __name__=='__main__':raise SystemExit(main())
