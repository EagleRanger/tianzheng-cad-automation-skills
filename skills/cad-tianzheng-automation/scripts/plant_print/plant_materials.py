"""Keep existing bound paving in planting outputs. Never edit a paving surface."""
from pathlib import Path
import json
import math
import copy
import re
from collections import Counter
import viewport_materials as display


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def bindings(cfg):
    handles=[v for node in cfg['nodes'] for v in node['views']]
    codes=cfg['sheets']
    require(len(codes)==len(handles)==len(set(codes))==len(set(handles))>0,
            'one planting viewport required per registered sheet')
    return [dict(vp=v,code=code,family='planting',title='') for v,code in zip(handles,codes)]


def scope(cfg):
    views=bindings(cfg)
    return dict(paving=cfg['paving'],plant_views=display.views_for_paving(views))


def display_changes(cfg,raw):
    if not cfg.get('paving'):
        return []
    surfaces=raw.get('paving')
    require(isinstance(surfaces,list),'missing native paving receipt')
    wanted=Counter('/'.join(sorted(h.upper() for h in rings)) for rings in cfg['paving'])
    require(all(k and count==1 for k,count in wanted.items()),'duplicate or empty paving footprint')
    got=Counter(x['key'] for x in surfaces)
    require(wanted==got,'paving footprint lacks a unique linked hatch: '+str(wanted-got))
    layers={item['layer'] for item in surfaces}
    frozen={v['h']:v['frozen'] for v in raw['views']}
    edits=display.requirements(bindings(cfg),layers,frozen)
    pending={e['layer'] for e in edits}
    for row in surfaces:
        require(row['visible'],'nonprinting or hidden paving '+row['h'])
        require(row['layer'] not in pending or row['dedicated'],
                'mixed layer with hidden paving, separate first: '+row['layer'])
    return edits


def verify_views(cfg,first,after):
    expected=copy.deepcopy(first['views'])
    if first.get('paving') is None and after.get('paving') is None:
        require(expected==after['views'],'legacy viewport mismatch')
        return None
    changes=display_changes(cfg,first)
    require(not display_changes(cfg,after),'paving remains frozen on reopen')
    require(first.get('paving')==after.get('paving'),'paving object or pattern changed')
    require(first.get('paper')==after.get('paper'),'plot viewport changed')
    by_handle={v['h']:v for v in expected}
    for edit in changes:
        by_handle[edit['viewport']]['frozen'].remove(edit['layer'])
    require(expected==after['views'],'non-paving viewport property changed')
    return changes


def restore(cfgfile,prior,root,host):
    cfg=host.load(cfgfile)
    src=Path(cfg['drawing']);refs=Path(cfg['references'])
    key=host.sha(src)
    before=host.load(prior/'reopen/native.json')
    require(before['sha256']==key==cfg['sha256'] and
            host.load(prior/'reopen/proof.json')['sha256']==key,'different saved revision')
    original=host.load(prior/'独立复核.json')
    require([(q['code'],q['view']) for q in original['prints']]==
            [(v['code'],v['vp']) for v in bindings(cfg)],'sheet or viewport not in the original planting review')
    require(not root.exists() and cfg.get('paving'),'require a new folder and known paving boundaries')
    root.mkdir(parents=True)
    host.ROOT=Path(__file__).resolve().parent/'native'
    module=host.ROOT/'GridNative.dll'
    require(host.sha(module)==host.load(module.with_name('build.json'))['sha'],'native module mismatch')
    existing=dict(read_trees=True,paving_only=True,sheets=cfg['sheets'],ticks=[],tick_layers=[],
                  labels=[],protect=[],retire=[],**scope(cfg))
    host.write(root/'start.json',dict(job=str(cfgfile),source=key,prior=str(prior),
               job_sha=host.sha(cfgfile),module_sha=host.sha(module)))
    def plan(raw,folder):
        require(raw['rows']==before['rows'] and raw['views']==before['views'],'scope mismatch with original saved readback')
        changes=display_changes(cfg,raw)
        host.write(root/'display-changes.json',changes)
        return [dict(kind='plant_paving',key='display')] if changes else []
    update=host.run_stage(src,root/'write','种植',existing=existing,plan=plan,
                          references=host.Dependencies(src,key,refs))
    first=host.load(root/'write/native.json')
    if isinstance(update,dict):
        require(not display_changes(cfg,first),'unresolved changes')
        result=dict(saved=key,drawing=str(src),reused=True,source=key,
                    readback=str(root/'write/native.json'),proof=str(prior/'reopen/proof.json'))
    else:
        digest=host.sha(update)
        receipt=host.load(root/'write/write.json')
        require(receipt['module_sha256']==host.sha(module) and receipt['input']==key,'wrong writer')
        new_refs=root/'refs.json'
        host.write(new_refs,dict(host.load(refs),source_sha256=digest))
        fresh=host.run_stage(update,root/'reopen','种植',existing=existing,plot=True,
                            references=host.Dependencies(update,digest,new_refs))
        require(fresh['sha256']==digest and fresh['rows']==first['rows'],'model entities or annotations changed')
        verify_views(cfg,first,fresh)
        result=dict(saved=digest,drawing=str(update),reused=False,source=key,
                    readback=str(root/'reopen/native.json'),proof=str(root/'reopen/proof.json'))
    require(host.sha(src)==key,'source changed during paving review')
    host.write(root/'stage.json',result)
    return result


def print_evidence(cfg,raw,proof,folder):
    """Require actual printed pattern strokes inside each footprint on every relevant sheet."""
    import fitz
    import shapely as sh
    import shapely.affinity
    from shapely.geometry import LineString, Polygon, box
    from fit_source_edges import dense

    require(raw['sha256']==proof['sha256'] and proof['status'].startswith('PLOTTED'),'paving proof stale')
    require(not display_changes(cfg,raw),'paving layer frozen in a required viewport')
    view={v['h']:v for v in raw['views']}
    paper={v['h']:v for v in raw['paper']}
    objects={r['h'].upper():r for r in raw['rows']}
    surfaces={}
    for hatch in raw['paving']:
        zone=None
        for h in hatch['key'].split('/'):
            b=objects[h]
            require(b.get('Closed') and len(b['v'])>=2,'unbound paving loop '+h)
            pts=[]
            for node in b['v']:
                if not pts or math.dist(pts[-1][:2],node['p'][:2])>1e-8:
                    pts.append([*node['p'][:2],node['b']])
            if math.dist(pts[0][:2],pts[-1][:2])>1e-8:pts.append(pts[0])
            area=sh.make_valid(Polygon(dense(pts,.025)))
            zone=area if zone is None else zone.symmetric_difference(area)
        require(zone is not None and zone.area>0,'empty paving '+hatch['h'])
        surfaces[hatch['h']]=zone
    links=bindings(cfg)
    require([v['code']for v in links]==[q['code'] for q in proof['pages']],'paving page order')
    pages=[]
    for pair,q in zip(links,proof['pages']):
        vp=pair['vp']
        cam=view[vp];sheet=paper[vp]
        require(sheet['layout']==q['layout'] and not sheet['clip'] and not sheet['perspective'] and
                cam['direction']==[0,0,1] and q.get('useStyles') and q['ratio']==1 and q['units']=='Millimeters',
                'check paper mapping '+vp)
        window=list(map(float,re.findall(r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)',str(q['window']))))
        require(len(window)==4,'print window missing')
        x0,y0,x1,y1=window
        x,y=sheet['pc'][:2]
        require(x0<x<x1 and y0<y<y1,'viewport does not belong to page '+q['code'])
        scale=cam['CustomScale']
        cs=math.cos(cam['TwistAngle']);sn=math.sin(cam['TwistAngle'])
        px=x-x0;py=y1-y
        xx,yy=cam['target'][:2];dx,dy=cam['view'][:2]
        trans=[scale*cs,-scale*sn,-scale*sn,-scale*cs,
               px-scale*(cs*xx-sn*yy+dx),py+scale*(sn*xx+cs*yy+dy)]
        clip=box(px-cam['Width']/2,py-cam['Height']/2,px+cam['Width']/2,py+cam['Height']/2)
        original=folder/Path(q['file']).name
        require(original.stat().st_size==q['bytes'],'plot size changed '+q['code'])
        with fitz.open(original)as doc:
            require(len(doc)==1 and abs(doc[0].rect.width*25.4/72-(x1-x0))<.8 and
                    abs(doc[0].rect.height*25.4/72-(y1-y0))<.8,'unexpected print scale')
            strokes=doc[0].get_cdrawings()
        checks=[]
        for obj in raw['paving']:
            region=sh.affinity.affine_transform(surfaces[obj['h']],trans).intersection(clip)
            if region.area<1e-6:continue
            core=region.buffer(-.06)
            n=0;length=0.
            for path in strokes:
                name=re.sub(r'^(?:\$\d+\$)+','',path.get('layer') or '')
                if name.casefold()!=obj['layer'].casefold():continue
                if path['type']not in ('s','fs') or path.get('stroke_opacity',1)<=0:continue
                colour=path.get('color')
                if colour and min(colour)>.985:continue
                for item in path['items']:
                    if item[0]!='l':continue
                    line=LineString([(x*25.4/72,y*25.4/72) for x,y in item[1:3]])
                    size=line.intersection(core).length
                    if size>.08:
                        n+=1;length+=size
            checks.append(dict(handle=obj['h'],layer=obj['layer'],pattern=obj['PatternName'],
                               area_mm2=round(region.area,3),segments=n,length_mm=round(length,3)))
        pages.append(dict(code=q['code'],vp=vp,coverage=checks,
                          missing=[t['handle'] for t in checks if not t['segments']]))
    return dict(pages=pages,visible_occurrences=sum(len(p['coverage']) for p in pages),
                missing=[(p['code'],h) for p in pages for h in p['missing']])


def verify_restore(cfgfile,prior,root,host):
    from verify_after import bypage, read_plant_heights
    cfg=host.load(cfgfile)
    begin=host.load(root/'start.json')
    saved=host.load(root/'stage.json')
    require(begin['job_sha']==host.sha(cfgfile) and begin['source']==cfg['sha256']==host.sha(cfg['drawing'])
            and begin['prior']==str(prior.resolve()),'different input or baseline')
    version=host.sha(saved['drawing'])
    first=host.load(root/'write/native.json')
    baseline=host.load(prior/'reopen/native.json')
    current=host.load(Path(saved['readback']))
    pages=host.load(Path(saved['proof']))
    require(baseline['sha256']==first['sha256']==cfg['sha256'] and
            version==saved['saved']==current['sha256']==pages['sha256'],'unbound version')
    require(first['rows']==current['rows']==baseline['rows'] and
            first['views']==baseline['views'],'model changed')
    changes=verify_views(cfg,first,current)
    require(changes==host.load(root/'display-changes.json'),'wrong view delta')
    for stage in (['write'] if saved['reused'] else ['write','reopen']):
        meta=host.load(root/stage/'host.json')['result']
        require(meta['exited'] and not meta['timed_out'] and not meta['exit_code'] and
                not meta['private_cad_observed_foreground'],'review planting host '+stage)
    inputs=host.load(prior/'独立复核.json')
    ref=prior if saved['reused'] else root
    require(Path(saved['proof']).resolve()==(ref/'reopen/proof.json').resolve(),'unexpected proof location')
    result=print_evidence(cfg,current,pages,ref/'reopen/proof_pdf')
    require(not result['missing'],'paving not visible on printed page: '+str(result['missing']))
    check=bypage(ref,cfg,inputs['details'])
    require(not check['missing'] and not any(p['pairs'] or p['edge_issues'] for p in check['prints']),
            'review label visibility and crossings')
    require(len(inputs['prints'])==len(check['prints']) and all(
        (old['code'],old['view'],old['locations'])==(cur['code'],cur['view'],cur['locations'])
        for old,cur in zip(inputs['prints'],check['prints'])),'a label moved or disappeared')
    heights=read_plant_heights(current,check['prints'],inputs['details'])
    require(heights['status']=='HEIGHT_ONLY_OK','review undersized planting annotation')
    return dict(**saved,changes=changes,body_heights=heights,paving=result,
                prints=check['prints'],visual_acceptance=False,status='REVIEW_PRINTS')
