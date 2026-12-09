"""Audit an explicitly index-free sheet; never delete objects or change visibility."""
def audit(version, required, evidence):
    sheets=evidence.get("sheets",{});missing={};visible=[]
    for view in sorted(required):
        item=sheets.get(view,{})
        if item.get("sha256")!=version:
            missing[view]=["same_version_inventory"];continue
        gaps=sorted({"paper","model","nested"}-set(item.get("complete_spaces",[])))
        if not item.get("actual_view_checked"):gaps.append("actual_view")
        if "visible_indices" not in item:gaps.append("visible_indices")
        if gaps:missing[view]=gaps
        for obj in item.get("visible_indices",[]):
            if not obj.get("handle") or obj.get("space") not in ("paper","model","nested"):
                raise ValueError("Index needs its actual occurrence identity")
            local=obj["space"]=="paper" and obj.get("only_target_occurrences") is True
            visible.append(dict(sheet=view,handle=obj["handle"],space=obj["space"],
                                action="remove_scoped_root" if local else "resolve_shared_visibility"))
    protected=evidence.get("protected",{})
    verified=(protected.get("sha256")==version and bool(protected.get("evidence")) and
              all(protected.get(k) is True for k in ("other_sheets_indices","coordinates","dimensions")))
    return dict(visible=visible,unverified=missing,protected_verified=verified,
                passed=bool(required) and not visible and not missing and verified)
