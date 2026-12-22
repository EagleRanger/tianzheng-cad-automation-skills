"""Full road dimensioning on a clean set of locked grid plans. Coordinates in
this module are consistently paper millimetres with the CAD Y direction."""
from collections import Counter
from pathlib import Path
import math
import re
import grid_projection as projection
import sys
import numpy as np
import shapely as sh
from shapely.geometry import LineString, Polygon, Point, box
from shapely.ops import unary_union
from continuous_height_bands import band_options
from road_chain_layout import arc_station_point, arc_readings
from dimension_coverage import measure_geometry
from radius_text_spacing import target
from road_ink_screen import angular_binding, text_standoff, crossing_cost, wid, short_dimension


def scale_dimensions(custom_scale, source_scale, dimtxt, dimscale=1.0):
    """Metre model / mm layout. Convert the native child height exactly once."""
    if not all(math.isfinite(t) and t>0 for t in (custom_scale,source_scale,dimtxt,dimscale)):
        raise ValueError("需天正原生有效字高、源比例与实际视口比例")
    paper=dimtxt*dimscale/source_scale
    return dict(scale=1./custom_scale,paper=paper,model=paper/custom_scale,denominator=1000./custom_scale)

def reference_dimensions(data,mm):
    # Dimension class is part of the key; title, leader and index sizes do not qualify.
    native=[s for s in data["samples"]if s["rx"]=="TDbDimension2" and s["scale"]>0
            and s.get("dimtxt",0)>0 and len(s["grips"])==5 and "尺寸" in s["Layer"]]
    if not native:raise ValueError("没有可核验天正宽尺母样。请读尺寸子件，不猜固定字号。")
    delta=min(abs(x['scale']-1./mm)for x in native)
    group=[s for s in native if abs(s['scale']-1./mm)<=delta+1e-6]
    heights=[scale_dimensions(mm,x['scale'],x['dimtxt'],x['dimscale']) for x in group]
    common=Counter(round(d['paper'],5) for d in heights).most_common()
    if len(common)>1 and common[0][1]==common[1][1]:raise ValueError("同角色母样字高冲突")
    i=next(i for i,a in enumerate(heights) if abs(a['paper']-common[0][0])<1e-5)
    matching=[x for x in data["samples"] if x['rx'] in ("AcDbAlignedDimension","AcDb3PointAngularDimension")
              and not x.get('text') and abs(x['scale']-heights[i]['model'])<.0001 and x["style"]]
    if not matching:
        # Cross-scale transfer only from a coherent native set on the same donor layer.
        src=group[i]
        pair={"AcDbAlignedDimension","AcDb3PointAngularDimension"}
        matching=[x for x in data["samples"] if x["rx"] in pair and x["Layer"]==src["Layer"]
                  and not x.get("text") and x["style"]
                  and abs(x["scale"]-heights[i]["paper"]*src["scale"])<.0001]
        if {x["rx"] for x in matching}!=pair or len({x["style"] for x in matching})!=1:
            raise ValueError("缺少与天正有效字高相符的已验尺寸样式")
    # Prefer a complete pair on the measured donor layer over more numerous one-off angles.
    siblings=[x for x in matching if x.get('Layer')==group[i]['Layer']]
    complete={s for s in {x['style'] for x in siblings} if len({x['rx'] for x in siblings if x['style']==s})==2}
    if len(complete)>1:raise ValueError("同层存在多套完整尺寸母样，须明确来源")
    style=next(iter(complete)) if complete else Counter(s['style']for s in matching).most_common(1)[0][0]
    return dict(**heights[i],reference=group[i]['h'],style=style,source_scale=group[i]['scale'])

def left(t): return np.array([-t[1],t[0]])
def bearing(t): return math.atan2(t[1],t[0])
def unit(t): return t / np.linalg.norm(t)
def orient(t): return t if t[0] >= 0 else -t
def vec(a): return np.array([math.cos(a),math.sin(a)])
def rect(p,t,w,h):
    u,v=t*(w*.5),left(t)*(h*.5)
    return Polygon([p+u+v,p+u-v,p-u-v,p-u+v])
def union(parts):
    return sh.union_all(parts) if parts else sh.GeometryCollection()
def gap(item,obs):
    if obs.is_empty:return 999.
    return item.distance(obs)
def strokes(points):return LineString(points)
def near(geoms,p,dist):
    return union([g for g in geoms if Point(p).distance(g)<dist])
def endpoints(center,a,b,bulge):
    chord=b-a
    return (a+b)/2+left(chord)*(1-bulge*bulge)/(4*bulge)

def band_score(level,slot,inward):
    return (level-1)*3+int(inward)*.35+slot*.25

def returns_back(p,k,end):
    return float(np.dot(np.subtract(p,k),np.subtract(end,k)))>1.e-7

def text_positions(mid,reading,height,short=False):
    """Only two labels per dimension body. The reading direction is on paper."""
    n=left(orient(unit(np.asarray(reading,float))))
    gap=text_standoff(height,short)
    return mid+n*gap,mid-n*gap


def measured_angle_ink(center, reading, label, height, template):
    """Optional conservative envelope for a measured leading 1 and raised degree mark.

    This is used only to test end clearances on the existing dimension band.
    The uncut rectangle is still required for road/viewport clearance.
    """
    if (not template or abs(height-template['height_mm'])>1e-5 or
            not re.fullmatch(r'1[02-9]\.[02-9]{2}°',label)):
        return None
    stem, cap, body, shoulder, bottom, top = template['extent_mm']
    if not (0 < body < stem < cap < wid(label)/2 and bottom<0<shoulder<top):
        return None
    pts=[(-cap,top),(cap,top),(cap,shoulder),(body,shoulder),
         (body,bottom),(-stem,bottom),(-stem,shoulder),(-cap,shoulder)]
    return Polygon(center+np.array(pts)@np.stack([reading,left(reading)]))


def angle_runs(axes, chosen, frames):
    """Partition at real kinks, fixed items, separate bands and view breaks."""
    for chain in axes:
        group=[]
        for e in chain:
            if e not in chosen or not e.angle:
                if len(group)>1:yield group
                group=[]
                continue
            if group:
                p=group[-1]
                if (p.src!=e.src or p.i+1!=e.i or math.dist(p.b,e.a)>.001 or
                        p.tan(1)@e.tan(0)<1-5e-11 or abs(chosen[p][1]-chosen[e][1])>.05 or
                        chosen[p][1]*chosen[e][1]<=0 or not any(
                        frame.covers(chosen[p][3]) and frame.covers(chosen[e][3]) for frame in frames)):
                    if len(group)>1:yield group
                    group=[]
            group.append(e)
        if len(group)>1:yield group


class Part:
    def __init__(self,src,i,a,b,bulge):
        self.src=src;self.i=i;self.a=a;self.b=b;self.bulge=bulge
        self.sweep=4*math.atan(bulge)
        self.angle=abs(self.sweep)>1e-8
        if self.angle:
            self.c=endpoints(None,a,b,bulge)
            self.r=np.linalg.norm(a-self.c)
            self.length=self.r*abs(self.sweep)
        else:
            self.length=np.linalg.norm(a-b)
        if self.length<1e-6:raise ValueError('存在零长测段，先核源段')
    def at(self,f):
        if isinstance(f,(np.floating,np.integer)):f=float(f)
        if not self.angle:return self.a+(self.b-self.a)*f
        return np.asarray(arc_station_point(self.a,self.b,math.degrees(self.sweep),f))
    def tan(self,f):
        if not self.angle:return unit(self.b-self.a)
        return left(unit(self.at(f)-self.c)) * np.sign(self.sweep)
    def shifted(self,f,off):return self.at(f)+left(self.tan(f))*off
    def path(self,off=0.):
        if not self.angle:return strokes([self.shifted(0,off),self.shifted(1,off)])
        r=self.r-np.sign(self.sweep)*off
        if r<=.25:raise ValueError('偏移反向或退化')
        count=max(4,math.ceil(abs(self.sweep)*math.sqrt(r/(8*.002))))
        t=np.linspace(0,self.sweep,count+1)+bearing(self.a-self.c)
        return strokes(self.c+r*np.column_stack((np.cos(t),np.sin(t))))
    def guide(self,off):
        shape=self.path(off)
        tips=[]
        for f in (0.,1.):
            t=self.tan(f);n=left(t)*np.sign(off)
            p=self.shifted(f,off)
            tips.append(strokes([self.at(f)+n*min(3,abs(off)),p+n*2.5]))
            tips.append(strokes([p-(n+t)*.85,p+(n+t)*.85]))
        return union([shape,*tips])

def choose_road_band(ref,height,nearby,offsets,fit,release,record):
    """Try coherent, compact sides first. Release paving only if moving out
    does not recover its details. Every option still has to pass fit()."""
    sign=1 if ref>0 else -1
    record['compact_clear']=False
    for direction in (sign,-sign):
        for dist in nearby:
            clear=fit(direction*dist)
            if clear:
                record.update(compact_clear=True,compact_side='same' if direction==sign else 'opposite')
                return clear
    far=None
    for off in sorted(offsets,key=lambda d:abs(d-ref)):
        if abs(off)>abs(ref)+4*height+.001:continue
        trial=fit(off)
        if trial and (far is None or trial[0]<far[0]):far=trial
    allowance=release(far)
    if allowance:
        permitted,obstacles=allowance
        for dist in nearby:
            close=fit(sign*dist,obstacles)
            if close:
                record.update(compact_side='over_paving',paving_comparison=permitted,
                              avoided_offset_mm=round(float(far[2]),4) if far else None)
                return close
    return far


def angle_text_station(part,point):
    """Project the current angle text onto its own finite arc, in path order."""
    sweep=part.sweep
    travel=math.remainder(bearing(point-part.c)-bearing(part.a-part.c),math.tau)
    station=travel/sweep
    return float(np.clip(station,0.,1.))


def radius_sample_width(samples,label,scale,height):
    """Upper observed advance of same-scale, tail-aligned native radius labels.
    Grips are centre, end of rod, arrow, centre of text. The native replot checks
    the resulting ink; a width inferred here never exempts a collision."""
    widths=[]
    for x in samples:
        if x.get('rx')!='TDbRadiusDim' or abs(x.get('scale',0)-scale)>1e-7 or len(x.get('grips',()))!=4:continue
        c,tip,arrow,txt=(np.array(p[:2],float) for p in x['grips'])
        word='R'+str(round(math.dist(c,arrow)*1000))
        if len(word)!=len(label) or word.count('1')!=label.count('1') or math.dist(tip,arrow)<1e-6:continue
        u=unit(tip-arrow)
        if abs((arrow-c)@left(u))>.001 or abs(abs((tip-txt)@left(u))/scale-.68*height)>.05:continue
        width=2*float((tip-txt)@u)/scale
        if .72*wid(label)<width<=wid(label)+.55:widths.append(width)
    if len(widths)<2 or max(widths)-min(widths)>.15*height:return None
    return round(max(widths),4)


def radius_alignment(part,guide,text,arrow,height):
    """Paper distances at the guide and at the actual text baseline."""
    radius=math.dist(guide,part.c)
    station=angle_text_station(part,arrow)
    center=angle_text_station(part,text)
    side_angle=abs(part.sweep)*min(station,1-station)
    clearance=radius*math.sin(side_angle)
    drift=abs(math.sin((station-center)*part.sweep))*math.dist(text,part.c)
    return dict(station=round(station,5),text_station=round(center,5),
        center_miss_mm=round(drift,4),nearest_extension_mm=round(clearance,4),
        nearest_extension_deg=round(math.degrees(side_angle),3),
        near_extension=bool(clearance<.6*height and drift>.25*height))


def light_range(obj,options,source,views):
    """An approved secondary range only. An engineering edge can never opt in."""
    policy=options.get("range_overprint",{})
    layer=obj.get("Layer")
    if (layer not in policy.get("layers",[]) or layer in options["edges"]+options["axis"]+
            options.get("platforms",[]) or obj.get("role") not in (None,"design_range")):return False
    # If effective properties are present they take precedence over a previous print.
    styles=obj.get("effective_print_by_view")
    def gray(row):
        return (isinstance(row,dict) and row.get("confirmed") is True and
                isinstance(row.get("gray"),(int,float)) and .50<=row["gray"]<1 and
                isinstance(row.get("pen_mm"),(int,float)) and 0<row["pen_mm"]<=.71)
    if styles is not None:
        visible=[v["h"] for v in views if layer not in v["frozen"]]
        return bool(visible) and all(gray(styles.get(h)) for h in visible)
    ref=policy.get("verified_sources",{}).get(source,{})
    return (layer in ref.get("layers",[]) and bool(ref.get("plot_sha256")) and
            gray(dict(ref,confirmed=True)) and (options.get("area",ref.get("area"))==ref.get("area")
            or options.get("area") in ref.get("area_aliases",[])))


class Plan:
    def __init__(self,data,options):
        self.options=options
        self.data=data
        views=data['view']
        if not views or len(views)!=len(data['plots']):raise ValueError('缺少责任视口')
        self.twist=projection.angle(views[0])
        self.R=np.array(projection.basis(self.twist))
        self.mm=views[0]['CustomScale']
        if self.mm<=0 or any(abs(v['CustomScale']-self.mm)>1e-6 or not v['On'] or not v['Locked'] or
                abs(math.remainder(projection.angle(v)-self.twist,math.tau))>1e-8 for v in views):
            raise ValueError('本批请按相同扭转角及相同比例分组，使用锁定顶视正投影')
        self.sc=1/self.mm
        self.dimension_reference=reference_dimensions(data,self.mm)
        self.H=self.dimension_reference["paper"]
        # Source style and effective output height have different roles.
        minimum=options.get("paper_minimum_mm")
        if minimum is not None:
            if type(minimum) not in (float,int) or not math.isfinite(minimum) or minimum<3.5:
                raise ValueError("新标注纸面正文下限不得低于3.5 mm")
            if self.H<minimum:
                self.dimension_reference.update(source_paper=self.H, output_paper=minimum, output_model=minimum*self.sc)
                self.H=float(minimum)
        self.o=np.array(projection.center(views[0]))
        self.frames=[];self.north=[]
        for v in views:
            x,y=self.xy(projection.center(v))
            w,h=v['Width']/2,v['Height']/2
            self.frames.append(box(x-w+1,y-h+1,x+w-1,y+h-1))
            self.north.append(box(x+w-35,y+h-44,x+w,y+h))
        self.layers=[l for l in data['layers'] if all(l not in v['frozen'] for v in views)]
        self.measured_widths={}
        self.donors={}
        self.axes=[];self.edges=[];roads=[];ground=[];self.active=[];self.platform_arcs={}
        self.platform_edges={};hard=[];self.soft_ranges=[]
        for obj in data['model']:
            layer=obj['Layer']
            if layer not in self.layers:continue
            if layer not in options['edges']+options['axis']+options['bounds']:continue
            if light_range(obj,options,options.get('source_sha256') or data.get('sha256'),views):
                self.soft_ranges.append(obj['h'])
                continue
            v=obj['v']
            parts=[Part(obj['h'],i,self.xy(p['p']),self.xy(q['p']),p['b'])
                   for i,(p,q) in enumerate(zip(v,v[1:]+(v[:1] if obj['Closed'] else []))) if math.dist(p['p'][:2],q['p'][:2])>1e-8]
            if layer in options['axis']:
                if obj['Closed'] or len(parts)!=len(v)-1:raise ValueError('中线必须是当前有效的开放直弧多段线')
                self.axes.append(parts)
            elif layer in options['edges']:
                self.edges.extend(parts)
                roads.extend(x.path() for x in parts)
            else:
                ground.extend(x.path() for x in parts)
                if layer in options.get('platforms',()):
                    self.platform_arcs[obj['h']]=[x for x in parts if x.angle]
                    self.platform_edges[obj['h']]=[x.path() for x in parts]
                else:hard.extend(x.path() for x in parts)
        if not self.axes or not roads:raise ValueError('无可绑定的现行道路中线或路缘，核对输入和图层角色')
        self.axes.sort(key=lambda path:-sum(e.length for e in path))
        self.all=[x for path in self.axes for x in path]
        if any(not any(frame.covers(Point(x.at(.5))) for frame in self.frames) for x in self.all):
            raise ValueError('接入了范围外中线，不能把未绑定的路段当成本批')
        self.roads=union(roads);self.boundaries=union(roads+ground)
        self.required_edges=roads+hard
        self.widths={};self.spots={};self.cross_sections={};self.width_pending=[]
        for path in self.axes:
            samples=[];flags=Counter();src=path[0].src
            for seg in path:
                for f in map(float,np.linspace(.035,.965,51)):
                    p=seg.at(f);u=left(seg.tan(f))
                    a,b=self.section_sides(p,u)
                    if f==.5 or abs(f-.5)<1e-8:self.cross_sections[src,seg.i]=(a,b)
                    if a is None or b is None:
                        flags['no_both' if a is b else 'no_left' if a is None else 'no_right']+=1
                        continue
                    flags['same' if abs(a-b)<.003 else 'offset']+=1
                    # Normal intercepts are measured from the axis. Dimension the actual chord midpoint.
                    samples.append(((a+b)*.5,p+u*((a-b)*.5),u,seg,f,abs(a-b)<.003))
            centered=[v for v in samples if v[-1]]
            stable=Counter(round(2*q[0]*self.sc,2) for q in centered)
            if not centered:stable=Counter(round(2*q[0]*self.sc,2) for q in samples)
            width=stable.most_common(1)[0][0] if stable else None
            usable=[q for q in (centered or samples) if abs(q[0]*2*self.sc-width)<.002]
            if not usable or (not centered and len(usable)<3):
                self.width_pending.append(dict(kind='width',source=src,reason='无稳定双侧真交' if samples else '无双侧站点',hits=dict(flags)))
                continue
            self.widths[src]=width
            self.spots.setdefault(width,[]).extend(q[:5] for q in usable)
        for item in data['annotations']:
            if not item['Visible'] or item['IsOff'] or item['IsFrozen'] or not item['IsPlottable']:continue
            if all(item['Layer'] in v['frozen'] for v in views):continue
            self.active.append(item)
    def xy(self,p):return ((np.asarray(p[:2])-self.o)@self.R)*self.mm
    def world(self,p):return (self.o+(np.asarray(p)@self.R.T)*self.sc).tolist()
    def fits(self,shape):return any(k.covers(shape) for k in self.frames)
    def section_sides(self,p,u):
        # Nearest real intersection on each side with analytic finite arcs.
        hits=[]
        for e in self.edges:
            if not e.angle:
                v=e.b-e.a;div=float(v@left(u))
                if abs(div)<1e-9:continue
                g=float((p-e.a)@left(u))/div
                if -1e-7<=g<=1+1e-7:hits.append((e.a+g*v-p)@u)
            else:
                delta=e.c-p;cross=float(delta@left(u))
                if abs(cross)>e.r:continue
                d=math.sqrt(max(0.,e.r**2-cross**2))
                for a in (delta@u+d,delta@u-d):
                    if abs(a)>20:continue
                    t=(bearing(p+a*u-e.c)-bearing(e.a-e.c))*np.sign(e.sweep)%(2*math.pi)
                    if t<=abs(e.sweep)+1e-7:hits.append(a)
        lhs=[z for z in hits if z>.01];rhs=[-z for z in hits if z<-.01]
        return min(lhs,default=None),min(rhs,default=None)
    def section(self,p,u):
        a,b=self.section_sides(p,u)
        return None if a is None or b is None else (a+b)/2
    def destinations(self,role):
        # Never infer the node from a donor or use an imported block/xref layer.
        return [l for l in self.layers if ('定位-'+role) in l and '|' not in l and not re.search(r'\$\d+\$',l)]
    def item(self,kind,part,**fields):
        rx={'angle':'AcDb3PointAngularDimension','length':'AcDbAlignedDimension','radius':'TDbRadiusDim','width':'TDbDimension2','coord':'TDbSymbCoord'}[kind]
        target=self.sc*(self.H if kind in ('angle','length') else 1.)
        if kind not in self.donors:
            available=[x for x in self.data['samples'] if x['rx']==rx and x['scale']>0 and not x.get('text')]
            if kind in ('angle','length'):available=[x for x in available if x['style']==self.dimension_reference['style']]
            if kind=='width':available=[x for x in available if len(x['grips'])==5]
            if not available:raise ValueError('图内缺可复用母样 '+rx)
            self.donors[kind]=min(available,key=lambda x:(abs(x['scale']-target),x['h']))
        template=self.donors[kind]
        role='坐标' if kind=='coord' else '尺寸'
        names=self.destinations(role)
        if len(names)!=1:
            raise ValueError('未能唯一确认本批可见定位-'+role+'层，不用外参、导入层或母样层代替')
        return dict(key=f'{part.src}:{part.i}:{kind}',kind=kind,role='road',src=part.src,segment=part.i,
                    layer=names[0],template=template['h'],scale=self.sc,**({"twist": self.twist} if self.twist else {}),paperHeight=self.H,style=self.dimension_reference['style'],**fields)
    def read_ink(self,*,exclude_coords=False):
        texts=[];lines=[];rods=[];self.width_boxes=[];self.dimension_text=[];self.fixed_text=[]
        for a in self.active:
            if exclude_coords and a.get('ncoord'):continue
            grips=[self.xy(p) for p in a['g']]
            if a['tradius'] and len(grips)==4:rods.append(strokes([grips[2],grips[1]]))
            if a.get('tlinear') and len(grips)==5:
                # The native width text can be wider than the measured road.
                # Use the full initial envelope until the real PDF is available.
                spans=self.measured_widths.get(a['h'],[])
                paper_width=max(spans)+.22 if spans else 2.08*self.H
                shape=rect(grips[4],unit(grips[3]-grips[2]),paper_width,1.08*self.H)
                self.width_boxes.append(shape);texts.append(shape);self.dimension_text.append(shape)
                lines.append(strokes(grips[2:4]))
            for t in a['tt']:
                if not t.get('b'):continue
                x,y,X,Y=t['b'];u=vec(t['Rotation']);ht=t.get('Height',t.get('height'))*self.mm
                w=abs(u[0])*(X-x)*self.mm+abs(u[1])*(Y-y)*self.mm-2*abs(u[0]*u[1])*ht
                texts.append(rect(self.xy([(x+X)/2,(y+Y)/2]),u@self.R,w,ht))
                target=self.dimension_text if (a.get('angle') or a.get('linear') or a.get('tlinear')) else self.fixed_text
                target.append(texts[-1])
            if a['angle'] or a['linear']:
                m=a['angle'] or a['linear'];p,q=self.xy(m['first']),self.xy(m['last'])
                if a['angle']:
                    c=self.xy(m['center']);r=np.linalg.norm(self.xy(m['arc'])-c)
                    sweep=math.remainder(bearing(q-c)-bearing(p-c),2*math.pi)
                    h=Part(a['h'],0,p,q,math.tan(sweep/4))
                    lines.append(h.guide((h.r-r)*np.sign(sweep)))
                else:
                    lines.append(Part(a['h'],0,p,q,0).guide((self.xy(m['guide'])-p)@left(unit(q-p))))
        return texts,lines,rods

    def continuous(self,*,require_coordinates=False):
        H=self.H
        self.preflight_issues={}
        self.unresolved=list(self.width_pending)
        missing=[]
        retained={}
        for note in self.active:
            m=note.get('angle')
            if not m or not note.get('tt'):
                raise ValueError('视口已有其他标注，交原生局部修改，不重复生成')
            a,b,c=map(self.xy,(m['first'],m['last'],m['center']))
            hits=[e for e in self.all if e.angle and
                  min(max(math.dist(e.a,a),math.dist(e.b,b)),max(math.dist(e.b,a),math.dist(e.a,b)))<1e-5
                  and np.linalg.norm(e.c-c)<.0001 and abs(abs(e.sweep)-m['Measurement'])<1e-7]
            if len(hits)!=1 or hits[0] in retained:raise ValueError('既有角尺未唯一绑定本版实段 '+note['h'])
            retained[hits[0]]=note['h']
        self.retained=[dict(handle=h,source=e.src,segment=e.i) for e,h in retained.items()]
        prior_text,prior_lines,_=self.read_ink() if retained else ([],[],[])
        old_text=union(prior_text);old_lines=union(prior_lines)
        # First choose complete runs. Score candidate ink and the finite guide together.
        choices={};parts=[e for e in self.all if e not in retained]
        template=self.options.get('angle_ink_profiles',{}).get(self.dimension_reference['style'])
        if template and template.get('source_sha256')!=self.data.get('sha256'):
            template=None
        def candidates(e,forced=None,overprint=None,short_mode=False,reading_angle=None):
            avoid=self.boundaries if overprint is None else overprint[0]
            half=.5*self.widths.get(e.src,0)*self.mm
            measured=self.cross_sections.get((e.src,e.i),(None,None))
            value=math.degrees(abs(e.sweep)) if e.angle else e.length*self.sc
            label=(f"{value:.2f}°" if e.angle else str(round(value*1000)))
            row=[]
            for sign in (1,-1):
                if forced is not None and sign*forced<=0:continue
                edge=measured[0 if sign>0 else 1]
                if not half or (all(x is not None for x in measured) and abs(sum(measured)-2*half)<.005 and abs(measured[0]-measured[1])>.003):
                    distance=edge if edge is not None else 0.
                else:distance=half
                H0=band_options(H,distance,measured_center_offset=2.55)[0][1]
                levels=(1,1.28,1.6,1.85,2.1,2.65,3.1) if forced is None else (1+(abs(forced)-H0)/H,)
                for level in levels:
                    if level<1-1e-6:continue
                    off=sign*(H0+(level-1)*H)
                    if e.angle and e.r-np.sign(e.sweep)*off<2:continue
                    guide=e.guide(off)
                    if not self.fits(guide) or (retained and gap(guide,old_text)<.40):continue
                    # Relocate the complete dimension, never slide a label.
                    mid=e.shifted(.5,off)
                    reading=orient(e.tan(.5)) if reading_angle is None else vec(reading_angle)
                    tilt=bearing(reading)
                    span=(e.r-np.sign(e.sweep)*off)*abs(e.sweep) if e.angle else e.length
                    short=short_mode and short_dimension(span,label,H)
                    outward=left(e.tan(.5))*sign
                    for slot,cen in enumerate(text_positions(mid,reading,H,short)):
                        if e.angle and (cen-e.c)@(mid-e.c)<=0:continue
                        ink=rect(cen,reading,(wid(label)-.30)*H/2.975+.30,H)
                        if not self.fits(ink) or gap(ink,avoid)<.44:continue
                        if reading_angle is not None:
                            refined=measured_angle_ink(cen,reading,label,H,template)
                            if refined is None or not self.fits(refined) or gap(refined,avoid)<.44:continue
                            ink=refined
                        if gap(ink,guide)<.337:continue
                        if retained and (gap(ink,old_text)<1.20 or gap(ink,old_lines)<.40):continue
                        # A legal alternate normal at the existing offset is cheaper
                        # than raising an entire run for one label. Never move tangentially.
                        score=band_score(level,slot,float((cen-mid)@outward)<0)
                        if overprint is not None:score+=min(3.,ink.intersection(overprint[1]).length/H)
                        row.append((score,off,guide,ink,mid,cen,tilt))
            return sorted(row,key=lambda q:q[0])
        paving_checks={}
        for e in parts:
            row=candidates(e)
            if e.length<2*wid(f"{math.degrees(abs(e.sweep)):.2f}°" if e.angle else str(round(e.length*self.sc*1000))):
                seen_off={round(v[1],5) for v in row}
                row.extend(t for t in candidates(e,short_mode=True) if round(t[1],5) not in seen_off)
                row.sort(key=lambda z:z[0])
            if not row:
                for direction in (1,-1):
                    for dist in np.arange(3.75*H,6.1*H,H/12):
                        more=candidates(e,direction*dist)
                        if more:
                            row+=more
                            break
            if e.angle and self.platform_edges and any(
                    e.path().distance(line)<4*H for lines in self.platform_edges.values() for line in lines):
                # Keep the two centred slots. A subordinate paving hatch can
                # host the text only if its outline cannot itself be dimensioned.
                unavailable={h for h,arcs in self.platform_arcs.items()
                             if any(x.path().distance(e.path())<4*H for x in arcs)
                             and any(not candidates(x) for x in arcs)}
                if unavailable:
                    hard=union(self.required_edges+[line for h,lines in self.platform_edges.items()
                                                    if h not in unavailable for line in lines])
                    soft=union([line for h in unavailable for line in self.platform_edges[h]])
                    alternative=candidates(e,overprint=(hard,soft))
                    if alternative:
                        paving_checks[e]=(sorted(unavailable),soft)
                        row+= [(a+3.5,*xyz) for a,*xyz in alternative if gap(xyz[2],soft)<.44]
                        row.sort(key=lambda candidate:candidate[0])
            if not row:
                missing.append(dict(handle=e.src,segment=e.i,role='angle' if e.angle else 'length',
                                    first=self.world(e.a),last=self.world(e.b)))
            choices[e]=row
        # Collect independent failures without claiming that partial coverage is final.
        roles=('尺寸','坐标') if require_coordinates else ('尺寸',)
        ambiguous=[role for role in roles if len(self.destinations(role))!=1]
        if ambiguous:self.preflight_issues['unbound_layers']=ambiguous
        if missing:self.preflight_issues['no_position']=missing
        if ambiguous:
            failures=[]
            if ambiguous:failures.append('未能唯一确认本批可见定位层 '+','.join(ambiguous))
            if missing:failures.append('无清晰可用的字位 '+','.join(f"{x['handle']}:{x['segment']}" for x in missing[:12]))
            raise ValueError('；'.join(failures)+'；保留真段，不自动写入')
        # Offer the same body offset to a tangent neighbour during initial
        # generation. Never change a retained dimension to gain a candidate.
        for chain in self.axes:
            for e,k in zip(chain,chain[1:]):
                if not (e in choices and k in choices) or float(e.tan(1)@k.tan(0))<1-5e-11:continue
                for current,other in ((e,k),(k,e)):
                    if not choices[current] or not choices[other]:continue
                    off=choices[current][0][1]
                    if any(abs(off-t[1])<.01 for t in choices[other]):continue
                    if abs(off)<=max(abs(q[1]) for q in choices[other]):continue
                    # A remote end of a tight curve must not pull back an
                    # already feasible arc on the preceding tangent run.
                    if abs(off)>4*H and other.angle and len(choices[other])>1:continue
                    choices[other].extend(candidates(other,off) or candidates(other,off,short_mode=True))
        # A short branch attached at BOTH ends can have a legal interval much
        # narrower than the regular height bands. Enrich just that initial
        # choice set, without touching any retained label or moving text along it.
        fine_ids=set()
        for chain in self.axes:
            if len(chain)!=1:continue
            e=chain[0]
            if not e.angle or e not in choices or len(choices[e])>6:continue
            contacts=[{p.src for p in parts if p.src!=e.src and p.path().distance(Point(tip))<.02}
                      for tip in (e.a,e.b)]
            if not contacts[0] or not contacts[1] or not contacts[0].isdisjoint(contacts[1]):continue
            previous={round(q[1],6) for q in choices[e]}
            for direction in (1,-1):
                for step in range(140,352,2):
                    off=direction*H*step/100
                    if round(off,6) in previous:continue
                    for q in candidates(e,off):
                        # Preserve the original coarse solution when it works.
                        # An additional candidate may meet one connected axis,
                        # never an unrelated road or both ends.
                        intersections={p.src for p in self.all if p.src!=e.src and q[2].crosses(p.path())}
                        if len(intersections)>1 or not intersections.issubset(contacts[0]|contacts[1]):continue
                        choices[e].append((q[0]+0.5,*q[1:]))
                        fine_ids.add(id(choices[e][-1]))
            choices[e].sort(key=lambda q:q[0])
            if choices[e]:
                missing[:]=[x for x in missing if (x['handle'],x['segment'])!=(e.src,e.i)]
                self.unresolved=[x for x in self.unresolved if (x.get('source'),x.get('segment'),x.get('kind'))!=(e.src,e.i,'angle')]
        if not missing:self.preflight_issues.pop("no_position",None)
        # Solve adjacent combinations with neighbouring constraints fixed.
        # Do not let one earlier greedy choice force all successors to the other side.
        def contact(a,b):
            return (a[3].distance(b[3])<1.20 or a[3].distance(b[2])<.40 or b[3].distance(a[2])<.40)
        def joint(a,b):
            return 0 if abs(a[1]-b[1])<.01 else 38 if a[1]*b[1]<0 else 14+min(12.,abs(a[1]-b[1]))
        def filt(e,blocked):
            rows=[];used=Counter()
            for p in choices[e]:
                if used[p[1]]>=8:continue
                if any(contact(p,q) for q in blocked):continue
                used[p[1]]+=1;rows.append(p)
            return rows
        singles=[part for chain in self.axes if len(chain)==1 for part in chain if choices.get(part)]
        # A new main-road run cannot consume every slot of a short side road.
        # Check first, before any existing position is fixed.
        conflicts={}
        for e in parts:
            for k in singles:
                if e.src==k.src or e.path().distance(k.path())>25:continue
                for q in choices[e]:
                    blocked={id(x) for x in choices[k] if contact(q,x)}
                    if blocked:conflicts.setdefault(id(q),[]).append((k,blocked))
        def free(q,prior):
            for k,hit in conflicts.get(id(q),()):
                blocked=hit.copy()
                for z in prior:
                    for part,more in conflicts.get(id(z),()):
                        if part is k:blocked.update(more)
                if len(blocked)==len(choices[k]):return False
            return True
        chosen={}
        # Most constrained roads first. Search again in the reverse order if blocked.
        paths=[]
        for group in self.axes:
            run=[]
            for e in group:
                if choices.get(e):run.append(e)
                elif run:paths.append(run);run=[]
            if run:paths.append(run)
        self.unresolved.extend(dict(x,kind=x['role'],source=x['handle'],reason='本段无清晰可用字位') for x in missing)
        valid=sum(map(len,paths))
        def optimize(path):
            partial=[(0.,[])]
            for e in path:
                around=[p for k,p in chosen.items() if k not in path and Point(e.at(.5)).distance(p[2])<e.length*.6+42]
                options=filt(e,around)
                next_rows=[]
                for q in options:
                    best=None
                    for cost,prev in partial:
                        val=cost+q[0]+(joint(q,prev[-1]) if prev else 0)
                        if best and val>=best[0]:continue
                        if any(contact(q,other) for other in prev[-2:]) or not free(q,prev):continue
                        best=(val,prev+[q])
                    if best:next_rows.append(best)
                if not next_rows:return None
                partial=sorted(next_rows,key=lambda p:p[0])[:30]
            return partial[0][1]
        for retry in range(len(paths)+1):
            chosen.clear()
            for group in paths:
                selected=optimize(group)
                if selected is None:
                    paths.remove(group);paths.insert(0,group)
                    break
                chosen.update(zip(group,selected))
            else:break
        if len(chosen)!=valid:
            chosen.clear()
            for group in sorted(paths,key=len,reverse=True):
                proposal=optimize(group)
                if proposal is not None:
                    chosen.update(zip(group,proposal));continue
                # Preserve complete, feasible runs even if an unrelated leg cannot fit.
                remainder=list(group)
                while remainder:
                    for length in range(len(remainder),0,-1):
                        partial=optimize(remainder[:length])
                        if partial:
                            chosen.update(zip(remainder,partial))
                            del remainder[:length]
                            break
                    else:
                        e=remainder.pop(0)
                        self.unresolved.append(dict(kind='angle' if e.angle else 'length',source=e.src,segment=e.i,
                              reason='局部联合排位待核',first=self.world(e.a),last=self.world(e.b)))
        for group in reversed(self.axes if valid==len(parts) and len(chosen)==valid else paths):
            if not all(e in chosen for e in group):continue
            proposal=optimize(group)
            if proposal is not None:chosen.update(zip(group,proposal))
        # A short excursion across a smooth road cannot be solved by a cost penalty
        # when there was no candidate on the original side. Refit the tangent run,
        # keeping other roads, protected objects and printed margins fixed.
        self.band_repairs=[]
        self.detail_scopes=[]
        def smooth(a,b):
            return a.src==b.src and a.i+1==b.i and float(a.tan(1)@b.tan(0))>1-5e-11
        # An isolated congested segment never changes either neighbour.
        # This pass runs after initial generation, not on the supplied drawing.
        self.body_trials=[]
        def fits_one(e,trial):
            if any(contact(trial,v) for k,v in chosen.items() if k is not e):return False
            return not any(trial[2].crosses(route) for source,route in routes_by_axis.items()
                           if source!=e.src and e.path().distance(route)<.02)
        routes_by_axis={g[0].src:union([x.path() for x in g]) for g in self.axes if g}
        for chain in self.axes:
            for i in range(1,len(chain)-1):
                a,e,b=chain[i-1:i+2]
                if not all(x in chosen for x in (a,e,b)) or not (smooth(a,e) and smooth(e,b)):continue
                ref=chosen[a][1]
                if abs(chosen[b][1]-ref)>.05 or chosen[e][1]*ref>0:continue
                # Retain a justified opposite body, otherwise inspect a single
                # return to the existing band. Neither path repacks the group.
                same=next((q for q in choices[e] if abs(q[1]-ref)<.01 and fits_one(e,q)),None)
                if same is not None:
                    chosen[e]=same
                    continue
                if not fits_one(e,chosen[e]):
                    self.unresolved.append(dict(kind='alignment',source=e.src,segment=e.i,
                            reason='单段换侧仍冲突，仅该尺寸待复核'))
                self.band_repairs.append(dict(source=e.src,segment=e.i,neighbours_mm=float(ref),
                    offset_mm=float(chosen[e][1]),action='opposite_body_for_review',check_print=[]))
        # A side change is a break between two runs. Restore the last aligned
        # body before a junction where that is feasible without a new branch cut.
        for chain in self.axes:
            for i in range(1,len(chain)-1):
                prev,e,nxt=chain[i-1:i+2]
                if not all(x in chosen for x in (prev,e,nxt)) or not smooth(prev,e):continue
                ref=chosen[prev][1]
                if e not in paving_checks or ref*chosen[e][1]>=0 or ref*chosen[nxt][1]>=0:continue
                obs=[w for k,w in chosen.items() if k is not e]
                linked=[union([y.path() for y in group]) for group in self.axes if group[0].src!=e.src
                        and any(e.path().distance(Point(pt))<.02 for pt in (group[0].a,group[-1].b))]
                for candidate in choices[e]:
                    if abs(candidate[1]-ref)>.01:continue
                    if any(contact(candidate,w) for w in obs):continue
                    if any(candidate[2].crosses(route) for route in linked):continue
                    chosen[e]=candidate
                    break
        # Try only the failed object. Never move a previously solved neighbour.
        for chain in self.axes:
            for i,e in enumerate(chain):
                if e in chosen or e not in choices:continue
                neighbours=[chosen[k] for k in chain[max(0,i-1):i+2] if k in chosen]
                if not neighbours:
                    neighbours=[chosen[y] for y in sorted(chain,key=lambda t:abs(t.i-i)) if y in chosen]
                if not neighbours:continue
                ref=neighbours[0][1]
                if abs(ref)<1e-6:continue
                trial_offsets=[-ref]+[ref+math.copysign(H*k,ref) for k in (.25,.5,.75,1,1.25,1.5,2,2.25,2.5,2.75,3)]
                for off in trial_offsets:
                    pool=candidates(e,off) or candidates(e,off,short_mode=True)
                    self.body_trials.append(dict(source=e.src,segment=e.i,body_offset_mm=float(off)))
                    pick=next((q for q in pool if fits_one(e,q)),None)
                    if pick is None:continue
                    chosen[e]=pick
                    self.unresolved=[r for r in self.unresolved if not (r.get('source')==e.src
                                     and r.get('segment')==e.i and r.get('kind') in ('angle','length'))]
                    break
        # New work only. Jointly place a blocked bend with ONE blocking
        # candidate on its other side at the exact same absolute band distance.
        # Saved or unselected objects are never in the editable candidate set.
        swaps=set()
        for e in parts:
            if e in chosen or not e.angle or not choices[e]:continue
            if not any(x['kind']=='angle' and x['source']==e.src and x['segment']==e.i
                       for x in self.unresolved):continue
            best=None
            for q in choices[e]:
                if any(q[2].crosses(line) for src,line in routes_by_axis.items() if src!=e.src):continue
                conflict=[k for k,v in chosen.items() if contact(q,v)]
                if len(conflict)!=1:continue
                k=conflict[0]
                current=chosen[k]
                if not k.angle or k in swaps or k.src==e.src:continue
                if k.path().distance(e.path())>max(10*H,e.length):continue
                for alt in choices[k]:
                    # The opposing band at the original distance wins. For oversized
                    # text, only this conflicting body may use a nearby band.
                    drift=abs(alt[1]+current[1])
                    if drift>1e-6 and (not self.dimension_reference.get('source_paper') or drift>1.1*H):continue
                    if alt[1]*current[1]>=0 or contact(q,alt):continue
                    if any(alt[2].crosses(line) for src,line in routes_by_axis.items() if src!=k.src):continue
                    if not fits_one(k,alt):continue
                    score=(drift>1e-6,q[0]+alt[0]+drift)
                    if best is None or score<best[0]:best=(score,q,k,alt)
            if best is None:continue
            _,picked,k,swap=best
            self.band_repairs.append(dict(source=e.src,segment=e.i,action='joint_single_opposite',
                    blocking_source=k.src,blocking_segment=k.i,before_mm=float(chosen[k][1]),
                    after_mm=float(swap[1]),offset_mm=float(picked[1]),check_print=[]))
            chosen[k]=swap
            chosen[e]=picked
            swaps.update((e,k))
            self.unresolved=[x for x in self.unresolved if not (x.get('kind')=='angle' and
                              x.get('source')==e.src and x.get('segment')==e.i)]
        for e,v in chosen.items():
            if id(v) in fine_ids:
                self.band_repairs.append(dict(source=e.src,segment=e.i,action='short_junction_band',
                                              offset_mm=float(v[1]),check_print=[]))
        # Resolve reading on the connected paper run, before considering
        # which normal is "above". Only the two centred slots are candidates.
        self.arc_reading=[]
        linked=set()
        for group in angle_runs(self.axes,chosen,self.frames):
            headings=arc_readings([bearing(e.tan(.5)) for e in group])
            linked.update(group)
            for e,angle in zip(group,headings):
                old=chosen[e]
                chosen[e]=(*old[:6],angle)
            def above(e,q):
                return (q[5]-q[4])@left(vec(chosen[e][6]))>0
            stable={e:chosen[e] for e in group}
            initial=[above(e,chosen[e]) for e in group]
            for e in group:
                q=chosen[e]
                if above(e,q):continue
                def safe(v):
                    return (abs(v[1]-q[1])<1e-5 and above(e,v) and
                            not any(contact(v,w) for k,w in chosen.items() if k is not e))
                pick=next((v for v in choices[e] if safe(v)),None)
                if pick is None and template:
                    # Test the measured ink only on this same body. Do not
                    # release a platform unless the original solver already did.
                    release=None
                    if e in paving_checks:
                        ids,soft=paving_checks[e]
                        hard=union(self.required_edges+[line for key,lines in self.platform_edges.items()
                                                        if key not in ids for line in lines])
                        release=hard,soft
                    pick=next((v for v in candidates(e,q[1],release,reading_angle=q[6]) if safe(v)),None)
                if pick is not None:
                    chosen[e]=(*pick[:6],q[6])
            sides=[above(e,chosen[e]) for e in group]
            # If only part of an otherwise coherent lower run fits above,
            # do not introduce new switches in the name of consistency.
            def switches(values):
                return sum(a!=b for a,b in zip(values,values[1:]))
            if switches(sides)>switches(initial):
                chosen.update(stable)
                sides=initial
            self.arc_reading.append(dict(source=group[0].src,segments=[e.i for e in group],
                angles_deg=[round(math.degrees(a)%360,4) for a in headings],
                sides=['above' if up else 'below' for up in sides],
                review=any(sides) and not all(sides)))
        # Keep straight and isolated dimensions on their previous policy.
        original=chosen.copy()
        for chain in self.axes:
            for i,e in enumerate(chain):
                if e not in chosen or e in linked:continue
                q=chosen[e]
                def side(t):return 1 if (t[5]-t[4])@left(vec(t[6]))>0 else -1
                neighbours=[original[x] for x in chain[max(0,i-1):i+2] if x is not e
                            and x in original and abs(original[x][1]-q[1])<.05
                            and (smooth(x,e) or smooth(e,x))]
                preferred=-1 if len(neighbours)==2 and all(side(x)<0 for x in neighbours) else 1
                if side(q)==preferred:continue
                for candidate in choices[e]:
                    if abs(candidate[1]-q[1])>.00001 or side(candidate)!=preferred:continue
                    if not any(contact(candidate,w) for k,w in chosen.items() if k is not e):
                        chosen[e]=candidate
                        break
        self.choice=chosen
        result=[]
        for e in self.all:
            if e not in chosen:continue
            score,off,guide,ink,pos,cen,angle=chosen[e]
            val=abs(e.sweep) if e.angle else e.length*self.sc
            if e.angle:
                anchor=angular_binding(e.a,e.b,e.c,pos,cen,H,label=f"{math.degrees(val):.2f}°")
                if not anchor['inside']:raise ValueError('偏离所属角度弧')
            result.append(self.item('angle' if e.angle else 'length',e,a=self.world(e.a),b=self.world(e.b),
                expected=float(val),center=self.world(e.c) if e.angle else None,
                text=self.world(cen),guide=self.world(e.shifted(.5,off) if e.angle else pos),rotation=(angle-self.twist)%(math.pi*2),
                anchor=anchor if e.angle else None))
            if e in paving_checks and gap(ink,paving_checks[e][1])<.44:
                result[-1]['pavingText']=True
                for source in paving_checks[e][0]:
                    self.detail_scopes.append(dict(source=source,road=e.src,segment=e.i,
                        placement='detail_only',reason='道路优先，铺面内字位须同版实印复查'))
            if e.angle and any(k['source']==e.src and k['segment']==e.i and k['text_box_contact_mm']>0
                               for rec in self.band_repairs for k in rec.get('check_print',[])):
                result[-1]['pavingText']=True
        # Each physically independent road needs its own true cross-section.
        # Count visibility in shared viewports, not layer or rounded-width values.
        occupied=union(prior_text+[r[3] for r in chosen.values()])
        forbidden=union(prior_lines+[r[2] for r in chosen.values()])
        selected=set()
        for width,all_pairs in sorted(self.spots.items()):
            for source in dict.fromkeys(q[3].src for q in all_pairs):
                pairs=[q for q in all_pairs if q[3].src==source]
                # Crossing the two measured edges is normal for a narrow width.
                # Crowding a different roadway at a junction is avoidable.
                pending={i for i,f in enumerate(self.frames) if any(f.covers(Point(p)) for h,p,u,q,t in pairs)}
                while pending:
                    viable=[]
                    for half,p,u,e,t in pairs:
                        reading=orient(u)
                        shape=rect(p+left(reading)*H,reading,2.08*H,1.08*H)
                        owners={i for i in pending if self.frames[i].covers(shape) and self.frames[i].covers(strokes([p-u*half,p+u*half]))}
                        if not owners or (e.src,e.i,t) in selected:continue
                        margin=occupied.distance(shape)
                        free=forbidden.distance(shape)
                        leg=strokes([p-u*half,p+u*half])
                        if margin>.83 and free>.42 and occupied.distance(leg)>.42:
                            viable.append(((-len(owners),int(round(half*2*self.sc*1000)!=round(width*1000)),-min(8,margin,free),abs(.5-t),-e.length),p,u,e,half,t,owners,shape))
                    if not viable:
                        if any(k[0]==source for k in selected):break
                        self.unresolved.append(dict(kind='width',source=source,reason='双边已量，无清晰尺位'));break
                    _,p,u,e,half,t,owners,shape=min(viable,key=lambda a:a[0])
                    rec=self.item('width',e,a=self.world(p-u*half),b=self.world(p+u*half),expected=float(half*2*self.sc))
                    rec['key']+='/'+str(min(owners))
                    selected.add((e.src,e.i,t));occupied=union([occupied,shape])
                    result.append(rec);pending-=owners
        return result
    def radius_routes(self,roots):
        # Audit the actual saved endpoints, including neighbours moved by pair repair.
        by_handle={row['new_handle']:row for row in roots if row['kind']=='radius'}
        axes=[(part,part.path()) for part in self.all]
        rows=[]
        for x in self.active:
            if not x.get('tradius') or x['h'] not in by_handle:continue
            job=by_handle[x['h']]
            tip,arrow=map(self.xy,x['g'][1:3])
            rod=strokes([arrow,tip])
            others=sorted({p.src for p,line in axes if p.src!=job['src'] and rod.crosses(line)})
            prefix={}
            part=next((p for p,_ in axes if p.src==job['src'] and p.i==job['segment'] and p.angle),None)
            if part is not None:
                for root in self.active:
                    m=root.get('angle')
                    if not m or not m.get('text') or math.dist(self.xy(m['center']),part.c)>.0001:continue
                    pa,pb=self.xy(m['first']),self.xy(m['last'])
                    if not any(max(math.dist(a,pa),math.dist(b,pb))<1e-5 for a,b in ((part.a,part.b),(part.b,part.a))):continue
                    center=self.xy(m['text'])
                    prefix=radius_alignment(part,self.xy(m['arc']),center,arrow,self.H)
                    prefix['passes_text_center']=bool(rod.distance(Point(center))<=.05)
                    prefix['angle_handle']=root['h']
                    break
            rows.append(dict(**prefix,source=job['src'],segment=job['segment'],handle=x['h'],
                             label=x['tradius']['text'],other_axes=others,
                             direction=[float(t) for t in unit(tip-arrow)],length_mm=round(rod.length,3)))
        return rows

    def radii(self):
        H=self.H
        # Reopened, measured text and guides are fixed obstacles for the next phase.
        existing,lines,other=self.read_ink()
        if not existing or other:raise ValueError('半径阶段需同版连续尺且尚未生成半径')
        calibration=self.options["spacing"]
        min_gap=target(calibration)['target_gap_mm']
        fixed=union(existing); guides=union(lines); chosen={};options={}
        self.unresolved=[]
        self.radius_trials=[];centers={}
        protected=[]
        for note in self.active:
            if not (note.get('angle') or {}).get('pavingText'):continue
            center=self.xy(note['angle']['text'])
            if existing:protected.append((note['angle'],min(existing,key=lambda ink:ink.distance(Point(center)))))
        axes=sh.STRtree([x.path() for x in self.all])
        def crosses(part,rod):
            return any(self.all[k].src!=part.src for k in axes.query(rod,predicate='crosses'))
        def isolate(part,reason):
            self.unresolved.append(dict(kind='radius',source=part.src,segment=part.i,reason=reason,
                first=self.world(part.a),last=self.world(part.b),center=self.world(part.c),
                radius_m=float(part.r*self.sc),sweep_rad=float(part.sweep)))

        for part in self.all:
            if not part.angle:continue
            label='R'+str(int(round(part.r*self.sc*1000)))
            size=(wid(label)-.30)*self.H/2.975+.85
            dominant=next((o['angle'] for o in self.active if o.get('angle') and
                math.dist(self.xy(o['angle']['center']),part.c)<.0001 and
                any(math.dist(self.xy(o['angle']['first']),x)<1e-5 and math.dist(self.xy(o['angle']['last']),y)<1e-5
                    for x,y in ((part.a,part.b),(part.b,part.a)))),None)
            if not dominant:
                isolate(part,'缺本弧已读角度根');continue
            guide_radius=np.linalg.norm(self.xy(dominant['arc'])-part.c)
            sense=1 if guide_radius>part.r else -1
            # At a branch, continuing the offset row also keeps outgoing rays
            # clear of the junction. Keep both sides available if the row is full.
            junction=abs(guide_radius-part.r)>3*H and any(
                min(math.dist(pt,part.a),math.dist(pt,part.b))<4*H and
                any(x.path().distance(Point(pt))<.02 for x in self.all if x.src==part.src)
                for path in self.axes if path[0].src!=part.src for pt in (path[0].a,path[-1].b))
            reverse_cost=9 if junction else 5
            tested=[]
            # Refine only blocked sectors. Preserve endpoints, side costs and all clearance limits.
            coarse=(.5,.4,.6,.30,.70,.20,.80,.13,.87,.06,.94)
            text=self.xy(dominant['text'])
            guide=self.xy(dominant['arc'])
            f0=angle_text_station(part,text)
            if not .02<=f0<=.98:f0=.5
            centers[part]=text
            def search(probes,step,size,refine=False):
                for f in probes:
                    p=part.at(f)
                    for direction in ((sense,) if refine else (sense,-sense)):
                        u=unit(p-part.c)*direction
                        reading=orient(u)
                        for length in np.arange(max(14.,size+1.6), 11*H if refine else 53., step):
                            if direction<0 and length>=part.r-1:break
                            tip=p+length*u
                            seg=strokes([p,tip])
                            if any(seg.distance(w)<.41 for w in self.width_boxes):continue
                            if any(seg.distance(w)<.20 and (owner is not dominant or abs(f-f0)>1e-7)
                                   for owner,w in protected):continue
                            if not self.fits(seg):continue
                            if refine and crosses(part,seg):break
                            for side in (1,-1):
                                center=tip-size*.5*u+left(reading)*side*(.68*H)
                                ink=rect(center,u,size,H+.12)
                                if not self.fits(ink) or fixed.distance(ink)<min_gap+.28:continue
                                if gap(ink,guides)<.63 or gap(ink,self.boundaries)<.62:continue
                                penalty=(abs(.5-f)*15+(0 if direction==sense else reverse_cost)+(.9 if side<0 else 0)
                                         +length*.33+max(0,length-32)*.11)
                                tested.append((penalty,ink,seg,p,u,float(length),1 if left(u)@left(reading)*side>0 else -1))
            search(tuple(dict.fromkeys((f0,*coarse))),1.65,size)
            if not tested:
                search(np.linspace(.02,.98,49),.65,size)
            elif crosses(part,min(tested,key=lambda x:x[0])[2]):
                search((.98,.02,.96,.04,.92,.08,.90,.10,.85,.15,.75,.25),.18,size,True)
            if tested:
                initial=min(tested,key=lambda v:(crosses(part,v[2]),v[0]))
                drift=radius_alignment(part,guide,text,initial[3],H)
                if drift['near_extension'] or drift['center_miss_mm']>H:
                    # Keep the measured endpoints. Refine the rod *through* the text
                    # before accepting a position alongside a witness line.
                    self.item('radius',part)
                    layer=self.donors['radius']['Layer']
                    measured=radius_sample_width([z for z in self.data['samples'] if z.get('Layer')==layer],label,self.sc,H)
                    start=len(tested)
                    search([f0],.12,min(size,measured+.12) if measured else size,True)
                    self.radius_trials.append(dict(source=part.src,segment=part.i,label=label,**drift,
                        measured_width_mm=measured,nominal_width_mm=size,center_options=len(tested)-start))
            if not tested:
                isolate(part,'同弧有限区间无满足实边和相邻字距的位置');continue
            def quality(v):
                # Finite road crossing first. Keep the radius on its angle side
                # if it can be placed locally, then compare lengths and arrow travel.
                same_side=(v[3]-part.c)@v[4]*sense>0
                center=abs(float((v[3]-part.c)@left(unit(text-part.c))))<1e-5
                return (crosses(part,v[2]),bool(dominant.get("pavingText")) and not same_side,
                        not (same_side and center and v[5]<=11*H),v[0])
            options[part]=sorted(tested,key=quality)
        # Give scarce arcs priority. Test both bodies and both finite leaders.
        order=sorted(options,key=lambda k:len(options[k]))
        def collides(q,p):
            ink,seg=q[1:3]
            return (ink.distance(p[1])<1.65 or ink.distance(p[2])<.51 or
                    seg.distance(p[1])<.51 or seg.distance(p[2])<.32)
        def choose(e):
            for val in options[e]:
                if any(collides(val,p) for p in chosen.values()):continue
                chosen[e]=val
                return True
            return False
        attempted=set()
        while tuple(order) not in attempted and len(attempted)<=len(order):
            attempted.add(tuple(order))
            chosen.clear()
            for e in order:
                if not choose(e):
                    order.remove(e);order.insert(0,e);break
            else:break
        if len(chosen)!=len(options):
            chosen.clear()
            for e in sorted(options,key=lambda k:len(options[k])):
                if not choose(e):isolate(e,'本组半径互压，待原生联合调整')
        # A scarce neighbour can force a long rod through a side road. Reconsider
        # that pair on their own finite arcs; keep all other printed objects fixed.
        self.radius_pairs=[]
        def merit(v):
            return v[0]+max(0,v[5]-10*H)*.5
        for e in list(chosen):
            old=chosen[e]
            if old[5]<=10*H or old[5]-options[e][0][5]<2*H:continue
            owners={x.src for x in self.all if x.src!=e.src and old[2].crosses(x.path())}
            if not owners:continue
            blockers=[x for x,p in chosen.items() if x is not e and collides(options[e][0],p)]
            if len(blockers)!=1 or blockers[0].src not in owners:continue
            other=blockers[0];peer=chosen[other]
            rest=[p for x,p in chosen.items() if x not in (e,other)]
            def shortlist(x):
                rows=[]
                for v in options[x]:
                    if v[5]>=old[5] or any(collides(v,p) for p in rest):continue
                    if x is e and any(v[2].crosses(y.path()) for y in self.all if y.src!=e.src):continue
                    rows.append((merit(v),v))
                    if len(rows)==64:break
                return sorted(rows,key=lambda pair:pair[0])
            lefts,rights=shortlist(e),shortlist(other)
            best=merit(old)+merit(peer);pair=None
            for score,u in lefts:
                for cost,v in rights:
                    if score+cost>=best:break
                    if u[5]+v[5]>=old[5]+peer[5] or collides(u,v):continue
                    if any(v[2].crosses(y.path()) and not peer[2].crosses(y.path())
                           for y in self.all if y.src!=other.src):continue
                    best=score+cost;pair=u,v
                    break
            if pair:
                chosen[e],chosen[other]=pair
                self.radius_pairs.append(dict(segments=[[x.src,x.i] for x in (e,other)],
                    before_mm=[old[5],peer[5]],after_mm=[p[5] for p in pair]))
        # Preserve a centred rod. Only try to clear unrelated text.
        adjusted={tuple(x) for pair in self.radius_pairs for x in pair['segments']}
        for e,old in chosen.items():
            if not any((e.src,e.i+k) in adjusted for k in (-1,1)):continue
            if old[2].distance(Point(centers[e]))<.05 or old[2].intersection(fixed).length<H*.5:continue
            for v in options[e]:
                if v[5]>old[5]+1e-6 or v[4]@old[4]<=0 or v[2].distance(fixed)<.25:continue
                if any(collides(v,w) for x,w in chosen.items() if x!=e):continue
                if any(v[2].crosses(y.path()) and not old[2].crosses(y.path())
                       for y in self.all if y.src!=e.src):continue
                chosen[e]=v
                break
        result=[]
        for part in self.all:
            if part not in chosen:continue
            _,ink,rod,p,u,length,side=chosen[part]
            result.append(self.item('radius',part,center=self.world(part.c),point=self.world(p),direction=(u@self.R.T).tolist(),
                      leader=length*self.sc,radius=part.r*self.sc,textSide=side))
        return result

    def coordinate_tips(self,proof):
        """Match black printed end marks to native anchors in paper mm."""
        import fitz
        anchors=[];self.dimension_paths=[]
        for a in self.active:
            m=a['angle'] or a['linear']
            if m:
                p,q=self.xy(m['first']),self.xy(m['last'])
                if a['angle']:
                    c=self.xy(m['center']);r=np.linalg.norm(self.xy(m['arc'])-c)
                    ends=[c+r*unit(t-c) for t in (p,q)]
                    sweep=math.remainder(bearing(q-c)-bearing(p-c),math.tau)
                    arc=Part(a['h'],0,p,q,math.tan(sweep/4))
                    guide=arc.path((arc.r-r)*np.sign(sweep))
                else:
                    n=left(unit(q-p))
                    shift=n*((self.xy(m['guide'])-p)@n)
                    ends=[p+shift,q+shift]
                    guide=strokes(ends)
                self.dimension_paths.append((a['h'],guide,arc.path() if a['angle'] else strokes([p,q])))
            elif a['tlinear']:ends=[self.xy(t) for t in a['g'][2:4]]
            elif a['tradius']:ends=[self.xy(a['g'][2])]
            else:continue
            anchors.extend((a['h'],Point(pt)) for pt in ends)
        self.end_marks=[];matched=set()
        for view,plot,page in zip(self.data['view'],self.data['plots'],proof['pages'],strict=True):
            x,y,X,Y=plot['window']
            shift=self.xy(projection.center(view))-np.array([view['paper'][0]-x,view['paper'][1]-Y])
            with fitz.open(page['file']) as doc:paths=doc[0].get_drawings()
            shapes=[]
            for obj in paths:
                if not obj['fill'] or max(obj['fill'])>.2:continue
                pts=[list(t) for it in obj['items'] if it[0]=='l' for t in it[1:]]
                if len(pts)<3:continue
                poly=sh.MultiPoint(np.asarray(pts)*[25.4/72,-25.4/72]+shift).convex_hull
                if .03<poly.area and .45<max(poly.bounds[2]-poly.bounds[0],poly.bounds[3]-poly.bounds[1])<5:
                    shapes.append(poly)
            tree=sh.STRtree(shapes)
            for idx,(h,pt) in enumerate(anchors):
                for j in tree.query(pt,predicate='dwithin',distance=.22):
                    matched.add(idx)
                    self.end_marks.append((h,page['code'],shapes[j]))
        self.dimension_tree=sh.STRtree([line for _,line,_ in self.dimension_paths])
        self.departures={}
        self.tip_ink=union([shape for _,_,shape in self.end_marks])
        return dict(anchors=len(anchors),matches=len(self.end_marks),
                    missing=[h for i,(h,_) in enumerate(anchors) if i not in matched])

    def crossed_dimensions(self,p,k,end):
        # Diagnostic only. A dimension path alone never vetoes a leader.
        key=tuple(p)
        if key not in self.departures:
            self.departures[key]={i for i,(_,_,source) in enumerate(self.dimension_paths)
                                  if source.distance(Point(p))<.01}
        line=strokes([p,k,end])
        for i in self.dimension_tree.query(line,predicate='dwithin',distance=.30):
            h,guide,_=self.dimension_paths[i]
            if i in self.departures[key]:
                leg=strokes([p,k])
                hit=leg.intersection(guide)
                if (hit.geom_type=='Point' and not hit.is_empty
                    and hit.distance(Point(p))<=2*Point(p).distance(guide)+.30
                    and strokes([k,end]).distance(guide)>.30):continue
            yield h

    def coordinate_conflicts(self,rows):
        """Use both finite legs. Do not test arbitrary background or unrelated R-to-angle crossings."""
        texts,lines,rods=self.read_ink(exclude_coords=True)
        text=union(texts);rod=union(rods)
        guides,dim,fixed=map(union,(lines,self.dimension_text,self.fixed_text))
        self.coordinate_crossings=[]
        seen=[];issues=[]
        for key,grips in rows:
            p,k,end=map(self.xy,grips)
            if returns_back(p,k,end):issues.append(dict(key=key,kind='acute_elbow'))
            line=strokes([p,k,end])
            body=rect((k+end)*.5,np.array([1.,0.]),np.linalg.norm(end-k)+.45,8.75)
            for h,sheet,mark in self.end_marks:
                if min(line.distance(mark),body.distance(mark))<.36:
                    issues.append(dict(key=key,other=h,sheet=sheet,kind='end_mark'))
            a,b,c=(bool(line.intersects(g)) for g in (guides,dim,rod))
            if a or b or c:
                self.coordinate_crossings.append(dict(key=key,dimension_line=a,dimension_text=b,radius_rod=c))
            if crossing_cost(a,b,c) is None:issues.append(dict(key=key,kind='triple_crossing'))
            if gap(line,fixed)<.55:issues.append(dict(key=key,kind='other_text'))
            if gap(body,text)<1.5 or min(gap(body,rod),gap(body,guides))<.82:
                issues.append(dict(key=key,kind='coordinate_body'))
            for other,a,b in seen:
                if min(a.distance(line),b.distance(line),a.distance(body),b.distance(body))<.72:
                    issues.append(dict(key=key,other=other,kind='coordinate'))
            seen.append((key,line,body))
        return list({tuple(x.items()):x for x in issues}.values())

    def coordinates(self):
        if not hasattr(self,'tip_ink'):raise ValueError('缺少本版实印端划')
        ink,lines,rods=self.read_ink()
        if len(rods)!=sum(e.angle for e in self.all):raise ValueError('半径未在当前保存版齐套')
        text,leaders,rod=union(ink),union(lines+rods),union(rods)
        routes={path[0].src:union([e.path() for e in path]) for path in self.axes}
        controls=[]
        def add(p,part,idx,role):
            if not any(f.covers(Point(p)) for f in self.frames):return
            if any(np.linalg.norm(p-v[0])<.01 for v in controls):return
            controls.append((p,part,idx,role))
        for path in self.axes:
            for i,pt in enumerate([e.a for e in path]+[path[-1].b]):
                cross=any(k!=path[0].src and shape.distance(Point(pt))<.02 for k,shape in routes.items())
                if cross or i in (0,len(path)):
                    add(pt,path[min(i,len(path)-1)],i,'junction' if cross else 'end')
        if not self.options.get('road_controls_only'):
            for path in self.axes:
                for i,e in enumerate(path[1:],1):
                    if abs(float(path[i-1].tan(1)@e.tan(0)))<.999 or path[i-1].sweep*e.sweep<0:
                        add(e.a,e,i,'turn')
            for line in self.data["model"]:
                if line["Layer"] not in self.options["platforms"] or line['Closed']:continue
                for i in (0,len(line["v"])-1):
                    v=line['v'];k=min(i,len(v)-2)
                    part=Part(line["h"],k,self.xy(v[k]["p"]),self.xy(v[k+1]["p"]),v[k]['b'])
                    add(self.xy(v[i]["p"]),part,i,'platform')
        solved={};self.deferred=[]
        # Filter whole fans against prepared paper obstacles, then check exact distances.
        guides,dim=union(lines),union(self.dimension_text)
        for obstacle in (guides,dim,rod):sh.prepare(obstacle)
        leg_mask=union([union(self.fixed_text).buffer(.55),self.tip_ink.buffer(.36),*self.north])
        body_mask=union([self.boundaries.buffer(.63),leaders.buffer(.82),text.buffer(1.5),
                         self.tip_ink.buffer(.36),*self.north])
        fixed_leg,fixed_body=leg_mask,body_mask
        def make_row(p,k,sign):
            end=k+np.array([sign*29.,0])
            if returns_back(p,k,end):return
            body=rect((k+end)*.5,np.array([1.,0.]),29.45,8.75)
            shape=strokes([p,k,end])
            if abs(k[1]-p[1])<5.5 or not self.fits(shape) or not self.fits(body):return
            if sh.intersects(leg_mask,shape) or sh.intersects(body_mask,body):return
            if any(f.intersects(body) and not (f.covers(body) and f.covers(Point(p))) for f in self.frames):return
            if min(gap(shape,self.tip_ink),gap(body,self.tip_ink))<.36:return
            penalty=crossing_cost(*(g.intersects(shape) for g in (guides,dim,rod)))
            if penalty is None:return
            if self.boundaries.distance(body)<.63 or leaders.distance(body)<.82 or text.distance(body)<1.5:return
            dx,dy=abs(k-p)
            # Improve clearances using available space before adding leader length.
            crowd=max(0.,4.-text.distance(body))+max(0.,3.-leaders.distance(body))
            return (math.hypot(dx,dy)+2.5*abs(dy-dx)/(dy+dx)+penalty+4.*crowd,shape,body,k,end)
        def candidates(p,fine):
            angles=np.deg2rad(np.arange(.25,360,.25) if fine else np.r_[np.arange(1,360,3),89.5,90.5,269.5,270.5])
            angles=angles[np.abs(np.sin(angles))>.13]
            directions=np.column_stack([np.cos(angles),np.sin(angles)])
            # Only hard obstacles can eliminate all longer rays in this direction.
            for length in (range(7,116,1) if fine else (5.75,7,*range(8,116,2))):
                if not len(directions):break
                knees=p+directions*length
                legs=sh.linestrings(np.stack((np.broadcast_to(p,knees.shape),knees),axis=1))
                free=~sh.intersects(leg_mask,legs)
                directions=directions[free];knees=knees[free]
                if not len(knees):break
                # Only a genuinely vertical stem may carry the shelf either way.
                vertical=np.abs(directions[:,0])<1.e-10
                signs=np.where(directions[:,0]>=0.,1.,-1.)
                signs=np.r_[signs,-signs[vertical]]
                knees=np.vstack((knees,knees[vertical]))
                centers=knees[:,0]+signs*14.5
                bodies=sh.box(centers-14.725,knees[:,1]-4.375,centers+14.725,knees[:,1]+4.375)
                keep=~sh.intersects(body_mask,bodies)
                for frame in self.frames:
                    keep &= ~sh.intersects(frame,bodies) | (sh.covers(frame,bodies) & frame.covers(Point(p)))
                for k,sign in zip(knees[keep],signs[keep]):
                    row=make_row(p,k,sign)
                    if row:yield row
        def conflict(a,b):
            return (a[1].distance(b[1])<.72 or a[1].distance(b[2])<.8 or
                    a[2].distance(b[1])<.8 or a[2].distance(b[2])<2.8)
        saved_options={}
        for role in ('junction','end','turn','platform'):
            leg_mask=union([fixed_leg]+[v[i].buffer(d) for v in solved.values() for i,d in ((1,.72),(2,.8))])
            body_mask=union([fixed_body]+[v[i].buffer(d) for v in solved.values() for i,d in ((1,.8),(2,2.8))])
            sh.prepare(leg_mask);sh.prepare(body_mask)
            options={}
            for idx,(p,part,i,tag) in enumerate(controls):
                if tag!=role:continue
                options[idx]=[]
                grid=np.array([(sign*dx,y) for y in (8,-8,11,-11,13,-13,16,-16,22,-22,29,-29,35,-35,40,-40,47,-47,54,-54,61,-61,68,-68,75,-75,82,-82)
                               for dx in (.5,2,5,7,14,23,35,48,63,3,10,19,29,41,55) for sign in (-1,1)])
                knees=p+grid
                legs=sh.linestrings(np.stack((np.broadcast_to(p,knees.shape),knees),axis=1))
                centers=knees[:,0]+np.sign(grid[:,0])*14.5
                bodies=sh.box(centers-14.725,knees[:,1]-4.375,centers+14.725,knees[:,1]+4.375)
                for k in knees[~sh.intersects(leg_mask,legs) & ~sh.intersects(body_mask,bodies)]:
                    row=make_row(p,k,1 if k[0]>p[0] else -1)
                    if row:options[idx].append(row)
                options[idx].sort(key=lambda row:row[0])
                if role!='platform' and (not options[idx] or options[idx][0][0]>45):
                    bins=set()
                    for row in candidates(p,True):
                        delta=row[3]-p
                        key=(round(bearing(delta)*15),int(row[0]/5),row[4][0]>row[3][0])
                        if key in bins:continue
                        bins.add(key);options[idx].append(row)
                        if len(bins)>=40:break
                    options[idx].sort(key=lambda row:row[0])
            saved_options.update(options)
            # Constrain the sparsest point first. One-step relocation protects
            # earlier high-priority anchors without creating an arbitrary quota.
            for idx in sorted(options,key=lambda x:len(options[x])):
                if role=='platform':
                    p,part,i,tag=controls[idx]
                    self.deferred.append(dict(source=part.src,vertex=i,role=tag,point=self.world(p),
                        reason='no_clear_printed_position',viable_before_coordination=len(options[idx])))
                    continue
                chosen=next((c for c in options[idx] if not any(conflict(c,k)for k in solved.values())),None)
                if chosen is None:
                    for c in options[idx]:
                        blockers=[k for k,v in solved.items() if conflict(c,v)]
                        if len(blockers)!=1 or blockers[0] not in options:continue
                        other=blockers[0]
                        alt=next((v for v in options[other] if not conflict(c,v) and not any(
                            conflict(v,t)for k,t in solved.items() if k!=other)),None)
                        if alt is not None:
                            chosen=c;solved[other]=alt;break
                if chosen is not None:solved[idx]=chosen
                else:
                    p,part,i,tag=controls[idx]
                    self.deferred.append(dict(source=part.src,vertex=i,role=tag,point=self.world(p),
                        reason='no_clear_printed_position',viable_before_coordination=len(options[idx])))
        # Revisit deferred and long leaders. Relocate one existing label, never its control.
        leg_mask,body_mask=fixed_leg,fixed_body
        sh.prepare(leg_mask);sh.prepare(body_mask)
        priority={'junction':0,'end':1,'turn':2,'platform':3}
        order=sorted(range(len(controls)),key=lambda i:(i in solved,priority[controls[i][3]],-min((v[0] for v in saved_options[i]),default=0)))
        # Bounded local reassignment. Every displaced anchor must be placed again.
        pools={}
        def nearby(idx):
            if idx not in pools:
                q=controls[idx][0]
                pool=[];bins=set()
                for row in candidates(q,not any(v[0]<40 for v in saved_options[idx]) and controls[idx][3]=="junction"):
                    key=(*np.round((row[3]-q)/3),row[4][0]>row[3][0])
                    if key in bins:continue
                    bins.add(key);pool.append(row)
                    if len(pool)>=350:break
                pools[idx]=sorted(pool+saved_options[idx][:75],key=lambda v:v[0])
            return pools[idx]
        # Reassign the local conflict group with forward checking. Keep every
        # already placed point. The budget bounds search, not the mark count.
        cache={}
        def compatible(a,b):
            key=(id(a),id(b))
            if key not in cache:cache[key]=not conflict(a,b)
            return cache[key]
        def repair(idx):
            region={idx}
            for depth in range(3):
                counts=Counter()
                for k in region:
                    for candidate in nearby(k)[:50]:
                        for j,other in solved.items():
                            if j not in region and not compatible(candidate,other):counts[j]+=1
                if not counts or len(region)>=9:break
                region.update(k for k,_ in counts.most_common(min(4,9-len(region))))
            available={}
            for k in sorted(region):
                rows=([solved[k]] if k in solved else [])+nearby(k)
                available[k]=[row for row in rows if all(j in region or compatible(row,other) for j,other in solved.items())]
                if not available[k]:return {}
            budget=8000
            def place(options):
                nonlocal budget
                if not options:return {}
                k=min(options,key=lambda i:len(options[i]))
                for row in options[k]:
                    budget-=1
                    if budget<0:return
                    reduced={}
                    for j,rows in options.items():
                        if j==k:continue
                        valid=[v for v in rows if compatible(row,v)]
                        if not valid:break
                        reduced[j]=valid
                    else:
                        result=place(reduced)
                        if result is not None:return {k:row,**result}
            return place(available) or {}
        # Route the endpoints of a platform together while space is available.
        def ranking(i):
            _,part,vertex,role=controls[i]
            first=next(j for j,x in enumerate(controls) if x[1].src==part.src and x[3]==role)
            shortest=nearby(first)[0][0] if role=='platform' and nearby(first) else math.inf
            return priority[role],shortest,part.src,vertex
        for idx in sorted(order,key=ranking):
            if idx not in solved and nearby(idx):solved.update(repair(idx))
        expanded=set()
        for idx in order:
            old=solved.get(idx)
            if old and old[0]<50:continue
            p,part,i,tag=controls[idx]
            best=None;cost=old[0] if old else math.inf
            for row in candidates(p,False):
                if row[0]>=min(65,cost+3):break
                blockers=[k for k,v in solved.items() if k!=idx and conflict(row,v)]
                if len(blockers)>1:continue
                if not blockers:
                    if row[0]<cost:cost=row[0];best=(row,None,None)
                    continue
                other=blockers[0]
                if other not in expanded:
                    expanded.add(other)
                    op=controls[other][0]
                    for extra in candidates(op,False):
                        if extra[0]>65:break
                        if not any(conflict(extra,v) for k,v in solved.items() if k not in (other,idx)):
                            saved_options[other].append(extra)
                            if len(saved_options[other])>260:break
                    saved_options[other].sort(key=lambda a:a[0])
                for alt in saved_options[other]:
                    score=row[0]+max(0,alt[0]-solved[other][0])
                    if score>=cost:break
                    if conflict(row,alt) or any(conflict(alt,v) for k,v in solved.items() if k not in (other,idx)):continue
                    cost=score;best=(row,other,alt);break
                if cost<15:break
            if best:
                solved[idx],other,alt=best
                if other is not None:solved[other]=alt
        # Pull each shelf back along its selected ray, retaining every anchor.
        for idx in sorted(solved,key=lambda k:-solved[k][0]):
            p=controls[idx][0]
            delta=solved[idx][3]-p
            reach=np.linalg.norm(delta)
            sign=1 if solved[idx][4][0]>solved[idx][3][0] else -1
            for length in np.arange(7.,reach-.25,.5):
                row=make_row(p,p+delta*(length/reach),sign)
                if row and not any(conflict(row,v) for k,v in solved.items() if k!=idx):
                    solved[idx]=row
                    break
        for i,(pt,part,vertex,role) in enumerate(controls):
            if i in solved:continue
            record=next(x for x in self.deferred if x['source']==part.src and x['vertex']==vertex)
            record['fixed_clear_candidates']=len(nearby(i))
            record['conflicting_controls']=sorted({f'{controls[k][1].src}:{controls[k][2]}' for row in nearby(i) for k,v in solved.items() if conflict(row,v)})
            record['reason']='joint_placement_unresolved' if nearby(i) else 'no_clear_sampled_leader'
        self.deferred=[x for x in self.deferred if not any(
            controls[i][1].src==x['source'] and controls[i][2]==x['vertex'] for i in solved)]
        result=[]
        for idx,(_,shape,body,k,end) in solved.items():
            p,part,i,tag=controls[idx]
            rec=self.item('coord',part,point=self.world(p),knee=self.world(k),end=self.world(end))
            rec.update(key=f'{part.src}:vertex:{i}:coord',role=tag)
            result.append(rec)
        if not result:raise ValueError('无可标控制点')
        clashes=self.coordinate_conflicts([(x['key'],[x['point'],x['knee'],x['end']]) for x in result])
        if clashes:raise ValueError('坐标引线冲突 '+str(clashes[:3]))
        mandatory=[x for x in self.deferred if x['role'] in ('end','junction')]
        if mandatory:raise ValueError('未排入必要控制 '+str(mandatory[:3]))
        return result
