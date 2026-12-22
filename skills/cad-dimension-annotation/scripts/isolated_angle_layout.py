"""Constrained local angle repair on already plotted, version-bound sheets.

Planning only. A successful proposal is a request for native readback and print
verification, not an edit to the paper evidence. Coordinates below are paper mm.
"""
import math
from pathlib import Path
import numpy as np
import fitz
import shapely as sh
from shapely.geometry import LineString, Point, Polygon, box
from shapely.affinity import translate

from dimension_line_support import _ink
import grid_projection
import road_ink_screen as ink
from layout_policy import calc_angle, need, unit, digest

# All distances here are *ink to ink*, not the planner's text-box to
# line-centre distances. Keep at least 0.40 mm to a neighbouring centre
# line (0.44 on real edges), and one plotted pen plus rounding room.
def _clearance(half, physical=False):
    return max(2*half+.05,(.44 if physical else .40)-half+.04)


def _wire(strokes):
    return sh.multilinestrings(sh.linestrings(np.asarray(strokes)))


def _stroke(strokes, half):
    return _wire(strokes).buffer(half, quad_segs=5)


def _arc(center, ends, radius):
    a,b=[math.atan2(t[1],t[0]) for t in ends]
    sweep=math.remainder(b-a, math.tau)
    count=max(8,math.ceil(abs(sweep)*math.sqrt(radius/(8*.001))))
    phase=np.linspace(a,a+sweep,count+1)
    return LineString(center+radius*np.column_stack((np.cos(phase),np.sin(phase))))


def _distance(shape, obstacles):
    if not len(obstacles):return 999.
    return float(obstacles.query_nearest(shape,all_matches=False,return_distance=True)[1][0])


def _steps(offset, height):
    """Move the body, never shift the word along the arc. Distances in mm."""
    sign=math.copysign(1.,offset)
    yield 'opposite',(-offset,0.,0.)
    # Check both sides at progressively larger offsets. Keep the first
    # feasible interval and balance ink clearance inside that interval.
    end=max(0., min(4*height, 6*height-abs(offset)))
    for label,side in [('farther',sign),('opposite_farther',-sign)]:
        yield label,(offset*side*sign,side,end)
    # In a wedge, increasing the offset can drive the word into the
    # intersecting road. Last resort: recover at most half a text height.
    yield 'nearer',(offset,-sign,min(.5*height,abs(offset)-height))


def _search(start, direction, span, gap, evaluate, limit):
    """Skip only distances that cannot recover the measured deficit.

    Translation of the word and radial expansion of the guide each move
    by at most the chosen radial increment against a fixed obstacle.
    Near contact, refine to 0.01 paper mm instead of jumping over a slot.
    """
    travel=.01
    while travel<=min(span,limit)+1e-8:
        value=start+direction*travel
        reason,scores,plans=evaluate(value,gap)
        yield value,reason,scores,plans
        if not reason:
            limit=min(limit,travel+.5)
            step=.01
        else:
            deficit=scores.get('deficit',0.)
            step=max(.01,min(.25,math.floor(deficit*90)/100))
        travel=round(travel+step,6)


class Page:
    def __init__(self, native, view, plot, entry, folder):
        self.view=view
        self.code=plot['code']
        self.scale=view['CustomScale']
        self.edge_layers=set(native.get('boundary_handles') or [])
        self.project=grid_projection.pdf(view,plot['window'])
        p=self.project(grid_projection.center(view))
        half=np.array([view['Width'],view['Height']])*.5
        self.frame=box(*(p-half),*(p+half))
        path=folder/entry['file']
        self.sha=digest(path)
        with fitz.open(path) as pdf:
            self.draw=pdf[0].get_drawings()
            _,_,paths=_ink(self.draw)
        self.paths={k:(a,w) for k,a,w in paths}
        centers=np.array([(a.min(axis=(0,1))+a.max(axis=(0,1)))/2 for _,a,_ in paths])
        self.glyphs={}
        self.text_ids=set()
        self.rows={}
        self.fallback=[]
        for row in native['annotations']:
            if (not row.get('Visible') or not row.get('IsPlottable') or row.get('IsOff')
                    or row.get('IsFrozen') or row['Layer'] in view['frozen']):
                continue
            h=row['h']
            self.rows[h]=row
            for tx in row.get('tt',[]):
                l,b,r,t=tx['b']
                bounds=Polygon([self.project((x,y)) for x,y in ((l,t),(l,b),(r,b),(r,t))])
                found=ink._text_paths(tx,self.project,self.scale,paths,centers)
                if found:
                    self.text_ids.update(found[2])
                    if row.get('angle') and len(row['tt'])==1:
                        self.glyphs[h]=found
                elif bounds.intersects(self.frame):
                    self.fallback.append(bounds)
        self.leaders=ink._leaders(native,set(self.rows),self.project)
        self.physical=set(o['Layer'] for o in native['model'] if o.get('h') in self.edge_layers or o.get('role') in ('road_edge','paving_edge')
                          or o['Layer'] in ('01-园建','01-广场','01-路沿石-压边'))
        self.dim_layers={r['Layer'] for r in self.rows.values() if r.get('angle') or r.get('linear')}
        self.reserved=[]

    def obstacles(self, target, envelope):
        """Exclude only the target. Keep the other copy of a shared end tick."""
        stacks={key:[] for key in ('edge','text','dimension','coordinate','ticks')}
        omit=set(self.glyphs.get(target,(None,None,()))[2])
        rods=[]
        for h,(role,ls,lo,hi) in self.leaders.items():
            if h==target or not envelope.intersects(box(*lo,*hi)):continue
            if role=='radius_rod':
                rods.append(_wire(ls).buffer(.18))
            elif role=='coordinate':
                stacks['coordinate'].append(_stroke(ls,.13))
            elif role=='dimension':
                stacks['dimension'].append(_stroke(ls,.13))
        for h,row in self.rows.items():
            if h==target or not row.get('angle'):continue
            tip=row['angle'].get('tickProof',{})
            for s,w in zip(tip.get('strokes',[]),tip.get('widths',[])):
                tick=LineString([self.project(v) for v in s])
                if tick.intersects(envelope):
                    stacks['ticks'].append(tick.buffer(w*self.scale/2,cap_style=2))
        stacks['text'].extend(b for b in self.fallback if b.intersects(envelope))
        # Curves and their extensions are separate printed paths. Match
        # extensions by direction and real endpoint, not by path order.
        own=self.rows[target]['angle']
        c=self.project(own['center'])
        ends=[unit(self.project(own[x])-c) for x in ('first','last')]
        radius=math.dist(self.project(own['arc']),c)
        own_ends=[c+d*radius for d in ends]
        removed=set()
        for k,(a,w) in self.paths.items():
            if k in omit:continue
            lo=a.min(axis=(0,1));hi=a.max(axis=(0,1))
            if not envelope.intersects(box(*lo,*hi)):continue
            layer=self.draw[k]['layer']
            if k in self.text_ids:
                group='text'
            elif layer in self.physical:
                group='edge'
            elif layer in self.dim_layers:
                guide=_wire(a)
                if any(rod.covers(guide) for rod in rods):continue
                if layer==self.rows[target]['Layer']:
                    if (self.draw[k]['items'][0][0]=='c' and
                            np.max(abs(np.linalg.norm(a-c,axis=2)-radius))<.17 and
                            all(guide.distance(Point(p))<.17 for p in own_ends)):
                        continue
                    if len(a)==1:
                        own_leg=next((i for i,d in enumerate(ends)
                            if i not in removed and guide.distance(Point(own_ends[i]))<.17
                            and abs(unit(a[0,0]-a[0,1])@d)>.999),None)
                        if own_leg is not None:
                            removed.add(own_leg)
                            continue
                group='dimension'
            elif layer=='DIM_SYMB':
                group='text'
            else:
                continue
            stacks[group].append(_stroke(a,w))
        for h,txt,guide,tips in self.reserved:
            stacks['text'].append(txt)
            stacks['dimension'].append(guide)
            stacks['ticks'].append(tips)
        return {k:sh.STRtree(items) for k,items in stacks.items()}

def _geometry(row,page):
    a=row['angle'];tx,=row['tt'];scale=page.scale
    c,r,d,off,normal=calc_angle(row)
    h=tx['height']
    need(0<a['Measurement']<math.pi and abs(off)>1e-6 and h>0,'non-finite angle')
    need(tx['s']==f"{math.degrees(a['Measurement']):.2f}°",'unexpected angle text')
    check=ink.angular_binding(a['first'],a['last'],a['center'],a['arc'],a['text'],h,label=tx['s'])
    need(check['inside'] and abs(math.remainder(tx['Rotation']-math.atan2(d[1],d[0])-math.pi/2,math.pi))<1e-4,
         'repair angular anchor or rotation first')
    tick=a.get('tickProof',{})
    need(tick.get('measured') and len(tick.get('strokes',[]))==len(tick.get('widths',[]))==2
         and tick.get('maxGap',1)*scale<.01,'missing or detached end ticks')
    height=h*scale
    center=page.project(c)
    mid=unit(page.project(c+d)-center)
    ends=[unit(page.project(a[k])-center) for k in ('first','last')]
    radius=r*scale
    glyphs,half,_=page.glyphs[row['h']]
    text=_stroke(glyphs,half)
    slashes=[]
    extensions=[]
    for u in ends:
        corner=center+u*(radius+off*scale)
        # Read actual extension starts and overshoots from the printed witness.
        # A shared extension may occur twice with the same endpoints.
        limits=[]
        for k,(segments,_) in page.paths.items():
            if len(segments)!=1 or page.draw[k]['layer']!=row['Layer']:continue
            points=segments[0]-center
            if np.max(np.abs(points@np.array([-u[1],u[0]])))>.17:continue
            lo,hi=sorted((points@u-radius)*math.copysign(1,off))
            if -.17<=lo<abs(off*scale)<hi:limits.append((max(lo,0.),hi-abs(off*scale)))
        need(limits and np.max(np.ptp(limits,axis=0))<.1,'extension witnesses missing or inconsistent')
        extensions.append(limits[0])
        choices=[]
        for s,w in zip(tick['strokes'],tick['widths']):
            pts=np.array([page.project(x) for x in s])
            if np.linalg.norm(pts.mean(axis=0)-corner)<.01:
                choices.append((LineString(pts-corner).buffer(w*scale/2,cap_style=2),u))
        need(len(choices)==1,'ambiguous tick')
        slashes.extend(choices)
    def projected(new,gap):
        word=translate(text,*(mid*(new+gap-scale*(off+normal))))
        band=_arc(center,ends,radius+new)
        extended=[LineString([center+u*(radius+math.copysign(start,new)),
                              center+u*(radius+new+math.copysign(tail,new))])
                  for u,(start,tail) in zip(ends,extensions)]
        guide=sh.union_all([band,*extended]).buffer(half)
        tips=sh.union_all([translate(t,*(center+u*(radius+new))) for t,u in slashes])
        return word,guide,tips
    return projected,height,radius,off*scale,normal*scale,max(lo for lo,_ in extensions)


def _solve(row,pages):
    h=row['h']
    relevant=[p for p in pages if h in p.rows]
    home=next((p for p in relevant if h in p.glyphs),None)
    need(home is not None,'no plotted word')
    project,height,radius,off,normal,extension=_geometry(row,home)
    half=home.glyphs[h][1]
    current=project(off,normal)
    need(home.frame.covers(current[0]),'clipped source glyphs')
    envelope=box(*sh.union_all(current).bounds).buffer(2*abs(off)+7*height)
    views=[]
    origin=home.project(row['angle']['center'])
    for p in relevant:
        shift=p.project(row['angle']['center'])-origin
        region=translate(envelope,*shift)
        if not p.frame.intersects(region):continue
        need(abs(p.scale-home.scale)<1e-7 and abs(math.remainder(p.project.twist-home.project.twist,math.tau))<1e-7,
             'mixed projection needs separate verification')
        views.append((p,shift,p.obstacles(h,region)))
    def evaluate(new,gap,baseline=False):
        if radius+new<=0 or radius+new+gap<=0 or abs(new)<=extension:
            return 'inside_center',{'deficit':1.},[]
        word,guide,tips=project(new,gap)
        scores={}
        def save(k,d):
            scores[k]=min(scores.get(k,999.),d)
        complete=False
        plans=[]
        for page,shift,obs in views:
            txt,line,dash=[translate(x,*shift) for x in (word,guide,tips)]
            if page.frame.covers(txt) and page.frame.covers(line) and page.frame.covers(dash):complete=True
            if not page.frame.intersects(txt) and not page.frame.intersects(line):continue
            # A previously legible word must remain complete on its own sheet.
            if page.frame.covers(translate(current[0],*shift)) and not page.frame.covers(txt):
                return 'clipped',{'deficit':.01},[]
            plans.append((page,(h,txt,line,dash)))
            save('word_edge',_distance(txt,obs['edge']))
            save('word_guide',_distance(txt,obs['dimension']))
            save('word_tick',_distance(txt,obs['ticks']))
            save('word_word',_distance(txt,obs['text']))
            save('guide_word',_distance(line,obs['text']))
            save('tick_word',_distance(dash,obs['text']))
            save('tip_gap',_distance(dash,obs['ticks']))
            save('tip_edge',_distance(dash,obs['edge']))
            # Do not introduce another crossing of a coordinate and an angle.
            save('coordinate',_distance(sh.union_all([txt,line,dash]),obs['coordinate']))
        save('self_gap',min(word.distance(guide),word.distance(tips)))
        if not complete:return 'outside',dict(scores,deficit=.1),plans
        if baseline:return '',scores,plans
        limits={k:_clearance(half,k=='word_edge') for k in
                ('word_edge','word_guide','word_tick','guide_word','tick_word','self_gap','tip_gap','tip_edge')}
        limits['word_word']=min(1.2,baseline_gaps['word_word'])
        limits['coordinate']=min(.12,baseline_gaps['coordinate'])
        worst=max(limits,key=lambda k:limits[k]-scores[k])
        if scores[worst]<limits[worst]:
            scores['deficit']=(limits[worst]-scores[worst])/(2 if worst=='self_gap' else 1)
            return worst,scores,plans
        return '',scores,plans
    reason,baseline_gaps,_=evaluate(off,normal,True)
    need(not reason,'source lacks a complete view')
    def mm(scores):return {k:round(v,4) for k,v in scores.items()}
    log=dict(handle=h,label=row['tt'][0]['s'],from_mm=off,baseline=mm(baseline_gaps),trials=[])
    if min(baseline_gaps[k] for k in ('word_edge','word_guide','word_tick'))>.003:
        return None,dict(log,state='unchanged')
    for mode,(start,direction,span) in _steps(off,height):
        tried={};best=None
        # Prefer the normal already used by the run. Try the other legal
        # normal only when an intact body cannot clear on this one.
        for gap in (normal,-normal):
            tests=[(start,*evaluate(start,gap))] if mode=='opposite' else _search(
                start,direction,span,gap,evaluate,span)
            for proposed,reason,scores,plans in tests:
                if reason:
                    tried[reason]=tried.get(reason,0)+1
                    continue
                merit=min(scores[k] for k in ('word_edge','word_guide','word_tick','guide_word',
                                              'tick_word','self_gap','tip_gap','tip_edge'))
                rank=(round(min(merit,.6),3),-abs(proposed-off))
                if best is None or rank>best[0]:best=(rank,proposed,gap,plans,scores)
            if best:break
        log['trials'].append(dict(mode=mode,rejected=tried))
        if best:
            _,picked,gap,plans,scores=best
            for page,mark in plans:page.reserved.append(mark)
            move=dict(kind='angle',isolated=True,extensionLimit=0.,h=h,layer=row['Layer'],before=row['g'],
                      value=row['angle']['Measurement'],offset=float(picked/home.scale),normal=float(gap/home.scale))
            return move,dict(log,state='candidate',mode=mode,to_mm=float(picked),normal_mm=float(gap),
                             projected=mm(scores),sheets=[p.code for p,_ in plans])
    return None,dict(log,state='needs_local_review')


def recommend(native, proof, folder, report, handles):
    """Keep every other handle locked, including an unresolved neighbour."""
    need(native['sha256']==proof['sha256']==report['drawing_sha256'],'print version mismatch')
    need(len(native['plots'])==len(proof['pages'])==len(native['view']) and
         all(v.get('On') and v.get('Locked') for v in native['view']),'incomplete or unlocked views')
    by_handle={o['h']:o for o in native['annotations']}
    selected=list(dict.fromkeys(handles))
    need(selected and all(h in by_handle and by_handle[h].get('angle')for h in selected),'require real angle handles')
    pages_by_code={x['code']:x for x in proof['pages']}
    pages=[]
    for plot,view in zip(native['plots'],native['view'],strict=True):
        code=plot['code']
        page=Page(native,view,plot,pages_by_code[code],Path(folder))
        need(page.sha==report['pdf_sha256'][code],'stale print')
        pages.append(page)
    commands=[];results=[]
    targets={x['handle'] for x in report['affected_contacts'] if x.get('role') in ('dimension','printed_digit','road_or_paving_edge')}
    for h in sorted(selected):
        if (h in report.get('missing_text_ink',[]) or h in report.get('missing_complete_view',[])
                or any(q[1]==h for q in report.get('pending',[]))):
            results.append(dict(handle=h,state='needs_local_review',reason='incomplete target evidence'));continue
        if h not in targets:
            results.append(dict(handle=h,state='unchanged'));continue
        try:
            move,record=_solve(by_handle[h],pages)
        except ValueError as exc:
            move,record=None,dict(handle=h,state='needs_local_review',reason=str(exc))
        if move:commands.append(move)
        results.append(record)
    return dict(commands=commands,results=results,drawing_sha256=native['sha256'],write=False,visual_acceptance=False)


def conflict_handles(native, report, selected=None):
    """Make suggestions only for measured conflicts, never just a layer name."""
    by_id={o['h']:o for o in native['annotations'] if o.get('angle')}
    paving={o['h'] for o in native.get('model',[]) if o.get('Layer')=='01-广场'}
    keys=[]
    for hit in report.get('affected_contacts',[]):
        h=hit.get('handle')
        if h not in by_id or (selected is not None and h not in selected):continue
        if hit.get('role') not in ('printed_digit','dimension','road_or_paving_edge'):continue
        # A projection onto an already backed paving contour is a print-review
        # item. Do not move a neighbour on the basis of that projection alone.
        if hit.get('edge') in paving and by_id[h]['angle'].get('pavingText'):continue
        if h not in keys:keys.append(h)
    return keys


def suggest(native,proof,folder,report,selected=None):
    keys=conflict_handles(native,report,selected)
    if not keys:return None
    try:
        return recommend(native,proof,folder,report,keys)
    except (OSError,KeyError,ValueError,TypeError,IndexError,sh.errors.GEOSException) as exc:
        # Failure of optional planning must not suppress the original inspection.
        return dict(commands=[],results=[],write=False,visual_acceptance=False,
                    status='needs_local_review',reason=str(exc))


def repair_job(native,proof,folder,report,recovery,drawing,area):
    """Emit a reproducible, read-only plan request tied to the saved input."""
    from layout_policy import js
    folder=Path(folder).resolve()
    version=native['sha256']
    refs=folder/'references.json'
    if (not recovery['commands'] or digest(drawing)!=version or
            recovery.get('drawing_sha256')!=version or proof['sha256']!=version or
            js(refs).get('source_sha256')!=version):
        return None
    return dict(drawing=str(Path(drawing).resolve()),version=version,area=area,
                references=str(refs),survey=str(folder/'native.json'),
                survey_sha256=digest(folder/'native.json'),proof=str(folder/'proof.json'),
                peers=[p['code'] for p in proof['pages']],
                proof_files={p['code']:dict(path=str(folder/p['file']),digest=report['pdf_sha256'][p['code']])
                             for p in proof['pages']},
                isolated_angles=[c['h'] for c in recovery['commands']])


def plan_only(job, native):
    """Existing plan-layout contract. Rebuild the two-way binding before any write."""
    allowed={'drawing','area','references','survey','version','peers','proof_files',
             'isolated_angles','proof','survey_sha256'}
    need(not set(job)-allowed,'local angle repair cannot be combined with other moves')
    keys=job['isolated_angles']
    need(isinstance(keys,list) and keys and len(keys)==len(set(keys)), 'select each angle once')
    need(job['version']==native['sha256'] and digest(job['survey'])==job['survey_sha256'],
         'changed native readback')
    from layout_policy import js
    from dimension_line_support import screen
    folder=Path(job['proof']).parent
    proof=js(job['proof'])
    need(proof['sha256']==job['version'],'stale angle proof')
    codes=[v['code'] for v in native['plots']]
    need(len(codes)==len(set(codes)) and set(codes)==set(job['peers']),'missing co-visible sheet')
    need(all(v.get('Locked') and v.get('On') for v in native['view']),'requires locked views')
    report=screen(native,proof,folder,keys)
    report['drawing_sha256']=job['version']
    need(report['pdf_sha256']=={k:v['digest'] for k,v in job['proof_files'].items()},'wrong ink receipts')
    need(set(conflict_handles(native,report,keys))==set(keys),'no measured conflict for selected angle')
    result=recommend(native,proof,folder,report,keys)
    moves=result.pop('commands')
    result['protected_count']=len(native['annotations'])-len(moves)
    return moves,result
