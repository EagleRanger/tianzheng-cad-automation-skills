"""Role-specific native LINE/ARC endpoint contacts with an optional terminal-arc design trial.

Default: extend/trim the existing endpoint primitive to its assigned target.
Explicit optional centerline policy: if no local same-arc center contact, stop at
the assigned near edge and construct a tangent segment to parent center. A separate
opt-in permits tangent extension from the existing endpoint if even the edge is
unreachable. Merge that segment into the source polyline before final CAD output.
"""
import math
import numpy as np
from fit_source_edges import geometry,end_angles,wrap
from round_native_road_joins import intersections,fraction

def classify_shared_source_width_step(source_a,center_a,width_a,source_b,center_b,width_b,
                                      tolerance_m=1e-5,angular_tolerance_degrees=.01):
 """Read-only diagnosis of two consecutive same-side source/offset runs.
 A's end and B's start must describe the SAME directed physical source edge.
 A half-width difference is reported, not repaired or automatically redesigned.
 """
 if min(width_a,width_b)<=0:raise ValueError('WIDTH_MUST_BE_POSITIVE')
 p=np.asarray(source_a[-1][:2],float);q=np.asarray(source_b[0][:2],float)
 aa=end_angles(source_a)[1];ab=end_angles(source_b)[0]
 angle=(ab-aa+math.pi)%(2*math.pi)-math.pi
 if np.linalg.norm(p-q)>tolerance_m or abs(angle)>math.radians(angular_tolerance_degrees):
  return {'classification':'not_one_shared_directed_source','automatic_geometry_change':False}
 tangent=np.array([math.cos(aa),math.sin(aa)]);normal=np.array([-tangent[1],tangent[0]])
 ca=np.asarray(center_a[-1][:2],float);cb=np.asarray(center_b[0][:2],float)
 da,db=float((ca-p)@normal),float((cb-q)@normal)
 errors=[abs(abs(da)-width_a/2),abs(abs(db)-width_b/2),
         abs(float((ca-p)@tangent)),abs(float((cb-q)@tangent))]
 gap=float(np.linalg.norm(cb-ca));expected=abs(width_b-width_a)/2
 errors.append(abs(gap-expected));same_side=da*db>0
 good=same_side and max(errors)<=tolerance_m
 return {'classification':('expected_half_width_step' if expected>tolerance_m else 'continuous_same_width') if good else 'offset_geometry_mismatch',
         'actual_center_gap_m':gap,'expected_half_width_gap_m':expected,
         'max_offset_residual_m':max(errors),'same_offset_side':same_side,
         'automatic_geometry_change':False}

def audit_center_arc_lineage(upstream,output,tolerance_m=1e-4):
 """Read-only S3 guard: new circular arcs need an upstream geometric source.
 Inputs: [{id, vertices:[(x,y,bulge),...]}], with explicit approved originals
 already included in upstream. Same-circle trimming/extension is permitted.
 Straight connectors, topology, source-fit and width require their own checks.
 This is NOT a full-stage acceptance test and never edits a drawing.
 """
 circles=[]
 for row in upstream:
  for i,(a,b) in enumerate(zip(row['vertices'],row['vertices'][1:])):
   g=geometry(a[:2],b[:2],a[2])
   if g:circles.append((row['id'],i,g))
 unknown=[];checked=0
 for row in output:
  for i,(a,b) in enumerate(zip(row['vertices'],row['vertices'][1:])):
   g=geometry(a[:2],b[:2],a[2])
   if not g:continue
   checked+=1
   match=next(((name,k) for name,k,h in circles
               if np.linalg.norm(g[0]-h[0])<=tolerance_m+1e-8*max(g[1],h[1])
               and abs(g[1]-h[1])<=tolerance_m+1e-8*max(g[1],h[1])),None)
   if match is None:unknown.append({'id':row['id'],'segment':i,'radius_m':float(g[1]),'center':g[0].tolist()})
 return {'status':'UNSOURCED_CENTER_ARCS' if unknown else 'ARC_LINEAGE_MATCHED',
         'arc_count':checked,'unsourced_arcs':unknown,'geometry_modified':False,
         'scope':'Only circle identity for the center-contact stage; not design or full-stage acceptance.'}

def reverse(v):
 return [(v[-1-i][0],v[-1-i][1],-v[-2-i][2] if i<len(v)-1 else 0.) for i in range(len(v))]

def primitive(a,b,g):
 if g:return ('circle',g[0],g[1])
 t=np.array(b)-a;return ('line',np.array(a),t/np.linalg.norm(t))

def closest(v,point):
 point=np.array(point);hits=[]
 for k,(a,b) in enumerate(zip(v,v[1:])):
  p=np.array(a[:2]);q=np.array(b[:2]);g=geometry(p,q,a[2]);hits.extend([(p,k),(q,k)])
  if g:
   radial=point-g[0]
   if np.linalg.norm(radial)>1e-10:
    z=g[0]+g[1]*radial/np.linalg.norm(radial)
    if -1e-8<=fraction(g,p,q,z)<=1+1e-8:hits.append((z,k))
  else:
   z=p+np.clip((point-p).dot(q-p)/(q-p).dot(q-p),0,1)*(q-p);hits.append((z,k))
 return min(hits,key=lambda h:np.linalg.norm(h[0]-point))

def same_primitive_contact(vertices,target,at_start=False,max_change=12.,tolerance=1e-6):
 w=reverse(vertices) if at_start else list(vertices)
 p=np.array(w[-1][:2]);existing,k=closest(target,p)
 # Tangent circles can have a tiny negative discriminant after CAD serialization.
 # A verified endpoint already ON the intended target does not need another solve.
 if np.linalg.norm(existing-p)<=tolerance:
  return list(vertices),{'mode':'already_on_target','signed_change_m':0.,'target_segment':k,'endpoint':p.tolist()}
 a=np.array(w[-2][:2]);b=p;g=geometry(a,b,w[-2][2]);length=g[1]*abs(g[3]) if g else np.linalg.norm(b-a);hits=[]
 for k,(aa,bb) in enumerate(zip(target,target[1:])):
  c=np.array(aa[:2]);d=np.array(bb[:2]);h=geometry(c,d,aa[2])
  for pt in intersections(primitive(a,b,g),primitive(c,d,h)):
   f=fraction(g,a,b,pt);u=fraction(h,c,d,pt);change=(f-1)*length
   if not(-1e-7<=u<=1+1e-7 and -.999*length<change<=max_change):continue
   if abs(change)>max_change:continue
   if g and abs(g[3]*(f-1))>math.pi/2:continue
   hits.append((abs(change),change,pt,f,k))
 if not hits:raise ValueError('NO_LOCAL_SAME_PRIMITIVE_CONTACT')
 _,change,pt,f,k=min(hits,key=lambda z:z[0]);w[-2]=(*a,math.tan(g[3]*f/4) if g else 0.);w[-1]=(*pt,0.)
 return (reverse(w) if at_start else w),{'mode':'trim' if change<0 else 'extend','signed_change_m':float(change),'target_segment':k,'endpoint':pt.tolist(),'same_primitive':True}

def tangent_line(point,tangent,target,max_length=20.):
 hits=[]
 for k,(a,b) in enumerate(zip(target,target[1:])):
  g=geometry(a[:2],b[:2],a[2])
  for pt in intersections(('line',point,tangent),primitive(a[:2],b[:2],g)):
   length=float((pt-point).dot(tangent));u=fraction(g,np.array(a[:2]),np.array(b[:2]),pt)
   if 1e-7<length<=max_length and -1e-8<=u<=1+1e-8:hits.append((length,pt,k))
 if not hits:raise ValueError('NO_FORWARD_TANGENT_LINE_CONTACT')
 length,end,k=min(hits,key=lambda z:z[0]);return {'start':point.tolist(),'end':end.tolist(),'length_m':length,'target_segment':k}

def select_approach_edge(vertices,edge_candidates,at_start=False,max_change=12.):
 """Choose the local first bank crossed in the child's approach direction.
 Caller supplies ONLY the two physical edges of the identified parent road.
 A 'source'/'other' label does not mean near/far. Returns a diagnosis, not a
 CAD edit; needs the caller's known branch/parent relationship and local scope.
 """
 work=reverse(vertices) if at_start else list(vertices)
 def length(v):
  total=0.
  for a,b in zip(v,v[1:]):
   g=geometry(a[:2],b[:2],a[2]);total+=g[1]*abs(g[3]) if g else math.dist(a[:2],b[:2])
  return total
 total=length(work);hits=[];failures=[]
 for edge in edge_candidates:
  try:
   body,detail=trim_or_extend_to_target(work,edge['vertices'],False,max_change)
   change=length(body)-total
   hits.append({'id':edge['id'],'signed_endpoint_change_m':change,'contact':detail,
                'point':list(body[-1][:2])})
  except ValueError as ex:failures.append({'id':edge['id'],'reason':str(ex)})
 if not hits:raise ValueError('NO_LOCAL_PARENT_EDGE_CROSSING: '+str(failures))
 # Earlier station is the entry bank: negative means already crossed, positive
 # means still ahead. Do not pick merely the shortest distance from the tip.
 hits.sort(key=lambda x:x['signed_endpoint_change_m'])
 if len(hits)>1 and abs(hits[0]['signed_endpoint_change_m']-hits[1]['signed_endpoint_change_m'])<1e-6:
  raise ValueError('AMBIGUOUS_PARENT_EDGE_CROSSING')
 return {'selected_id':hits[0]['id'],'entry':hits[0],'candidates':hits,
         'unreached_edges':failures,'geometry_modified':False}

def terminal_arc_trial(vertices, parent_center, *, start_index, parent_segment,
                       basis, internal_controls, half_width_m, at_start=False):
 """Replace only a named smooth tail in a design trial. Never auto-approve it.

 The index is in approach order. Preserve both the entry tangent of the
 retained preceding segment and the existing true finite parent junction.
 An old terminal tangent may be a connector, not a mandated tangent at B.
 """
 from fit_source_edges import native_arc_merge_trial
 if not isinstance(basis,str) or not basis.strip() or internal_controls!=[]:
  raise ValueError("PRESERVE_REAL_OR_UNRESOLVED_CONTROLS")
 if not math.isfinite(half_width_m) or half_width_m<=0:
  raise ValueError("NEED_REAL_HALF_WIDTH")
 w=reverse(vertices) if at_start else list(vertices)
 i=start_index
 if type(i)!=int or not 1<=i<=len(w)-3 or type(parent_segment)!=int or not 0<=parent_segment<len(parent_center)-1:
  raise ValueError("NEED_BOUNDED_TERMINAL_RUN")
 # Ignore an old open end's unused bulge. Don't allow a kink or a reverse
 # bend to be swallowed by a single new arc.
 def delta(a,b):
  return abs(wrap(end_angles(a)[1]-end_angles(b)[0]))
 if any(delta(w[k-1:k+1],w[k:k+2])>1e-6 for k in range(i,len(w)-1)):
  raise ValueError("RETAIN_OR_RESOLVE_CORNER")
 arrival=end_angles(w[i-1:i+1])[1]
 trial=native_arc_merge_trial(w[i:],allow_terminal_line=True,entry_angle=arrival)
 if not trial or trial["radius_m"]<=half_width_m:
  raise ValueError("NO_VALID_SINGLE_TURN")
 a,b=np.array(trial["start"]),np.array(trial["end"])
 target=parent_center[parent_segment:parent_segment+2]
 if np.linalg.norm(closest(target,b)[0]-b)>1e-6:
  raise ValueError("END_NOT_ON_NAMED_PARENT_SEGMENT")
 g=geometry(a,b,trial["bulge"])
 for m,n in zip(parent_center,parent_center[1:]):
  p,q=np.array(m[:2]),np.array(n[:2]);h=geometry(p,q,m[2])
  for pt in intersections(primitive(a,b,g),primitive(p,q,h)):
   if np.linalg.norm(pt-b)>1e-6 and 0<fraction(g,a,b,pt)<1 and -1e-8<=fraction(h,p,q,pt)<=1+1e-8:
    raise ValueError("EARLIER_FINITE_PARENT_INTERSECTION")
 out=w[:i]+[(*a,trial["bulge"]),(*b,0.)]
 detail=dict(trial,mode="single_terminal_arc_trial",basis=basis,
             target_segment=parent_segment,previous_segments=len(w)-1-i,
             angle_deg=math.degrees(abs(g[3])),offset_radii_m=[g[1]-half_width_m,g[1]+half_width_m],
             needs=["source_edges","both_offsets","junction_fillets","closed_areas","linked_annotations","paper"],
             production_verified=False)
 return (reverse(out) if at_start else out),detail,None

def center_contact(vertices,parent_center,near_edge,at_start=False,allow_edge_tangent=False,max_change=12.,allow_endpoint_tangent=False,*,terminal_arc=None):
 if terminal_arc is not None:
  return terminal_arc_trial(vertices,parent_center,at_start=at_start,**terminal_arc)
 try:
  body,detail=trim_or_extend_to_target(vertices,parent_center,at_start,max_change)
  return body,detail,None
 except ValueError as error:
  if not allow_edge_tangent:raise
  direct_error=str(error)
 work=reverse(vertices) if at_start else list(vertices)
 try:
  body,edge_detail=trim_or_extend_to_target(work,near_edge,False,max_change)
  # Keep the legacy planning-mode key; the current final writer merges the segment.
  mode='break_at_near_edge_then_tangent_LINE'
 except ValueError as error:
  if not allow_endpoint_tangent:raise
  body=list(work);edge_detail={'mode':'existing_endpoint_tangent_explicitly_enabled','edge_contact_result':str(error)}
  mode='existing_endpoint_tangent_segment'
 point=np.array(body[-1][:2]);angle=end_angles(body)[1];direction=np.array([math.cos(angle),math.sin(angle)])
 line=tangent_line(point,direction,parent_center,max_length=max_change)
 # Return temporary geometry pieces. Final delivery merges them into one polyline.
 body[-1]=(*body[-1][:2],0.)
 return (reverse(body) if at_start else body),{'mode':mode,'direct_contact_result':direct_error,'edge_contact':edge_detail,'line_length_m':line['length_m']},line

def inspect_terminal_links(native, history, *, tolerance_m=1e-5):
    """Compare an as-saved road network with the original connector log.

    Survey both ends, in native units (metres), independently of displayed
    dimensions. An endpoint match alone never removes linework. In particular
    a previously replaced connector can share the same end with a new arc.
    """
    if not math.isfinite(tolerance_m) or tolerance_m <= 0:
        raise ValueError("Invalid point tolerance")
    joins = history["joins"]
    if not isinstance(joins, list):
        raise ValueError("Need original connector records")
    handles = history.get("axis_handles")
    curves = {}
    for obj in native["model"]:
        if (obj["h"] in handles if handles is not None else
                obj.get("role")=="road_axis" or "道路中线" in obj.get("Layer","")):
            if obj.get("Closed") is not False or obj["h"] in curves:
                raise ValueError("Specify unique open road axes for endpoint screening")
            path = [(*v["p"][:2],v["b"]) for v in obj["v"]]
            if len(path)<2 or not np.isfinite(path).all() or any(
                    math.dist(a[:2],b[:2])<=1e-10 for a,b in zip(path,path[1:])):
                raise ValueError("Invalid axis geometry")
            curves[obj["h"]] = path
    if not curves or (handles is not None and set(handles)!=set(curves)):
        raise ValueError("Bind axis_handles to readable native road polylines")
    offsets = {}
    for item in history.get("offset_checks", []):
        offsets.setdefault(item["route"],set()).add(float(item["signed_left_distance"]))
    rows = []
    used = set()
    for h,path in curves.items():
        for at_start in (True,False):
            w = reverse(path) if at_start else path
            start,end = w[-2][:2],w[-1][:2]
            rec = dict(axis=h, end="start" if at_start else "finish",
                       segment=0 if at_start else len(path)-2)
            rows.append(rec)
            hits = []
            for name,parent in curves.items():
                if name==h:
                    continue
                p,k = closest(parent,end)
                if math.dist(p,end)<=tolerance_m:
                    hits.append((name,k))
            rec["contacts"] = hits
            refs = [(i,v) for i,v in enumerate(joins) if math.dist(end,v["end"][:2])<=tolerance_m]
            if abs(w[-2][2])>1e-10:
                rec["state"] = "ARC_AT_PREVIOUS_CONTACT" if refs else "ARC_END"
                continue
            linked = [(i,v) for i,v in refs if math.dist(start,v["start"][:2])<=tolerance_m
                      and abs(math.dist(start,end)-v["length_m"])<=tolerance_m]
            rec["length_m"] = math.dist(start,end)
            if len(linked)!=1:
                rec["state"] = "UNPROVEN_STRAIGHT_KEEP"
                continue
            idx,link = linked[0]
            used.add(idx)
            rec.update(route=link["route"],log_index=idx)
            if len(hits)!=1:
                rec["state"]="REVIEW_PARENT"
                continue
            name,k = hits[0]
            # Unknown provenance, explicit tangent requests and independent
            # engineering controls take precedence over reducing segment count.
            role = link.get("role",link.get("origin"))
            if role not in ("non_control_connector","merged existing connector") or link.get("controls"):
                rec["state"]="KEEP_CONTROL_OR_REVIEW_ROLE"
                continue
            values = offsets.get(link["route"],set())
            half = link.get("half_width_m")
            if half is None and len(values)==2 and abs(sum(values))<=tolerance_m:
                half = max(values)
            if not half or not math.isfinite(half) or half<=0:
                rec["state"]="VERIFY_WIDTH"
                continue
            if len(w)<4 or abs(w[-3][2])<1e-10:
                rec["state"]="REVIEW_INCOMING_TANGENT"
                continue
            try:
                _,info,_=center_contact(path,curves[name],None,at_start=at_start,terminal_arc=dict(
                    start_index=len(w)-3,parent_segment=k,basis=role,internal_controls=[],half_width_m=half))
            except ValueError as exc:
                rec.update(state="KEEP_GEOMETRY",reason=str(exc))
                continue
            rec.update(state="TRIAL_ONLY",trial=info)
    return dict(axis_count=len(curves),end_count=len(rows),ends=rows,
                unused_log_entries=sorted(set(range(len(joins)))-used),
                production_verified=False,automatic_deletions=[])


def merge_tangent_segment(vertices,line,at_start=False,tolerance=1e-6):
 """Join a temporary tangent segment to its source into ONE native polyline.
 The line is oriented from the existing body endpoint toward its target.
 """
 w=reverse(vertices) if at_start else list(vertices)
 p=np.array(w[-1][:2]);a=np.array(line['start']);b=np.array(line['end'])
 if np.linalg.norm(a-p)>tolerance:raise ValueError('CONNECTOR_NOT_AT_BODY_ENDPOINT')
 angle=end_angles(w)[1];tangent=np.array([math.cos(angle),math.sin(angle)]);delta=b-a
 if np.linalg.norm(delta)<=tolerance:raise ValueError('ZERO_CONNECTOR')
 if np.linalg.norm(delta/np.linalg.norm(delta)-tangent)>1e-5:raise ValueError('CONNECTOR_NOT_FORWARD_TANGENT')
 # Clear the formerly unused endpoint bulge before appending a straight segment.
 w[-1]=(*p,0.);w.append((*b,0.))
 return reverse(w) if at_start else w

def trim_or_extend_to_target(vertices,target,at_start=False,max_change=12.,tolerance=1e-6):
 """Trim already-crossing tails across multiple primitives, or extend the last.
 Offset of a center's tangent head can meet the parent on an earlier ARC, so
 checking only the final LINE is insufficient and leaves an unnecessary stub.
 """
 w=reverse(vertices) if at_start else list(vertices);endpoint=np.array(w[-1][:2]);near,k=closest(target,endpoint)
 if np.linalg.norm(endpoint-near)<=tolerance:return list(vertices),{'mode':'already_on_target','target_segment':k,'removed_segments':0}
 lengths=[]
 for a,b in zip(w,w[1:]):
  g=geometry(a[:2],b[:2],a[2]);lengths.append(g[1]*abs(g[3]) if g else math.dist(a[:2],b[:2]))
 stations=np.r_[0.,np.cumsum(lengths)];total=float(stations[-1]);hits=[]
 for i,(a,b) in enumerate(zip(w,w[1:])):
  if total-stations[i+1]>max_change:continue
  p=np.array(a[:2]);q=np.array(b[:2]);g=geometry(p,q,a[2])
  for k,(c,d) in enumerate(zip(target,target[1:])):
   c=np.array(c);d=np.array(d);h=geometry(c[:2],d[:2],c[2])
   for pt in intersections(primitive(p,q,g),primitive(c[:2],d[:2],h)):
    u=fraction(g,p,q,pt);v=fraction(h,c[:2],d[:2],pt)
    if not(-1e-7<=u<=1+1e-7 and -1e-7<=v<=1+1e-7):continue
    station=float(stations[i]+lengths[i]*np.clip(u,0,1));trim=total-station
    if trim<=max_change and station>tolerance:hits.append((trim,i,float(np.clip(u,0,1)),pt,k,g))
 if hits:
  trim,i,u,pt,k,g=min(hits,key=lambda h:h[0]);out=list(w[:i+1])
  if u<1e-8:out[-1]=(*pt,0.)
  else:out[-1]=(*out[-1][:2],math.tan(g[3]*u/4) if g else 0.);out.append((*pt,0.))
  if len(out)<2:raise ValueError('TRIM_REMOVES_WHOLE_ROAD')
  detail={'mode':'trim_existing_tail','trimmed_length_m':trim,'retained_terminal_segment':i,'target_segment':k,'removed_segments':len(w)-len(out)}
  return (reverse(out) if at_start else out),detail
 return same_primitive_contact(vertices,target,at_start,max_change,tolerance)


def audit_road_axes(routes, native_curves, *, position_m, width_m, direction_deg):
    """Check source-selected cross-sections, required controls and joined finite axes.

    The caller identifies real passable edges and named routes from the approved
    source first. An empty axis binding means an unmapped route, and is reported.
    Cross-sections are paired actual edge points, not points sampled from the axis.
    This locates failures at sampled stations and does not approve a road design.
    """
    if not all(math.isfinite(v) and v > 0 for v in (position_m, width_m, direction_deg)) or direction_deg >= 90:
        raise ValueError("Specify positive position, width and acute angular tolerances")
    if not routes or len({v["id"] for v in routes}) != len(routes):
        raise ValueError("Specify a unique list of source road routes")
    curves = {row["h"]: row for row in native_curves}
    if len(curves) != len(native_curves):
        raise ValueError("Ambiguous native curve handles")

    def path(binding):
        row = curves[binding["handle"]]
        vertices = row["vertex"] + ([row["vertex"][0]] if row.get("Closed") else [])
        lo, hi = binding.get("segment_range", [0, len(vertices) - 1])
        if not 0 <= lo < hi < len(vertices):
            raise ValueError("Invalid finite native span")
        points = np.asarray(vertices[lo:hi + 1], dtype=float)
        if points.shape != (hi - lo + 1, 3) or not np.isfinite(points).all():
            raise ValueError("Need finite native XY and bulge")
        if np.any(np.linalg.norm(np.diff(points[:, :2], axis=0), axis=1) < 1e-10):
            raise ValueError("Degenerate native segment")
        return reverse(points) if binding.get("reverse") else points.tolist()

    def bank_point(ref):
        idx, f = ref["segment"], ref["fraction"]
        if type(idx) is not int or not 0 <= f <= 1:
            raise ValueError("A cross-section needs a point on a finite edge segment")
        a, b = path(dict(handle=ref["handle"], segment_range=[idx, idx + 1]))
        g = geometry(a[:2], b[:2], a[2])
        if g is None:
            return np.array(a[:2]) + f * (np.array(b[:2]) - a[:2])
        center, radius, start, sweep = g
        angle = start + f * sweep
        return center + radius * np.array([math.cos(angle), math.sin(angle)])

    results = {}
    for route in routes:
        if not route.get("basis") or len(route["sections"]) < 2:
            raise ValueError("Need source route evidence and at least two distinct sampled stations")
        pieces = [path(spec) for spec in route["axis"]]
        segments = [[a, b] for p in pieces for a, b in zip(p, p[1:])]
        controls = route.get("controls", [])
        if any(not c["basis"] or c["kind"] not in ("along_axis", "vertex", "turn")
               or np.shape(c["xy"]) != (2,) or not np.isfinite(c["xy"]).all() for c in controls):
            raise ValueError("Need located control, role and its engineering source")
        issues = [] if segments else ["missing_axis"]
        stations = []
        mids = []
        for section in route["sections"]:
            left_ref, right_ref = section["left"], section["right"]
            if (left_ref["handle"], left_ref["segment"]) == (right_ref["handle"], right_ref["segment"]):
                raise ValueError("Supply distinct physical bank spans")
            left, right = [bank_point(section[k]) for k in ("left", "right")]
            across = right - left
            width = float(np.linalg.norm(across))
            expected = section["width_m"]
            if width <= 1e-10 or (expected is not None and (not math.isfinite(expected) or expected <= 0)):
                raise ValueError("Invalid measured or assigned road width")
            midpoint = (left + right) / 2
            if any(math.dist(midpoint, other) <= 1e-10 for other in mids):
                raise ValueError("Repeated cross-section location")
            mids.append(midpoint)
            width_ok = None if expected is None else abs(width - expected) <= width_m
            station = dict(id=section["id"], midpoint=midpoint.tolist(), measured_width_m=width,
                           expected_width_m=expected, width_ok=width_ok, axis_ok=False)
            if segments:
                p, s = min(((closest(s, midpoint)[0], s) for s in segments),
                           key=lambda hit: math.dist(hit[0], midpoint))
                a, b = s
                g = geometry(a[:2], b[:2], a[2])
                normal = across / width
                tangent = np.array(b[:2]) - a[:2] if g is None else (p - g[0])[::-1] * [-1, 1]
                deviation = math.degrees(math.asin(min(1., abs(float(normal @ tangent) / np.linalg.norm(tangent)))))
                offset = math.dist(p, midpoint)
                station.update(axis_offset_m=offset, axis_skew_deg=deviation,
                               axis_ok=offset <= position_m and deviation <= direction_deg)
            if width_ok is False or (segments and not station["axis_ok"]):
                issues.append("cross_section:" + section["id"])
            stations.append(station)

        for i, (a, b) in enumerate(zip(segments, segments[1:])):
            if math.dist(a[-1][:2], b[0][:2]) > position_m:
                issues.append(f"axis_gap:{i}")
                continue
            start, end = end_angles(b)[0], end_angles(a)[1]
            at_turn = any(c["kind"] == "turn" and math.dist(c["xy"], a[-1][:2]) <= position_m for c in controls)
            if not at_turn and abs(math.degrees(wrap(start - end))) > direction_deg:
                issues.append(f"axis_tangent:{i}")
        for control in controls:
            point = control["xy"]
            hits = (closest(s, point)[0] for s in segments) if control["kind"] == "along_axis" else (
                v[:2] for s in segments for v in s)
            if not any(math.dist(point, p) <= position_m for p in hits):
                issues.append("lost_control:" + control["id"])
        results[route["id"]] = dict(issues=issues, stations=stations, verified=not issues)
    return {"audit": "road_axis_source_coverage", "routes": results,
            "verified": all(r["verified"] for r in results.values())}
