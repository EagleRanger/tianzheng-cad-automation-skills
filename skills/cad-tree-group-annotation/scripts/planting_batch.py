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
    report = audit_batch(plan)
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["write","saved"])
    parser.add_argument("job", type=Path)
    parser.add_argument("--readback",type=Path)
    parser.add_argument("--dwg",type=Path)
    args = parser.parse_args()
    try:
        job = json.loads(args.job.read_bytes())
        if args.phase == "write":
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
    return 0 if report["status"]=="READY" else 2


if __name__ == "__main__":
    sys.exit(main())
