"""Screen finite dimension strokes under labels on native, unrotated millimetre plots.
Only the matched line is tested here. Do not certify a drawing from this signal.
"""
import hashlib
import math
import re
from pathlib import Path

import fitz
import numpy as np


def _segments(item):
    kind, *pts = item
    if kind == "l":
        return [pts]
    if kind != "c":
        return []
    a, b, c, d = np.asarray([list(p) for p in pts])
    # A short arc at the tip can be an independent cubic in the plot.
    # Keep its chords above the line filter, without coarsening long curves.
    steps=max(1,min(16,int(np.linalg.norm(d-a)*(25.4/72)/.12)))
    t = np.linspace(0., 1., steps+1)[:, None]
    curve = (1-t)**3*a + 3*(1-t)**2*t*b + 3*(1-t)*t**2*c + t**3*d
    return zip(curve, curve[1:])


def _ink(page):
    from road_ink_screen import paths_mm
    paths=paths_mm(page,_segments)
    if not paths:
        raise ValueError("本页没有可核的黑色矢量笔画")
    strokes=np.concatenate([xy for _,xy,_ in paths])
    return strokes[:,0],strokes[:,1],paths


def _gaps(stations, length):
    # Ignore plot tessellation seams in paper mm. Never extend beyond the
    # measured segment or join together evidence from two different views.
    right = 0.
    gaps = []
    for u, v in sorted(stations):
        if v <= 0 or u >= length:
            continue
        if u - right > .33:
            gaps.append((right, u))
        right = max(right, min(v, length))
    if length - right > .33:
        gaps.append((right, length))
    return gaps


def _inspect(obj, project, scale, text, p, q, lengths):
    geom = obj["angle"] or obj["linear"]
    a, b = project(geom["first"]), project(geom["last"])
    x, y, X, Y = text["b"]
    t = project(((x + X) / 2, (y + Y) / 2))
    theta = text["Rotation"]
    width = scale * (abs(math.cos(theta))*(X-x) + abs(math.sin(theta))*(Y-y)
                     - abs(math.sin(2*theta))*text.get("Height",text.get("height")))
    if width <= 0 or not math.isfinite(width):
        raise ValueError("需核实际文本宽度")
    if obj["angle"]:
        c = project(geom["center"])
        arc = project(geom["arc"])
        r = np.linalg.norm(arc - c)
        start = math.atan2(*(a-c)[::-1])

        def angle(point):
            d = point - c
            return (np.arctan2(d[..., 1], d[..., 0]) - start + math.pi) % (2*math.pi) - math.pi

        sweep = angle(b)
        if r <= 0 or abs(abs(sweep)-geom["Measurement"]) > 1e-6:
            raise ValueError("需核实际弧段方向和量值")
        length = abs(sweep)*r
        guide = r-np.linalg.norm(a-c)
        anchor = np.linalg.norm(t-c)-np.linalg.norm(a-c)

        def station(point):
            return angle(point) * np.sign(sweep) * r

        def offset(point):
            return np.linalg.norm(point-c, axis=-1) - r

        normal_dot = ((q-p)*((p+q)*.5-c)).sum(axis=1)/r
    else:
        length = np.linalg.norm(b-a)
        if not length > 0 or obj["rx"] != "AcDbAlignedDimension":
            raise ValueError("仅支持实长直尺")
        axis = (b-a)/length
        normal = np.array([-axis[1], axis[0]])
        guide = project(geom["guide"])
        anchor = (t-a) @ normal
        signed_guide = (guide-a) @ normal

        def station(point):
            return (point-a) @ axis

        guide_point=guide
        def offset(point):
            return (point-guide_point) @ normal

        normal_dot = (q-p) @ normal
        guide = signed_guide

    good = ((abs(offset(p)) < .165) & (abs(offset(q)) < .165)
            & (abs(normal_dot) < lengths*.075) & (lengths > .07))
    intervals = np.sort(np.column_stack((station(p[good]), station(q[good]))), axis=1)
    gaps = _gaps(intervals.tolist(), length)
    middle = station(t)
    if not (length > 0 and middle + width/2 > 0 and middle - width/2 < length):
        raise ValueError("外置文字需另核")
    # End clipping isn't an internal text slot. A second complete viewport can
    # cover clipped ends but cannot excuse a genuine break under this label.
    cut = max((min(v, middle+width/2)-max(u, middle-width/2)
               for u, v in gaps if u > 0 and v < length), default=0.)
    crossed = bool(guide*anchor < 0 and min(abs(guide),abs(anchor))>.01)
    return ("gap" if cut > 0 else "partial" if gaps else "continuous"), round(max(cut, 0.), 3), crossed


def screen(native, proof, root, handles=(), *, spacing=None):
    views, plots, pages = native["view"], native["plots"], proof["pages"]
    by_code = {page["code"]: page for page in pages}
    if (native["status"] != "READ" or not proof["status"].startswith("PLOTTED")
            or not views or len(views) != len(plots) or len(plots) != len(pages)
            or len(by_code) != len(pages) or set(by_code) != {s["code"] for s in plots}):
        raise ValueError("需同版重开、图号、视口和完整实印回执")
    wanted = {x.upper() for x in handles}
    from radius_text_spacing import project_reference,target
    scoped=project_reference(root,by_code)
    if scoped:
        if spacing and any(target(spacing.get(c,spacing))["target_gap_mm"]+1e-6<target(scoped)["target_gap_mm"] for c in by_code):
            raise ValueError("实印校准低于本项目当前净距，核对本版依据")
        spacing=spacing or scoped
    seen, complete, broken, pending = set(), set(), [], []
    from road_chain_layout import native_guide_joints, group_guide_reviews, arc_text_review
    arc_review=[]
    from road_ink_screen import real_edge_contacts,angular_binding,linear_binding
    sources, joins, ink_review, crossed_axis = {}, {}, {}, []
    for view, sheet in zip(views, plots):
        code = sheet["code"]
        entry = by_code[code]
        window = sheet["window"]
        x, y, X, Y = window
        bounds = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", str(entry["window"]))]
        scale = view["CustomScale"]
        if (not view["On"] or view["dir"] != [0,0,1]
                or scale <= 0 or entry["ratio"] != 1 or entry["units"] != "Millimeters"
                or entry["type"] != "Window" or entry["origin"] != "(0,0)" or bounds != window):
            raise ValueError(f"{code} 非适用的正投影原比例出图窗")
        base = np.array([view["paper"][0]-x, Y-view["paper"][1]])
        half = np.array([view["Width"], view["Height"]]) / 2
        if np.any(base < 0) or np.any(base > [X-x,Y-y]):
            raise ValueError(f"{code} 视口不对应当前出图窗")

        import grid_projection
        project=grid_projection.pdf(view,window)

        file = Path(root) / entry["file"]
        blob = file.read_bytes()
        digest = hashlib.sha256(blob).hexdigest()
        if (len(blob) != entry["bytes"] or (entry.get("sha256") and entry["sha256"].lower() != digest)
                or digest in sources.values()):
            raise ValueError(f"{code} 实印文件变化或重复")
        sources[code] = digest
        with fitz.open(stream=blob, filetype="pdf") as doc:
            if len(doc) != 1 or doc[0].rotation or max(abs(b-mm*72/25.4)
                    for b, mm in zip(doc[0].rect[2:], (X-x,Y-y))) > .51:
                raise ValueError(f"{code} 页数、旋转或纸面比例变化")
            drawings = doc[0].get_drawings()
            p, q, paths = _ink(drawings)
        lengths = np.linalg.norm(q-p,axis=1)
        local, shown = set(), set()
        for obj in native["annotations"]:
            h = obj["h"].upper()
            if (obj.get("Visible") and obj.get("IsPlottable") and not obj.get("IsFrozen") and
                    not obj.get("IsOff") and obj["Layer"] not in view["frozen"] and
                    any(obj.get(t) for t in ("angle","linear","tradius","ncoord"))):
                for tx in obj.get("tt") or []:
                    l,b,r,t=tx["b"]
                    if np.all(abs(project(((l+r)*.5,(b+t)*.5))-base)<=half):
                        shown.add(h)
                        break
            if (not (obj.get("angle") or obj.get("linear"))
                    or not obj["Visible"] or obj["IsOff"] or obj["IsFrozen"]
                    or not obj["IsPlottable"] or obj["Layer"] in view["frozen"]):
                continue
            if len(obj.get("tt") or []) != 1:
                if not wanted or h in wanted:
                    pending.append([code, h, "需补单串实际字形"])
                continue
            tx = obj["tt"][0]
            left, bottom, right, top = tx["b"]
            if np.any(abs(project(((left+right)/2,(bottom+top)/2))-base) > half):
                continue
            local.add(h)
            if wanted and h not in wanted:
                continue
            seen.add(h)
            try:
                angle=obj.get('angle')
                geom=angle or obj.get('linear')
                if geom and geom.get('first') and geom.get('last'):
                    hgt=tx.get("height",tx.get("Height"))
                    if not hgt:
                        pending.append([code,h,"缺实际尺寸字高"])
                    else:
                        centre=[(left+right)/2,(bottom+top)/2]
                        args=[geom["first"],geom["last"]]+([geom["center"],geom["arc"]] if angle else [geom["guide"]])
                        check=(angular_binding if angle else linear_binding)(
                            *args,centre,hgt,reference=geom.get("reference_normal"),label=tx.get("s"))
                        if not check["inside"]:
                            pending.append([code,h,"尺寸字偏离本体上下居中母样位",check])
                state, gap, crossed = _inspect(obj, project, scale, tx, p, q, lengths)
                if crossed:
                    crossed_axis.append(dict(sheet=code,handle=h,text=tx["s"]))
            except ValueError as exc:
                pending.append([code, h, str(exc)])
                continue
            if state == "continuous":
                complete.add(h)
            elif state == "gap":
                broken.append(dict(sheet=code, handle=h, text=tx["s"], under_text_mm=gap))
        calibration=None
        if spacing:
            from radius_text_spacing import target
            calibration=target(spacing[code] if code in spacing else spacing)
        paper = real_edge_contacts(native,view,project,paths,shown,calibration,drawings)
        if calibration:paper["spacing_reference"]=calibration
        # Keep the printed object set for source-to-paper reconciliation.
        # Never replace visual review with a count of matched glyphs.
        paper["text_handles"] = sorted(paper.pop("paths"))
        ink_review[code] = paper
        # Bind the full visible run even when only a single handle is under
        # review. Apply the requested scope to the findings, not the geometry.
        pairs = native_guide_joints(native, local, scale)
        arc_review.extend(dict(sheet=code,**v) for v in
                          arc_text_review(native,pairs,project.twist,focus=wanted))
        if wanted:
            pairs=[p for p in pairs if wanted.intersection(p["handles"])]
        joins[code] = dict(checked=len(pairs), review=[joint for joint in pairs if joint["check_alignment"]])
    missing = sorted((wanted | seen) - complete)
    status = ("OPEN_UNDER_TEXT" if broken else "TARGETED_READ_NEEDED"
              if not seen or pending or missing else "LINE_SCREEN_CLEAR")
    # A line can be continuous while the next dimension starts on the
    # wrong side. Keep these outcomes separate even on the same sheet.
    alignment_status = ("CHECK_GUIDE_ALIGNMENT" if any(v["review"] for v in joins.values())
                        else "JOINTS_ALIGNED" if any(v["checked"] for v in joins.values())
                        else "NO_BOUND_PAIR")
    overall = alignment_status if status=="LINE_SCREEN_CLEAR" and alignment_status=="CHECK_GUIDE_ALIGNMENT" else status
    affected = [m for page in ink_review.values() for key in ("contacts","leader_contacts","printed_ends","spacing")
                for m in page[key] if not wanted or m["handle"] in wanted or m.get("other") in wanted]
    # Keep a targeted commission local, but never silently lose same-sheet evidence.
    other_contacts=[dict(hit,sheet=code) for code,page in ink_review.items()
                    for key in ("contacts","leader_contacts","printed_ends","spacing")
                    for hit in page[key] if wanted and hit["handle"] not in wanted and hit.get("other") not in wanted]
    missing_ink = sorted({h for page in ink_review.values() for h in page["needs_ink"] if not wanted or h in wanted})
    if status=="LINE_SCREEN_CLEAR" and (affected or missing_ink or crossed_axis):
        overall="CHECK_TEXT_INK"
    ends=[dict(row,sheet=code) for code,page in ink_review.items()
          for row in page.get("radius_end_offsets",[]) if not wanted or row['handle'] in wanted]
    from dimension_tick_contact import audit as audit_tips
    rows=[row for row in native['annotations'] if row['h'].upper() in seen and row.get("angle")]
    tick_report=audit_tips(dict(annotations=rows))
    if rows and tick_report["open_handles"]:
        overall="CHECK_ANGULAR_ENDS"
    # A permitted collision-driven side choice stays a review note. A
    # 180-degree reading reversal is not detected by the modulo-pi tangent test.
    if overall=="LINE_SCREEN_CLEAR" and any(r['reading_reversal'] or r['isolated_side'] for r in arc_review):
        overall="CHECK_ARC_READING"
    # Older point-only exports cannot prove the displayed marker. Do not
    # infer a broken slash on a different, intentionally used arrow type.
    self_check=dict(technical_findings=len(affected)+len(broken)+len(crossed_axis)+len(tick_report["open_handles"]),
                    unverified=len(pending)+len(missing_ink)+len(missing),
                    same_sheet_followup=len(other_contacts),alignment_review=len(group_guide_reviews(joins)),
                    arc_reading_review=len(arc_review), owner="execution",visual_acceptance=False)
    return dict(status=overall, line_status=status, alignment_status=alignment_status,angular_ends=tick_report,
                arc_reading_review=arc_review, execution_self_check=self_check,
                scope="selected" if wanted else "all_visible",selected_handles=sorted(wanted),
                same_sheet_followup=other_contacts,whole_sheet_review_required=bool(other_contacts),
                radius_end_offsets=ends,
                ink_review=ink_review, affected_contacts=affected, missing_text_ink=missing_ink,
                text_across_source=crossed_axis,
                observed=len(seen), continuous_in_a_view=len(complete),
                gaps=broken, missing_complete_view=missing, pending=pending,
                guide_joints=joins, unique_review_joints=group_guide_reviews(joins),
                pdf_sha256=sources, visual_acceptance=False)
