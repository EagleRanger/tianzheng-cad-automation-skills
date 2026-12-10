"""Read-only local planting layout planner for a reviewer. All collision measurements are in paper units."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

from preflight_tree_groups import audit_external, audit_views, _element, _conflict, _surface_geometry, _surface_relation
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"cad-check-review/scripts"))
from annotation_clearance import Choice,choose


def _xy(value):
    if len(value)!=2 or not all(math.isfinite(v) for v in value):
        raise ValueError("Expected a finite XY point")
    return list(value)


def _delta(a,b):
    return [a[0]-b[0],a[1]-b[1]]


def _add(a,b):
    return [a[0]+b[0],a[1]+b[1]]


def _cross(a,b):
    return a[0]*b[1]-a[1]*b[0]


def _map(matrix,p,inverse=False,vector=False):
    a,b,c,d,tx,ty=matrix
    det=a*d-b*c
    if not all(math.isfinite(v) for v in matrix) or det==0:
        raise ValueError("Missing or singular view transform")
    x,y=_xy(p)
    if vector:tx=ty=0
    if inverse:
        return [(d*(x-tx)-b*(y-ty))/det,(a*(y-ty)-c*(x-tx))/det]
    return [a*x+b*y+tx,c*x+d*y+ty]


def _candidate(owner,target,view_by_id,aim,flip=False,straight=False):
    """Keep one proven native free-leader topology; intersect the original leader and bearing directions."""
    ref=target["reference_view"]
    transforms=target["native_to_paper"]
    original=list(map(_xy,target["native_leader"]))
    anchor,old_elbow,old_end=original[0],original[-2],original[-1]
    straight = straight or len(original)==2
    origin=_xy(target["native_text_origin"])
    delta=_delta(_map(transforms[ref],aim,inverse=True),origin)
    end=_add(old_end,delta)
    ray=_delta(old_elbow,anchor); bar=_delta(old_end,old_elbow)
    ref_label=next(l for l in view_by_id[ref]["labels"] if l["id"]==owner)
    ref_text=[_xy(pt) for part in ref_label["parts"] if part["kind"]=="text" for pt in part["points"]]
    if not ref_text:raise ValueError("Full visible text footprints required")
    if flip:
        if not target.get("flip_basis"):raise ValueError("Side change requires known native alignment behaviour")
        mat=transforms[ref]
        prev=_map(mat,old_end);e0=_map(mat,old_elbow)
        if abs(prev[1]-e0[1])>1e-6:raise ValueError("Side change requires a horizontal bearing in the reference view")
        xs=[pt[0] for pt in ref_text]
        # Reflect the attachment edge across the text run, keeping glyphs upright and retaining its end margin.
        end=_add(end,_map(mat,[min(xs)+max(xs)-2*prev[0],0],inverse=True,vector=True))
        bar=[-x for x in bar]
    if straight:
        elbow=anchor
    else:
        leg_start=original[-3]
        ray=_delta(old_elbow,leg_start)
        det=_cross(ray,bar)
        if abs(det)<=1e-10*math.hypot(*ray)*math.hypot(*bar):
            raise ValueError("Use a typed candidate for a degenerate or straight leader")
        factor=_cross(_delta(end,leg_start),bar)/det
        elbow=_add(leg_start,[factor*v for v in ray])
        if (factor<=0 and not (target.get("reverse_leader_basis") and abs(ray[0]*bar[0]+ray[1]*bar[1])<1e-9*math.hypot(*ray)*math.hypot(*bar))) or factor==0 or sum(a*b for a,b in zip(_delta(end,elbow),bar))<=0:
            return None
    leader_points=[anchor,end] if straight else [*original[:-2],elbow,end]
    displays={}
    for vid,mat in transforms.items():
        base=next(l for l in view_by_id[vid]["labels"] if l["id"]==owner)
        vdelta=_map(mat,delta,vector=True)
        leaders=[part for part in base["parts"] if part["kind"]=="leader"]
        native_before=[_map(mat,pt) for pt in original]
        if any(len(pt)!=2 for part in base["parts"] for pt in part["points"]):
            raise ValueError("Project native parts to the actual paper plane first")
        if not leaders and owner in view_by_id[vid].get("continuations",{}) and all(part["kind"]=="chain" for part in base["parts"]):
            displays[vid]=base
            continue
        def same_path(pts,expected):
            return len(pts)==len(expected) and all(math.dist(p,q)<=1e-6 for p,q in zip(pts,expected))
        split = len(leaders)==2 and {r.get("line_role") for r in leaders}=={"free","bearing"}
        if split:
            matches=all(same_path(r["points"],native_before[:-1] if r["line_role"]=="free" else native_before[-2:]) for r in leaders)
        else:
            matches=len(leaders)==1 and same_path(leaders[0]["points"],native_before)
        if not matches:
            raise ValueError("Visible leader and native control roles differ")
        if base["family"]=="tree" and vid==ref:
            projected_leader=[_map(mat,pt) for pt in leader_points]
            chains=[part["points"] for part in base["parts"] if part["kind"]=="chain"]
            chain=[projected_leader[0]] if base.get("single_tree") else next((
                path for path in chains if len(path)>=2 and min(
                    math.dist(projected_leader[0],path[0]),math.dist(projected_leader[0],path[-1]))<=1e-6), None)
            if chain is None:
                return None
            check=audit_external(chain,projected_leader,1e-6)
            if check["errors"] or check["holds"]:
                return None
        if straight:
            if base["family"]!="tree":
                return None
            chains=[part["points"] for part in base["parts"] if part["kind"]=="chain"]
            if not base.get("single_tree") and (len(chains)!=1 or not _straight_clear_of_chain(
                    _map(mat,anchor),_map(mat,end),chains[0])):
                return None
        parts=[]
        for part in base["parts"]:
            kind=part["kind"]
            if kind=="leader":
                if split and straight and part["line_role"]=="free":continue
                geometry=leader_points if not split else (leader_points[:-1] if part["line_role"]=="free" else leader_points[-2:])
                points=[_map(mat,pt) for pt in geometry]
            elif kind=="text":
                points=[_add(pt,vdelta) for pt in part["points"]]
            else:
                points=part["points"]
            updated=dict(part,points=points)
            if kind=="text" and part.get("paper_baseline"):
                updated["paper_baseline"]=[_add(pt,vdelta) for pt in part["paper_baseline"]]
            parts.append(updated)
        et,bt=[_map(mat,n) for n in (elbow,end)]
        if abs(et[1]-bt[1])>1e-6:return None
        sign_new=1 if bt[0]>et[0] else -1
        actual_near=min((pt[0]-et[0])*sign_new for part in parts if part["kind"]=="text" for pt in part["points"])
        if actual_near < -1e-6:return None
        if target.get("flush_text"):
            sign=1 if bt[0]>et[0] else -1
            vals=[(pt[0]-et[0])*sign for part in parts if part["kind"]=="text" for pt in part["points"]]
            if not vals or min(vals)<-1e-6 or abs(max(vals)-abs(bt[0]-et[0]))>1e-6:return None
        displays[vid]=dict(base,parts=parts)
        if "world_leader" in base:displays[vid]["world_leader"]=leader_points
        if "world_anchor" in base:displays[vid]["world_anchor"]=anchor
    placement=dict(handle=owner,native_space=target["native_space"],protected_anchor=anchor,
                   before=dict(text_origin=origin,elbow=old_elbow,bearing_end=old_end),
                   after=dict(text_origin=_add(origin,delta),elbow=elbow,bearing_end=end),
                   paper_text_origin=aim,reference_view=ref,native_delta=delta)
    if straight or len(original)==4:
        placement.update(typed_operation="rewrite_straight_tree_polyline" if straight else "rewrite_tree_polyline",
                         before=dict(text_origin=origin,leader_points=original),
                         after=dict(text_origin=_add(origin,delta),leader_points=leader_points))
    return dict(displays=displays,move=math.dist(aim,_map(transforms[ref],origin)),flipped=flip,
                straight=straight,placement=placement)


def _straight_clear_of_chain(anchor,end,observed):
    points=list(map(_xy,observed))
    if math.dist(anchor,points[-1])<1e-6:
        points.reverse()
    if math.dist(anchor,points[0])>=1e-6 or math.dist(anchor,end)<=1e-8:
        return False
    dx,dy=_delta(points[1],points[0])
    if abs(dy)<1e-8 and dx*(end[0]-anchor[0])>0:
        return False
    return not any(_conflict(("leader",[anchor,end],0),("chain",[a,b],0),0)
                   for a,b in zip(points[1:],points[2:]))


def _straight_tree_option(owner,target,views):
    limit=target.get("straight_tree_max_leg_paper")
    if limit is None or len(target["native_leader"])!=3:
        return None
    if not math.isfinite(limit) or limit<=0:
        raise ValueError("Invalid approved short-leg tolerance")
    ref=target["reference_view"]
    mat=target["native_to_paper"][ref]
    a,b,e=[_map(mat,p) for p in target["native_leader"]]
    if abs(a[0]-b[0])>1e-6 or abs(b[1]-e[1])>1e-6 or not 0<abs(a[1]-b[1])<=limit:
        return None
    position=_map(mat,target["native_text_origin"])
    return _candidate(owner,target,views,_add(position,[0,a[1]-b[1]]),straight=True)


def _elements(label):
    return [_element(p) for p in label["parts"]]


def _collide(a,b,gap):
    return any(_conflict(p,q,gap) for p in a for q in b)


def _valid_choices(owner,variants,scope,views,moving):
    """Evaluate each variant once against unmodified neighbours, clip, and real surfaces."""
    result=[]
    for rank,candidate in enumerate(variants):
        if set(candidate["displays"])!=scope:
            continue
        relevant=[]
        geometry={}
        for vid in scope:
            v=views[vid]; label=candidate["displays"][vid]
            if label["id"]!=owner or not v.get("inventory_basis") or not {"tree","groundcover"}<=set(v.get("inventory_families",[])):
                break
            fixed=[a for a in v["labels"] if a["id"] not in moving]
            relevant.append(dict(v,labels=fixed+[label],
                expected_labels=[k for k in v["expected_labels"] if k==owner or k not in moving]))
            geometry[vid]=_elements(label)
            ink=[p for p in geometry[vid] if p[0]=="text"]
            bounds=v.get("paper_clip")
            if bounds:
                rings=_surface_geometry({"id":vid,"role":"open","rings":bounds})[2]
                if any(not _surface_relation(part,rings,0.)[1] for part in geometry[vid] if part[0]=="text"):
                    break
        else:
            report=audit_views(relevant)
            if any(label == owner for _, label, _ in report["missing"]) or any(owner in (h["left"],h["right"]) for h in report["conflicts"]):
                continue
            if any(h["label"]==owner for h in report["road_paving_hits"] + report["fixed_annotation_hits"]):
                continue
            move=candidate.get("move",0)
            if move<0 or not math.isfinite(move):raise ValueError("Invalid paper displacement")
            score=(sum(s[owner] is False for s in report["preferred_text"].values()),
                   int(not candidate.get("straight")),int(move>1e-8 or bool(candidate.get("flipped"))),move,rank)
            result.append((score,candidate,geometry))
    return sorted(result,key=lambda x:x[0])


def select_joint(variants,required,view_list,limit=20000):
    views={v["id"]:v for v in view_list}
    if len(views)!=len(view_list) or set(variants)!=set(required) or limit<1:
        raise ValueError("Invalid local review scope")
    choices={k:_valid_choices(k,v,set(required[k]),views,set(variants)) for k,v in variants.items()}
    options={h:[Choice(rank,candidate,geometry) for rank,candidate,geometry in rows] for h,rows in choices.items()}
    selected,info=choose(options,lambda a,b:any(_collide(a.views[v],b.views[v],views[v]["clearance"])
                                               for v in a.views.keys() & b.views.keys()),limit)
    if not selected and info["reason"]=="NO_LOCAL_CANDIDATE":
        info["unresolved"]=sorted(h for h,rows in options.items() if not rows)
    return {h:choice.value for h,choice in selected.items()},info


def select_components(variants,required,views,limit=20000):
    """Include potential neighbours at any candidate position and at the original position."""
    by_view={v["id"]:v for v in views}
    bounds={}
    for owner, options in variants.items():
        bounds[owner]={}
        for vid in required[owner]:
            v=by_view[vid]
            labels=[a for a in v["labels"] if a["id"]==owner]
            labels.extend(c["displays"][vid] for c in options if vid in c["displays"])
            pts=[(pt,part.get("stroke",0)/2+v["clearance"]) for label in labels
                 for part in label["parts"] for pt in part["points"]]
            if pts:
                bounds[owner][vid]=(min(p[0]-w for p,w in pts),min(p[1]-w for p,w in pts),
                                    max(p[0]+w for p,w in pts),max(p[1]+w for p,w in pts))
    def adjacent(a,b):
        for vid in bounds[a].keys() & bounds[b].keys():
            l,h=bounds[a][vid],bounds[b][vid]
            if not (l[2]<h[0] or h[2]<l[0] or l[3]<h[1] or h[3]<l[1]):return True
        return False
    remaining=set(variants); result={}; reports=[]
    while remaining:
        group={min(remaining)};remaining-=group;stack=list(group)
        while stack:
            a=stack.pop()
            neighbours={b for b in remaining if adjacent(a,b)}
            remaining-=neighbours;group.update(neighbours);stack.extend(neighbours)
        local_views=[]
        for v in views:
            present={l["id"] for l in v["labels"]}
            local_views.append(dict(v,expected_labels=[k for k in v["expected_labels"]
                               if k not in variants or k in group or k in present]))
        keys=sorted(group)
        selected,info=select_joint({k:variants[k] for k in keys},{k:required[k] for k in keys},local_views,limit)
        result.update(selected);reports.append(dict(info,handles=keys))
    return result,reports


def _check_registration(v):
    image=v["image_basis"]
    if not isinstance(image,dict) or not image.get("path") or not image.get("sha256"):
        raise ValueError("Pixel aims require the exact source image")
    if hashlib.sha256(Path(image["path"]).read_bytes()).hexdigest()!=image["sha256"]:
        raise ValueError("Review capture changed")
    mapping=v["pixel_to_paper"]
    controls=v["image_registration_checks"]
    tol=v["registration_tolerance_paper"]
    if (not math.isfinite(tol) or tol<0 or len(controls)<3
            or not any(abs(_cross(_delta(c["pixel"],controls[0]["pixel"]),_delta(d["pixel"],controls[0]["pixel"])))>1e-6
                       for c in controls[1:] for d in controls[2:])
            or any(math.dist(_map(mapping,c["pixel"]),_xy(c["paper"]))>tol for c in controls)):
        raise ValueError("Image to paper registration failed")
    return mapping


def review_plan(scene):
    sha=scene["drawing_sha256"]
    if len(sha)!=64 or any(c not in "0123456789abcdef" for c in sha.lower()):
        raise ValueError("Expected the saved source DWG fingerprint")
    views={v["id"]:v for v in scene["planting_views"]}
    if not views or len(views)!=len(scene["planting_views"]):raise ValueError("Missing or duplicate view identity")
    for v in views.values():
        if not v.get("paper_clip") or not v.get("image_basis") or v.get("drawing_sha256")!=sha or "fixed_annotation_parts" not in v:
            raise ValueError("Review requires sheet bounds, image basis and visible neighbouring annotations")
    registrations={vid:_check_registration(views[vid]) for vid in
                   {t["reference_view"] for t in scene["targets"] if t.get("image_aims")}}
    variants={};required={}
    if not scene["targets"]:raise ValueError("No targets in this local review")
    for t in scene["targets"]:
        owner=t["handle"]; scope=set(t["native_to_paper"])
        if (owner in variants or not scope or t["reference_view"] not in scope
                or scope!={vid for vid,v in views.items() if owner in v["expected_labels"]}):
            raise ValueError("Incomplete target or viewport binding")
        ref=t["reference_view"]; start=_map(t["native_to_paper"][ref],t["native_text_origin"])
        aims=[(tuple(start),False)]
        for aim in t.get("paper_aims",[]):
            xy=aim["xy"] if isinstance(aim,dict) else aim
            aims.append((tuple(_xy(xy)),bool(isinstance(aim,dict) and aim.get("flip"))))
        for aim in t.get("image_aims",[]):
            v=views[ref]
            mapping=registrations[ref]
            aims.append((tuple(_map(mapping,aim["pixel"])),bool(aim.get("flip"))))
        variants[owner]=[cand for xy,flip in dict.fromkeys(aims)
                         if (cand:=_candidate(owner,t,views,list(xy),flip)) is not None]
        short=_straight_tree_option(owner,t,views)
        if short:
            variants[owner].append(short)
        required[owner]=scope
    chosen,info=select_components(variants,required,scene["planting_views"],scene.get("search_limit",20000))
    return {"status":"REVIEW_PROPOSAL" if chosen and len(chosen)==len(variants) else ("PARTIAL" if chosen else "UNRESOLVED"),"drawing_sha256":sha,
            "view_evidence":{k:v["image_basis"] for k,v in views.items()},
            "selection":info,"unresolved":sorted(variants.keys()-chosen.keys()),
            "preview_geometry":{k:c["displays"] for k,c in chosen.items() if c["move"]>1e-8 or c.get("flipped")},
            "placements":[c["placement"] for c in chosen.values() if c["move"]>1e-8 or c.get("flipped")],
            "keep":[k for k,c in chosen.items() if c["move"]<=1e-8 and not c.get("flipped")],"cad_writes":0}


def save_review_preview(scene,proposal,view_id,destination):
    """Draw proposed outlines on a copy of the linked (hash-bound) capture for visual comparison."""
    from PIL import Image, ImageDraw
    view=next(v for v in scene["planting_views"] if v["id"]==view_id)
    basis=view["image_basis"]
    src=Path(basis["path"])
    mat=_check_registration(view)
    with Image.open(src) as picture:
        preview=picture.convert("RGB")
    draw=ImageDraw.Draw(preview)
    for owner,display in proposal["preview_geometry"].items():
        if view_id not in display:continue
        for part in display[view_id]["parts"]:
            if part["kind"]=="chain":continue
            pts=[tuple(_map(mat,p,inverse=True)) for p in part["points"]]
            if part["kind"]=="text":
                draw.line(pts+[pts[0]],fill=(255,175,35),width=3)
            else:draw.line(pts,fill=(0,220,255),width=3)
    with Path(destination).open("xb") as output:preview.save(output,format="PNG")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("scene",type=Path)
    parser.add_argument("--drawing",type=Path,help="Verify current saved DWG before adopting a review proposal")
    parser.add_argument("--preview",nargs=2,metavar=("VIEW","NEW_PNG"),help="Overlay proposed outlines on the matching review capture")
    args=parser.parse_args()
    scene=json.loads(args.scene.read_bytes())
    if args.drawing:
        h=hashlib.sha256()
        with args.drawing.open("rb") as src:
            for block in iter(lambda:src.read(1024*1024),b""):h.update(block)
        if h.hexdigest()!=scene["drawing_sha256"].lower():parser.error("Drawing version changed; refresh the affected neighbourhood")
    proposal=review_plan(scene)
    if args.preview:save_review_preview(scene,proposal,*args.preview)
    print(json.dumps(proposal,ensure_ascii=False,indent=2))
