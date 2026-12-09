"""Plan two declared edits in one registered revision; perform no CAD or dispatch action."""
import re


def parallel_edits(request, library_root):
    from cad_object_relations import relation_revision
    common={k:request[k] for k in ("db","project_id","drawing_sha256")}
    with relation_revision(request,library_root) as (graph,nodes):
        common["revision_id"]=nodes.revision
        nodes.load_vertices()
        def scope(work):
            change=work["change"]
            if change not in graph.IMPACT_CHANGES:raise ValueError("需注明本次实际写入类型")
            writes=nodes.resolve(work["writes"])
            reads=nodes.resolve(work["reads"]) if work.get("reads") else set()
            affected=graph.impact(nodes.db,sorted(writes),change,within=nodes.rows)
            return writes,reads,set(affected["nodes"])-writes
        aw,ar,ad=scope(request["a"])
        bw,br,bd=scope(request["b"])
        def owners(roots):return {nodes.owners[n] for n in roots if nodes.owners[n]}
        same_native=(owners(aw)&owners(bw|br)) | (owners(bw)&owners(ar))
        causal=((aw|ad)&nodes.footprint(bw|br)) | ((bw|bd)&nodes.footprint(aw|ar))
        joint=(ad&bd)-aw-bw
        decision="queue" if same_native or causal else "parallel_then_join" if joint else "parallel"
        result={**common,"decision":decision,"same_native_handles":sorted(same_native),
                "conflicting_nodes":nodes.describe_parts(causal),"a_writes":nodes.describe_parts(aw),
                "b_writes":nodes.describe_parts(bw),"deferred_common":nodes.describe_parts(joint),
                "a_affected":nodes.describe_parts(ad),"b_affected":nodes.describe_parts(bd),
                "scope":"仅限本版本已绑定的读写对象和影响关系；分支分别另存，合并前重新比对实际改动及新旧同显范围。",
                "cad_writes":0}
    if "merge" in request:result["merge"]=three_way(request["merge"],result)
    return result


def three_way(snapshots,relations):
    """Plan replacements on existing ancestry-bound roots. The apply adapter must recheck before and after."""
    base,left,right=(snapshots[k] for k in ("base","a","b"))
    valid=lambda value:isinstance(value,str) and re.fullmatch(r"[a-f0-9]{64}",value) is not None
    versions=[v.get("sha256") for v in (base,left,right)]
    if not all(valid(v) for v in versions) or versions[0]!=relations["drawing_sha256"] or any(
            side.get("ancestor_sha256")!=versions[0] for side in (left,right)):
        return {"action":"locate_common_ancestor"}
    if snapshots.get("current_target_sha256")!=versions[2]:
        return {"action":"refresh_target","planned_target":versions[2],"actual_target":snapshots.get("current_target_sha256")}
    original,a,b=(side["objects"] for side in (base,left,right))
    if not all(isinstance(v,dict) and v for v in (original,a,b)):
        raise ValueError("需要指定对象范围的三份原生读回")
    if a.keys()!=original.keys() or b.keys()!=original.keys():
        return {"action":"resolve_added_deleted_or_clone_identity"}
    changed_a={k for k in original if original[k]!=a[k]}
    changed_b={k for k in original if original[k]!=b[k]}
    def writable(k):
        return {v["handle"] or v["id"] for v in relations[k]}
    a_roots,b_roots=writable("a_writes"),writable("b_writes")
    required=a_roots|b_roots
    missing=required-original.keys()
    for obj in required-missing:
        if any(side[obj] is None or side[obj] in ("",{},[]) for side in (original,a,b)):
            missing.add(obj)
    if missing:
        return {"action":"read_missing_objects","objects":sorted(missing)}
    if ((versions[0]==versions[1] and changed_a) or (versions[0]==versions[2] and changed_b)
            or (versions[1]==versions[2] and a!=b)):
        return {"action":"recheck_version_readback"}
    undeclared=(changed_a-a_roots)|(changed_b-b_roots)
    duplicate=changed_a&changed_b
    if relations["decision"]=="queue" or undeclared or duplicate:
        return {"action":"queue","undeclared":sorted(undeclared),"common_writes":sorted(duplicate)}
    for side in ("a_writes","b_writes"):
        for scope in relations[side]:
            part=scope.get("segment",scope.get("vertex"))
            if part is None:continue
            handle=scope["handle"] or scope["id"]
            if any(not isinstance(obs[handle],list) or type(part) is not int or not 0<=part<len(obs[handle])
                   for obs in (original,a,b)):
                return {"action":"resolve_native_component_delta","object":handle}
    for name,changes,side in (("a_writes",changed_a,a),("b_writes",changed_b,b)):
        for handle in changes:
            scopes=[v for v in relations[name] if (v["handle"] or v["id"])==handle]
            if any("segment" not in v and "vertex" not in v for v in scopes):continue
            before,after=original[handle],side[handle]
            if not isinstance(before,list) or not isinstance(after,list) or len(before)!=len(after):
                return {"action":"resolve_native_component_delta","object":handle}
            spans={v["segment"] for v in scopes if "segment" in v}
            points={v["vertex"] for v in scopes if "vertex" in v}
            for i,(old,new) in enumerate(zip(before,after)):
                if old==new:continue
                if not isinstance(old,dict) or not isinstance(new,dict):return {"action":"resolve_native_component_delta","object":handle}
                if old.keys()!=new.keys():return {"action":"resolve_native_component_delta","object":handle}
                changed={k for k in old if old[k]!=new[k]}
                if changed-{"x","y","z","bulge","start_width","end_width"}:return {"action":"resolve_native_component_delta","object":handle}
                if ((changed&{"x","y","z"} and i not in points) or
                        (changed&{"bulge","start_width","end_width"} and i not in spans)):
                    return {"action":"queue","reason":"声明外的原生顶点或段发生变化","object":handle,"index":i}
    if not changed_a:
        return {"action":"reuse_current_target","target_sha256":versions[2],"replace":[],
                "preserve_from_target":sorted(changed_b),
                "verify_affected":sorted(v["id"] for v in relations["b_affected"]) if changed_b else []}
    return {"action":"apply_to_new_copy","target_sha256":versions[2],"donor_sha256":versions[1],
            "replace":[{"object":k,"expect":original[k],"value":a[k]} for k in sorted(changed_a)],
            "preserve_from_target":sorted(changed_b),
            "deferred_common":[v["id"] for v in relations["deferred_common"]],
            "verify_affected":sorted({v["id"] for name in ("a_affected","b_affected") for v in relations[name]}),
            "verification":"按原生读回核合入对象、B方成果与保护范围，然后复核受影响闭区、表与实际图面。"}
