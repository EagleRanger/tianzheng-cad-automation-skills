"""Independent tree-centre search. Old group and viewport IDs are evidence, never fences."""
from collections import defaultdict, Counter
from itertools import combinations
import math


def adjacency(job, trees, groups, xy, proposals):
    from shapely.geometry import Point, LineString, Polygon, box
    from shapely.strtree import STRtree
    env = job.get("planting_context", {})
    span = env.get("review_span")
    clearance = env.get("other_tree_clearance", 0)
    if (span is not None and (not math.isfinite(span) or span <= 0)) or not math.isfinite(clearance) or clearance < 0:
        raise ValueError("项目观察距离及邻株净距无效")
    owner = {h:g for g,ids in groups.items() for h in ids}
    chains=[(g,LineString([xy[h] for h in ids])) for g,ids in groups.items() if len(ids)>1]
    chain_index=STRtree([v for _,v in chains])
    points={h:Point(p) for h,p in xy.items()}
    keys=list(points)
    point_index=STRtree(list(points.values()))
    by_kind=defaultdict(list)
    incomplete=[]
    for h,t in trees.items():
        if not t.get("species") or not t.get("spec"):
            incomplete.append(h)
        else:
            by_kind[t["species"],t["spec"]].append(h)
    def inspect(a,b):
        line=LineString([xy[a],xy[b]])
        g1,g2=owner[a],owner[b]
        foreign=sorted(chains[i][0] for i in chain_index.query(line,predicate="intersects")
                       if chains[i][0] not in (g1,g2))
        near=sorted(keys[i] for i in point_index.query(line.buffer(clearance) if clearance else line,predicate="intersects")
                    if owner[keys[i]] not in (g1,g2))
        shared=sorted(set(trees[a].get("views",[])) & set(trees[b].get("views",[])))
        status="check_crossing" if foreign or near else "continuous_candidate"
        return dict(pair=[a,b],fragments=[g1,g2],distance=round(line.length,6),surfaces=[],
                    barriers=[],count_line_road=None,other_chains=foreign,other_trees=near,shared_views=shared,
                    views=sorted(set(trees[a].get("views",[])) | set(trees[b].get("views",[]))),
                    state=status,species=trees[a]["species"],spec=trees[a]["spec"])
    accepted={frozenset((a,b)) for p in proposals for a,b in combinations(p["fragments"],2)}
    group_pairs=defaultdict(list)
    shortest={}
    for same in by_kind.values():
        for a,b in combinations(same,2):
            if owner[a]==owner[b]:continue
            if trees[a].get("node") and trees[b].get("node") and trees[a]["node"]!=trees[b]["node"]:continue
            d=math.dist(xy[a],xy[b])
            if d<=0:raise ValueError("重合树心待核 "+str(a)+" / "+str(b))
            group_pairs[frozenset((owner[a],owner[b]))].append((d,a,b))
            for h in (a,b):shortest[h]=min(shortest.get(h,d),d)
    findings=[]
    for pair,links in group_pairs.items():
        # No project distance is ever a grouping rule. Always examine each
        # tree's nearest other group, even outside the requested review range.
        ordered=sorted((d,a,b) for d,a,b in links if (span is not None and d<=span)
                       or d==shortest[a] or d==shortest[b])
        if not ordered:continue
        d,a,b=ordered[0]
        best=inspect(a,b)
        if best["state"]!="continuous_candidate":
            for dist,x,y in ordered[1:]:
                other=inspect(x,y)
                if other["state"]=="continuous_candidate":
                    other["nearest"]=best
                    best=other
                    break
        best["outside_review_span"]=span is not None and best["distance"]>span
        best["in_plan"]=pair in accepted
        best["singletons"]=[k for k in best["fragments"] if len(groups[k])==1]
        findings.append(best)
    findings.sort(key=lambda r:(r["distance"],r["pair"]))
    # Check every new segment, not just whether a nearby pair exists.
    divergent=[]
    # Ignore the discarded chain of a replaced fragment. Compare the new
    # chains to unaffected groups and each other instead.
    retired={g for prop in proposals for g in prop["fragments"]}
    planned=[(p["fragments"],LineString([xy[h] for h in p["member_ids"]])) for p in proposals]
    for (ga,pa),(gb,pb) in combinations(planned,2):
        if pa.intersects(pb):divergent.append(dict(reason="planned_chains_cross",fragments=ga+gb))
    chains=[(g,l) for g,l in chains if g not in retired]
    chain_index=STRtree([v for _,v in chains])
    for prop in proposals:
        order=prop["member_ids"]
        for a,b in zip(order,order[1:]):
            if owner[a]==owner[b] and abs(groups[owner[a]].index(a)-groups[owner[b]].index(b))==1:continue
            link=inspect(a,b)
            link["other_trees"]=[h for h in link["other_trees"] if owner[h] not in prop["fragments"]]
            if link["other_chains"] or link["other_trees"]:
                divergent.append(link)
    # Components are only prompts for a complete route check. Do not turn
    # a connected graph into a serial line without testing every segment.
    clusters=[]
    for link in findings:
        if link["state"]!="continuous_candidate" or link["outside_review_span"] or (span is None and not link["in_plan"]):continue
        group=set(link["fragments"])
        for prev in list(clusters):
            if group & prev:
                group.update(prev)
                clusters.remove(prev)
        clusters.append(group)
    # A text extent is only an inspection window. Confirm a hit on the
    # actual print, even when the affected label belongs to groundcover.
    overlaps=[]
    bounds=env.get("crown_bounds",{})
    labels=env.get("displayed_text",[])
    if bounds or labels:
        if set(bounds)!=set(trees) or not env.get("display_basis"):
            raise ValueError("冠幅和实显文字需同版、实物齐全")
        def rect(v):
            if len(v)!=4 or not all(map(math.isfinite,v)) or v[0]>=v[2] or v[1]>=v[3]:
                raise ValueError("无效显示范围")
            return box(*v)
        crowns=STRtree([rect(bounds[h]) for h in keys])
        for label in labels:
            area=rect(label["bounds"])
            for i in crowns.query(area,predicate="intersects"):
                h=keys[i]
                common=sorted(set(trees[h].get("views",[])) & set(label.get("views",[])))
                if common:
                    overlaps.append(dict(tree=h,label=label["id"],text=label["text"],views=common,
                                         state="check_print"))
    return dict(display_basis=env.get("display_basis"),crown_checks=overlaps,candidate_bands=[sorted(g) for g in clusters],trees=len(trees),groups=len(groups),singletons=[g for g,v in groups.items() if len(v)==1],
                unknown_spec=incomplete,compared=sum(map(len,group_pairs.values())),group_pairs=len(group_pairs),
                context=job.get("tree_inventory_basis"),review_span=span,states=dict(Counter(r["state"] for r in findings)),
                unlisted=[r["pair"] for r in findings if not r["in_plan"] and r["state"]!="separated"],
                conflicts=divergent,pairs=findings,write_allowed=False)
