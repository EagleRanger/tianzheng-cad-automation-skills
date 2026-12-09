"""Choose a verified native annotation writer before paper-space layout scores."""

RECIPE = {
    "preference": "adjust_existing_tianzheng_then_use_verified_same_role_tianzheng_command_or_template",
    "compatibility": "current_scope_and_host_verified_native_route_only",
    "protect_for_display_adjustment": ("source_binding", "measurement_controls", "measurement", "text_override"),
    "ready_output": "native_execution / writable_tasks",
    "readback": "check_root_class_controls_value_and_actual_sheet_ink_after_save_and_reopen",
}

EDIT_OPERATIONS = {"native_properties", "native_grips"}
PLACE_OPERATIONS = {"native_command", "native_template_clone"}
CONTROL_ROLES = {"display", "style", "measurement_control"}
NON_ANNOTATION_ROOTS = {"AcDbLine", "AcDbPolyline", "AcDb2dPolyline", "AcDb3dPolyline", "AcDbArc",
                        "AcDbCircle", "AcDbText", "AcDbMText", "AcDbBlockReference", "AcDbProxyEntity"}
MEASUREMENT_FIELDS = {"measurement", "textoverride", "dimlfac", "center", "centerpoint", "xline1point",
                      "xline2point", "xvalue", "yvalue"}
TEXT_MOTION_FIELDS = {"dimtmove", "textposition", "usingdefaulttextposition"}


def _family(native_class):
    if isinstance(native_class, str) and native_class not in NON_ANNOTATION_ROOTS:
        if native_class.startswith("TDb"):
            return "tianzheng"
        if native_class.startswith("AcDb"):
            return "autocad"
    return None


def _assess_route(context, route, task):
    host = context["host"]
    role = task[-1]
    donor = route.get("template") or {}
    target = context.get("target") or {}
    operation = route.get("operation")
    family = _family(route.get("native_class"))
    if not family or operation not in EDIT_OPERATIONS | PLACE_OPERATIONS:
        return "representation_is_not_a_native_annotation_writer"
    if route.get("access") != "verified_write" or route.get("host") != host or not all(
        route.get(field) for field in ("id", "entry", "evidence")
    ):
        return "no_verified_write_for_current_host"
    if (donor.get("role") != role or donor.get("native_class") != route["native_class"] or not all(
        donor.get(field) for field in ("view", "handle", "paper_basis", "evidence")
    )):
        return "missing_same_role_native_template"
    if not context.get("source_evidence"):
        return "missing_true_source_controls"
    if operation in EDIT_OPERATIONS and (not target.get("handle") or target.get("native_class") != route["native_class"]):
        return "edit_does_not_preserve_current_native_root"
    if context["intent"] == "adjust_display" and operation not in EDIT_OPERATIONS:
        return "display_adjustment_must_use_existing_root"
    controls = route.get("controls", [])
    if (not controls or any(not c.get("name") or not c.get("evidence") or c.get("role") not in CONTROL_ROLES
                            for c in controls)):
        return "unverified_native_controls"
    fields = {c["name"].rsplit(".", 1)[-1].lower().replace("_", "") for c in controls}
    if context["intent"] == "adjust_display" and (fields & MEASUREMENT_FIELDS or
                                                   any(c["role"] == "measurement_control" for c in controls)):
        return "display_adjustment_would_touch_measurement_control"
    if fields & TEXT_MOTION_FIELDS:
        motion = route.get("text_motion") or {}
        mode = motion.get("effective_dimtmove")
        if type(mode) is not int or mode not in (0, 1, 2) or not motion.get("evidence"):
            return "missing_native_text_motion_preflight"
        if mode == 1 and (donor.get("leader_use") != "native_role" or motion.get("preserving_existing_leader") is not True):
            return "would_enable_dimension_text_relocation_mode"
    if context["intent"] != "adjust_display" and not any(c["role"] == "measurement_control" for c in controls):
        return "native_measurement_binding_unverified"
    if family == "autocad":
        basis = route.get("compatibility") or {}
        if (basis.get("kind") not in {"current_normal_cad_authorization", "confirmed_native_fallback"}
            or basis.get("task") != list(task) or not basis.get("evidence")):
            return "autocad_fallback_scope_unconfirmed"
    return None


def plan_native_execution(rows, tasks):
    """Return the ordered eligible writers and exact rejected reasons for supplied task contexts."""
    execution = {}
    for row in rows:
        key = (row["view"], str(row["source"]), str(row["segment"]), row["role"])
        if key not in tasks or key in execution:
            raise ValueError("Native execution context must bind one planned view/source/segment/role")
        if not row.get("host") or row.get("intent") not in {"adjust_display", "create_or_rebind"}:
            raise ValueError("Require current host identity and native adjustment or source-binding intent")
        routes = row.get("routes", [])
        ids = [route.get("id") for route in routes]
        if len(ids) != len(set(ids)):
            raise ValueError("Native execution route IDs must be unique for one item")
        ready, rejected = [], []
        for route in routes:
            reason = _assess_route(row, route, key)
            if reason:
                rejected.append(dict(id=route.get("id"), reason=reason))
            else:
                ready.append(route)
        ready.sort(key=lambda route: (_family(route["native_class"]) != "tianzheng",
                                      route["operation"] not in EDIT_OPERATIONS))
        selected = ready[0] if ready else None
        execution[key] = dict(key=key, host=row["host"], intent=row["intent"], target=row.get("target"),
                              source_evidence=row.get("source_evidence"), selected=selected, rejected=rejected,
                              status="candidate_ready" if ready else "native_write_pending")
    return execution


def candidate_native_issue(execution, candidate, *, readback):
    if execution is None:
        return None
    route = execution["selected"]
    if route is None:
        return "no_verified_native_write_route"
    native = candidate.get("native_execution") or {}
    if native.get("route") != route["id"]:
        return "candidate_skips_preferred_native_write_route"
    if native.get("native_class") != route["native_class"]:
        return "candidate_native_class_does_not_match_verified_route"
    if readback:
        if not native.get("evidence"):
            return "missing_saved_native_execution_evidence"
    else:
        changes = native.get("controls") or []
        if ((not changes and candidate.get("original") is not True)
            or not set(changes) <= {control["name"] for control in route["controls"]}):
            return "candidate_uses_unverified_native_controls"
    return None
