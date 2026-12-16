"""Read-only, dependency-free tree-chain checks; never opens or writes CAD.

The caller supplies verified world-space symbol centres, independently sourced
expected quantities (never len of the tested members), and project tolerances.
This validates those inputs, not their provenance or full visual layout.
"""
from __future__ import annotations

from groundcover_quantities import audit_groundcover

import argparse
import copy
import hashlib
import json
import math
import re
from pathlib import Path
from collections import defaultdict

RULESET = "tree-coverage-and-leader-joins-20261209"
CENTER_BASES = {
    "native_symbol_center",
    "validated_block_basepoint",
    "transformed_native_crown_center",
}


def _point(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError("Expected a world-XY pair")
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in value):
        raise ValueError("Non-numeric coordinate")
    if not all(math.isfinite(x) for x in value):
        raise ValueError("Non-finite coordinate")
    return tuple(value)


def _interior_angle(a, vertex, b):
    ux, uy = a[0] - vertex[0], a[1] - vertex[1]
    vx, vy = b[0] - vertex[0], b[1] - vertex[1]
    return math.degrees(math.atan2(abs(ux * vy - uy * vx), ux * vx + uy * vy))


def audit_external(chain, external, tolerance, angle_tolerance=0.0, allowed_elbows=None):
    """Measure the outward leader and its join, keeping interior chain geometry out of the test."""
    errors = []
    if not 2 <= len(external) <= 4:
        return {"errors": errors, "holds": ["UNSUPPORTED_EXTERNAL_TOPOLOGY"]}
    anchor = external[0]
    head = math.dist(anchor, chain[0]) <= tolerance
    tail = math.dist(anchor, chain[-1]) <= tolerance
    if not (head or tail):
        errors.append("EXTERNAL_ANCHOR_NOT_GROUP_ENDPOINT")
    if any(math.dist(a, b) <= tolerance for a, b in zip(external, external[1:])):
        return {"errors": errors + ["DEGENERATE_EXTERNAL"], "holds": []}
    elbow_angles = [_interior_angle(a, vertex, b) for a, vertex, b
                    in zip(external, external[1:], external[2:])]
    if any(angle < 90.0 - 1e-7 for angle in elbow_angles):
        errors.append("ACUTE_EXTERNAL_ELBOW")
    if allowed_elbows is not None and any(not any(abs(angle - allowed) <= angle_tolerance
                                                  for allowed in allowed_elbows)
                                          for angle in elbow_angles):
        errors.append("EXTERNAL_ELBOW_NOT_PERMITTED")
    result = {"errors": errors, "holds": [], "external_elbow_degrees": elbow_angles}
    if len(elbow_angles) == 1:
        result["actual_elbow_degrees"] = elbow_angles[0]
    if len(chain) > 1 and (head or tail):
        neighbour = chain[1] if head else chain[-2]
        if math.dist(anchor, neighbour) <= tolerance:
            errors.append("DEGENERATE_CHAIN_LEADER_JOIN")
        else:
            angle = _interior_angle(neighbour, anchor, external[1])
            result["chain_leader_join_degrees"] = angle
            if angle < 90.0 - 1e-7:
                errors.append("ACUTE_CHAIN_LEADER_JOIN")
    return result


def audit_group(row, geometry_tolerance, angle_tolerance_degrees, allowed_elbow_degrees):
    errors, holds = [], []
    result = {"id": row.get("id"), "status": "HOLD", "errors": errors, "holds": holds}
    if row.get("status") == "hold":
        holds.append(row.get("reason") or "UNSPECIFIED_LOCAL_HOLD")
        return result
    if not row.get("id"):
        errors.append("MISSING_GROUP_ID")
    try:
        members = row["members"]
        if not isinstance(members, list) or not members:
            raise ValueError("No members")
        ids = [m["id"] for m in members]
        if any(not isinstance(x, str) or not x for x in ids) or len(set(ids)) != len(ids):
            errors.append("DUPLICATE_OR_INVALID_MEMBER_ID")
        centres = [_point(m["center"]) for m in members]
        if any(m.get("center_basis") not in CENTER_BASES for m in members):
            holds.append("UNVERIFIED_SYMBOL_CENTER_BASIS")
        chain = [_point(p) for p in row["chain"]]
        external = [_point(p) for p in row["external"]]
        if not chain:
            raise ValueError("Empty chain")
    except (KeyError, TypeError, ValueError) as exc:
        errors.append("MALFORMED_GEOMETRY:" + str(exc))
        result["status"] = "FAIL"
        return result
    quantity = row.get("quantity")
    if quantity is None:
        holds.append("GROUP_QUANTITY_UNRESOLVED")
    elif isinstance(quantity, bool) or not isinstance(quantity, int) or quantity != len(ids):
        errors.append("QUANTITY_MEMBER_MISMATCH")

    # Resolve every actual vertex to a unique verified member centre. A point
    # inside a canopy or a bbox is not a centre, nor an excuse for extra tails.
    assignments = []
    for i, point in enumerate(chain):
        hits = [j for j, centre in enumerate(centres)
                if math.dist(point, centre) <= geometry_tolerance]
        if not hits:
            errors.append(f"CHAIN_VERTEX_NOT_MEMBER_CENTER:{i}")
        elif len(hits) != 1:
            holds.append(f"AMBIGUOUS_MEMBER_CENTER:{i}")
        else:
            assignments.append(hits[0])
    if len(assignments) != len(set(assignments)):
        errors.append("REPEATED_MEMBER_IN_CHAIN")
    for i in range(len(members)):
        if i not in assignments:
            errors.append("MEMBER_CENTER_MISSING:" + str(ids[i]))
    if len(chain) != len(members):
        errors.append("CHAIN_VERTEX_MEMBER_COUNT_MISMATCH")

    from tree_turns import turn_check
    exterior = turn_check(chain,external,row.get("text_rotation",0.0),geometry_tolerance,
                          allowed_elbow_degrees,angle_tolerance_degrees)
    if len(external)>=3 and len(exterior.get("effective_path",[]))==2 and "BEARING_NOT_ON_LABEL_BASELINE" in exterior["errors"]:
        errors.append("DEGENERATE_EXTERNAL")
    errors.extend(exterior.pop("errors"))
    holds.extend(exterior.pop("holds"))
    result.update(exterior)
    result["status"] = "FAIL" if errors else "HOLD" if holds else "PASS"
    return result


def audit_bindings(bindings):
    """Verify an existing receipt once per revision; does not prove invocation."""
    issues = []
    for item in bindings:
        path = Path(item["path"])
        expected = item.get("sha256", "").lower()
        if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
            issues.append({"path": str(path), "error": "INVALID_EXPECTED_HASH"})
            continue
        if not path.is_file():
            issues.append({"path": str(path), "error": "BINDING_FILE_MISSING"})
            continue
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            issues.append({"path": str(path), "error": "BINDING_HASH_CHANGED",
                           "expected": expected, "actual": digest.hexdigest()})
    return issues


def source_memberships(sources):
    """Physical group IDs belong to verified source groups, not hatch IDs or viewports."""
    groups, membership = {}, {}
    for src in sources:
        gid = src["id"]
        if not gid or gid in groups:
            raise ValueError("Duplicate or absent physical group ID")
        ids = src["member_ids"]
        if (not isinstance(ids, list) or not ids or len(set(ids)) != len(ids)
                or any(not isinstance(i, str) or not i.strip() for i in ids)):
            raise ValueError("Invalid members in physical group " + gid)
        if not src.get("species") or not src.get("basis"):
            raise ValueError("Missing species or physical grouping evidence: " + gid)
        for i in ids:
            if i in membership:
                raise ValueError("Conflicting source ownership of tree " + i)
            membership[i] = gid
        groups[gid] = src
    return groups, membership


def plan_members(sources, trees):
    """Plan membership first. Missing/unproven members stay local; no group-size or sheet cap."""
    physical, _ = source_memberships(sources)
    lookup = {}
    for tree in trees:
        if tree["id"] in lookup:
            raise ValueError("Duplicate inventory tree: " + tree["id"])
        lookup[tree["id"]] = tree
    result = []
    for gid, src in physical.items():
        missing = [i for i in src["member_ids"] if i not in lookup]
        wrong = [i for i in src["member_ids"] if i in lookup and lookup[i].get("species") != src["species"]]
        result.append({"id":gid, "species":src["species"], "basis":src["basis"],
                       "quantity":len(src["member_ids"]), "members":[copy.deepcopy(lookup[i]) for i in src["member_ids"] if i in lookup],
                       "missing":missing, "wrong_species":wrong, "membership_ready":not missing and not wrong})
    return result


def membership_issues(sources, rows):
    physical, member_owner = source_memberships(sources)
    by_source = defaultdict(list)
    issues = defaultdict(list)
    for row in rows:
        ids = {m["id"] for m in row.get("members", [])}
        gid = row.get("physical_group", row["id"])
        if gid not in physical:
            issues[row["id"]].append("UNCONFIRMED_PHYSICAL_GROUP")
        else:
            by_source[gid].append(row["id"])
            src = physical[gid]
            if set(src["member_ids"]) != ids or row.get("quantity") != len(src["member_ids"]):
                issues[row["id"]].append("PHYSICAL_MEMBER_SET_MISMATCH")
            if row.get("species") != src["species"] or any(m.get("species",src["species"]) != src["species"] for m in row.get("members",[])):
                issues[row["id"]].append("SOURCE_SPECIES_MISMATCH")
        if any(i not in member_owner or member_owner[i] != gid for i in ids):
            issues[row["id"]].append("WRONG_OR_UNBOUND_SOURCE_MEMBER")
    for gid, represented in by_source.items():
        if len(represented)>1:
            for rid in represented:
                issues[rid].append("PHYSICAL_GROUP_SPLIT")
    return issues, sorted(physical.keys()-by_source.keys())


def audit_member_coverage(plan, rows, tolerance):
    """Compare planned and drawn membership to the independently enumerated physical trees."""
    source_ids = {i for source in plan["source_groups"] for i in source["member_ids"]}
    inventory_rows = plan.get("tree_inventory")
    has_inventory = isinstance(inventory_rows, list) and bool(plan.get("tree_inventory_basis"))
    inventory = {}
    for tree in inventory_rows or []:
        member = tree["id"]
        if not isinstance(member, str) or not member.strip() or member in inventory:
            raise ValueError("Inventory requires one stable identity per physical tree")
        inventory[member] = tree
    eligible = set(inventory) if has_inventory else set(plan.get("eligible_member_ids", inventory))
    invalid_centers = sorted(i for i, tree in inventory.items() if tree.get("center_basis") not in CENTER_BASES)
    observed_owners = defaultdict(list)
    issues = defaultdict(list)
    for row in rows:
        group = row["id"]
        for member in row.get("members", []):
            member_id = member.get("id")
            if not isinstance(member_id, str) or not member_id:
                continue
            observed_owners[member_id].append(group)
            if member_id not in inventory:
                if has_inventory:
                    issues[group].append("TREE_NOT_IN_SOURCE_INVENTORY:" + member_id)
                continue
            try:
                centre = _point(inventory[member_id]["center"])
            except (KeyError, ValueError):
                invalid_centers.append(member_id)
                continue
            if member.get("center_basis") not in CENTER_BASES:
                continue
            try:
                if math.dist(_point(member["center"]), centre) > tolerance:
                    issues[group].append("TREE_CENTER_DIFFERS_FROM_SOURCE:" + member_id)
            except (KeyError, ValueError):
                continue  # The native geometry audit already reports the malformed member.
    duplicated = {i: owners for i, owners in sorted(observed_owners.items()) if len(owners) > 1}
    for member, owners in duplicated.items():
        for group in set(owners):
            issues[group].append("DUPLICATE_PHYSICAL_TREE_MEMBER:" + member)
    unassigned = sorted(eligible - source_ids)
    unrepresented = sorted(eligible - observed_owners.keys())
    unexpected = sorted((source_ids | observed_owners.keys()) - eligible) if has_inventory else []
    report = {"status": "UNVERIFIED", "basis": plan.get("tree_inventory_basis"),
              "physical_member_count": len(eligible), "unassigned_member_ids": unassigned,
              "unrepresented_member_ids": unrepresented, "duplicated_member_ids": duplicated,
              "unexpected_member_ids": unexpected, "unverified_center_ids": sorted(set(invalid_centers))}
    if has_inventory:
        report["status"] = "INCOMPLETE" if any((unassigned, unrepresented, duplicated, unexpected, invalid_centers)) else "MATCH"
    return report, issues


def _paper_point(p):
    if len(p)!=2 or any(not math.isfinite(x) for x in p):
        raise ValueError("Invalid paper XY")
    return tuple(p)


def _side(a,b,p):
    return (b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0])


def _point_segment(p,a,b):
    dx,dy=b[0]-a[0],b[1]-a[1]
    length2=dx*dx+dy*dy
    if not length2:
        return math.dist(p,a)
    t=max(0,min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/length2))
    return math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy)


def _distance(a,b,c,d):
    if _side(a,b,c)*_side(a,b,d)<0 and _side(c,d,a)*_side(c,d,b)<0:
        return 0.
    return min(_point_segment(a,c,d),_point_segment(b,c,d),_point_segment(c,a,b),_point_segment(d,a,b))


def _inside(p,poly):
    inside=False
    for a,b in zip(poly,poly[1:]+poly[:1]):
        if (a[1]>p[1])!=(b[1]>p[1]) and p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0]:
            inside=not inside
    return inside


def _element(part):
    kind=part["kind"]
    if kind not in {"text","chain","leader"}:
        raise ValueError("Unknown label component")
    points=[_paper_point(p) for p in part["points"]]
    if len(points)<(3 if kind=="text" else 2):
        raise ValueError("Incomplete label geometry")
    if kind=="text":
        x0,y0=points[0]
        area2=sum((a[0]-x0)*(b[1]-y0)-(b[0]-x0)*(a[1]-y0) for a,b in zip(points,points[1:]+points[:1]))
        if not area2:
            raise ValueError("Empty displayed text footprint")
    elif all(pt==points[0] for pt in points):
        raise ValueError("Empty label stroke")
    width=part.get("stroke",0.)
    if not math.isfinite(width) or width<0:
        raise ValueError("Invalid paper stroke")
    return kind, points, width


def _conflict(a,b,clearance):
    ka,pa,wa=a
    kb,pb,wb=b
    gap=clearance+(wa+wb)/2
    if any(max(p[i] for p in pa)+gap<min(p[i] for p in pb)
           or max(p[i] for p in pb)+gap<min(p[i] for p in pa) for i in (0,1)):
        return False
    if (ka=="text" and _inside(pb[0],pa)) or (kb=="text" and _inside(pa[0],pb)):
        return True
    ea=list(zip(pa,pa[1:]+(pa[:1] if ka=="text" else [])))
    eb=list(zip(pb,pb[1:]+(pb[:1] if kb=="text" else [])))
    return any(_distance(p,q,r,s)<=gap for p,q in ea for r,s in eb)


def _surface_geometry(region):
    role = region["role"]
    if role not in {"road","paving","lawn","open"} or not region.get("id"):
        raise ValueError("Unidentified planting placement surface")
    # One exterior and zero or more holes, already projected to this viewport's paper plane.
    rings = [_element({"kind":"text","points":ring})[1] for ring in region["rings"]]
    if not rings:
        raise ValueError("Missing paper surface rings")
    return role, region["id"], rings


def _surface_relation(part, rings, clearance):
    kind, points, stroke = part
    in_fill = lambda p: _inside(p,rings[0]) and not any(_inside(p,hole) for hole in rings[1:])
    gap = clearance + stroke/2
    outer=rings[0]
    if any(max(p[i] for p in points)+gap < min(q[i] for q in outer)
           or max(q[i] for q in outer)+gap < min(p[i] for p in points) for i in (0,1)):
        return False,False
    edges = list(zip(points, points[1:] + (points[:1] if kind=="text" else [])))
    inside = [in_fill(p) for p in points]
    for ring in rings:
        if any(_distance(a,b,c,d)<=gap for a,b in edges for c,d in zip(ring,ring[1:]+ring[:1])):
            return True,False
        if kind=="text" and _inside(ring[0],points):
            # The footprint encloses a boundary, including a paved island within a lawn.
            return True,False
    return any(inside), all(inside)


def leader_pieces(label):
    """Return real free legs and the supporting segment, omitting the latter only from own-letter tests."""
    legs=[];supports=[]
    for raw in label["parts"]:
        if raw["kind"]!="leader":continue
        _,pts,w=_element(raw)
        role=raw.get("line_role")
        if role=="bearing":
            supports.append(("leader",pts,w))
        elif role=="free":
            legs.append(("leader",pts,w))
        elif len(pts)>2:
            legs.append(("leader",pts[:-1],w));supports.append(("leader",pts[-2:],w))
        elif role=="direct":
            # A qualified straight callout can support its own letters; neighbours still see the entire stroke.
            supports.append(("leader",pts,w))
    return legs,supports


def own_leader_findings(label):
    free,supports=leader_pieces(label)
    ink=[_element(raw) for raw in label["parts"] if raw["kind"]=="text"]
    chains=[_element(raw) for raw in label["parts"] if raw["kind"]=="chain"]
    errors=[]
    if any(_conflict(word,line,0) for word in ink for line in free+chains):
        errors.append("OWN_FREE_LEADER_OR_CHAIN_HITS_TEXT")
    # A tree-chain end and the beginning of its free leader meet deliberately.
    # Skip only that point, not a return along the same segment or a crossing later in the chain.
    if label["family"]=="tree":
        for line in free+supports:
            for a,b in zip(line[1],line[1][1:]):
                for chain in chains:
                    for c,d in zip(chain[1],chain[1][1:]):
                        if _distance(a,b,c,d)>1e-8:continue
                        common=[(u,v,w) for u,v in ((a,b),(b,a)) for q,w in ((c,d),(d,c))
                                if math.dist(u,q)<=1e-8 and min(math.dist(u,chain[1][0]),math.dist(u,chain[1][-1]))<=1e-8]
                        if len(common)==1:
                            u,v,w=common[0]
                            dot=(v[0]-u[0])*(w[0]-u[0])+(v[1]-u[1])*(w[1]-u[1])
                            if abs(_side(u,v,w))>1e-8 or dot<=0:continue
                        return errors+["OWN_LEADER_RECROSSES_TREE_CHAIN"]
    return errors


def audit_views(views, *, groundcover_scope=None, drawing_sha256=None):
    """Check already projected visible components, independently for each actual view."""
    findings, missing, terrain_hits, fixed_hits, placement = [], [], [], [], {}
    seen=set()
    by_id={v["id"]:v for v in views}
    for view in views:
        vid=view["id"]
        if vid in seen or not vid:
            raise ValueError("Duplicate or missing viewport")
        seen.add(vid)
        gap=view["clearance"]
        if not math.isfinite(gap) or gap<0:
            raise ValueError("Invalid paper clearance")
        surface_input=view.get("placement_surfaces") or {}
        surface_known=bool(surface_input.get("basis")) and isinstance(surface_input.get("areas"),list)
        surfaces=[_surface_geometry(area) for area in surface_input["areas"]] if surface_known else []
        fixed_rows=view.get("fixed_annotation_parts", [])
        boundary_rows=[p for p in fixed_rows if p.get("role")=="design_limit"]
        boundary_ids=set(view.get("required_boundary_ids",[]))
        measured={p["id"] for p in boundary_rows if p.get("kind")=="stroke" and len(p.get("points",[]))>=2}
        for boundary in sorted(boundary_ids-measured):
            missing.append([vid,boundary,"REQUIRED_BOUNDARY_STROKE_MISSING"])
        fixed_parts = [(p.get("id"), fixed_element(p)) for p in fixed_rows if p.get("role")!="design_limit"]

        labels={}
        placement[vid]={}
        for item in view["labels"]:
            owner=item["id"]
            if owner in labels:
                raise ValueError("Duplicate label identity in one view")
            parts=item["parts"]
            kinds={p["kind"] for p in parts}
            roles={role for p in parts if p["kind"]=="text" for role in p.get("roles",[])}
            family=item["family"]
            if family not in ("tree","groundcover"):
                raise ValueError("Unknown planting annotation family")
            required={"name","quantity" if family=="tree" else "area"}
            target=view.get("continuations",{}).get(owner)
            if target is not None:
                peer=by_id.get(target,{})
                if (target==vid or family!="tree" or "chain" not in kinds or owner in peer.get("continuations",{})
                        or owner not in peer.get("expected_labels",[]) or not any(other["id"]==owner and other["family"]=="tree" for other in peer.get("labels",[]))):
                    missing.append([vid,owner,"UNVERIFIED_CROSS_SHEET_CONTINUATION"])
            elif not required<=roles or "leader" not in kinds or (family=="tree" and not item.get("single_tree") and "chain" not in kinds):
                missing.append([vid,owner,"INCOMPLETE_DISPLAY_COMPONENTS"])
            labels[owner]=(family,[_element(p) for p in parts])
            if family=="tree" and target is None:
                # Check actual displayed geometry, including unselected neighbouring
                # labels after an edit. The final bearing may be a separate segment.
                from tree_turns import displayed_turns
                evidence=displayed_turns(item)
                for reason in evidence["errors"]+evidence["holds"]:
                    missing.append([vid,owner,reason])
            if family=="groundcover":
                from tree_turns import dual_shelf
                for reason in dual_shelf(item):
                    missing.append([vid,owner,reason])
            for reason in own_leader_findings(item):
                missing.append([vid,owner,reason])
            if boundary_rows and family=="groundcover":
                _,bearings=leader_pieces(item)
                if not bearings:
                    missing.append([vid,owner,"PA_BEARING_NOT_IDENTIFIED"])
                ink=[p for p in labels[owner][1] if p[0]=="text"]+bearings
                for boundary in boundary_rows:
                    if boundary.get("kind")!="stroke":
                        raise ValueError("范围线需提供实显有限线段")
                    for piece in ink:
                        if _conflict(piece,fixed_element(boundary),gap):
                            fixed_hits.append(dict(view=vid,label=owner,part="bearing" if piece[0]=="leader" else "text",
                                                   fixed_id=boundary["id"]))
            elif boundary_rows:
                for boundary in boundary_rows:
                    for piece in labels[owner][1]:
                        if _conflict(piece,fixed_element(boundary),gap):
                            fixed_hits.append(dict(view=vid,label=owner,part=piece[0],fixed_id=boundary["id"]))
            for fixed_id, fixed in fixed_parts:
                for part in labels[owner][1]:
                    if _conflict(part, fixed, gap):
                        fixed_hits.append(dict(view=vid, label=owner, part=part[0], fixed_id=fixed_id))
            display=[part for part in labels[owner][1] if part[0]=="text"]
            if display and not surface_known:
                missing.append([vid,owner,"ROAD_PAVING_INVENTORY_MISSING"])
            preferred=[]
            for part in display:
                within=False
                for role,feature,rings in surfaces:
                    hard=role in ("road","paving")
                    hit,contained=_surface_relation(part,rings,gap if hard else 0.)
                    if hard and hit:
                        terrain_hits.append(dict(view=vid,label=owner,part=part[0],surface=feature,role=role))
                    if not hard and contained:
                        within=True
                preferred.append(within)
            placement[vid][owner]=all(preferred) if preferred and surface_known else None
        for owner in set(view["expected_labels"])-labels.keys():
            missing.append([vid,owner,"EXPECTED_LABEL_ABSENT"])
        items=list(labels.items())
        for i,(left,(lf,lp)) in enumerate(items):
            for right,(rf,rp) in items[i+1:]:
                for a in lp:
                    for b in rp:
                        if _conflict(a,b,gap):
                            findings.append(dict(view=vid,left=left,right=right,families=[lf,rf],parts=[a[0],b[0]]))
    return {"conflicts":findings,"missing":missing,"views":sorted(seen),"road_paving_hits":terrain_hits,"fixed_annotation_hits":fixed_hits,"preferred_text":placement,
            "groundcover_semantics":audit_groundcover(groundcover_scope,views,drawing_sha256)}


def fixed_element(part):
    """Project other professions' symbols and strokes into the same collision representation."""
    kind = {"symbol": "text", "stroke": "leader"}.get(part["kind"], part["kind"])
    return _element(dict(part, kind=kind))


def audit_batch(plan):
    tolerance = plan["geometry_tolerance"]
    angular = plan["angle_tolerance_degrees"]
    allowed = plan["allowed_elbow_degrees"]
    if (isinstance(tolerance, bool) or not isinstance(tolerance, (int, float))
            or not math.isfinite(tolerance) or tolerance <= 0):
        raise ValueError("Project geometry_tolerance must be a positive finite value")
    if (isinstance(angular, bool) or not isinstance(angular, (int, float))
            or not math.isfinite(angular) or angular < 0):
        raise ValueError("Invalid angle_tolerance_degrees")
    if not allowed or any(isinstance(x, bool) or not isinstance(x, (int, float))
                          or not math.isfinite(x) or x <= 0 or x > 180 for x in allowed):
        raise ValueError("Invalid project allowed_elbow_degrees")
    rows = plan["tree_groups"]
    if not isinstance(rows, list):
        raise ValueError("tree_groups must be an array")
    ids = [r.get("id") for r in rows]
    if any(not isinstance(x, str) or not x for x in ids) or len(ids) != len(set(ids)):
        raise ValueError("Each group requires a unique stable id")
    checks = [audit_group(r, tolerance, angular, allowed) for r in rows]
    strict = "source_groups" in plan or "planting_views" in plan or "groundcover_scope" in plan or plan.get("phase") in ("plan","write","saved")
    absent = []
    unassigned = []
    coverage = {"status": "NOT_CHECKED"}
    view_report = {"views":[], "conflicts":[], "missing":[]}
    if strict:
        if "source_groups" not in plan or "planting_views" not in plan:
            raise ValueError("Physical source groups and a scoped viewport inventory are required")
        source_issues, absent = membership_issues(plan["source_groups"], rows)
        coverage, coverage_issues = audit_member_coverage(plan, rows, tolerance)
        unassigned = coverage["unassigned_member_ids"]
        views = plan["planting_views"]
        view_report = audit_views(views,groundcover_scope=plan.get("groundcover_scope"),drawing_sha256=plan.get("drawing_sha256"))
        view_by_id = {v["id"]:v for v in views}
        for check,row in zip(checks,rows):
            gid = check["id"]
            check["errors"].extend(source_issues.get(gid, ()))
            check["errors"].extend(coverage_issues.get(gid, ()))
            required = row.get("required_views", [])
            if not required:
                check["holds"].append("VIEW_SCOPE_UNKNOWN")
            for vid in required:
                v = view_by_id.get(vid)
                if not v or gid not in v["expected_labels"]:
                    check["holds"].append("MISSING_VIEW_COVERAGE:"+vid)
                    continue
                if not v.get("inventory_basis") or not {"tree","groundcover"} <= set(v.get("inventory_families",[])):
                    check["holds"].append("UNVERIFIED_VIEW_INVENTORY:"+vid)
                label = next((item for item in v["labels"] if item["id"]==gid),None)
                if label and gid not in v.get("continuations",{}):
                    roles={"name":[],"quantity":[]}
                    for part in (part for part in label["parts"] if part["kind"]=="text"):
                        for role in roles.keys() & set(part.get("roles",[])):
                            roles[role].append(part.get("display_text",""))
                    name=row.get("display_name") or row.get("species")
                    number=r"(?<![0-9.])"+re.escape(str(row.get("quantity")))+r"(?![0-9.])"
                    if isinstance(row.get("quantity"), int) and row["quantity"]>1 and not any(part["kind"]=="chain" for part in label["parts"]):
                        check["holds"].append("VISIBLE_CHAIN_EVIDENCE_MISSING:"+vid)
                    actual_text=label.get("native_text") or "".join(part.get("display_text","") for part in label["parts"] if part["kind"]=="text")
                    if row.get("label_text") and "".join(row["label_text"].split()) != "".join(actual_text.split()):
                        check["errors"].append("LABEL_CONTENT_CHANGED:"+vid)
                    if label["family"]!="tree" or not name or name not in "".join(roles["name"]) or not re.search(number,"".join(roles["quantity"])):
                        check["errors"].append("DISPLAY_SPECIES_OR_QUANTITY_MISMATCH:"+vid)
                if any(v == vid and owner == gid for v, owner, _ in view_report["missing"]):
                    check["holds"].append("VIEW_COMPONENTS_INCOMPLETE:"+vid)
            if any(hit["label"]==gid for hit in view_report["road_paving_hits"]):
                check["errors"].append("TEXT_ON_ROAD_PAVING")
            if any(gid in (hit["left"],hit["right"]) for hit in view_report["conflicts"]):
                check["errors"].append("VISIBLE_LABEL_CONFLICT")
            if any(hit["label"] == gid for hit in view_report["fixed_annotation_hits"]):
                check["errors"].append("VISIBLE_FIXED_ANNOTATION_CONFLICT")
            check["status"]="FAIL" if check["errors"] else "HOLD" if check["holds"] else "PASS"
    ready = [r["id"] for r in checks if r["status"] == "PASS"]
    held = [r["id"] for r in checks if r["status"] == "HOLD"]
    failed = [r["id"] for r in checks if r["status"] == "FAIL"]
    status = "READY" if checks and len(ready) == len(checks) and not absent and not unassigned else "PARTIAL" if ready else "BLOCKED"
    # A groundcover-only batch can have an independently surveyed empty tree scope.
    if (strict and not checks and (plan.get("groundcover_scope") or {}).get("regions")
            and not plan["source_groups"] and coverage["status"] == "MATCH"):
        status = "READY"
    if strict and status=="READY" and (coverage["status"] != "MATCH" or view_report["road_paving_hits"]
                                     or view_report["missing"] or view_report["conflicts"] or view_report["fixed_annotation_hits"]):
        status="PARTIAL"  # Eligible targets may continue; the whole planting view still has an issue.
    semantic = view_report.get("groundcover_semantics", {"status":"NOT_CHECKED","issues":[]})
    if semantic["issues"] and status == "READY":
        status = "PARTIAL"
    return {"groundcover_semantics":semantic,"tree_coverage":coverage,"ruleset": RULESET, "scope":"physical_and_view" if strict else "geometry_only",
            "unrepresented_sources":absent, "unassigned_member_ids":unassigned, "view_report":view_report, "status": status, "ready_ids": ready,
            "hold_ids": held, "failed_ids": failed, "checks": checks,
            "visual_and_native_provenance_accepted": False}


def choose_placement(group_id, candidates, views, required_views):
    """Select the first conflict-free candidate in caller's established visual preference order.
    candidates carry the same physical group; each display is already clipped/projected
    for the named viewport. A print viewport never determines membership.
    """
    known={v["id"]:v for v in views}
    required=set(required_views)
    if not required or not required <= known.keys():
        return None
    best=None
    best_penalty=math.inf
    for candidate in candidates:
        displays=candidate["displays"]
        if set(displays)!=required:
            continue
        relevant=[]
        for vid in required:
            view=known[vid]
            if (not view.get("inventory_basis") or not {"tree","groundcover"}<=set(view.get("inventory_families",[]))
                or group_id not in view["expected_labels"] or displays[vid]["id"]!=group_id):
                break
            relevant.append(dict(view,labels=[x for x in view["labels"] if x["id"]!=group_id]+[displays[vid]]))
        else:
            report=audit_views(relevant)
            if report["missing"] or any(group_id in (h["left"],h["right"]) for h in report["conflicts"]):
                continue
            if any(h["label"]==group_id for h in report["road_paving_hits"] + report["fixed_annotation_hits"]):
                continue
            penalty=sum(scores[group_id] is False for scores in report["preferred_text"].values())
            if penalty<best_penalty:
                best,best_penalty=candidate,penalty
                if penalty==0:
                    break
    return best


def review_saved(plan, observed, saved_path, verify_file=None):
    """Re-audit actual native export for this saved DWG, using original memberships and view scope."""
    if verify_file is None:
        with Path(saved_path).open("rb") as stream:
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024*1024), b""):
                digest.update(chunk)
            matches = digest.hexdigest() == observed.get("drawing_sha256")
    else:
        matches = verify_file(saved_path, observed.get("drawing_sha256"))
    if not matches or observed.get("basis")!="saved_native_export":
        raise ValueError("Saved native export version does not match drawing")
    expected={row["id"]:row for row in plan["tree_groups"]}
    groups=[dict(row,required_views=expected.get(row["id"], {}).get("required_views", []),
                 physical_group=expected.get(row["id"], {}).get("physical_group",row["id"]))
            for row in observed["tree_groups"]]
    view_scope={v["id"]:v for v in plan["planting_views"]}
    if set(view_scope)!={v["id"] for v in observed["planting_views"]}:
        raise ValueError("Saved and planned view coverage differ")
    views=[dict(v,expected_labels=view_scope[v["id"]]["expected_labels"],clearance=view_scope[v["id"]]["clearance"],continuations=view_scope[v["id"]].get("continuations",{})) for v in observed["planting_views"]]
    for view in views:
        planned_view=view_scope[view["id"]]
        declared=set(planned_view.get("required_boundary_ids",[]))
        declared.update(p["id"] for p in planned_view.get("fixed_annotation_parts",[]) if p.get("role")=="design_limit")
        if declared:view["required_boundary_ids"]=sorted(declared)
        if "pa_direction" in view_scope[view["id"]]:
            view["pa_direction"] = view_scope[view["id"]]["pa_direction"]
    final = dict(plan,phase="saved",drawing_sha256=observed["drawing_sha256"],tree_groups=groups,planting_views=views)
    if "groundcover_scope" in plan:
        actual = observed.get("groundcover_scope")
        if not actual:
            raise ValueError("保存版缺本批地被独立净量读回")
        wanted = plan["groundcover_scope"]
        by_id = {r["id"]:r for r in wanted["regions"]}
        actual_ids = [r["id"] for r in actual["regions"]]
        if len(set(actual_ids))!=len(actual_ids) or set(actual_ids)!=set(by_id):
            raise ValueError("保存版的地被分区与原核查范围不同")
        if any(row.get("name")!=by_id[row["id"]].get("name") for row in actual["regions"]):
            raise ValueError("保存稿地被品种与计划不符")
        final["groundcover_scope"] = dict(actual,regions=[
            dict(row, required_views=by_id[row["id"]]["required_views"],decimals=by_id[row["id"]]["decimals"],
                 name=by_id[row["id"]]["name"]) for row in actual["regions"]])
        checked = final["groundcover_scope"]
        for key in ("native_pa", "area_partitions"):
            if key in wanted:
                checked[key] = wanted[key]
        for row in checked["regions"]:
            if "sample_hatch" in by_id[row["id"]]:
                row["sample_hatch"] = by_id[row["id"]]["sample_hatch"]
        if "table_rows" in wanted or "table_region_ids" in wanted:
            final["groundcover_scope"]["table_region_ids"] = wanted.get("table_region_ids",list(by_id))
    result = audit_batch(final)
    if plan.get("complete_scene"):
        from tree_turns import attach_scene
        attach_scene(result,observed.get("complete_scene"),observed["drawing_sha256"],
                     plan["complete_scene"]["all_text_ids"])
    saved_issues = []
    if plan.get("tree_inventory_basis"):
        source = {tree["id"]: tree for tree in plan["tree_inventory"]}
        actual = {tree["id"]: tree for tree in observed.get("tree_inventory", [])}
        if not observed.get("tree_inventory_basis") or len(actual) != len(observed.get("tree_inventory", [])):
            saved_issues.append({"kind": "SAVED_TREE_INVENTORY_UNVERIFIED"})
        else:
            for member in sorted(source.keys() - actual.keys()):
                saved_issues.append({"kind": "SAVED_SOURCE_TREE_ABSENT", "id": member})
            for member in sorted(actual.keys() - source.keys()):
                saved_issues.append({"kind": "SAVED_UNEXPECTED_SOURCE_TREE", "id": member})
            for member in sorted(source.keys() & actual.keys()):
                if (actual[member].get("center_basis") not in CENTER_BASES
                        or math.dist(_point(source[member]["center"]), _point(actual[member]["center"])) > plan["geometry_tolerance"]
                        or source[member].get("species") != actual[member].get("species")):
                    saved_issues.append({"kind": "SAVED_SOURCE_TREE_CHANGED", "id": member})
    for view in views:
        vid = view["id"]
        protected = view_scope[vid].get("protected_annotations", [])
        actual = {part["id"]: part for part in view.get("protected_annotations", [])}
        displayed = {part.get("id") for part in view.get("fixed_annotation_parts", [])}
        for expected_part in protected:
            key = expected_part["id"]
            if (key not in actual or key not in displayed
                    or expected_part["text"] != actual[key].get("text")
                    or math.dist(_point(expected_part["anchor"]), _point(actual[key]["anchor"])) > plan["geometry_tolerance"]):
                saved_issues.append({"kind": "SAVED_PROTECTED_ANNOTATION_CHANGED_OR_UNVERIFIED", "id": key, "view": vid})
    result["saved_issues"] = saved_issues
    if saved_issues and result["status"] == "READY":
        result["status"] = "PARTIAL"
    return result


def prepare_regroup(plan):
    """Resolve physical membership once, then choose layout variants against current neighbours."""
    sources=plan["source_groups"]
    physical=plan_members(sources,plan["tree_inventory"])
    views=[dict(v,labels=list(v["labels"])) for v in plan["planting_views"]]
    # Preserve the existing native write contract, but choose simultaneously wherever
    # the old position or any candidate could affect a neighbouring group.
    from review_planting_layout import select_components
    rows=[]; variants={}; required={}
    for src in physical:
        gid=src["id"]
        row=dict(id=gid,species=src["species"],quantity=src["quantity"],members=src["members"],
                 required_views=plan["required_views"].get(gid,[]))
        rows.append(row)
        if src["membership_ready"] and row["required_views"]:
            options=[]
            for candidate in plan["candidates"].get(gid,[]):
                proposed=dict(row,chain=candidate["chain"],external=candidate["external"])
                if audit_group(proposed,plan["geometry_tolerance"],plan["angle_tolerance_degrees"],plan["allowed_elbow_degrees"])["status"]=="PASS":
                    options.append(dict(candidate, straight=len(candidate["external"]) == 2))
            if options and set(row["required_views"])<={v["id"] for v in views}:
                variants[gid]=options;required[gid]=row["required_views"]
        if gid not in variants:
            row.update(status="hold",reason="UNRESOLVED_PHYSICAL_MEMBERS" if not src["membership_ready"] else "NO_VERIFIED_LAYOUT_CANDIDATE")
    chosen,_=select_components(variants,required,views)
    for row in rows:
        gid=row["id"]; choice=chosen.get(gid)
        if not choice:
            row.setdefault("status","hold");row.setdefault("reason","NO_JOINT_LAYOUT");continue
        for key in ("chain","external","label_text","text_insert","text_rotation"):
            row[key]=choice[key]
        for v in views:
            if v["id"] in choice["displays"]:
                v["labels"]=[l for l in v["labels"] if l["id"]!=gid]+[choice["displays"][v["id"]]]
    guard={k:plan[k] for k in ("geometry_tolerance","angle_tolerance_degrees","allowed_elbow_degrees","source_groups","drawing_sha256")}
    if "groundcover_scope" in plan:
        guard["groundcover_scope"]=plan["groundcover_scope"]
    guard.update(phase="write",tree_groups=rows,planting_views=views,tree_inventory=plan["tree_inventory"],
                 tree_inventory_basis=plan.get("tree_inventory_basis"))
    return {"guard_input":guard,"guard_result":audit_batch(guard)}


def validate_writer_job(job):
    if job.get("planting_scope") == "planting_batch":
        from planting_batch import check_write
        report = check_write(job)
        if report["status"] != "READY":
            raise ValueError("种植批次写前校验未通过：" + report["status"])
        return report
    return validate_tree_payload(job)


def validate_tree_payload(job):
    """Bind the existing native creator's actual payload to exactly the checked targets."""
    guard=job.get("guard_input",{})
    strict = "source_groups" in guard or "planting_views" in guard or guard.get("phase") in ("plan","write","saved")
    if not strict:
        if job.get("planting_scope")=="regroup":
            raise ValueError("Regrouping requires independent physical membership and scoped planting displays")
        return {"scope":"legacy_geometry_only"}
    if (guard.get("phase")!="write" or guard.get("drawing_sha256")!=job.get("input_sha256")
            or not re.fullmatch(r"[0-9a-fA-F]{64}",job.get("input_sha256") or "")):
        raise ValueError("Current write scope and saved input identity are required")
    audit=audit_batch(guard)
    if guard.get("complete_scene"):
        from tree_turns import attach_scene
        attach_scene(audit,guard["complete_scene"],guard["drawing_sha256"],guard["complete_scene"]["all_text_ids"])
        if audit["status"]!="READY":
            raise ValueError("树组联查未通过 "+str(audit["scene"].get("issues",[])[:5]))
    rows={row["id"]:row for row in guard["tree_groups"]}
    ready=set(audit["ready_ids"])
    sent=set()
    if not job["plans"]:
        raise ValueError("No qualified native write actions")
    for op in job["plans"]:
        gid=op["source"]
        if gid in sent or gid not in ready:
            raise ValueError("Duplicate or unqualified write group: "+gid)
        sent.add(gid)
        row=rows[gid]
        centers={m["id"]:m["center"] for m in row["members"]}
        ids=op["members_in_path"]
        leader = op["leader"]
        points = leader.get("points")
        if points is None or any(key in leader for key in ("anchor", "bend", "end")):
            legacy = [leader.get(k) for k in ("anchor", "bend", "end")]
            if points is not None and points != legacy:
                raise ValueError("Native leader payload has conflicting coordinates: " + gid)
            points = legacy
        if (len(ids)!=len(centers) or set(ids)!=set(centers) or op["source_quantity"]!=row["quantity"]
            or op["world_centers"]!=[centers[i] for i in ids] or op["path_vertices"]!=row["chain"]
            or points!=row["external"]
            or op["text"]!=row["label_text"] or leader["text_insert"]!=row["text_insert"]
            or leader["rotation"]!=row["text_rotation"]):
            raise ValueError("Write payload differs from audited geometry or label: "+gid)
    return {"scope":"physical_and_view","write_ids":sorted(sent),"pending_ids":sorted(set(rows)-sent),
            "unrepresented_sources":audit["unrepresented_sources"],"unassigned_member_ids":audit["unassigned_member_ids"],
            "tree_coverage":audit["tree_coverage"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, help="Existing job adapted to tree_groups")
    parser.add_argument("--prepare-regroup",action="store_true",help="Select validated physical groups and per-view placements")
    parser.add_argument("--audit-views",action="store_true",help="Check planting text against road and paving surfaces, and annotation components against neighbouring labels")
    parser.add_argument("--audit-groundcover",action="store_true",help="按同版实物分区核地被标注及指定表行")
    parser.add_argument("--writer-job",action="store_true",help="Verify actual native write payload without starting CAD")
    parser.add_argument("--saved-export",type=Path,help="Same-version native group and visible-part export")
    parser.add_argument("--saved-dwg",type=Path)
    args = parser.parse_args()
    if bool(args.saved_export)!=bool(args.saved_dwg) or args.writer_job and args.saved_export:
        parser.error("use --saved-export and --saved-dwg together, independently of --writer-job")
    data=json.loads(args.plan.read_text(encoding="utf-8-sig"))
    if args.audit_groundcover:
        if args.audit_views or args.writer_job or args.saved_export or args.prepare_regroup:
            parser.error("选择一项核验")
        report=audit_groundcover(data["groundcover_scope"],data["planting_views"],data["drawing_sha256"])
        print(json.dumps(report,ensure_ascii=False,indent=2))
        return 0 if report["status"]=="MATCH" else 2
    if args.audit_views:
        if args.writer_job or args.prepare_regroup or args.saved_export:
            parser.error("choose only one operation")
        if not data["planting_views"]:
            parser.error("actual view inventory is empty")
        report=audit_views(data["planting_views"],groundcover_scope=data.get("groundcover_scope"),drawing_sha256=data.get("drawing_sha256"))
        semantic=report["groundcover_semantics"]
        print(json.dumps(report,ensure_ascii=False,indent=2))
        return 2 if report["missing"] or report["conflicts"] or report["road_paving_hits"] or report["fixed_annotation_hits"] or semantic["issues"] else 0
    if args.prepare_regroup:
        if args.writer_job or args.saved_export:
            parser.error("choose only one operation")
        result=prepare_regroup(data)
        print(json.dumps(result,ensure_ascii=False))
        return {"READY":0,"PARTIAL":2,"BLOCKED":3}[result["guard_result"]["status"]]
    if args.writer_job:
        print(json.dumps(validate_writer_job(data),ensure_ascii=False));return 0
    result = review_saved(data,json.loads(args.saved_export.read_bytes()),args.saved_dwg) if args.saved_export else audit_batch(data)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return {"READY": 0, "PARTIAL": 2, "BLOCKED": 3}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
