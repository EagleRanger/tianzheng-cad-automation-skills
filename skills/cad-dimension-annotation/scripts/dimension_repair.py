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
    from continuous_height_bands import band_options, retarget_arc_text_anchor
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
            for factor,dist in runs[:3]:
                band=[old[i]+(dist-gap)*normal[i] for i in (0,1)]
                if center:
                    radius=(band[0]-center[0])*ux+(band[1]-center[1])*uy
                    if radius<=0:continue
                    target=retarget_arc_text_anchor(dict(center=center,band=old,text_anchor=text),radius,(ux,uy))
                else:
                    target=[text[i]+(dist-gap)*normal[i] for i in (0,1)]
                options.append(dict(edge_gap_h=factor,band=band,text_position=target))
            if not options:raise ValueError("真实有限侧无可用尺寸带")
            result[h]={"text_side":"outside" if min(glyphs)>=0 else "between","original_gap_h":gap/height,
                       "protected":{k:row[k] for k in ("value","measurement","angle","first","last","center") if k in row},
                       "candidates":options}
        except (ValueError,KeyError,TypeError) as exc:
            pending.append({"handle":h,"reason":str(exc)})
    return {"status":"CANDIDATES_FOR_LOCAL_LAYOUT" if not pending else "TARGETED_READ_NEEDED",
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


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",type=Path,help="原生成/保存回执，或现有纸面 scene")
    parser.add_argument("--handle",nargs="+",required=True)
    parser.add_argument("--ink",action="store_true",help="只核本幅目标尺寸与邻字的实际笔画")
    parser.add_argument("--bands",type=Path,help="从真测段、实边与原生字形生成共带候选")
    parser.add_argument("--phase",choices=["continuous","radius"])
    parser.add_argument("--dwg-sha",help="有纸面候选时绑定当前实际保存版本")
    parser.add_argument("--readback",action="store_true")
    args=parser.parse_args()
    try:
        data=json.loads(args.input.read_bytes())
        if args.ink:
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
