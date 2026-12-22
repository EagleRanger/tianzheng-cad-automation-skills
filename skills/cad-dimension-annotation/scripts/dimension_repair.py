"""Retain all same-version ink but move only the named existing dimensions."""
import argparse
import json
import math
from pathlib import Path
import re
import sys

import local_dimension_layout as layout


def fingerprint(data):
    fields = [data[k] for k in ("drawing_sha256","sha256","sha") if data.get(k)]
    if len(set(fields)) != 1 or not re.fullmatch(r"[a-fA-F0-9]{64}", fields[0]):
        raise ValueError("需要唯一的保存版 DWG 指纹")
    return fields[0].lower()


def receipt_targets(receipt, handles):
    if str(receipt.get("status","")).upper() in {"FAILED","ERROR","REJECTED","PLANNED"}:
        raise ValueError("失败或拟写回执不能作为保存后的对象清单")
    wanted = {h.upper() for h in handles}
    found = {}
    keys = ("axis","source","segment","role","kind","owner","value","measurement","radius","center",
            "first","last","tip","side","parameter","band","arc","angle","position","grips","before","after",
            "view","paper_text_height","evidence","native_route","native_class","paper_text_anchor","paper_band")
    sections = [receipt.get(section, []) for section in ("notes","audit","log","roots","rows","bindings")]
    # Some native jobs record named before/after pairs. Select only their saved after-state.
    sections.append([v for k,v in receipt.items() if k.endswith("1") and k[:-1]+"0" in receipt and isinstance(v,dict)])
    for rows in sections:
        for row in rows:
            if not isinstance(row,dict):
                continue
            h = str(row.get("handle") or row.get("h") or "").upper()
            if h in wanted:
                obj = {k:row[k] for k in keys if k in row}
                if h in found and any(k in found[h] and found[h][k]!=v for k,v in obj.items()):
                    raise ValueError("同句柄回执的数据有歧义：" + h)
                found.setdefault(h, {}).update(obj)
    return {"drawing_sha256":fingerprint(receipt),"objects":found,"missing":sorted(wanted-found.keys()),
            "status":"TARGETS_LOCATED" if set(found)==wanted else "TARGETED_READ_NEEDED"}


def repair_scene(scene, scope, *, readback=False, allowed_tasks=None, native_execution=None):
    if fingerprint(scene) != fingerprint(scope):
        raise ValueError("图面与返修依据的 DWG 版本不同")
    handles = [h.upper() for h in scope["handles"]]
    if not handles or len(set(handles)) != len(handles):
        raise ValueError("返修目标需要唯一的原生句柄")
    phase = scope["phase"]
    if phase not in ("continuous","radius"):
        raise ValueError("选择本次已到的 continuous 或 radius 审美步骤")
    targets = []
    seen = set()
    fixed = list(scene.get("fixed", []))
    for m in scene["members"]:
        owner, h = layout._identity(m)
        if not h or h in seen:
            raise ValueError("需要保存版对象的唯一句柄")
        seen.add(h)
        originals = [c for c in m["candidates"] if c.get("original") is True]
        if readback and not originals and len(m["candidates"])==1 and m["candidates"][0].get("ink_evidence"):
            originals = m["candidates"]
        if len(originals)!=1 or layout._identity(originals[0]) != (owner,h) or not originals[0].get("parts"):
            raise ValueError("缺此版现状字线，只补该句柄：" + h)
        if h in handles:
            if layout._binding(m, originals[0]):
                raise ValueError("已存尺寸与真测段绑定不一致：" + h)
            if m["role"] not in layout.ROLES or (m["role"]=="radius") != (phase=="radius"):
                raise ValueError("不同审美工序须按先后各自处理")
            targets.append(dict(m,prefer_original=True))
            continue
        fixed.append(dict(owner=owner,handle=h,family=m["role"],parts=originals[0]["parts"]))
    if set(handles) - seen:
        raise ValueError("本幅未定位目标：" + ",".join(sorted(set(handles)-seen)))
    projected = dict(scene,members=targets,fixed=fixed)
    projected.pop("repair_scope",None)
    keys = {layout._name(scene["view"],m) for m in targets}
    if native_execution is None:
        projected["native_execution_context"] = [row for row in scene.get("native_execution_context", [])
                if (row["view"],str(row["source"]),str(row["segment"]),row["role"]) in keys]
    result = layout.solve_scene(projected,allowed_tasks,readback=readback,native_execution=native_execution)
    routed = native_execution if native_execution is not None else layout.plan_native_execution(
        projected.get("native_execution_context",[]), keys)
    write, keep, proposals = [], [], []
    for item in result["selected"]:
        c = item["candidate"]
        if readback or c.get("original") is True:
            keep.append(c["handle"])
        elif routed.get(item["key"],{}).get("selected"):
            write.append(c["handle"])
        else:
            proposals.append(c["handle"])
    result.update(repair_phase=phase, drawing_sha256=fingerprint(scene),
                  target_count=len(targets),fixed_count=len(fixed),write_handles=write,
                  retained_handles=keep,candidate_only=proposals)
    return result


def band_candidates(receipt, handles, spec):
    """Derive native band/text candidates from measured controls before local ink selection."""
    from continuous_height_bands import band_options
    if fingerprint(receipt) != fingerprint(spec) or not spec.get("view"):
        raise ValueError("共带条件需绑定当前保存稿和职责视口")
    found=receipt_targets(receipt,handles)
    result={}; pending=list(found["missing"])
    for h,row in found["objects"].items():
        try:
            metric=spec["measurements"][h]
            if not metric.get("edge_basis") or not row.get("first") or not row.get("last"):
                raise ValueError("缺该测段现行实边依据或真实测端")
            old=layout._point((row.get("band") or row["arc"])[:2])
            text=layout._point(row["position"][:2])
            edge=layout._point(metric["edge"])
            nx,ny=layout._point(metric["outward"])
            norm=math.hypot(nx,ny)
            if not norm or not math.isfinite(metric["height"]) or metric["height"]<=0:
                raise ValueError("缺法向或有效字高")
            normal=(nx/norm,ny/norm)
            dot=lambda a,b:sum((a[i]-b[i])*normal[i] for i in (0,1))
            gap=dot(old,edge); height=metric["height"]
            glyphs=[dot(layout._point(p),old) for p in metric["glyph_points"]]
            if len(glyphs)<2 or max(glyphs)==min(glyphs) or gap < 0 or min(glyphs)<0<max(glyphs):
                raise ValueError("字跨尺寸线或实边侧别待核")
            runs=band_options(height,0,thickness=max(glyphs)-min(glyphs),
                              measured_center_offset=(min(glyphs)+max(glyphs))/2,
                              outside_reference_h=metric.get("common_band_h"))
            ref=metric.get("common_band_h")
            if ref is not None:
                if not metric.get("common_band_basis") or not math.isfinite(ref) or ref<=0:
                    raise ValueError("共带须有同侧同类样本")
                runs=sorted(runs,key=lambda pair:(abs(pair[0]-ref),pair[0]))
            options=[]
            center=layout._point(row["center"][:2]) if row.get("center") else None
            axis=center or layout._point(row["first"][:2])
            direction=(old[0]-axis[0],old[1]-axis[1]) if center else (
                row["last"][0]-row["first"][0],row["last"][1]-row["first"][1])
            length=math.hypot(*direction)
            if not length:raise ValueError("局部法向未确定")
            ux,uy=direction[0]/length,direction[1]/length
            off_axis=ux*normal[1]-uy*normal[0] if center else ux*normal[0]+uy*normal[1]
            if abs(off_axis)>1e-6:raise ValueError("测带法向与当前尺寸几何不符")
            first,last=(layout._point(row[k][:2]) for k in ("first","last"))
            if center:
                u=math.atan2(first[1]-center[1],first[0]-center[0])
                v=math.atan2(last[1]-center[1],last[0]-center[0])
                middle=u+math.remainder(v-u,math.tau)/2
                if math.cos(middle)*ux+math.sin(middle)*uy<1-1e-8:
                    raise ValueError("请以有限弧中点法向重算尺寸本体")
                offset=math.dist(text,center)-math.dist(old,center)
            else:
                midpoint=[(a+b)/2 for a,b in zip(first,last)]
                offset=dot(text,old)
            if abs(offset)<1e-8:raise ValueError("缺线上或线下母样间距")
            # Candidates are specific to this root. The previously measured
            # neighbours remain fixed even when there is no clean alternative.
            if center:
                r=math.dist(first,center)
                if abs(r-math.dist(last,center))>1e-5:
                    raise ValueError("两端不属同一实测弧")
                base=[center[0]+ux*r,center[1]+uy*r]
            else:
                base=midpoint
            extent=dot(old,base)
            if extent<=1e-7:raise ValueError("必须沿本体外侧法向核原尺寸距离")
            trials=[("opposite",-extent)]
            farther=sorted(set([dist-gap for _,dist in runs if dist>gap+1e-6]+
                               [height*x for x in (.25,.5,1.)]))
            trials.extend(("farther",extent+d) for d in farther[:3])
            for action,dist in trials:
                band=[base[i]+dist*normal[i] for i in (0,1)]
                if center:
                    radius=(band[0]-center[0])*ux+(band[1]-center[1])*uy
                    if min(radius,radius+offset)<=0:continue
                    target=[band[0]+offset*ux,band[1]+offset*uy]
                else:
                    target=[band[i]+offset*normal[i] for i in (0,1)]
                options.append(dict(action=action,body_distance=dist,band=band,text_position=target,
                                    edge_gap_h=(gap+dist-extent)/height if action=="farther" else None))
            if not options:raise ValueError("真实有限侧无可用尺寸带")
            result[h]={"text_side":"outside" if min(glyphs)>=0 else "between","original_gap_h":gap/height,
                       "protected":{k:row[k] for k in ("value","measurement","angle","first","last","center") if k in row},
                       "candidates":options}
        except (ValueError,KeyError,TypeError) as exc:
            pending.append({"handle":h,"reason":str(exc)})
    return {"scope":"selected_handles_only","fixed_unselected":True,"status":"CANDIDATES_FOR_LOCAL_LAYOUT" if not pending else "TARGETED_READ_NEEDED",
            "view":spec["view"],"drawing_sha256":fingerprint(spec),"objects":result,"pending":pending}


def ink_neighbours(page, handles):
    """Shortlist by the drawn extent, then measure finite glyph strokes for affected pairs only."""
    from radius_text_spacing import plotted_text_pairs, target
    from annotation_clearance import near_bounds
    by_id={}; boxes={}; requested={h.upper() for h in handles}
    view=page["view"]
    base=page.get("text_clearance_mm",0)
    if not math.isfinite(base) or base<0:raise ValueError("纸面净距无效")
    for raw in page["owners"]:
        h=raw["handle"].upper()
        if h in by_id or raw.get("view",view)!=view:raise ValueError("文字归属图号或句柄不唯一")
        if raw.get("ink_source")!="plotted_strokes" or not raw.get("paths_mm"):
            raise ValueError("该幅缺实际归属字形笔画："+h)
        obj=by_id[h]=dict(raw,view=view)
        p=[layout._point(x) for path in obj["paths_mm"] for x in path]
        if not p or any(len(path)<2 for path in obj["paths_mm"]):raise ValueError("文字笔画不完整："+h)
        w=obj["stroke_width_mm"]/2
        if not math.isfinite(w) or w<0:raise ValueError("笔宽无效")
        boxes[h]=(min(x for x,y in p)-w,min(y for x,y in p)-w,max(x for x,y in p)+w,max(y for x,y in p)+w)
    if requested-by_id.keys():raise ValueError("本幅缺指定尺寸的完整字形："+",".join(sorted(requested-by_id.keys())))
    pairs={tuple(sorted((h,peer))) for h in requested for peer in by_id if h!=peer}
    selected=[]; unique_gap=None
    for a,b in sorted(pairs):
        families={by_id[h]["kind"] for h in (a,b)}
        required=base
        if "radius" in families and families & layout.CONTINUOUS_DIMENSIONS:
            if unique_gap is None:unique_gap=target(page["calibration"])["target_gap_mm"]
            required=max(required,unique_gap)
        if near_bounds(boxes[a],boxes[b],required):
            selected.append((a,b,required))
    marks=plotted_text_pairs(by_id,selected)
    for record,(_,_,gap) in zip(marks,selected):
        record["required_mm"]=gap
    inventory=page.get("visible_text_handles")
    complete=bool(page.get("inventory_basis") and isinstance(inventory,list) and
                  len(inventory)==len(by_id) and {str(h).upper() for h in inventory}==set(by_id))
    return {"view":view,"scope_complete":complete,"targets":sorted(requested),"available_pairs":len(pairs),
            "measured_pairs":len(selected),"results":marks,"conflicts":[v for v in marks if not v["readable_spacing"]]}


def saved_annotation_diff(plan, receipts, original=None, reopened=None, *, preserved=()):
    """Diff the logical keys, not the DWG save count. Never promote this to visual acceptance."""
    version=fingerprint(plan)
    requested={};completed={};signals={};seen_handles=set()
    for group, rows in (("rebuilt",plan.get("rebuild",[])),("additions",plan.get("marks",[]))):
        for row in rows:
            if not row.get("key") or row["key"] in requested:raise ValueError("Ambiguous annotation key")
            requested[row["key"]]=(group,row)
    if not requested or not receipts:raise ValueError("Empty annotation batch")
    if original is not None and fingerprint(original)!=version:raise ValueError("Wrong source version")
    for receipt in receipts:
        if receipt.get("input")!=version or receipt.get("status")!="SAVED":
            raise ValueError("Receipt chain is incomplete or out of order")
        version=fingerprint(receipt)
        for group in ("rebuilt","additions"):
            for x in receipt[group]:
                key=x["key"];h=x["new_handle"]
                if key not in requested or key in completed or h in seen_handles:raise ValueError("Out-of-scope or duplicate write")
                kind,req=requested[key]
                if (kind!=group or req["kind"]!=x["kind"] or req.get("role")!=x.get("role") or not h or
                    x["readback"]["h"]!=h or (kind=="rebuilt" and req["h"]!=x["old"])):
                    raise ValueError("Annotation receipt identity mismatch")
                seen_handles.add(h);completed[key]=h
                signals.pop(key,None)
        for fail in receipt["fails"]:
            if fail['key'] not in requested or fail['key'] in completed:raise ValueError("Unreconciled failure")
            signals[fail['key']]=fail["error"]
    inherited={}
    if reopened is not None:
        if fingerprint(reopened)!=version or reopened.get("status")!="READ":raise ValueError("Wrong saved version")
        roots={v['h']:v for v in reopened['annotations']}
        if len(roots)!=len(reopened["annotations"]):raise ValueError("Ambiguous readback")
        for key,h in completed.items():
            if h not in roots or not roots[h].get('Visible'):raise ValueError("Missing or invisible output: "+key)
        if preserved:
            if not original or original.get('status')!='READ':raise ValueError("Missing original readback")
            before={v['h']:v for v in original['annotations']}
            for k in preserved:
                role,x=requested[k];h=x.get('h')
                if role!='rebuilt' or k in completed or h not in before or not before[h].get('Visible') or before[h]!=roots.get(h):
                    raise ValueError("Claimed preserved annotation is not the unchanged original")
                inherited[k]=h
    elif preserved:raise ValueError("Cannot credit preservation without reopening")
    pending=sorted(requested.keys()-completed.keys()-inherited.keys())
    return {"state":"REPAIR_ONLY_MISSING" if pending else ("CONFIRM_REOPEN" if reopened is None else "CHECK_PAPER"),
            "expected":len(requested),"rebuilt":sum(requested[k][0]=="rebuilt" for k in completed),
            "added":sum(requested[k][0]=="additions" for k in completed),"preserved":inherited,
            "pending":pending,"errors":signals,"drawing_sha256":version,"visual_acceptance":False}


def coordinate_leader_findings(objects,view,selected):
    """Screen every visible coordinate pair in a top view, including the horizontal supports."""
    from annotation_clearance import part,clip_visible,intersects
    from itertools import combinations
    import grid_projection
    xy=grid_projection.relative(view)
    boundary=(-view["Width"]/2,-view["Height"]/2,view["Width"]/2,view["Height"]/2)
    def clip(kind,ps):
        return [part(t,"coordinate") for t in clip_visible(dict(kind=kind,points=ps),boundary)]
    pieces={}
    for obj in objects:
        if obj.get("rx")!="TDbSymbCoord" or not obj["Visible"] or obj["IsOff"] or obj["IsFrozen"] or not obj["IsPlottable"] or obj["Layer"] in view["frozen"]:continue
        h=obj["h"].upper()
        if h in pieces:raise ValueError("ambiguous coordinate identity")
        g=obj.get("g",[])
        if len(g)!=3:raise ValueError("check actual coordinate grip topology: "+h)
        # Each object's two legs meet by definition. Compare only different roots.
        segs=[(i,t) for i in (0,1) if math.dist(g[i][:2],g[i+1][:2])>1e-10
              for t in clip("leader",[xy(g[i]),xy(g[i+1])])]
        boxes=[]
        for row in obj.get("tt",[]):
            x,y,X,Y=row["b"]
            boxes.extend(clip("text",[xy(point)for point in ((x,y),(X,y),(X,Y),(x,Y))]))
        if segs or boxes:pieces[h]=segs,boxes
    out=[]
    for a,b in combinations(pieces,2):
        if "*" not in selected and not selected.intersection((a,b)):continue
        l,m=pieces[a];r,n=pieces[b]
        line_pairs=[(i,j)for i,p in l for j,q in r if intersects(p,q,0)]
        text_cross=any(intersects(p,q,0) for _,p in l for q in n) or any(intersects(p,q,0) for _,p in r for q in m)
        if line_pairs or text_cross:
            out.append(dict(view=view["h"],handles=[a,b],leg_pairs=line_pairs,leader_on_other_text=text_cross))
    return out


def native_overlap_check(data, handles):
    """Read-back screen only. Never promote a text box or a leader crossing to a visual verdict."""
    if data.get("status")!="READ" or not data.get("view") or not data.get("annotations"):
        raise ValueError("Expected a native drawing census, views and annotations")
    def rect(center,a,b,half_w,half_h):
        return (center, a,b,half_w, half_h)
    def shape(text):
        x,y,X,Y=map(float,text["b"])
        t=float(text["Rotation"]);height=float(text.get("Height",text.get("height")))
        if not all(math.isfinite(v) for v in (x,y,X,Y,t,height)) or x>=X or y>=Y or height<=0:
            raise ValueError("Bad native text box")
        a,b=math.cos(t),math.sin(t)
        width=(X-x)*abs(a)+(Y-y)*abs(b)-2*height*abs(a*b)
        # Some native extents include a font-specific margin; retain the conservative AABB then.
        if width<=0 or max(abs(width*abs(a)+height*abs(b)-(X-x)),abs(width*abs(b)+height*abs(a)-(Y-y)))>height*.03:
            a,b,width,height=1.,0.,X-x,Y-y
        return rect(((x+X)/2,(y+Y)/2),(a,b),(-b,a),width/2,height/2)
    def dot(a,b):
        return a[0]*b[0]+a[1]*b[1]
    def extent(box,d):
        return box[3]*abs(dot(box[1],d))+box[4]*abs(dot(box[2],d))
    def on_axis(box,d):
        q=dot(box[0],d);w=extent(box,d)
        return q-w,q+w
    picks={h.upper() for h in handles}
    if "*" in picks and len(picks)!=1:raise ValueError("use either * or explicit handles")
    seen=set(); pairs=[];unread=[];visible={};coordinate_conflicts=[]
    for view in data["view"]:
        if not view["On"]:continue
        t=float(view["TwistAngle"]);s=float(view["CustomScale"])
        import grid_projection
        vx,vy=grid_projection.center(view)
        if not all(math.isfinite(k) for k in (vx,vy,t,view["Width"],view["Height"])) or min(view["Width"],view["Height"])<=0:
            raise ValueError("Invalid paper window")
        limits=rect((vx,vy),*grid_projection.basis(-t),view["Width"]/(2*s),view["Height"]/(2*s))
        coordinate_conflicts.extend(coordinate_leader_findings(data["annotations"],view,picks))
        used=set();inks=[]
        for obj in data["annotations"]:
            if not obj["Visible"] or obj["IsOff"] or obj["IsFrozen"] or not obj["IsPlottable"] or obj["Layer"] in view["frozen"]:continue
            h=obj["h"].upper()
            if h in used:raise ValueError("Duplicate native root")
            used.add(h)
            if not obj.get("tt"):
                unread.append([view['h'],h]);continue
            for txt in obj['tt']:
                ink=shape(txt)
                if any(abs(dot(ink[0],d)-dot(limits[0],d))>extent(limits,d)+extent(ink,d) for d in limits[1:3]):continue
                inks.append((h,txt['s'],ink));seen.add(h)
        visible[view['h']]=len(set(x[0] for x in inks))
        for j,(a,word,left) in enumerate(inks):
            for b,other,right in inks[j+1:]:
                if a==b or ("*" not in picks and not {a,b}.intersection(picks)):continue
                depths=[]
                for axis in left[1:3]+right[1:3]+limits[1:3]:
                    spans=[on_axis(v,axis) for v in (left,right,limits)]
                    depths.append(min(p[1]for p in spans)-max(p[0]for p in spans))
                if min(depths)>1.e-7:
                    pairs.append(dict(view=view["h"],handles=[a,b],text=[word,other],overlap_mm=round(min(depths)*s,4)))
    absent=sorted(picks-seen-{"*"})
    if not visible or not seen:raise ValueError("No observed view with native text")
    return dict(status="REPAIR_COORDINATE_LEADERS" if coordinate_conflicts else ("CHECK_PRINTED_TEXT" if pairs or absent or unread else "BOX_SCREEN_CLEAR"),
                coordinate_conflicts=coordinate_conflicts,
                visible=visible,unread=unread,missing=absent,pairs=pairs,read_only=True,visual_acceptance=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",type=Path,help="原生成/保存回执，或现有纸面 scene")
    parser.add_argument("--tick-contact",action="store_true",help="按重开派生几何逐端核圆弧和两枚端划中心")
    parser.add_argument("--joint-bands",action="store_true",help="按现有道路、广场真段及其原生编号联排，只出局部候选")
    parser.add_argument("--handle",nargs="+")
    parser.add_argument("--batch-receipts",type=Path,nargs="+",help="按原单和保存回执顺序核实写，失败仅补差集")
    parser.add_argument("--original-census",type=Path)
    parser.add_argument("--reopen-census",type=Path)
    parser.add_argument("--preserved-key",action="append",default=[])
    parser.add_argument("--spacing-reference",type=Path,help="同版纸面核查按既定字距和实印数字进位核半径文字，可按图号给校准值")
    parser.add_argument("--axis-length-factor",type=float,help="道路逐段全核，给每模型单位对应的标注长度单位数")
    parser.add_argument("--road-joins",type=Path,help="用中线补接记录筛查所有轴线的两端，直尺不按长度删除")
    parser.add_argument("--paper-lines",type=Path,help="按同版实印回执筛查直距及角度的字下尺寸线")
    parser.add_argument("--native-overlap",action="store_true",help="只读同显旋转字框筛查，不能代替实印；--handle * 表示所有实显字组")
    parser.add_argument("--ink",action="store_true",help="只核本幅目标尺寸与邻字的实际笔画")
    parser.add_argument("--bands",type=Path,help="从真测段、实边与原生字形生成共带候选")
    parser.add_argument("--phase",choices=["continuous","radius"])
    parser.add_argument("--dwg-sha",help="有纸面候选时绑定当前实际保存版本")
    parser.add_argument("--readback",action="store_true")
    args=parser.parse_args()
    try:
        data=json.loads(args.input.read_bytes())
        if args.tick_contact:
            if any(v for k,v in vars(args).items()if k not in ('input','handle','tick_contact')):
                raise ValueError("端划自检单独读取同版几何")
            from dimension_tick_contact import audit
            import hashlib
            result=audit(data,args.handle)
            result["evidence_sha256"]=hashlib.sha256(args.input.read_bytes()).hexdigest()
            print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
            return 0 if result["status"]=="TICK_CONTACT_VERIFIED" else 2
        if args.joint_bands:
            if any(v for k,v in vars(args).items() if k not in ('joint_bands','input')):
                raise ValueError("局部角尺与半径候选不混用其它模式")
            from joint_body_layout import plan
            result=plan(data)
            print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
            return 0 if result["status"]=="CANDIDATES_RECHECK_NATIVE" else 2
        if args.axis_length_factor is not None and not (args.road_joins and args.paper_lines):
            raise ValueError("整网标注核漏需要指定中线路网及同版出图")
        if args.spacing_reference and not args.paper_lines:
            raise ValueError("请给实印回执")
        network=None
        if args.road_joins:
            if (not args.dwg_sha or fingerprint(data)!=args.dwg_sha.lower() or data.get("status")!="READ" or
                    args.batch_receipts or args.original_census or args.reopen_census or args.preserved_key or
                    args.bands or args.ink or args.phase or args.native_overlap or args.readback or
                    (args.handle and not args.paper_lines)):
                raise ValueError("补接检查需要同版原生重开清单，可并行核纸面，不混用其它模式")
            sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"cad-check-review"/"scripts"))
            try:
                from road_endpoint_contacts import inspect_terminal_links
                network=inspect_terminal_links(data,json.loads(args.road_joins.read_bytes()))
            except ImportError as exc:
                raise ValueError("缺道路几何依赖："+str(exc)) from exc
        if network is not None and not args.paper_lines:
            result=dict(status="ENDPOINTS_SCREENED",drawing_sha256=fingerprint(data),road_ends=network)
            ok=True
        elif args.paper_lines:
            if (args.batch_receipts or args.original_census or args.reopen_census or args.preserved_key
                    or args.ink or args.bands or args.phase or args.native_overlap or args.readback):
                raise ValueError("字下尺寸线按同版出图回执单独筛查")
            proof=json.loads(args.paper_lines.read_bytes())
            if not args.dwg_sha or fingerprint(data)!=args.dwg_sha.lower() or fingerprint(data)!=fingerprint(proof):
                raise ValueError("普查、实印与保存版指纹不一致")
            try:
                # The standalone paper check uses the same geometry runtime as grid-dimensions.
                sys.path.insert(0,str(Path(__file__).resolve().parent/'grid_runtime'/'deps'))
                from dimension_line_support import screen
                result=screen(data, proof, args.paper_lines.parent, [] if args.handle==["*"] else args.handle or [],
                              spacing=json.loads(args.spacing_reference.read_bytes()) if args.spacing_reference else None)
            except (ImportError, RuntimeError, ArithmeticError, AttributeError) as exc:
                raise ValueError("字下线实印需要补核："+str(exc)) from exc
            result["drawing_sha256"]=fingerprint(data)
            if args.handle and args.handle!=['*'] and result.get('affected_contacts'):
                from isolated_angle_layout import suggest
                proposal=suggest(data,proof,args.paper_lines.parent,result,{h.upper() for h in args.handle})
                if proposal:result['isolated_angle_repair']=proposal
            if network is not None:result["road_ends"]=network
            if args.axis_length_factor is not None:
                from dimension_coverage import audit_axis_marks
                audit=audit_axis_marks(data,network,result["ink_review"],args.axis_length_factor)
                result["road_dimensions"]=audit
                if (audit["unresolved"] or audit["ambiguous"] or audit["other_scope_or_stale"]) and result["status"]=="LINE_SCREEN_CLEAR":
                    result["status"]="CHECK_ROAD_COVERAGE"
            ok=result["status"]=="LINE_SCREEN_CLEAR"
        elif args.batch_receipts:
            if args.handle or args.bands or args.ink or args.native_overlap or args.phase or args.readback or args.dwg_sha:
                raise ValueError("整批收据与单件排布分开")
            read=lambda f:json.loads(f.read_bytes()) if f else None
            result=saved_annotation_diff(data,[read(f) for f in args.batch_receipts],
                read(args.original_census),read(args.reopen_census),preserved=args.preserved_key)
            ok=result["state"]=="CHECK_PAPER"
        elif args.original_census or args.reopen_census or args.preserved_key or not args.handle:
            raise ValueError("需要指定目标 --handle 或提供 --batch-receipts")
        elif args.native_overlap:
            if args.ink or args.bands or args.phase or args.readback or not args.dwg_sha or fingerprint(data)!=args.dwg_sha.lower():
                raise ValueError("需要单独核同版原生重开清单")
            result=native_overlap_check(data,args.handle)
            result['drawing_sha256']=fingerprint(data)
            ok=result['status']=='BOX_SCREEN_CLEAR'
        elif args.ink:
            if args.bands or args.phase or args.readback or not args.dwg_sha or fingerprint(data)!=args.dwg_sha.lower():
                raise ValueError("字形核验单独运行，并给当前图纸指纹")
            result=ink_neighbours(data,args.handle)
            result.update(drawing_sha256=fingerprint(data),status="TEXT_CONFLICT" if result["conflicts"] else
                          "TEXT_CLEAR" if result["scope_complete"] else "VIEW_INVENTORY_NEEDED")
            ok=not result["conflicts"] and result["scope_complete"]
        elif args.bands:
            if args.readback or args.phase or args.dwg_sha:raise ValueError("候选只读同版实边和字形资料")
            result=band_candidates(data,args.handle,json.loads(args.bands.read_bytes()))
            ok=not result["pending"]
        elif "members" not in data:
            if args.readback or args.phase:
                raise ValueError("仅有保存回执时先定位对象；排版与读回须提供本幅同版实显 scene")
            result=receipt_targets(data,args.handle)
            if args.dwg_sha and fingerprint(data)!=args.dwg_sha.lower():
                raise ValueError("回执与当前稿不是同一版")
            ok=not result["missing"]
        else:
            result=repair_scene(data,{"handles":args.handle,"phase":args.phase,"drawing_sha256":args.dwg_sha},
                                readback=args.readback)
            ok=not result["pending"] and not result["candidate_only"]
    except (ValueError,OSError,TypeError,KeyError,IndexError) as exc:
        result={"status":"TARGETED_READ_NEEDED","error":str(exc)}
        ok=False
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if ok else 2


if __name__=="__main__":
    sys.exit(main())
