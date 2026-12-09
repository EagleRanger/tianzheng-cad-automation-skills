"""Select setting-out controls and check native WCS/printed axes; no drawing writes."""
import argparse
from itertools import combinations
import json
import math
from pathlib import Path


DESIGN_ROLES = {"road_endpoint", "road_intersection", "road_setting_out_turn",
                "paving_boundary_intersection", "assigned_grid_point", "construction_corner",
                "independent_reference"}


def xy(p):
    if len(p)<2 or not all(math.isfinite(v) for v in p[:2]):
        raise ValueError("Finite WCS coordinates required")
    return tuple(p[:2])


def endpoint_pairs(roads, tolerance):
    """Use actual end coordinates. Contact in XY alone does not establish level or role."""
    if tolerance < 0 or not math.isfinite(tolerance):
        raise ValueError("Invalid source precision")
    ends=[]
    for road in roads:
        if road["closed"] or len(road["vs"])<2:
            continue
        for end,vertex in (("start",road["vs"][0]),("end",road["vs"][-1])):
            ends.append((road["h"],end,xy((vertex["x"],vertex["y"]))))
    for a,b in combinations(ends,2):
        if a[0]!=b[0] and math.dist(a[2],b[2])<=tolerance:
            yield dict(type="native_endpoint_contact",source=[a[0],b[0]],ends=[a[1],b[1]],
                       point=list(a[2]),other_point=list(b[2]))


def vertex_turn(vertices, index):
    """Absolute turn in radians using both native bulges at an interior seam."""
    if not 0<index<len(vertices)-1:
        raise ValueError("Interior vertex required")
    a,b,c=vertices[index-1:index+2]
    p,q,r=[xy((v["x"],v["y"])) for v in (a,b,c)]
    if p==q or q==r:
        raise ValueError("Degenerate vertex")
    incoming=math.atan2(q[1]-p[1],q[0]-p[0])+2*math.atan(a["bulge"])
    outgoing=math.atan2(r[1]-q[1],r[0]-q[0])-2*math.atan(b["bulge"])
    return abs(math.remainder(outgoing-incoming,2*math.pi))


def qualify(item):
    """Setting-out purpose comes from the project and actual sheet, never from hit distance."""
    if item.get("role") in DESIGN_ROLES and item.get("source") and item.get("role_evidence") and item.get("view") and item.get("source_verified") is True:
        return "qualified"
    if item.get("type") in ("native_endpoint_contact","native_endpoint_on_axis","axis_endpoint","axis_cross_approx"):
        return "check_route_role"
    return "requires_independent_purpose"


def rank_candidates(rows):
    order={"qualified":0,"check_route_role":1,"requires_independent_purpose":2}
    geometry={"native_endpoint_contact":0,"native_endpoint_on_axis":0,"axis_cross_approx":1,"axis_endpoint":2}
    rows=[dict(row,selection=qualify(row)) for row in rows]
    return sorted(rows,key=lambda r:(order[r["selection"]],geometry.get(r["type"],3),r["distance"]))


def assess(target, cross, x_value, y_value, axis_order, tolerance):
    """Coordinates and displayed properties use units of the identified drawing."""
    if qualify(target)!="qualified":
        return {"action":"resolve_control_preserve_existing"}
    if axis_order not in ("XY","YX") or not math.isfinite(tolerance) or tolerance<0:
        raise ValueError("Confirmed axis mapping and tolerance required")
    point=xy(target["point"])
    if cross is None or x_value is None or y_value is None:
        return {"action":"read_native_cross_and_axes"}
    delta=math.dist(xy(cross),point)
    expected=point if axis_order=="XY" else point[::-1]
    values=xy((x_value,y_value))
    error=max(abs(a-b) for a,b in zip(values,expected))
    action="true_point_update" if delta>tolerance or error>tolerance else "keep"
    return dict(action=action,world_xy=point,expected_axes=expected,cross_error=delta,axis_error=error,
                display_only_allowed=action=="keep")


def saved_control_audit(binding, record):
    """Check the same saved version, handle, engineering control and native cross/readout."""
    version=binding["drawing_sha256"]
    if (not isinstance(version,str) or len(version)!=64 or any(c not in "0123456789abcdef" for c in version.lower())
            or version!=record.get("drawing_sha256") or record.get("handle")!=binding["handle"]
            or record.get("rxclass")!="TDbSymbCoord" or binding["target"].get("view")!=record.get("view")):
        return {"action":"read_same_saved_native_object"}
    result=assess(binding["target"],record.get("cross"),record.get("x_value"),record.get("y_value"),
                  binding["axis_order"],binding["tolerance"])
    if result["action"]=="keep" and record.get("printed_axes") is not None:
        digits=binding["precision"]
        expected=[format(x,"."+str(digits)+"f") for x in result["expected_axes"]]
        if list(record["printed_axes"])!=expected:
            result.update(action="check_printed_axes",display_only_allowed=False)
    result["visual_review_needed"]=True
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",type=Path,help="JSON list of assess arguments, bound by the consumer to the saved DWG")
    parser.add_argument("--saved",action="store_true",help="Input rows contain binding and record from same saved drawing")
    args=parser.parse_args()
    print(json.dumps([(saved_control_audit if args.saved else assess)(**row) for row in json.loads(args.input.read_bytes())],ensure_ascii=False))
