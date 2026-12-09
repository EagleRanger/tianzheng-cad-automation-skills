"""Prepare and check the affected drawings against their own references. No CAD writes."""
import hashlib
import json
import math
from pathlib import Path
import re
import unicodedata

from cad_saved_file import verify as verify_saved_file
from reference_section_links import check_linkage


def _require(test, reason):
    if not test:
        raise ValueError(reason)


def _sha(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{64}", value) is not None


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


SUPPORT_ROLES = {"station_support": "station_support", "toe_break_station": "station_support",
                 "axis_leader": "axis_leader", "plan_axis_leader": "axis_leader"}

STYLE_WRITE_FIELDS = {
    "control_point": {"leader_widths", "marker_radius", "marker_color"},
    "axis_leader": {"leader_widths", "axis_shoulder"},
    "station_support": {"support_tail"},
}


def check_style_fields(role, fields):
    role = SUPPORT_ROLES.get(role, {"plan_control_point":"control_point"}.get(role, role))
    common = {"text_style", "text_height", "text_width_factor", "text_color", "leader_color"}
    _require(role in STYLE_WRITE_FIELDS and isinstance(fields, list)
             and all(isinstance(field, str) and field in common | STYLE_WRITE_FIELDS[role] for field in fields)
             and len(fields) == len(set(fields)), "本次原生角色没有该授权样式字段")


def _vector(value, length):
    return isinstance(value, list) and len(value) == length and all(_number(n) for n in value)


def _support(role, group):
    scale = group.get("scale")
    anchor, fold, end = group.get("anchor"), group.get("shoulder"), group.get("end")
    start = anchor if role == "station_support" or fold is None else fold
    if (not _number(scale) or scale <= 0 or
            not all(_vector(point, 3) for point in (anchor, start, end))):
        return None
    length = math.dist(start, end) * scale
    if length <= 0:
        return None
    if role == "station_support":
        ink = group.get("station_text_projection_paper")
        tail = group.get("support_tail_paper")
        outward = group.get("station_reads_outward")
        if not _vector(ink, 2) or not _number(tail) or type(outward) is not bool:
            return None
        margins = [ink[0], length - ink[1]]
    else:
        margins = group.get("axis_end_clearance_paper")
        if not _vector(margins, 2):
            return None
        ink = [margins[0], length - margins[1]]
    if ink[1] <= ink[0]:
        return None
    basis = group.get("extent_basis") or "archived_native_projection_font_resolution_unrecorded"
    result = dict(measurement_basis=basis, paper_scale=scale, layout=group.get("layout"),
                  viewport=group.get("viewport"), text_handle=group.get("text"), leader_handle=group.get("leader"),
                  text=group.get("text_value"), text_height_mm=group.get("height_paper"),
                  text_width_factor=group.get("text_width_factor"),
                  text_style=group.get("text_style"), font=group.get("font"), big_font=group.get("big_font"),
                  text_color=group.get("text_color"), leader_color=group.get("leader_color"),
                  true_anchor=anchor, text_base=group.get("text_position"),
                  support_start=start, support_end=end, support_mm=[0, length],
                  glyph_projection_mm=ink, end_margins_mm=margins,
                  glyph_extent_inside_support=min(margins) >= 0,
                  covered_fraction=max(0, min(ink[1], length) - max(ink[0], 0)) / (ink[1] - ink[0]))
    if role == "station_support":
        result.update(reading="outward" if outward else "inward", base_tail_mm=tail)
    return result


def compare_native_support(native):
    """Read a native writer row. Projection margins describe the CAD glyph extent, not plotted strokes."""
    role = SUPPORT_ROLES.get(native.get("role"))
    if role is None:
        return None
    fields = native.get("changes")
    snapshots = [native.get(key) for key in ("source", "before", "after")]
    if not isinstance(fields, list) or not all(isinstance(group, dict) for group in snapshots):
        return dict(status="needs_native_readback")
    source, before, after = [_support(role, group) for group in snapshots]
    if not all((source, before, after)):
        return dict(status="needs_native_readback")
    actual_status = native.get("status")
    action = {"applied": "modify", "unchanged": "keep", "mismatch": "needs_change"}.get(actual_status)
    if action is None:
        return dict(status="needs_native_readback")
    return dict(status="measured", action=action, actual_fields=fields,
                mother=source, before=before, after=after,
                before_minus_mother_margins_mm=[a-b for a,b in zip(before["end_margins_mm"], source["end_margins_mm"])],
                support_growth_mm=after["support_mm"][1]-before["support_mm"][1],
                true_anchor_unchanged=before["true_anchor"] == after["true_anchor"],
                text_base_unchanged=before["text_base"] == after["text_base"],
                text_unchanged=before["text"] == after["text"])


def _per_view(value, view):
    return value.get(view, []) if isinstance(value, dict) else value


class Evidence:
    """Read a pinned file once per call, even when several items share the same viewport."""
    def __init__(self):
        self.files = {}
        self.documents = {}
        self.page_counts = {}

    def file(self, ref):
        p = Path(ref["path"])
        _require(p.is_absolute() and _sha(ref["sha256"]), "缺路径或文件指纹")
        expected = ref["sha256"].lower()
        if p not in self.files:
            _require(verify_saved_file(p, expected)["matches"], "证据文件已变")
            self.files[p] = expected
        _require(self.files[p] == expected, "证据文件版本冲突")
        return p

    def row(self, ref):
        p = self.file(ref)
        if p not in self.documents:
            self.documents[p] = json.loads(p.read_bytes())
        value = self.documents[p]
        pointer = ref.get("pointer", "")
        if pointer:
            _require(isinstance(pointer,str) and pointer.startswith("/"), "无效的证据定位")
            for key in pointer[1:].split("/"):
                key = key.replace("~1","/").replace("~0","~")
                value = value[int(key)] if isinstance(value,list) else value[key]
        _require(isinstance(value,dict), "证据未定位到对象记录")
        return value


def _same(a, b, tolerance):
    if _number(a) and _number(b):
        return abs(a-b) <= tolerance
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a)==len(b) and all(_same(x,y,tolerance) for x,y in zip(a,b))
    if isinstance(a, dict):
        return a.keys()==b.keys() and all(_same(a[k],b[k],tolerance) for k in a)
    return a==b


def _snapshot(row, view, version):
    _require(row["drawing_sha256"]==version and row["view"]==view, "读回图号或保存版不符")
    return row


def _usable(value):
    if isinstance(value,(list,dict)):
        return bool(value) and all(_usable(x) for x in (value.values() if isinstance(value,dict) else value))
    return _number(value) or isinstance(value,bool) or (isinstance(value,str) and bool(value.strip()))


def _prepare_support(row, evidence, job, input_version):
    expected_role = SUPPORT_ROLES[job["role"]]
    readback = row.get("native_support")
    if not readback:
        return dict(status="needs_native_readback", reason="当前参数只含样式；同批原生写入读取实际有限承托与字形")
    receipt = evidence.row(readback)
    _require(_sha(input_version) and receipt.get("input_sha256") == input_version,
             "承托原生回执与本次输入保存版不符")
    _require(receipt.get("status") in ("saved", "unchanged"), "承托准备须引用包含输入原态的写入回执")
    matches = [r for r in receipt["rows"] if r["target"] == job["target"] and r["role"] == expected_role]
    _require(len(matches) == 1, "承托原生回执缺本图位角色与目标的唯一对象")
    matched = matches[0]
    observed = _snapshot(evidence.row(row["observed"]), job["view"], input_version)
    _require(observed.get("target") == job["target"] and observed.get("role") == job["role"],
             "承托回执目标未绑同图位和角色")
    for side, handles, scale in (
        ("source", job["source_handles"], job["source_paper_scale"]),
        ("before", observed["handles"], job["target_paper_scale"]),
    ):
        obj = matched[side]
        _require({h.upper() for h in handles} == {obj[k].upper() for k in ("text", "leader")} and
                 _same(obj.get("scale"), scale, 1e-6), "承托读取的原生句柄或纸面比例不符")
    return {**compare_native_support(matched), "input_sha256":input_version,
            "native_receipt": readback, "target_handles": observed["handles"]}


def _style(req, row, evidence, stage, revision, version, input_version):
    role, view, target = row["role"], row["view"], row["target"]
    _require(all(isinstance(x,str) and x.strip() for x in (role,view,target)), "缺对象角色、目标或图位")
    _require(isinstance(row.get("reference"),dict) and row["reference"].get("path")
             and row["reference"].get("sha256"), "缺已选同角色原生母样及其图位证据")
    source = evidence.row(row["reference"])
    _require(source["role"]==role and source.get("view") and _sha(source["drawing_sha256"])
             and isinstance(source["handles"],list) and all(isinstance(h,str) and h.strip() for h in source["handles"])
             and source["handles"], "母样未绑定同角色图号、源版及原生对象")
    origin = req.get("reference_by_view", {}).get(view)
    if origin:
        _snapshot(source, origin["view"], origin["drawing_sha256"])
    options = req.get("reference_options", {}).get(role, [])
    if options:
        _require(any(source["view"] == choice["view"]
                     and set(choice["handles"]).issubset(source["handles"])
                     for choice in options), "未取本项指定原图的同角色母样")
    scale = row["target_paper_scale"]
    _require(_number(scale) and scale>0 and _number(source["paper_scale"]) and source["paper_scale"]>0,
             "源或目标图位缺真实纸面换算")
    fields = req.get("fields",{}).get(role) or list(source["parameters"])
    _require(fields and all(_usable(source["parameters"].get(k)) for k in fields), "母样缺本角色所需参数")
    params = {k:source["parameters"][k] for k in fields}
    tol = req.get("tolerances",{})
    _require(all(_number(v) and v>=0 for v in tol.values()), "无效的实测容差")
    job = dict(target=target, role=role, view=view, source_view=source["view"],
               source_sha256=source["drawing_sha256"],source_handles=source["handles"],
               source_paper_scale=source["paper_scale"], target_paper_scale=scale,parameters=params)
    job["native_lengths"] = {k[:-3]: value / scale for k, value in params.items()
                             if k.endswith("_mm") and _number(value)}
    scope = req.get("authorized_style_fields", {}).get(role)
    if scope is not None:
        check_style_fields(role, scope)
        job["authorized_style_fields"] = scope
    key = _digest(json.dumps([req["id"], row["reference"]["sha256"],
                              row["reference"].get("pointer", ""), job],
                             sort_keys=True, allow_nan=False).encode())
    job["reference_key"] = key
    if role in SUPPORT_ROLES:
        job["support_comparison"] = (_prepare_support(row,evidence,job,input_version) if stage == "prepare"
                                     else dict(status="needs_native_readback",
                                               reason="当前图位证据没有逐组有限承托读数"))
    if stage!="prepare":
        observed = _snapshot(evidence.row(row["observed"]),view,version)
        _require(observed.get("target")==target and observed.get("role")==role and observed.get("handles")
                 and _same(observed.get("paper_scale"),scale,0), "同版目标对象、角色或尺度不符")
        changed = [k for k in params if not _same(observed["parameters"].get(k),params[k],tol.get(k,0))]
        _require(not changed,"同母样比对有差异："+",".join(changed))
        handles = observed["handles"]
        _require(isinstance(handles, list) and all(isinstance(h, str) and h for h in handles),
                 "缺实际目标句柄")
        # Only the native write/readback knows which job was consumed. A prepared
        # job alone cannot establish that a CAD writer executed those parameters.
        if stage == "review" and row.get("existing_candidate") is True and not row.get("written"):
            job["generation_trace"] = "existing_candidate_readback"
            return job
        written = evidence.row(row["written"])
        _require(all(written.get(k)==job[k] for k in ("reference_key","target","view","role","parameters")),
                 "实际写入作业与该母样参数不符")
        bound_job = observed.get("consumed_job_sha256") == row["written"]["sha256"]
        bound_write = (written.get("drawing_sha256") == version
                       and set(written.get("handles", [])) == set(handles))
        _require(bound_job or bound_write, "缺原生写入或保存读回与实际作业的对应关系")
        if role in SUPPORT_ROLES and bound_write and isinstance(written.get("support_comparison"), dict):
            job["support_comparison"] = written["support_comparison"]
    return job


def _text(value):
    return "".join(unicodedata.normalize("NFKC",value).split()).casefold()


def _selectors(value):
    allowed={"role","layer","text_contains","text_equals"}
    for sel in value:
        _require(isinstance(sel,dict) and sel and set(sel)<=allowed and
                 all(isinstance(s,str) and s.strip() for s in sel.values()),"缺有针对性的删留条件")
    return value


def _match(obj,selector):
    missing=False
    for name,expected in selector.items():
        if name.startswith("text_"):
            value=obj.get("txt")
            if value is None and "txt" in obj:
                return False   # A classified non-text entity.
            if value is None:
                missing=True
            elif not (_text(expected) in _text(value) if name=="text_contains" else _text(value)==_text(expected)):
                return False
        elif name not in obj:
            missing=True
        elif obj[name]!=expected:
            return False
    return None if missing else True


def _inventory(inventory, forbidden, preserve):
    _require(inventory.get("complete") is True and isinstance(inventory.get("objects"),list),
             "所需图位的完整实显集合待核")
    residuals = set()
    incomplete = False
    missing = []
    for selector in forbidden:
        for obj in inventory["objects"]:
            match = _match(obj, selector)
            if match is True:
                residuals.add(str(obj.get("h", "?")))
            elif match is None:
                incomplete = True
    for selector in preserve:
        if not any(_match(obj, selector) is True for obj in inventory["objects"]):
            missing.append(str(selector))
    issues = []
    if residuals:
        issues.append("图面仍有：" + ",".join(sorted(residuals)))
    if incomplete:
        issues.append("部分对象缺辨别禁留项的属性")
    if missing:
        issues.append("同址受保护对象未找到：" + ",".join(missing))
    _require(not issues, "。".join(issues))


def _absence(req, view, row, evidence, stage, version, revision):
    forbidden=_selectors(_per_view(req.get("forbidden",[]),view))
    preserve=_selectors(_per_view(req.get("preserve",[]),view))
    _require(forbidden,"未指定本图位需清除的角色或字样")
    plan = dict(view=view, forbidden=forbidden, preserve=preserve)
    origin = req.get("reference_by_view", {}).get(view, {})
    reference_absence = origin.get("absent", [])
    if reference_absence:
        _require(row.get("reference_inventory") and row.get("reference_printed"),
                 "缺同角色原图无对象盘点或实印")
        source_view, source_version = origin["view"], origin["drawing_sha256"]
        _require(all(selector in forbidden for selector in reference_absence),
                 "候选需核与原图一致的无对象条件")
        source = _snapshot(evidence.row(row["reference_inventory"]),source_view,source_version)
        _require(bool(source.get("objects")), "原图必须有实际图位的实显盘点")
        _inventory(source, _selectors(reference_absence), [])
        _paper(evidence,row["reference_printed"],source_view,source_version,revision,req["id"])
        plan.update(source_view=source_view, source_sha256=source_version)
    if stage!="prepare":
        inventory=_snapshot(evidence.row(row["inventory"]),view,version)
        if reference_absence:
            _require(bool(inventory.get("objects")), "候选必须有实际图位的实显盘点")
        _inventory(inventory, forbidden, preserve)
        if stage=="review" or reference_absence:
            _require(row.get("printed"), "缺候选同版实印")
            _paper(evidence,row["printed"],view,version,revision,req["id"])
    return plan


def _paper(evidence,ref,view,version,revision,item):
    paper=_snapshot(evidence.row(ref),view,version)
    _require(paper.get("requirements_revision")==revision,"图审沿用了旧意见版")
    path = evidence.file(paper)
    if path not in evidence.page_counts:
        if path.suffix.lower() == ".pdf":
            import fitz
            try:
                with fitz.open(path) as doc:
                    _require(doc.is_pdf and len(doc) > 0, "同版 PDF 无有效页面")
                    evidence.page_counts[path] = len(doc)
            except RuntimeError as exc:
                raise ValueError("无法读取同版 PDF") from exc
        else:
            from PIL import Image
            with Image.open(path) as img:
                _require(img.width > 0 and img.height > 0, "同版图片为空")
                img.verify()
            evidence.page_counts[path] = 1
    count = evidence.page_counts[path]
    page = paper.get("page", 1 if count == 1 else None)
    _require(type(page) is int and 1 <= page <= count, "须定位同版图册的实际页码")
    finding=paper["reviewed"][item]
    _require(isinstance(finding.get("observation"),str) and finding["observation"].strip()
             and finding.get("findings")==[],"该项图面仍有差异或无同图位审查记录")


def evaluate(requirements,evidence,*,stage,revision,candidate_sha=None):
    """requirements comes from the current work order. All measurements use named file/pointer evidence."""
    _require(stage in ("prepare","execution","review"),"未知阶段")
    pending=[]
    generation=[]
    def issue(item,kind,view,reason):
        pending.append(dict(id=item,kind=kind,view=view,reason=reason))
    if not requirements or not revision or not isinstance(evidence,dict) or evidence.get("requirements_revision")!=revision:
        issue("*","scope","","缺当前意见或意见版本不符")
    elif stage!="prepare" and (not _sha(candidate_sha) or evidence.get("drawing_sha256")!=candidate_sha):
        issue("*","scope","","缺同版候选或保存指纹不符")
    else:
        store=Evidence()
        seen = set()
        for req in requirements:
            if not isinstance(req, dict) or not isinstance(req.get("id"), str) or not req["id"]:
                issue("*","scope","","缺有效原要求编号")
                continue
            item = req["id"]
            if item in seen or not isinstance(req.get("kinds"), list) or not req["kinds"]:
                issue(item,"scope","","原要求编号重复或无核验类型")
                continue
            seen.add(item)
            views=req.get("views",[])
            if not isinstance(views, list) or not views or not all(isinstance(v, str) and v.strip() for v in views):
                issue(item,"scope","","尚未绑定当前实际图号")
                continue
            collection = evidence.get("items", {})
            items = collection.get(item,{}) if isinstance(collection, dict) else None
            if not isinstance(items, dict):
                issue(item,"scope","","缺该项证据")
                continue
            for kind in req["kinds"]:
                for view in views:
                    if kind not in req.get("kinds_by_view", {}).get(view, req["kinds"]):
                        continue
                    try:
                        rows=[r for r in items.get(kind,[]) if r["view"]==view]
                        if kind=="style":
                            roles=_per_view(req.get("roles",[]),view) or ([req["role"]] if req.get("role") else [])
                            _require(rows and roles,"缺本图位同角色母样")
                            _require(set(roles)=={r["role"] for r in rows},"角色缺失或混用")
                            targets=_per_view(req.get("targets",[]),view)
                            if targets:
                                _require(set(targets)=={r["target"] for r in rows},"目标对象覆盖不符")
                            _require(len({(r["target"],r["role"]) for r in rows})==len(rows),"目标角色重复")
                            for r in rows:
                                try:
                                    plan=_style(req,r,store,stage,revision,candidate_sha,evidence.get("drawing_sha256"))
                                    if stage=="review":_paper(store,r["printed"],view,candidate_sha,revision,item)
                                    generation.append(dict(id=item,kind=kind,**plan))
                                except (KeyError,ValueError,TypeError,OSError,IndexError,OverflowError,AttributeError) as error:
                                    pending.append(dict(id=item,kind=kind,view=view,role=r["role"],
                                                        target=r["target"],reason=str(error)))
                        elif kind=="absence":
                            if stage=="prepare" and not req.get("reference_by_view", {}).get(view, {}).get("absent"):
                                rows=[{}]
                            _require(len(rows)==1,"每幅需一份合并的可见对象清单")
                            plan=_absence(req,view,rows[0],store,stage,candidate_sha,revision)
                            generation.append(dict(id=item,kind=kind,**plan))
                        elif kind=="linkage":
                            if stage=="prepare":rows=[{}]
                            _require(len(rows)==1,"缺本图位联动实测")
                            facts=[] if stage=="prepare" else _snapshot(store.row(rows[0]["facts"]),view,candidate_sha)["records"]
                            deps=_per_view(req.get("dependencies",[]),view)
                            plan,errors=check_linkage(deps,facts,stage=stage)
                            for error in errors:issue(item,kind,view,error)
                            if stage=="review":_paper(store,rows[0]["printed"],view,candidate_sha,revision,item)
                            generation.append(dict(id=item,kind=kind,view=view,**plan))
                        else:raise ValueError("未知检查类型")
                    except (KeyError,ValueError,TypeError,OSError,IndexError,OverflowError,AttributeError) as error:
                        issue(item,kind,view,str(error))
    return dict(ok=not pending,status="pending" if pending else ("ready" if stage=="prepare" else "verified"),
                stage=stage,requirements_revision=revision,drawing_sha256=candidate_sha,
                generation=generation,findings=pending)
