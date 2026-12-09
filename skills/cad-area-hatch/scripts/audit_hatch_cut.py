"""Check an interior HATCH cut from saved native receipts. Never edits a DWG."""
import argparse
import json
import math
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"cad-check-review/scripts"))
from cad_saved_file import verify as verify_saved_file


def load(path):
    return json.loads(path.read_bytes())


def number(value, name):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name} 需为有限数值")
    return value


def loops(value):
    if type(value) is not int or value < 1:
        raise ValueError("缺有效原生环数")
    return value


def audit(spec_file):
    spec_file = Path(spec_file).resolve()
    spec = load(spec_file)
    base = spec_file.parent
    if spec["boundary"] != "interior_hole":
        return {"status":"check_boundary", "next":"先核扣片与实际外环的关系；贴边切除走外环差集。"}
    before = load(base / spec["before"])
    written = load(base / spec["write"])
    if str(written.get("status","")).lower() in ("failed", "error") or written.get("error"):
        return {"status":"write_failed", "next":"查看原操作及回滚记录。"}
    raw_handle = before.get("hatch")
    if not isinstance(raw_handle, str) or not re.fullmatch(r"[a-fA-F0-9]+", raw_handle):
        raise ValueError("源记录缺有效 HATCH 句柄")
    handle = raw_handle.upper()
    if before.get("status") != "READ_ONLY" or str(written.get("hatch","")).upper() != handle:
        raise ValueError("写入记录与原读回对象不对应")
    area = number(before["area"], "原面积")
    removed = number(spec["removed_area"], "精确扣片面积")
    tol = number(spec["area_tolerance"], "同单位面积比较容差")
    if not 0 <= tol < removed <= area:
        raise ValueError("扣片面积/容差超出本算例适用范围")
    original_loops = loops(before["loops"])
    if (abs(number(written["oldarea"],"写前面积") - area) > tol
        or loops(written["oldloops"]) != original_loops
        or abs(number(written["expected"],"作业扣片面积") - removed) > tol):
        raise ValueError("原生写前状态或作业扣片面积与本次输入不符")
    saved = (base / written["output"]).resolve(strict=True)
    version = written["sha256"].lower()
    if not re.fullmatch(r"[0-9a-f]{64}",version):
        raise ValueError("缺另存版本指纹")
    if not verify_saved_file(saved,version)["matches"]:
        raise ValueError("另存文件已换版")
    result = {"handle":handle, "saved_sha256":version, "before_area":area, "expected_removed":removed,
              "in_transaction_removed":area-number(written["newarea"],"事务内面积")}
    if loops(written["newloops"]) != original_loops + 1:
        return dict(result, status="check_loops", next="新增内孔的环数不符，核查本批边界及写入回执。")
    if not spec.get("read_config"):
        return dict(result,status="need_saved_read",next="保留这份另存稿，按同版本重开读取原生对象；不重复扣孔。")
    config_path = (base / spec["read_config"]).resolve(strict=True)
    config = load(config_path)
    if (config["sha256"].lower() != version or (config_path.parent/config["input"]).resolve()!=saved):
        raise ValueError("读回入口与另存文件的路径或版本不同")
    after = load(config_path.parent / config["receipt"])
    if after.get("status") != "READ_ONLY" or str(after.get("hatch","")).upper() != handle:
        raise ValueError("缺同一 HATCH 的实际原生读回")
    observed = area - number(after["area"],"保存版面积")
    issues = []
    if abs(observed - removed) > tol:
        issues.append("扣减面积")
    if loops(after["loops"]) != original_loops + 1:
        issues.append("内孔环数")
    for key in ("style","assoc","pattern","angle","scale","loop0"):
        if key not in before or key not in after or before[key] is None or after[key] != before[key]:
            issues.append(key)
    return dict(result, status="mismatch" if issues else "native_values_match", actual_removed=observed,
                differences=issues, next="回本次差异定位。" if issues else "核该孔在受影响图幅中的实际显示。")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request",type=Path)
    args=parser.parse_args()
    try:
        result=audit(args.request)
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        result={"status":"invalid_evidence","reason":str(exc)}
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["status"]=="native_values_match" else 2


if __name__=="__main__":
    raise SystemExit(main())
