"""Audit native tree callouts after placement, independently of the choice of placement."""
import math
from collections import Counter
from preflight_tree_groups import audit_external


def clean(points, tol):
    out=[]
    for pt in points:
        if len(pt)<2 or not all(math.isfinite(x) for x in pt[:2]):
            raise ValueError("无效树组坐标")
        if not out or math.dist(out[-1],pt[:2])>tol:
            out.append(pt[:2])
    return out


def turn_check(chain, external, rotation, tol, allowed=None, angle_tolerance=1e-6):
    """Test actual outward path. Never impose angles on the internal planting chain."""
    pts=clean(external,tol)
    chain=clean(chain,tol)
    if not chain or len(pts)<2:
        return dict(errors=["NO_EFFECTIVE_TREE_LEADER"],holds=[])
    # Longer polylines may have more bends than a native writer template.
    # Test overlapping windows, once only for the true join.
    report=audit_external(chain,pts[:4],tol,angle_tolerance,allowed)
    for i in range(4,len(pts)):
        last=audit_external([pts[i-2]],pts[i-2:i+1],tol,angle_tolerance,allowed)
        report["errors"].extend(last["errors"])
        report.setdefault("external_elbow_degrees",[]).extend(last.get("external_elbow_degrees",[]))
    x,y=pts[-2];u,v=pts[-1]
    # Direction may be reversed; paper horizontal is measured in the text's local axes.
    if abs((u-x)*math.sin(rotation)-(v-y)*math.cos(rotation))>tol:
        report["errors"].append("BEARING_NOT_ON_LABEL_BASELINE")
    report["effective_path"]=pts
    return report


def scene_audit(scene):
    """Recheck all roots, including unselected ones, and compare all co-visible neighbours."""
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"cad-dimension-annotation/scripts/grid_runtime/deps"))
    try:
        from shapely.geometry import LineString,Point,Polygon
        from shapely.strtree import STRtree
    finally:
        sys.path.pop(0)
    tol=scene["geometry_tolerance"]
    if not math.isfinite(tol) or tol<=0 or not scene.get("inventory_basis"):
        raise ValueError("需同版完整树组盘点和坐标精度")
    groups=scene["groups"]
    roots=scene["all_text_ids"]
    if not roots or Counter(roots)!=Counter(g["id"] for g in groups) or len(set(roots))!=len(roots):
        raise ValueError("完整标注清单与重开明细不一致")
    trees=scene["trees"]
    if not trees or Counter(list(trees))!=Counter(h for g in groups if g["family"]=="tree" for h in g["members"]):
        raise ValueError("实体树心与全部树组成员不符")
    checks=[];hits=[];geom=[];meta=[];unknown=[]
    def add(key,kind,points,views):
        o=Polygon(points) if kind in ("text","crown") else LineString(points)
        if o.is_empty or not o.is_valid or (kind in ("chain","leader") and not o.is_simple):
            hits.append(dict(owner=key,issue="INVALID_"+kind.upper()))
            return
        meta.append((key,kind,set(views)));geom.append(o)
    for h,t in trees.items():
        if not t.get("center_basis"):raise ValueError("树心缺依据 "+h)
        if t.get("crown"):add(h,"crown",t["crown"],t["views"])
        else:unknown.append([h,"crown"])
    for g in groups:
        key=g["id"];views=g["views"]
        if not views or not g.get("body"):unknown.append([key,"display"])
        p=clean(g["leader"],tol)
        if len(p)<2:
            hits.append(dict(owner=key,issue="NO_EFFECTIVE_LEADER"));continue
        if g["family"]=="tree":
            ids=g["members"]
            chain=clean(g["chain"],tol)
            cs=[trees[h]["center"][:2] for h in ids]
            if (not cs or len(cs)!=len(chain) or len(cs)!=g["quantity"] or
                not any(all(math.dist(a,b)<=tol for a,b in zip(cs,path)) for path in (chain,chain[::-1]))):
                hits.append(dict(owner=key,issue="TREE_CENTER_OR_COUNT"))
            if len({(trees[h]["species"],trees[h]["spec"]) for h in ids})!=1:
                hits.append(dict(owner=key,issue="MIXED_GROUP"))
            check=turn_check(chain,p,g["rotation"],tol,g.get("allowed_elbows"),g.get("angle_tolerance",1e-6))
            checks.append(dict(id=key,**check))
            for e in check["errors"]+check["holds"]:hits.append(dict(owner=key,issue=e))
            if len(chain)>1:add(key,"chain",chain,views)
        elif g["family"]!="groundcover":
            raise ValueError("只接收乔木和邻近地被实物")
        if LineString(p).is_simple is False:hits.append(dict(owner=key,issue="SELF_CROSSING_LEADER"))
        if len(p)>2:add(key,"leader",p[:-1],views)
        add(key,"bearing",p[-2:],views)
        for poly in g["body"]:add(key,"text",poly,views)
    index=STRtree(geom)
    members={g["id"]:set(g.get("members",[])) for g in groups}
    for i,o in enumerate(geom):
        a,u,v=meta[i]
        for j in index.query(o,predicate="intersects"):
            if i>=j:continue
            b,k,w=meta[j]
            if not (v&w):continue
            if u=="crown":
                if k=="crown" or (a in members[b] and k in ("chain","leader")):continue
            if a==b:
                # A bearing supports its own letters, and only the intended
                # endpoint may touch its own chain.
                if {u,k}=={"text","bearing"} or u==k=="text":continue
                if {u,k}<= {"leader","chain","bearing"}:
                    joint=o.intersection(geom[j])
                    if joint.geom_type=="Point" and joint.distance(Point(o.coords[-1] if u=="leader" else geom[j].coords[0]))<=tol and not (u=="chain" and k=="bearing" and any(m[0]==a and m[1]=="leader" for m in meta)):continue
            if u=="crown" and k=="text" and not o.intersection(geom[j]).area:continue
            hits.append(dict(owner=b,other=a,issue=u+"_"+k,views=sorted(v&w)))
    # A circumscribed crown is a locator, not proof that ink touched.
    review=[q for q in hits if q["issue"].startswith("crown_") and
            trees[q["other"]].get("crown_basis")!="native_outline"]
    hits=[q for q in hits if q not in review]
    return dict(status="BLOCKED" if hits else "NEEDS_EVIDENCE" if unknown or review else "READY",
                crown_review=review,
                checked_groups=len(checks),trees=len(trees),checks=checks,issues=hits,missing=unknown)


def displayed_turns(label):
    """Use the displayed free legs and shelf, not the last predicted angle."""
    tol=1e-6
    chains=[p["points"] for p in label["parts"] if p["kind"]=="chain"]
    leads=[p for p in label["parts"] if p["kind"]=="leader"]
    if not leads:return {"errors":[],"holds":["MISSING_EFFECTIVE_LEADER"]}
    leads.sort(key=lambda p:p.get("line_role")=="bearing")
    seq=list(leads[0]["points"])
    for p in leads[1:]:
        q=p["points"]
        if math.dist(seq[-1],q[-1])<tol:q=q[::-1]
        if math.dist(seq[-1],q[0])>tol:return {"errors":[],"holds":["DISCONNECTED_BEARING"]}
        seq.extend(q[1:])
    if label.get("single_tree"):chain=[seq[0]]
    else:
        chain=next((c for c in chains if c and min(math.dist(c[0],seq[0]),math.dist(c[-1],seq[0]))<=tol),None)
        if chain is None:return {"errors":[],"holds":["CHAIN_END_NOT_BOUND"]}
    return turn_check(chain,seq,label.get("paper_baseline_rotation",0),tol)


def attach_scene(result,scene,sha,roots):
    if not scene or scene.get("drawing_sha256")!=sha or Counter(scene["all_text_ids"])!=Counter(roots):
        raise ValueError("全组核查必须绑定原定分母及本次图纸")
    result["scene"]=scene_audit(scene)
    if result["scene"]["status"]!="READY":result["status"]="BLOCKED"


def dual_shelf(label):
    """Project real upper/lower ink onto the finite bearing, in the viewport plane."""
    import math
    parts=label["parts"]
    native=label.get("native_text")
    if label.get("family")!="groundcover" or not isinstance(native,(list,tuple)) or len(native)!=2 or not all(native):
        return []
    strokes=[p["points"] for p in parts if p["kind"]=="leader" and
             (p.get("line_role")=="bearing" or not p.get("line_role") and len(p["points"])>=3)]
    if len(strokes)!=1:return ["PA_SHELF_EVIDENCE_REQUIRED"]
    (x,y),(a,b)=strokes[0][-2:]
    length=math.hypot(a-x,b-y)
    if length<1e-8:return ["PA_EMPTY_SHELF"]
    u,v=(a-x)/length,(b-y)/length
    found=set();sides={};issues=[]
    for p in parts:
        if p["kind"]!="text":continue
        coords=[((m-x)*u+(n-y)*v,(n-y)*u-(m-x)*v) for m,n in p["points"]]
        along,normal=zip(*coords)
        if min(along)<-1e-6 or max(along)>length+1e-6:
            issues.append("PA_ROW_OUTSIDE_SHELF")
        if min(normal)<=1e-6 and max(normal)>=-1e-6:
            issues.append("PA_ROW_TOUCHES_SHELF")
        for role in set(p.get("roles",[]))&{"name","area"}:
            found.add(role);sides.setdefault(role,set()).add(min(normal)>0)
    if found!={"name","area"}:issues.append("PA_BOTH_ROWS_REQUIRED")
    elif sides["name"]&sides["area"]:issues.append("PA_ROWS_SAME_SIDE")
    return sorted(set(issues))
