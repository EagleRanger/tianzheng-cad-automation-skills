"""Landscape sheet title -> annotation roles. Project IDs, handles and sheet numbers are not role rules."""
from pathlib import Path
import re
from runpy import run_path
import sys
import unicodedata

# The shared method resolver loads this entry through run_path.
_scripts = str(Path(__file__).resolve().parent)
if _scripts not in sys.path:
    sys.path.insert(0, _scripts)

from native_annotation_execution import RECIPE as NATIVE_EXECUTION_RECIPE, plan_native_execution

# required_if_present: a role is expanded only when the relevant physical source exists.
# optional: use only for a documented sheet purpose. Unlisted roles need an explicit assignment.
RULES = {
    "dimension": ({"grid","coordinate","cross_width"}, {"navigation_index"}),
    "vertical": ({"design_level","slope"}, {"section_index","navigation_index","coordinate"}),
    "detail_index": ({"detail_index"}, {"section_index","navigation_index"}),
    "overview": ({"feature_label"}, {"navigation_index","locator","scale"}),
    "planting": ({"tree_group","groundcover_area"}, {"navigation_index","locator","plant_table","planting_dimension"}),
    "section": ({"section_level","construction_dimension","material_note"}, {"detail_index"}),
    "detail": ({"construction_dimension","material_note","detail_title"}, {"detail_index","detail_level"}),
    "navigation": ({"navigation_index"}, {"locator","feature_label"}),
    "grid_coordinate": ({"grid","coordinate"}, {"cross_width","navigation_index"}),
}
FULL_DIMENSIONS={"linear","station_length","arc_length","included_angle_deg","radius"}
INDEX_ROLES={"navigation_index","detail_index","section_index"}

def classify(title):
    name="".join(unicodedata.normalize("NFKC",title).split())
    if not name or "图" not in name:return []
    roles=[]
    if "尺寸" in name and ("定位" in name or "标注" in name or re.search(r"尺寸(?:平面|竖向)?图",name)):roles.append("dimension")
    if "竖向" in name or "标高图" in name:roles.append("vertical")
    if "索引" in name and ("竖向" in name or "做法" in name or "详图索引" in name):roles.append("detail_index")
    if re.search(r"种植|苗木|乔木|灌木|地被",name):roles.append("planting")
    if re.search(r"断面图|剖面图",name):roles.append("section")
    if "详图索引" not in name and re.search(r"详图|大样图|构造图",name):roles.append("detail")
    if not roles and re.search(r"(?:网格|格网)(?:定位)?图|坐标定位图|放样定位图",name):roles.append("grid_coordinate")
    if any(x in name for x in ("分幅索引图","接图索引图","分幅示意图")):roles.append("navigation")
    if any(x in name for x in ("总平面图","总平面布置图","总平图","总布置图")):
        roles.append("overview")
    return roles


FAMILY_NAMES = {"尺寸":"dimension","尺寸定位":"dimension","网格尺寸定位":"dimension","竖向":"vertical",
                "做法索引":"detail_index","总平":"overview","种植":"planting","剖面":"section",
                "断面":"section","详图":"detail","大样":"detail","分幅导航":"navigation","坐标定位":"grid_coordinate"}

def sheet_families(title, assigned=None):
    if assigned is None:
        return classify(title)
    labels=[assigned] if isinstance(assigned,str) else assigned
    result=[]
    for label in labels:
        if label in RULES: found=[label]
        elif label in FAMILY_NAMES: found=[FAMILY_NAMES[label]]
        else: found=classify(label) or classify(label+"图")
        if not found:raise ValueError("Unknown assigned sheet family: "+label)
        result.extend(found)
    return list(dict.fromkeys(result))

def sheet_policy(title,mode=None,*,required=(),optional=(),forbidden=(),assigned=None,with_grid=None):
    families=sheet_families(title,assigned)
    if not families:return {"status":"unresolved_title","title":title}
    if mode not in (None,"light","full"):raise ValueError("Unknown dimension depth")
    if "dimension" in families and mode is None:return {"status":"unresolved_depth","title":title}
    req=set();opt=set();deny=set()
    for family in families:
        r,o=RULES[family];req.update(r);opt.update(o)
    if "dimension" in families:
        if mode=="full":req.update(FULL_DIMENSIONS)
        elif families==["dimension"]:
            deny.update(FULL_DIMENSIONS|INDEX_ROLES)
            opt-=INDEX_ROLES
    separate_dimensions = ("dimension" in families and re.search(r"尺寸(?:竖向|平面)图",title)
                           and not any(word in title for word in ("网格","格网","坐标","定位")))
    if separate_dimensions:
        req.discard("coordinate")
        opt.add("coordinate")
    if with_grid is not None and type(with_grid) is not bool:
        raise ValueError("with_grid must be a boolean")
    if with_grid is False or (with_grid is None and separate_dimensions):
        req.discard("grid")
        opt.discard("grid")
        deny.add("grid")
    elif with_grid is True:
        req.add("grid")
    ir,io,ix=map(set,(required,optional,forbidden))
    if (ir&io or ir&ix or io&ix):raise ValueError("Conflicting current role instructions")
    overridden=ir|io|ix
    req=(req-overridden)|ir
    opt=((opt-overridden)|io)-req
    deny=((deny-overridden)|ix)-req-opt
    return dict(status="resolved",title=title,families=families,depth=mode if "dimension" in families else None,
                required_if_present=sorted(req),optional=sorted(opt),forbidden=sorted(deny),
                other_roles="outside_scope_unless_explicitly_assigned")


# Exact short commands and normalized role lists are two ways to specify a task.
# Do not guess intent from a complaint, an unsupported clause, or a negation.
TERMS={"网格":("grid",),"主要坐标":("coordinate",),"坐标":("coordinate",),"放样坐标":("coordinate",),
       "路宽":("cross_width",),"直段长度":("linear",),"直线长度":("linear",),
       "沿线长度":("station_length",),"长度":("linear","arc_length","station_length"),
       "弧长":("arc_length",),"弧度":("included_angle_deg",),"圆心角":("included_angle_deg",),
       "角度":("included_angle_deg",),"半径":("radius",),"标高":("design_level",),
       "坡向":("slope",),"做法索引":("detail_index",),"接图索引":("navigation_index",),
       "剖切索引":("section_index",),"乔木":("tree_group",),"地被":("groundcover_area",)}

def command_terms(text):
    text="".join(unicodedata.normalize("NFKC",text).split()).strip("。！!")
    text=re.sub(r"^(?:请)?(?:这张图|本图)?(?:请)?(?:只需|只要|只)?","",text)
    clauses=re.split(r"(?:以及|和|及|与|、|,)",text)
    terms=[]
    for clause in clauses:
        clause=re.sub(r"(?:标上去|标出来|标注|标上)$","",clause)
        if clause not in TERMS:
            clause=re.sub(r"^(?:进行|做|把)?(?:批量)?(?:补标|标注|标)?","",clause)
        if clause not in TERMS:return []
        terms.append(clause)
    return terms


def dimension_text_scope(scope, views):
    from local_dimension_layout import dimension_text_scope as normalize
    return normalize(scope, views)


def annotation_request(*, sheets, features, instruction=None, requested_roles=None, mode=None,
                       radius_spacing_by_view=None, radius_placement_mode=None, density_evidence=None,
                       local_dimension_scenes=None, native_execution_context=None):
    """Expand only scoped roles into source/segment/sheet work; no dispatch or DWG writes."""
    if instruction:
        # Recognise an explicit mode choice; leave other CAD instructions to the existing role parser.
        choice=re.fullmatch(r"(?:半径(?:标注)?(?:用|采用|选)?)?(弧中点直出|靠角度字边)(?:模式)?",
                            "".join(instruction.split()).strip("。"))
        if choice:
            selected_mode={"弧中点直出":"midpoint","靠角度字边":"text_edge"}[choice[1]]
            if radius_placement_mode and selected_mode!=radius_placement_mode:
                raise ValueError("Conflicting radius placement selections")
            radius_placement_mode=selected_mode
            instruction="半径"
    if radius_placement_mode is None:
        radius_placement_mode="midpoint"
    if radius_placement_mode not in ("midpoint","text_edge"):
        raise ValueError("Choose midpoint or text_edge")
    if instruction is not None and requested_roles is not None:
        raise ValueError("Choose one representation of the current instruction")
    direct=instruction is not None or requested_roles is not None
    known=set().union(*(a|b for a,b in RULES.values()),FULL_DIMENSIONS)
    main_only=False
    if instruction is not None:
        terms=command_terms(instruction)
        if not terms or any(t not in TERMS for t in terms):
            return {"status":"unresolved_instruction","instruction":instruction,"tasks":[]}
        selected={r for t in terms for r in TERMS[t]}
        main_only="主要坐标" in terms and not any(t in terms for t in ("坐标","放样坐标"))
    else:
        if requested_roles is not None and not isinstance(requested_roles,(list,tuple,set)):
            raise ValueError("Expected a collection of role names")
        selected=set(requested_roles or [])
        if direct and (not selected or selected-known):
            raise ValueError("Unknown or empty requested role set")
    plans={};tasks=set();source_keys=set()
    feature_roles={"line":{"linear"},"arc":{"radius","included_angle_deg","arc_length"},
                   "road_width":{"cross_width"},"length_interval":{"station_length"},
                   "primary_coordinate":{"coordinate"}}
    for sheet in sheets:
        identity=sheet["view"]
        if not identity or identity in plans:raise ValueError("Distinct bound views required")
        title=sheet.get("title","");assigned=sheet.get("families")
        banned=set(sheet.get("forbidden",[]))
        if direct:
            if selected&banned:
                return {"status":"conflicting_scope","view":identity,"roles":sorted(selected&banned),"tasks":[]}
            roles=selected
        else:
            policy=sheet_policy(title,mode,assigned=assigned,required=sheet.get("required",()),
                                optional=sheet.get("optional",()),forbidden=banned,with_grid=sheet.get("with_grid"))
            if policy["status"]!="resolved":return dict(policy,tasks=[])
            roles=set(policy["required_if_present"])
        if direct and instruction is not None and "标高" in terms and "section" in sheet_families(title,assigned):
            roles=(set(roles)-{"design_level"})|{"section_level"}
            if roles & banned:return {"status":"conflicting_scope","view":identity,"tasks":[]}
        plans[identity]=sorted(roles)
    if not plans:return {"status":"target_scope_required","tasks":[]}
    for row in features:
        available=feature_roles.get(row["kind"],{row["kind"]})
        if available-known:raise ValueError("Unknown feature role: "+row["kind"])
        if not row.get("source") or row.get("segment") in (None,"") or not row.get("views"):
            raise ValueError("Expected source, component and actual view")
        for view in row["views"]:
            if view not in plans:continue
            if density_evidence is not None:
                source_keys.update((view,str(row["source"]),str(row["segment"]),role) for role in available)
            if main_only and row["kind"]=="coordinate":continue
            for role in available.intersection(plans[view]):
                if not direct and mode=="light" and row["kind"]=="coordinate" and plans[view]==sorted({"grid","coordinate","cross_width"}):continue
                tasks.add((view,str(row["source"]),str(row["segment"]),role))
    coverage = run_path(str(Path(__file__).with_name("dimension_coverage.py")))
    layout = run_path(str(Path(__file__).with_name("mixed_dimension_layout.py")))
    # Classify full-interval physical duplicates before density choices and placement.
    shared = coverage["shared_edge_omissions"](tasks, features)
    density = {}
    if density_evidence is not None:
        coverage["validate_depth_evidence"](density_evidence)
        snapshot = dict(density_evidence, features=features, observed=density_evidence.get("observed", []))
        for name in ("plaza_reviews", "plaza_coordinate_reviews", "construction_crowding"):
            snapshot[name] = [row for row in snapshot.get(name, []) if row["view"] in plans]
        omitted, decisions = layout["density_omissions"](snapshot, source_keys)
        density["scoped_omissions"] = [dict(key=key, reason=omitted[key]) for key in sorted(tasks & omitted.keys())]
        density["plaza_decisions"] = decisions
        tasks.difference_update(omitted)
        if omitted and shared:
            # Never remove the lower expression if the responsible upper control was dropped.
            shared = coverage["shared_edge_omissions"](tasks, features)
    tasks.difference_update(shared)
    if density_evidence is not None:
        needed, covered = layout["detail_coverage"](snapshot, source_keys - omitted.keys(), decisions)
        transfers = needed & tasks
        density["detail_needed"] = sorted(transfers)
        density["detail_pending"] = sorted(transfers - covered.keys())
        density["covered_in_detail"] = [dict(key=key, **covered[key]) for key in sorted(transfers & covered.keys())]
        tasks.difference_update(transfers)
    batches=layout["coordinate_batches"](features)
    coord_order={key:i for i,group in enumerate(batches.values()) for key in group}
    continuous={"grid","linear","station_length","arc_length","included_angle_deg","cross_width"}
    def phase(key):
        return 1 if key[-1]=="radius" else (2 if key[-1]=="coordinate" else 0)
    ordered=sorted(tasks,key=lambda key:(phase(key),coord_order.get(key,1),key))
    mixed=any("dimension" in sheet_families(sh.get("title",""),sh.get("families")) for sh in sheets)
    execution_sequence=[]
    if mixed:
        for family,roles in (("continuous",continuous),("radius",{"radius"}),("coordinate",{"coordinate"})):
            subset=[key for key in ordered if key[-1] in roles]
            if subset:
                execution_sequence.extend([dict(step=family,tasks=subset),
                                           dict(step=family+"_visual_review",views=sorted({k[0] for k in subset}))])
    for step in execution_sequence:
        if step["step"]=="coordinate":
            step.update(reserve_before_dimensions=False,placement="remaining_clear_space",
                        on_no_space="reduce_secondary_then_minimal_local_adjustment",
                        grid_priority="key_controls_only_unless_explicit_full")
        if step["step"]=="coordinate_visual_review":
            step.update(no_inter_coordinate_crossings=True,inspect=["sloping_leg","support","neighbour_text"])
    recipes={"native_annotation_execution": dict(NATIVE_EXECUTION_RECIPE)} if tasks else {}
    if any(key[-1] in FULL_DIMENSIONS|{"cross_width"} for key in tasks):
        from local_dimension_layout import TEXT_PLACEMENT_RECIPE
        recipes["dimension_text_placement"]=dict(TEXT_PLACEMENT_RECIPE)
        for step in execution_sequence:
            if any(key[-1] in FULL_DIMENSIONS|{"cross_width"} for key in step.get("tasks", [])):
                step["text_placement_recipe"]="dimension_text_placement"
    if any(key[-1]=="radius" for key in tasks):
        recipes["radius"]=run_path(str(Path(__file__).with_name("radius_arrow.py")))["NATIVE_RECIPE"]
        recipes["radius"]=dict(recipes["radius"], placement="use_reference_side_or_connected_road_run",
                               auto_flip_for_text=False, angle_text_gap="review_only_by_default",
                               radius_placement_mode=radius_placement_mode, allow_station_adjustment_on_source=True,
                               arrow_fraction=.5 if radius_placement_mode=="midpoint" else None,
                               edge_fallback="midpoint",
                               rod_or_arrow_over_continuous_text="allowed",
                               continuous_text_position="native_default")
        for step in execution_sequence:
            if step["step"] in ("radius", "radius_visual_review"):
                step["recipe"]="radius"
                if step["step"]=="radius_visual_review":
                    step.update(native_readback="radius_arrow.py --native-stations",
                                print_scope="affected_sheets")
    road_layout={"runs":[],"shared_handles_requiring_review":[]}
    spacing_rules={}
    if radius_spacing_by_view:
        if not set(radius_spacing_by_view)<=set(plans):raise ValueError("Unbound spacing view")
        if any(ref.get("view",view)!=view for view,ref in radius_spacing_by_view.items()):
            raise ValueError("Spacing calibration belongs to a different viewport")
        measure=run_path(str(Path(__file__).with_name("radius_text_spacing.py")))["target"]
        spacing_rules={view:measure(ref) for view,ref in radius_spacing_by_view.items()}
        for step in execution_sequence:
            if step["step"] in ("radius","radius_visual_review"):
                step["required_paper_spacing"]=spacing_rules
                step["spacing_entry"]="--radius-spacing-plan" if step["step"]=="radius" else "--radius-spacing-audit"
        if "radius" in recipes:
            recipes["radius"]["requested_text_clearance"]={"unit":"paper_mm","extra_digit_advances":2,
                "plan":"--radius-spacing-plan","actual_print":"--radius-spacing-audit","views":sorted(spacing_rules)}
    if any(row.get("layout_by_view") for row in features):
        planner=run_path(str(Path(__file__).with_name("road_chain_layout.py")))
        road_layout=planner["plan_road_chains"](ordered,features,radius_spacing_by_view,radius_placement_mode)
        held_views=set();radius_pending=set()
        for run in road_layout["runs"]:
            for row in run["rows"]:
                if ((set(row["required"]) & continuous) and
                    (row["missing_native"] is None or set(row["missing_native"]) & continuous
                     or row["edge_band_h"] is None or any(k.startswith("continuous_") for k in row["readback_conflicts"]))):
                    held_views.add(run["view"])
                if "radius" in row["required"] and (row["missing_native"] is None or "radius" in row["missing_native"] or
                                                     "radius_side" in row["readback_conflicts"] or
                                                     (row["radius_text_spacing"] and not row["radius_text_spacing"].get("readback_passes",False))):
                    radius_pending.add(run["view"])
        for step in execution_sequence:
            if step["step"] in ("continuous","radius"):
                step["placement_source"]="road_layout.runs"
            blocked=held_views | radius_pending if step["step"].startswith("coordinate") else held_views
            if step["step"] in ("radius","coordinate") and blocked:
                step["held_tasks"]=[key for key in step["tasks"] if key[0] in blocked]
                step["tasks"]=[key for key in step["tasks"] if key[0] not in blocked]
                step["resume_after"]="recheck_preceding_phase_on_affected_sheet"
            if step["step"] in ("radius_visual_review","coordinate_visual_review") and blocked:
                step["held_views"]=sorted(set(step["views"]) & blocked)
                step["views"]=sorted(set(step["views"]) - blocked)
    native_plan=plan_native_execution(native_execution_context or (), tasks)
    writable={key for key, execution in native_plan.items() if execution["selected"]}
    local_result={}
    if local_dimension_scenes:
        from local_dimension_layout import solve_scene, apply_run_bands
        scoped=set()
        targeted = any("repair_scope" in scene for scene in local_dimension_scenes)
        if targeted and any("repair_scope" not in scene for scene in local_dimension_scenes):
            raise ValueError("局部返修请逐幅明确可移动对象")
        changed=set()
        results={}
        chosen=set()
        for scene in local_dimension_scenes:
            scene=apply_run_bands(scene, road_layout)
            if radius_spacing_by_view and scene["view"] in radius_spacing_by_view:
                scene=dict(scene,radius_spacing_calibration=radius_spacing_by_view[scene["view"]])
            view=scene["view"]
            handles = {h.upper() for h in scene["repair_scope"]["handles"]} if targeted else None
            members={(view,str(row["source"]),str(row["segment"]),row["role"]) for row in scene["members"]
                     if handles is None or str(row.get("handle","")).upper() in handles}
            if view in results or not members or not members<=tasks:
                raise ValueError("Invalid local dimension scene scope")
            scoped.update(members)
            results[view]=solve_scene(scene, tasks, native_execution=native_plan if native_execution_context is not None else None)
            chosen.update(row["key"] for row in results[view]["selected"])
            if targeted:
                writes=set(results[view].get("write_handles",[]))
                changed.update(row["key"] for row in results[view]["selected"] if row["candidate"]["handle"] in writes)
        if targeted:
            writable=changed.copy()
            phases={s["repair_scope"]["phase"] for s in local_dimension_scenes}
            execution_sequence=[step for step in execution_sequence if
                                any(step["step"] in (phase,phase+"_visual_review") for phase in phases)]
            local_result["recheck_changed_neighbours_after_save"]=True
            for step in execution_sequence:
                if "tasks" in step:
                    step["tasks"]=[key for key in step["tasks"] if key in changed]
                if "views" in step:
                    step["views"]=[v for v in step["views"] if v in results]
        writable.difference_update(scoped - chosen)
        local_result["local_dimension_layout"]=results
        for step in execution_sequence:
            if step["step"] in ("continuous","radius"):
                candidates=set(step["tasks"]) & scoped
                if candidates:
                    step["local_placement_keys"]=sorted(candidates & chosen)
                    step["held_local_placement_keys"]=sorted(candidates - chosen)
                    step["tasks"]=[key for key in step["tasks"] if key not in candidates - chosen]
    if native_execution_context is not None:
        for step in execution_sequence:
            if "tasks" in step:
                blocked=set(step["tasks"]) - writable
                step["held_native_execution_keys"]=sorted(blocked)
                step["tasks"]=[key for key in step["tasks"] if key not in blocked]
        for step in execution_sequence:
            writable.difference_update(step.get("held_tasks", []))
    return {"status":"planned","recipes":recipes,"scope":"requested_roles" if direct else "sheet_task",
            "road_layout":road_layout,"radius_spacing_targets":spacing_rules,"radius_spacing_by_view":radius_spacing_by_view or {},
            "shared_edge_controls":sorted(shared.items()),"roles_by_view":plans,"execution_sequence":execution_sequence,
            "tasks":ordered,"overall_depth":mode,"native_execution":list(native_plan.values()),
            "writable_tasks":[key for key in ordered if key in writable],**density,**local_result}
