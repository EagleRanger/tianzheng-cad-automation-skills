"""Read-only viewport checks shared by first assembly and independent review.
World coordinates are model units. Width and Height are paper mm, CustomScale
is mm per model unit, and TwistAngle is the native viewport twist in radians.
"""
import argparse
import json
import math
from pathlib import Path


def numbers(seq, count):
    if not isinstance(seq, (tuple, list)) or len(seq) != count:
        raise ValueError("invalid geometry")
    if not all(type(x) in (float, int) and math.isfinite(x) for x in seq):
        raise ValueError("non-finite geometry")
    return seq


def camera(page):
    view = page["viewport"]
    x, y = numbers(view["target"][:2], 2)
    width, height, scale, angle = numbers(
        [view[k] for k in ("Width", "Height", "CustomScale", "TwistAngle")], 4)
    if min(width, height, scale) <= 0 or abs(angle) > 2*math.pi + 1e-8:
        raise ValueError("invalid scale, size or twist")
    if view.get("clip") or view.get("perspective"):
        raise ValueError("non-rectangular or perspective view requires native clip")
    ox,oy = numbers(view.get("offset",[0,0]),2)
    c,s = math.cos(angle),math.sin(angle)
    return x+c*ox+s*oy, y-s*ox+c*oy, width/2, height/2, scale, c, s


def relation(cam, bounds):
    """Separating axes of WCS extents and a rectangular viewport, in paper mm."""
    x, y, half_w, half_h, scale, c, s = cam
    a, b, u, v = numbers(bounds, 4)
    if a > u or b > v:
        raise ValueError("inverted object bounds")
    dx, dy = ((a+u)/2-x)*scale, ((b+v)/2-y)*scale
    ex, ey = (u-a)*scale/2, (v-b)*scale/2
    px, py = abs(c*dx-s*dy), abs(s*dx+c*dy)
    c, s = abs(c), abs(s)
    rx, ry = c*ex+s*ey, s*ex+c*ey
    margin = min(half_w-px-rx, half_h-py-ry)
    gap = max(px-half_w-rx, py-half_h-ry, abs(dx)-ex-c*half_w-s*half_h,
              abs(dy)-ey-s*half_w-c*half_h)
    if not math.isfinite(gap+margin):
        raise ValueError("invalid projected bounds")
    return "full" if margin >= -1e-7 else "outside" if gap > 1e-7 else "partial", round(margin, 5)


def covered_path_box(bounds, cameras):
    """Sufficient proof only: the entire WCS envelope is in the window union.
    Never use this for a label, whose complete body must fit in one window.
    """
    a,b,u,v = numbers(bounds,4)
    rects=[]
    for x,y,w,h,scale,c,s in cameras:
        if abs(s)>1e-12:
            continue  # a rotated window needs a polygon/actual path check
        rects.append((x-w/scale,y-h/scale,x+w/scale,y+h/scale))
    if not rects:
        return False
    # Test closed interval coverage in every vertical slab, including zero-width lines.
    xs=sorted({a,u,*(t for r in rects for t in (r[0],r[2]) if a<t<u)})
    for lo,hi in zip(xs, xs[1:] or xs):
        intervals=sorted((r[1],r[3]) for r in rects if r[0]<=lo and r[2]>=hi)
        start=b
        covered=False
        for y0,y1 in intervals:
            if y0>start:
                break
            if y1>=v:
                covered=True
                break
            start=max(start,y1)
        if not covered:
            return False
    return True


def audit(job, expected_codes=None):
    """An object needs one complete eligible window. Never pool different roles."""
    pages, views, found = {}, {}, set()
    issues, pending, results = [], [], []
    def issue(bucket, code, reason, **kw):
        bucket.append(dict(code=code, reason=reason, **kw))

    if job.get("stage") not in ("plan","reopen"):
        raise ValueError("stage must be plan or reopen")
    for p in job["pages"]:
        code = p["code"]
        if not isinstance(code, str) or not code.strip() or code in pages:
            raise ValueError("empty or duplicate sheet code")
        pages[code] = p
        if not all(isinstance(p.get(k),str) and p[k].strip() for k in ("zone", "family")):
            issue(pending,code,"missing_role_or_zone")
            continue
        try:
            views[code] = camera(p)
        except (KeyError, ValueError, TypeError, IndexError) as err:
            issue(pending,code,"missing_or_unsupported_view",detail=str(err))
            continue
        if job["stage"]=="reopen" and p["viewport"].get("Locked") is not True:
            issue(issues if p["viewport"].get("Locked") is False else pending,code,"unverified_view_lock")
        for field in ("titleOK","scaleOK","frozenOK","targetOK","frameOK","stampOK","plotOK"):
            if field in p and p[field] is not True:
                issue(issues if p[field] is False else pending,code,field)
        required = p.get("required_roles", [])
        if not isinstance(required,list) or not all(isinstance(x,str) and x.strip() for x in required):
            raise ValueError("invalid required roles")
        for role in required:
            # False means measured missing. Absent observations require review.
            value = p.get("observed_roles",{}).get(role)
            if value is not True:
                issue(issues if value is False else pending,code,"sheet_content",role=role)
        if p.get("view_changed") and p.get("reprojected") is not True:
            issue(pending,code,"reproject_frames_and_paper_index")
        for obj in p.get("objects",[]):
            if obj.get("contained") is False:
                issue(issues,code,"paper_object_clipped",handle=obj.get("target"))
    if not pages:
        raise ValueError("empty page inventory")
    if expected_codes is not None:
        for code in sorted(set(expected_codes)-pages.keys()):
            issue(pending,code,"page_not_supplied")
        for code in sorted(pages.keys()-set(expected_codes)):
            issue(issues,code,"unbound_page")
    for row in job.get("required",[]):
        code, obj = row["sheet"], row["object"]
        handle = obj["handle"]
        if code not in pages or not isinstance(handle,str) or not handle.strip():
            raise ValueError("object without sheet or handle")
        page = pages[code]
        group = row.get("eligible", [code])
        if not isinstance(group,list) or code not in group or len(set(group))!=len(group):
            raise ValueError("invalid eligible windows")
        signature = tuple(page.get(k) for k in ("model","zone","family"))
        key = (signature,handle.upper(),tuple(sorted(group)))
        if key in found:
            raise ValueError("duplicated object responsibility")
        found.add(key)
        states, unclear = {}, False
        for sheet in group:
            other = pages.get(sheet)
            if other is None or tuple(other.get(k) for k in ("model","zone","family")) != signature:
                issue(issues,code,"wrong_sheet_group",handle=handle,other=sheet)
                unclear=True
                continue
            if sheet not in views or "frozen" not in other or not obj.get("layer"):
                issue(pending,code,"missing_visibility_or_geometry",handle=handle,other=sheet)
                unclear=True
                continue
            layers = other["frozen"]
            if not isinstance(layers,list) or not all(isinstance(s,str) for s in layers):
                raise ValueError("invalid frozen layer list")
            if obj["layer"].casefold() in {s.casefold() for s in layers} or obj.get("visible") is False:
                states[sheet] = ("hidden", None)
            else:
                states[sheet] = relation(views[sheet],obj["box"])
        visible = [k for k,v in states.items() if v[0]=="full"]
        partial = [k for k,v in states.items() if v[0]=="partial"]
        results.append(dict(code=code,handle=handle,windows=states,complete=visible,fragments=partial))
        if not visible and not unclear:
            if (partial and row.get("role")=="continuous_path"
                    and obj.get("type") in ("AcDbPolyline","AcDbLine","AcDbArc")
                    and covered_path_box(obj["box"],[views[k] for k in partial])):
                results[-1]["union_covers_envelope"]=True
            elif partial:
                issue(pending,code,"partial_only_check_actual_ink_or_long_line",handle=handle)
            else:
                issue(issues,code,"outside_or_hidden_in_all",handle=handle)
    if not results:
        issue(pending,None,"missing_object_inventory")
    return dict(status="REVISE" if issues else "NEEDS_REVIEW" if pending else "CHECKED_SCOPE",
                page_count=len(pages), object_count=len(results), issues=issues, pending=pending,
                objects=results, executed=False, visual_acceptance=False, grants_runtime_authority=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job",type=Path,required=True)
    a=parser.parse_args()
    try:
        spec=json.loads(a.job.read_bytes())
        report=audit(spec,spec.get("expected_codes"))
    except (KeyError,ValueError,TypeError,AttributeError,OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report,ensure_ascii=False))
    return 2 if report["issues"] else 0


if __name__=="__main__":
    raise SystemExit(main())
