"""Reconcile an independent source worklist with saved native objects and reviewed printed marks."""
from collections import defaultdict
from contextlib import ExitStack
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path


@lru_cache(maxsize=32)
def _pdf_digest(path, stamp):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _field_key(row):
    fields = [row.get(k) for k in ("view", "source", "segment", "role")]
    if any(value is None or value == "" for value in fields):
        raise ValueError("A printed dimension needs a sheet, physical source, finite interval and measurement role")
    return tuple(map(str, fields))


def _bound_record(ref):
    raw = Path(ref["path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
        raise ValueError("Changed evidence: " + str(ref["path"]))
    return json.loads(raw)


def _source_intervals(ledger, roots, roles):
    intervals = set()
    for handle in ledger.get("centerlines", []):
        for i, segment in enumerate(roots[handle]["segments"]):
            length = segment["length"]
            if not math.isfinite(length) or length < 0:
                raise ValueError("Invalid native segment length")
            if length == 0:
                continue
            kind = segment["kind"].lower()
            if kind not in ("line", "arc"):
                raise ValueError("Unclassified native centerline primitive")
            role = "linear" if kind == "line" else "included_angle_deg"
            if role in roles:
                intervals.add((str(handle), str(i), role))
    return intervals


def _page_review(view, version, packet):
    review = _bound_record(packet["review"])
    number = packet["page"]
    if (type(number) is not int or number < 1 or review.get("page") != number
            or review.get("drawing_sha256") != version or review.get("plot_sha256") != packet["plot_sha256"]
            or review.get("view") != view or review.get("actual_sheet_review") is not True
            or not isinstance(review.get("marks"), list)):
        raise ValueError("missing matching independent page readback")
    return review


def _printed_page(packet, documents, stack):
    import fitz
    path = Path(packet["path"]).resolve(strict=True)
    if path.suffix.lower() != ".pdf":
        raise ValueError("Need the formal plotted PDF")
    stat = path.stat()
    stamp = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    if _pdf_digest(path, stamp) != packet["plot_sha256"]:
        raise ValueError("plot file changed")
    number = packet["page"]
    if path not in documents:
        documents[path] = stack.enter_context(fitz.open(path))
    if not documents[path].is_pdf or number > len(documents[path]):
        raise ValueError("page outside the issued file")
    return documents[path][number - 1]


def _ink_on_page(page, mark, search_box):
    import fitz

    box = mark.get("box_pt")
    if not (isinstance(box, list) and len(box) == 4 and all(isinstance(x, (float, int))
            and math.isfinite(x) for x in box)):
        return False
    region = fitz.Rect(box)
    if (not isinstance(search_box, (list, tuple)) or len(search_box) != 4
            or not all(isinstance(n, (float, int)) and math.isfinite(n) for n in search_box)
            or region.is_empty or not page.rect.contains(region) or not fitz.Rect(search_box).contains(region)
            or not str(mark.get("text") or "").strip()):
        return False
    method = mark.get("read_by")
    if method == "pdf_text":
        printed = "".join(word[4] for word in page.get_text("words", clip=region))
        return "".join(printed.split()) == "".join(mark["text"].split())
    if method not in ("reviewed_glyphs", "vector_glyphs"):
        return False
    # Nonuniform pixels only corroborate a localized reviewer's reading of SHX/vector text.
    # They never identify a label or its source on their own.
    pixels = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=region,
                             colorspace=fitz.csGRAY, alpha=False, annots=False).samples
    return bool(pixels) and min(pixels) < max(pixels)


def issued_coverage(snapshot, requirements, phase):
    from dimension_coverage import CONTINUOUS_ROLES
    from viewport_dimension_ink import evidence_view, layout_observations, local_text_box

    if phase not in ("continuous", "radius", "all"):
        raise ValueError("Unknown drawing issue phase")
    version = snapshot["drawing_sha256"]
    if (len(version) != 64 or any(c not in "0123456789abcdef" for c in version)
            or snapshot.get("geometry_sha256") != version or snapshot.get("native_sha256") != version):
        raise ValueError("Need source and native evidence of the same save")
    views = set(snapshot["required_sheets"])
    roles = set(CONTINUOUS_ROLES) if phase == "continuous" else {"radius"}
    if phase == "all":
        roles.update(CONTINUOUS_ROLES)
    required = {tuple(map(str, key)) for key in requirements if key[-1] in roles}
    if not views or any(key[0] not in views for key in required):
        raise ValueError("Missing assigned formal sheets")
    text_scope = {}
    if snapshot.get("required_dimension_text_review") is not None:
        from local_dimension_layout import dimension_text_scope
        text_scope = dimension_text_scope(snapshot["required_dimension_text_review"], views)
        if phase != "all":
            roles_by_handle = defaultdict(set)
            for row in snapshot.get("observed", ()):
                if row.get("handle") and row.get("role"):
                    roles_by_handle[str(row["handle"]).upper()].add(row["role"])
            text_scope = {view:{h:rule for h,rule in scoped.items()
                                if not roles_by_handle[h] or roles_by_handle[h] & roles}
                          for view,scoped in text_scope.items()}
            text_scope = {view:scoped for view,scoped in text_scope.items() if scoped}
    # A project may classify individual road intervals or key radii. An unexplained
    # retention, stair, exclusion or unassigned interval remains visible as unresolved.
    unresolved = set()
    unassigned = set()
    source_proof = snapshot.get("source_worklist", {})
    source_bound = False
    scope_complete = set()
    empty_reasons = {}
    declared_viewports = {}
    if source_proof:
        ledger = _bound_record(source_proof)
        geometry = _bound_record(ledger["geometry_evidence"])
        geometry_version = geometry.get("drawing_sha256") or geometry.get("sha256") or geometry.get("sha")
        if not geometry_version and ledger.get("geometry_readback_receipt"):
            receipt = _bound_record(ledger["geometry_readback_receipt"])
            if receipt.get("native_sha256") == ledger["geometry_evidence"]["sha256"]:
                geometry_version = receipt.get("drawing_sha256")
        source_bound = ledger.get("drawing_sha256") == version == geometry_version
        if phase in ("continuous", "all") and not isinstance(ledger.get("centerlines"), list):
            source_bound = False
        if phase in ("radius", "all") and not isinstance(ledger.get("key_radii"), list):
            source_bound = False
        if source_bound:
            scope_complete = set(ledger["complete_source_sheets"])
            empty_reasons = ledger.get("no_required_in_view", {})
            declared_viewports = ledger.get("viewport_ids", {})
            source_curves = geometry.get("curves", [])
            roots = {r["h"]:r for r in source_curves}
            if len(roots) != len(source_curves):
                raise ValueError("Ambiguous native source handle")
            axes = set(ledger.get("centerlines", []))
            classifications = {}
            for item in ledger["rows"]:
                if item.get("role") not in roles:
                    continue
                if not item.get("view"):
                    unassigned.add((str(item["source"]), str(item["segment"]), item["role"]))
                    continue
                key = _field_key(item)
                if key[0] not in views:
                    raise ValueError("Source worklist names an unassigned sheet")
                action = item.get("decision")
                if key in classifications and classifications[key] != action:
                    unresolved.add(key)
                classifications[key] = action
                if item.get("source_role") == "centerline" and key[1] not in axes:
                    unresolved.add(key)
                if action == "required":
                    required.add(key)
                elif action != "exempt" or not item.get("reason") or not item.get("evidence"):
                    unresolved.add(key)
            unresolved.update(required - classifications.keys())
            unresolved.update(key for key in required if classifications.get(key) == "exempt")
            intervals = _source_intervals(ledger, roots, roles)
            unassigned.update(intervals - {key[1:] for key in classifications})
            if "radius" in roles:
                for radius in ledger.get("key_radii", []):
                    key = _field_key({**radius, "role":"radius"})
                    if key[0] not in views:
                        raise ValueError("Key radius names an unassigned sheet")
                    index = str(radius.get("native_segment",key[2]))
                    spans = roots.get(key[1], {}).get("segments", [])
                    if (classifications.get(key) != "required" or not index.isdecimal() or int(index) >= len(spans)
                            or spans[int(index)]["kind"].lower() != "arc" or not spans[int(index)]["length"] > 0
                            or (radius.get("source_role") == "centerline" and key[1] not in axes)):
                        unresolved.add(key)
                    required.add(key)
    # Physical identity and source/measurement are independent of the sheet chosen
    # by a previous layout. A second handle with the same number cannot supply this proof.
    subjects = {key[1:] for key in required}
    by_subject = defaultdict(lambda: defaultdict(list))
    by_assignment = defaultdict(set)
    for row in snapshot.get("observed", ()):
        if row.get("role") not in roles:
            continue
        key = _field_key(row)
        if (key[1:] in subjects and row.get("origin") == "saved_native"
                and row.get("drawing_sha256") == version and row.get("finite_source_verified") is True
                and row.get("verified") is True and row.get("evidence") and row.get("handle")
                and row.get("display_text") and row.get("control_use") not in ("redundant", "retired", "unresolved")):
            obj = (str(row["handle"]), row.get("component", 0))
            by_subject[key[1:]][obj].append(row)
            by_assignment[key].add(obj)

    viewport_ref = snapshot.get("viewport_inventory")
    inventory = _bound_record(viewport_ref) if viewport_ref else {}
    version_bound = inventory.get("drawing_sha256") == version
    shapes = defaultdict(list)
    if version_bound:
        for item in inventory["objects"]:
            if item.get("role") in roles:
                shapes[str(item["handle"]), item.get("component", 0)].append(item)

    sheets = {}
    signed = {}
    good = defaultdict(list)
    proven = set()
    cells = defaultdict(set)
    layout_cuts = []
    documents = {}
    clips = {}
    inspected = views | set(declared_viewports)
    with ExitStack() as stack:
        for view in sorted(inspected, key=lambda code:(code not in views,code)):
            packet = snapshot.get("issued_views", {}).get(view, {})
            sheet = {"plot_sha256": packet.get("plot_sha256"), "page": packet.get("page"),
                     "plot_path": packet.get("path"), "review": packet.get("review"), "page_issue": None,
                     "viewport_review": {"locations": [], "layout_observations": []}}
            sheets[view] = sheet
            if not packet:
                continue
            try:
                review = _page_review(view, version, packet)
                signed[view] = review
                cuts = layout_observations(review, roles)
                sheet["viewport_review"]["layout_observations"] = cuts
                layout_cuts.extend(dict(view=view, **cut) for cut in cuts)
                partial = {(c["handle"], c["component"], c["viewport"]) for c in cuts}
                peer_marks = [m for m in review["marks"] if m.get("role") in roles and m.get("handle")
                              and m.get("view",view)==view and m.get("segment") is not None and m.get("source")]
                partial.update((str(m["handle"]),m.get("component",0),m.get("viewport"))
                               for m in peer_marks if m.get("handle") and m.get("ink_state","full") != "full")
                pending_witness = False
                for m in peer_marks:
                    obj = (str(m["handle"]),m.get("component",0))
                    subject = _field_key({**m,"view":view})[1:]
                    if (obj in by_subject.get(subject,{}) and
                            ((subject,obj) not in proven or obj[0].upper() in text_scope.get(view, {}))
                            and m.get("ink_state","full") == "full"):
                        pending_witness = True
                        break
                if (not pending_witness and view not in text_scope) or not version_bound:
                    continue
                stamp = inventory.get("plots", {}).get(view, {})
                if (stamp.get("plot_sha256"), stamp.get("page")) != (packet["plot_sha256"], packet["page"]):
                    raise ValueError("Viewport geometry belongs to another plot or page")
                page = _printed_page(packet, documents, stack)
                sheet["page_bounds_pt"] = list(page.rect)
            except (KeyError, TypeError, ValueError, IndexError, OSError, RuntimeError) as exc:
                sheet["page_issue"] = str(exc)
                continue

            local_cells = set()
            for mark in peer_marks:
                try:
                    if mark.get("role") not in roles or mark.get("view",view) != view:
                        continue
                    subject = _field_key({**mark, "view": view})[1:]
                    obj = (str(mark.get("handle", "")), mark.get("component", 0))
                    candidates = by_subject.get(subject, {}).get(obj, ())
                    if not candidates or len(shapes[obj]) != 1 or shapes[obj][0]["role"] != subject[-1]:
                        continue
                    shape = shapes[obj][0]
                    vp = evidence_view(inventory, declared_viewports, view, mark, shape, page, clips)
                    if vp is None or (*obj, vp["id"]) in partial or (*obj, None) in partial:
                        continue
                    text = str(mark.get("text") or "").strip()
                    if not any(text == str(row["display_text"]).strip() and
                               not (row.get("visible_in_view") is False and row["view"] == view
                                    and row.get("viewport",vp["id"]) == vp["id"]) and
                               _ink_on_page(page, mark, local_text_box(row,view,vp,inventory,shape))
                               for row in candidates):
                        continue
                    entry = dict(view=view, viewport=vp["id"], source=subject[0], segment=subject[1], role=subject[2],
                                 handle=obj[0], component=obj[1], text=text, box_pt=mark["box_pt"])
                    cell = (view,vp["id"],tuple(mark["box_pt"]))
                    cells[cell].add((subject,obj))
                    local_cells.add(cell)
                    good[subject,obj].append((cell,entry))
                except (KeyError, TypeError, ValueError, IndexError, OSError, RuntimeError):
                    # This proposed witness is unusable. Other windows can still prove the same object.
                    continue
            for cell in local_cells:
                if len(cells[cell]) == 1:
                    proven.update(cells[cell])

    wanted = defaultdict(set)
    for key in required:
        wanted[key[1:]].add(key[0])
    witnesses = {}
    text_marks = defaultdict(dict)
    for (subject,obj), found in good.items():
        valid = [entry for cell,entry in found if len(cells[cell]) == 1]
        if valid:
            witnesses[subject,obj] = min(valid, key=lambda m:(m["view"] not in wanted[subject],
                                                               m["view"],m["viewport"],tuple(m["box_pt"])))
            for mark in valid:
                if obj[0].upper() in text_scope.get(mark["view"], {}):
                    text_marks[mark["view"]].setdefault((*subject,obj[0].upper(),obj[1]),mark)
    covered = {}
    native_keys = set()
    for key in required:
        candidates = by_assignment.get(key) or by_subject.get(key[1:], {})
        if candidates:
            native_keys.add(key)
        if key not in unresolved and len(candidates) == 1:
            result = witnesses.get((key[1:],next(iter(candidates))))
            if result:
                covered[key] = result

    unique = {(m["handle"],m["component"],m["source"],m["segment"],m["role"]):m for m in covered.values()}
    required_phases = {"radius" if key[-1]=="radius" else "continuous" for key in required}
    for m in unique.values():
        sheets[m["view"]]["viewport_review"]["locations"].append(m)
    text_review = {}
    if text_scope:
        from local_dimension_layout import issued_text_review
        for view, scoped in sorted(text_scope.items()):
            text_review[view] = issued_text_review(view,version,scoped,sheets[view],signed.get(view),
                                                   (snapshot.get("continuous_visual") or {}).get(view, {}),text_marks[view])
    for view,sheet in sheets.items():
        expected = {key for key in required if key[0] == view}
        marks = [covered[key] for key in sorted(expected) if key in covered]
        missing = sorted(expected - covered.keys())
        pending = sorted(key for key in unresolved if key[0] == view)
        empty, unexplained = {}, []
        if view in views:
            for part in (("continuous","radius") if phase=="all" else (phase,)):
                if part in required_phases:
                    continue
                reason = empty_reasons.get(view, {}).get(part)
                if reason and signed.get(view, {}).get("no_required_reason", {}).get(part) == reason:
                    empty[part] = reason
                else:
                    unexplained.append(part)
        sheet.update(required=len(expected), saved_source_matches=len(expected & native_keys), printed=len(marks),
                     printed_here=len(sheet["viewport_review"]["locations"]), missing=missing, marks=marks,
                     unclassified=pending, no_required_reason=empty, unexplained_phases=unexplained,
                     verified=bool(source_bound and not unassigned and (view not in views or view in scope_complete)
                                   and not missing and not pending and not unexplained
                                   and (view not in text_review or text_review[view]["verified"])))
    return {"audit":"issued_dimensions", "viewport_policy":"one_complete_viewport", "phase":phase,
            "drawing_sha256":version, "sheets":{v:r for v,r in sheets.items() if v in views},
            "peer_sheets":{v:r for v,r in sheets.items() if v not in views},
            "source_worklist_verified":source_bound, "source_worklist":source_proof,
            "viewport_inventory":viewport_ref, "unassigned_intervals":sorted(unassigned),
            "unique_complete_annotations":len({(m["handle"],m["component"]) for m in unique.values()}),
            "layout_observations":layout_cuts, "verified":all(sheets[v]["verified"] for v in views),
            **({"dimension_text_review":text_review} if text_review else {})}
