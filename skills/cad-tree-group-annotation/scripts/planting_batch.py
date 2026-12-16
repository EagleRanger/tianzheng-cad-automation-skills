"""Write and saved-readback checks for a scoped planting annotation batch."""
import argparse
import json
import math
from pathlib import Path
import re
import sys

from preflight_tree_groups import audit_batch, review_saved, validate_tree_payload


def scoped_plan(job):
    if not job.get("plans") and not job.get("native_pa"):
        raise ValueError("缺实际将写入的乔木或 PA 载荷")
    plan = dict(job["guard_input"])
    version = job.get("input_sha256")
    if (not isinstance(version, str) or not re.fullmatch("[0-9a-fA-F]{64}", version)
            or plan.get("drawing_sha256") != version or plan.get("phase") != "write"):
        raise ValueError("作业须绑定当前写入底稿及写前范围")
    if not plan.get("planting_views") or not plan.get("tree_inventory_basis"):
        raise ValueError("缺本批目标视口或源乔木盘点依据；纯地被可传已核的空树表")
    if not plan.get("tree_groups") and not (plan.get("groundcover_scope") or {}).get("regions"):
        raise ValueError("种植作业缺实际树组或地被闭区")
    if "groundcover_scope" in plan:
        scope = dict(plan["groundcover_scope"], native_pa=True)
        if scope.get("repartition") and not scope.get("area_partitions"):
            raise ValueError("固定外界内的分种重划须声明原有效外界面积、分区及精度")
        samples = {r["id"] for r in scope["regions"] if r.get("sample_hatch")}
        if set(scope.get("changed_hatches", [])) - samples:
            raise ValueError("新建或更换填充需指定这些分区的同品种母样")
        plan["groundcover_scope"] = scope
    return plan


def check_native_items(job, plan):
    """Match the actual, registered single-branch native writer payload to projected labels."""
    native = job["native_pa"]
    kind = native["kind"]
    if kind not in ("groundcover_create", "groundcover_update"):
        raise ValueError("仅可提交本批已核的原生地被创建或更新")
    runtime = Path(__file__).resolve().parents[2] / "cad-check-review" / "runtime"
    sys.path.insert(0, str(runtime))
    try:
        from cad_runtime.protocol import validate
        validate(kind, native["params"])
    finally:
        sys.path.pop(0)
    ids = native["ids"]
    items = native["params"]["items"]
    if not ids or len(ids) != len(items) or len(set(ids)) != len(ids):
        raise ValueError("原生写入项与标签身份需逐项唯一对应")
    if not plan.get("groundcover_scope", {}).get("regions"):
        raise ValueError("PA 写入缺少源闭区")
    for ident, item in zip(ids, items):
        if kind == "groundcover_update" and item["handle"].casefold() != ident.casefold():
            raise ValueError("PA 更新句柄与作业对象不一致：" + ident)
        if "display_delta" in item or "text_grip" in item:
            raise ValueError("该单支 PA 校核需使用与作业一致的最终夹点，独立移动模式需其专用适配")
        expected = item["expected"]
        grips = item.get("grips", expected.get("grips"))
        if not grips or len(grips) < 3:
            raise ValueError("需从本次原生载荷或母样读出真实锚点")
        rotation = item.get("rotation", expected.get("rotation"))
        if rotation is None or not math.isfinite(rotation):
            raise ValueError("需读取原生 PA 字向")
        up = item.get("up_text", expected.get("up"))
        down = item.get("down_text", expected.get("down"))
        found = False
        for view in plan["planting_views"]:
            for label in view["labels"]:
                if label["family"] != "groundcover" or label["id"] != ident:
                    continue
                found = True
                if label.get("region_id") not in {r["id"] for r in plan["groundcover_scope"]["regions"]}:
                    raise ValueError("实际写入标签缺少源分区：" + ident)
                if list(grips[2][:2]) != label.get("world_anchor") or label.get("native_text") != [up, down]:
                    raise ValueError("原生写入的锚点或上下文与排版不符：" + ident)
                actual_line = [list(grips[i][:2]) for i in (2,0,1)]
                if label.get("world_leader") != actual_line:
                    raise ValueError("原生落点、折点或承托末端与排版不符：" + ident)
                direction = view["pa_direction"]
                # Calibrate from this native mother and viewport; the sign is not universal.
                angle = rotation + direction["model_to_paper_deg"] - direction["degrees"]
                if not math.isfinite(angle) or abs(math.remainder(angle,360)) > direction["tolerance_deg"] + 1e-9:
                    raise ValueError("原生字向在本视口不符已核母样：" + ident)
        if not found:
            raise ValueError("原生写入对象未进入任何职责图位：" + ident)


def check_write(job):
    plan = scoped_plan(job)
    if plan.get("continuous_bands") or plan.get("physical_fragments"):
        check=continuity_candidates(plan)
        if check["proposals"] or check["blocked"]:return check
    report = audit_batch(plan)
    if report["status"]=="READY" and plan.get("tree_groups") and plan.get("source_groups") and plan.get("tree_inventory"):
        scope=dict(plan,physical_fragments=plan["source_groups"],continuous_bands=[])
        if all("member_ids" in g for g in scope["physical_fragments"]):
            report["scope_adjacency"]=continuity_candidates(scope)["adjacency"]
    if plan.get("complete_scene"):
        from tree_turns import attach_scene
        attach_scene(report,plan["complete_scene"],job["input_sha256"],plan["complete_scene"]["all_text_ids"])
    if report["status"] != "READY":
        return report
    if job.get("plans"):
        validate_tree_payload(dict(job, guard_input=plan))
    if job.get("native_pa"):
        check_native_items(job, plan)
    return report


def check_saved(job, observed, drawing, verify_file=None):
    plan = scoped_plan(job)
    result = review_saved(plan, observed, drawing, verify_file=verify_file)
    native = job.get("native_pa")
    if not native:
        return result
    # Inspect actual dispatch separately from visual/geometry findings. A
    # re-exported drawing can point back to its original sidecar.
    runtime=Path(__file__).resolve().parents[2]/"cad-check-review"/"runtime"
    sys.path.insert(0,str(runtime))
    try:
        from cad_runtime.request_io import execution_evidence
        result["execution"]=execution_evidence(drawing, observed.get("dispatch"),
            expected_kind=native["kind"],packet=job)
    finally:
        sys.path.pop(0)
    for ident,item in zip(native["ids"],native["params"]["items"],strict=True):
        grips = item.get("grips", item["expected"].get("grips"))
        target = [grips[i][:2] for i in (2,0,1)]
        for view in observed["planting_views"]:
            expected_view = next(v for v in plan["planting_views"] if v["id"] == view["id"])
            if not any(l["id"] == ident for l in expected_view["labels"]):
                continue
            labels = [l for l in view["labels"] if l["id"] == ident and l["family"] == "groundcover"]
            pts = labels[0].get("world_leader", []) if len(labels) == 1 else []
            if (len(pts) != len(target) or any(math.dist(a,b) > plan["geometry_tolerance"]
                                                for a,b in zip(pts,target))):
                result["saved_issues"].append({"kind":"PA_SAVED_GRIPS_DIFFER","label":ident,"view":view["id"]})
    if result["saved_issues"] and result["status"] == "READY":
        result["status"] = "PARTIAL"
    return result


def continuity_candidates(job):
    """Screen source-declared bands. Never approve membership from distance or a sheet."""
    import sys,math,itertools
    deps=Path(__file__).resolve().parents[2]/"cad-dimension-annotation"/"scripts"/"grid_runtime"/"deps"
    if deps.exists():sys.path.insert(0,str(deps))
    try:
        from shapely.geometry import LineString,Point,Polygon
    except ImportError as e:
        raise ValueError("缺已装CAD几何库，不能推断连续树带") from e
    trees={r["id"]:r for r in job["tree_inventory"]}
    groups={r["id"]:r["member_ids"] for r in job["physical_fragments"]}
    ids=[h for v in groups.values() for h in v]
    if set(trees)-set(ids):
        raise ValueError("未登记树心，先补核原注归属 "+",".join(sorted(map(str,set(trees)-set(ids)))))
    if (not job.get("tree_inventory_basis") or not ids or len(trees)!=len(job["tree_inventory"])
            or len(groups)!=len(job["physical_fragments"]) or any(not v for v in groups.values())
            or len(set(ids))!=len(ids) or set(ids)!=set(trees)):
        raise ValueError("树心盘点与原组成员不一致或存在重复")
    centres={h:tuple(t["center"][:2]) for h,t in trees.items()}
    if any(len(p)!=2 or not all(map(math.isfinite,p)) for p in centres.values()):
        raise ValueError("缺真实树心")
    proposals=[];blocked=[];touched=set()
    bands=job.get("continuous_bands",[])
    if not bands:
        from pathlib import Path as File
        path=File(__file__).resolve().parents[2]/"cad-tianzheng-automation/scripts/plant_print"
        if path.exists():sys.path.insert(0,str(path))
        from tree_proximity import nearby
        view=job.get('planting_context',{}).get('crown_bounds',{})
        for t in trees.values():
            if t['id'] in view and not t.get('diameter'):
                a,b,c,d=view[t['id']]
                t=dict(t,diameter=min(c-a,d-b));trees[t['id']]=t
        inputs=[dict(text=k,trees=lst,chain=(len(lst)>1))for k,lst in groups.items()]
        bands=[dict(fragments=[q['text']for q in g['sources']],basis='centres',max_span=g['limit'])
               for g in nearby(trees,inputs)]
    for band in bands:
        keys=band["fragments"]
        if not band.get("basis") or len(keys)<2 or len(set(keys))!=len(keys) or touched.intersection(keys):
            raise ValueError("核实连续组归属及原分组唯一性")
        touched.update(keys)
        members=[m for i in keys for m in groups[i]]
        max_span=band["max_span"]
        props={(trees[h].get("species"),trees[h].get("spec")) for h in members}
        if len(props)!=1 or not all(next(iter(props))) or not math.isfinite(max_span) or max_span<=0:
            blocked.append(dict(fragments=keys,reason="核同树种、规格及本图间距依据"));continue
        if len({trees[x].get("node")for x in members})>1:
            blocked.append(dict(fragments=keys,reason="不同节点"));continue
        if any(next(q for q in job["physical_fragments"] if q["id"]==k).get("quantity",len(groups[k]))!=len(groups[k])for k in keys):
            blocked.append(dict(fragments=keys,reason="源组数量不符"));continue
        links={h:{} for h in members}
        for a,b in itertools.combinations(members,2):
            seg=LineString([centres[a],centres[b]])
            if 0<seg.length<=max_span:
                links[a][b]=links[b][a]=seg.length
        def valid(path):
            return (all(b in links[a] for a,b in zip(path,path[1:])) and
                    LineString([centres[h] for h in path]).is_simple)
        def cost(path):return sum(links[a][b] for a,b in zip(path,path[1:]))
        # Preserve the original chains when a simple head/tail connection works.
        direct=[list(groups[keys[0]])]
        for key in keys[1:]:
            direct=sorted((x+y for prefix in direct for x in (prefix,prefix[::-1])
                    for y in (groups[key],groups[key][::-1]) if valid(x+y)),key=cost)[:24]
        if direct:
            best=direct[0];mode="join"
        else:
            # Bounded search over all actual centres; an exhausted budget only requests review.
            pool=[[h] for h in sorted(members,key=lambda x:(len(links[x]),x))]
            for _ in range(len(members)-1):
                nxt=[]
                for prefix in pool:
                    for h in links[prefix[-1]]:
                        if h not in prefix and valid(prefix+[h]):nxt.append(prefix+[h])
                pool=sorted(nxt,key=lambda a:(cost(a),a))[:128]
                if not pool:break
            # Project the entire band in multiple directions; a greedy partial
            # path can isolate trees near the far end of a long planting bed.
            for i in range(24):
                angle=i*math.pi/24
                order=sorted(members,key=lambda h:centres[h][0]*math.cos(angle)+centres[h][1]*math.sin(angle))
                if valid(order):pool.append(order)
            pool.sort(key=cost)
            if not pool:
                blocked.append(dict(fragments=keys,reason="无可核连续简单串线，保留原组待排"));continue
            best=pool[0];mode="reorder"
        assert set(best)==set(members) and len(best)==len(members) and valid(best)
        proposals.append(dict(fragments=keys,member_ids=best,mode=mode,count=len(best),
                              species=trees[best[0]]["species"],length=cost(best),
                              longest=max(links[a][b] for a,b in zip(best,best[1:])),simple=True))
    from tree_adjacency import adjacency
    scan=adjacency(job,trees,groups,centres,proposals)
    if scan["conflicts"]:
        bad={f for link in scan["conflicts"] for f in link["fragments"]}
        blocked.extend(dict(fragments=p["fragments"],reason="新串线存在实物阻隔、穿组或缺少连续通道") for p in proposals if bad.intersection(p["fragments"]))
        proposals=[p for p in proposals if not bad.intersection(p["fragments"])]
    return dict(status="REVIEW_GROUPING",adjacency=scan,inventory=len(trees),groups_before=len(groups),
                groups_after=len(groups)-sum(len(r["fragments"])-1 for r in proposals),
                proposals=proposals,blocked=blocked,write_allowed=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["groups","regroup","write","saved","turns"])
    parser.add_argument("job", type=Path)
    parser.add_argument("--readback",type=Path)
    parser.add_argument("--dwg",type=Path)
    args = parser.parse_args()
    try:
        job = json.loads(args.job.read_bytes())
        if args.phase=="turns":
            from tree_turns import scene_audit
            if args.readback or not args.dwg or job.get("basis")!="saved_native_export":
                raise ValueError("全组复核需原生重开记录与 --dwg 同版保存稿")
            from regroup_native import digest
            if digest(args.dwg)!=job.get("drawing_sha256"):
                raise ValueError("保存稿版本与转角记录不符")
            report=scene_audit(job)
            report.update(drawing_sha256=job["drawing_sha256"],visual_acceptance=False)
        elif args.phase == "regroup":
            if args.readback or args.dwg:parser.error("regroup 只生成已验参数")
            from regroup_native import project_group_updates
            grouped=continuity_candidates(job)
            if grouped["adjacency"]["conflicts"]:
                report=dict(status="BLOCKED",error="拟串线存在独立实物阻隔或穿组",adjacency=grouped["adjacency"])
            else:
                report=project_group_updates(job,grouped)
                report["adjacency"]=grouped["adjacency"]
            if report.get("status")=="READY":
                check=check_write(report["guard_job"])
                if check["status"]!="READY":raise ValueError("未通过现用 planting write")
        elif args.phase == "groups":
            if args.readback or args.dwg:parser.error("分组建议只读现状资料")
            report=continuity_candidates(job)
        elif args.phase == "write":
            if args.readback or args.dwg:
                parser.error("write 只读拟写作业；保存后用 saved")
            report = check_write(job)
        else:
            if not args.readback or not args.dwg:
                parser.error("saved 需要 --readback 与 --dwg")
            report = check_saved(job, json.loads(args.readback.read_bytes()), args.dwg)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        report = {"status":"BLOCKED","error":str(exc)}
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if report["status"]=="READY" or (args.phase=="groups" and report["status"]=="REVIEW_GROUPING") else 2


if __name__ == "__main__":
    sys.exit(main())
