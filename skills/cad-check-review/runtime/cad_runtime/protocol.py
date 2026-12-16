"""V736 operation contracts; no file or CAD access."""
import math, re
from .common import check


KINDS = {
    "model_roots_copy_scaled": ({"targets","offsets","scale","base_point","protected_original","protected_original_sha256"},set()),
    "model_roots_copy": ({"targets","offsets","protected_original","protected_original_sha256"},set()),
    "model_block_move": ({"target","offset","protected_original","protected_original_sha256"},set()),
    "shared_block_text": ({"texts","expected_source_sha256"},set()),
    "block_endpoint_move": ({"block","pipe","translation","expected_start","protected_far_end","proposal","proposal_sha256"},set()),
    "xref_attach": ({"relative_path","xref_sha256","name","layer"},{"remove"}),
    "xref_instantiate": ({"relative_path","xref_sha256","name","layer","reuse_definition"},{"container","nested_instance"}),
    "annotation_layout": ({"layout_edits"},set()),
    "image_repath": ({"definition","expected_path","relative_path","image_sha256"},set()),
    "reference_read": (set(),set()),
    "xref_bind": ({"xrefs"},set()),
    "linear_dimension_create": ({"layout","template_handle","template_layer","expected_template_grips","items"},set()),
    "dimension_endpoints": ({"dimensions"},set()),
    "dimension_text_move": ({"dimension_texts"},set()),
    "model_copy_translate": ({"targets","translation"},set()),
    "composing_scale": ({"handle","layout","layer","expected_text","before_scale","after_scale"},set()),
    "composing_bearing": ({"handle","layout","layer","expected_text","expected_grips","bearing"},set()),
    "composing_text": ({"handle","layout","layer","expected_text","line_index","replacement"},set()),
    "viewport_restore": ({"source","source_layout","source_handle","target_layout","offset"},set()),
    "layout_import": ({"source","source_layout","target_layout"},set()),
    "layout_delete": ({"layout","replacement_layout"},set()),
    "purge_unused": (set(),set()),
    "paper_roots_activate": ({"layout","targets"},set()),
    "paper_leaders_copy": ({"source","source_layout","target_layout","source_targets","offset"},set()),
    "frame_space_copy": ({"source","source_layout","target_layout","source_targets","source_origin","placements"},set()),
    "paper_roots_copy": ({"source","source_layout","target_layout","source_targets"},{"frozen_layer_pairs"}),
    "paper_index_create": ({"layout","boundary_template","index_template","expected_index_label","items"},set()),
    "table_rows_move": ({"source_table","target_table","rows","insert_before","renumber"},set()),
    "table_expand": ({"tables"},set()),
    "paper_patch": ({"items"},set()),
    "native_annotation_update": ({"annotations"},set()),
    "coord_update": ({"axis_order","items"},{"display_only"}),
    "index_anchor": ({"indexes"},set()),
    "hatch_pattern": ({"hatches"},set()),
    "source_register": ({"path", "expected_sha256", "role"}, set()),
    "text_read": (set(), {"handles","styles","source","keywords"}),
    "text_style_import": ({"source","styles"}, set()),
    "text_format": ({"texts"}, set()),
    "groundcover_update": ({"items"}, set()),
    "table_patch": ({"tables"}, set()),
    "groundcover_create": ({"items"}, set()),
    "table_read": ({"handles"}, set()),
    "viewport_freeze": ({"layout","freezes"}, set()),
    "text_patch": ({"layout","texts"}, set()),
    "paper_transform": ({"layout","transforms"}, set()),
    "coord_create": ({"axis_order","items"}, {"new_layers"}),
    "plant_layers": ({"roles"}, set()),
    "native_details": ({"handles"}, set()),
    "viewport_details": ({"handles","layers"}, set()),
    "inspect": ({"space"}, {"handles", "bounds", "view","polyline_widths","width_layers"}),
    "page_map": ({"layout", "title_contains", "frame_block_prefix", "grid_block_name"}, set()),
    "erase": ({"targets"}, set()),
    "hatch": ({"template", "template_layer", "expected_pattern", "parts"}, {"expected_color", "replace_target"}),
    "transfer": ({"source", "old_targets", "source_targets"}, set()),
    "copy_transform": ({"layout", "frame_block_prefix", "grid_block_name", "pairs"}, set()),
    "switch": ({"next_path"}, {"required_layers"}),
    "close": (set(), set()),
    "layer_patch": ({"layers"}, set()),
    "paper_read": ({"source", "source_layout", "handles"}, set()),
    "paper_copy": ({"source", "source_layout", "target_layout", "source_frame", "source_targets", "target_frames"}, {"target_layer"}),
    "paper_entities_copy": ({"source", "source_layout", "target_layout", "source_frame", "source_targets", "target_frames"}, {"target_layer"}),
    "paper_note": ({"source", "source_layout", "target_layout", "source_frame", "source_targets", "target_frames", "note_text"}, {"target_layer"}),
    "entity_display": ({"entities"}, {"new_layers","definitions"}),
    "polyline_sync": ({"source", "pairs"}, set()),
    "polyline_create": ({"creations"},set()),
    "polyline_edit": ({"edits"},set()),
    "polyline_offset": ({"offsets"},set()),
    "base_replace": ({"source", "source_targets", "old_targets", "protected_targets", "deferred_targets"}, {"source_groups"}),
    "model_import": ({"source", "source_targets", "old_targets", "protected_targets", "deferred_targets"}, {"source_groups","unused_layer_colors","rebuild_xrefs"}),
    "viewport_camera": ({"source","source_layout","target_layout","pairs"},set()),
    "viewport_layers": ({"source","source_layout","target_layout","pairs","layer_pairs","protected_layers"},set()),
}

BRIDGE_KINDS = {"coord_create","viewport_details","plant_layers","native_details","layer_patch", "paper_read", "paper_copy", "paper_note", "entity_display", "polyline_sync", "base_replace","viewport_camera","viewport_layers"}
MUTATING_KINDS = {"coord_create","plant_layers","erase", "hatch", "transfer", "copy_transform", "layer_patch", "paper_copy", "paper_note", "entity_display", "polyline_sync", "base_replace","viewport_camera","viewport_layers"}
BRIDGE_KINDS.update({'paper_transform','text_style_import','text_read','text_format','groundcover_update','table_patch','viewport_freeze','text_patch','hatch','inspect','groundcover_create','table_read'})
BRIDGE_KINDS.add('source_register')
BRIDGE_KINDS.add('switch')
BRIDGE_KINDS.add('model_import')
BRIDGE_KINDS.add('xref_instantiate')
MUTATING_KINDS.add('xref_instantiate')
MUTATING_KINDS.add('model_import')
BRIDGE_KINDS.add('page_map')
BRIDGE_KINDS.update({"coord_update","index_anchor","hatch_pattern","paper_entities_copy"})
MUTATING_KINDS.update({"coord_update","index_anchor","hatch_pattern","paper_entities_copy"})
BRIDGE_KINDS.add('native_annotation_update')
MUTATING_KINDS.add('native_annotation_update')
BRIDGE_KINDS.update({'composing_text','composing_scale'})
MUTATING_KINDS.update({'composing_text','composing_scale'})
BRIDGE_KINDS.add('composing_bearing')
MUTATING_KINDS.add('composing_bearing')
BRIDGE_KINDS.add('annotation_layout')
MUTATING_KINDS.add('annotation_layout')
BRIDGE_KINDS.add('dimension_text_move')
MUTATING_KINDS.add('dimension_text_move')
BRIDGE_KINDS.add('model_copy_translate')
MUTATING_KINDS.add('model_copy_translate')
BRIDGE_KINDS.add('dimension_endpoints')
MUTATING_KINDS.add('dimension_endpoints')
BRIDGE_KINDS.add('linear_dimension_create')
MUTATING_KINDS.add('linear_dimension_create')
BRIDGE_KINDS.update({"polyline_edit","polyline_offset","polyline_create"})
MUTATING_KINDS.update({"polyline_edit","polyline_offset","polyline_create"})
MUTATING_KINDS.update({'paper_transform','text_style_import','text_format','groundcover_update','table_patch','viewport_freeze','text_patch','groundcover_create'})


BRIDGE_KINDS.add("paper_patch")
MUTATING_KINDS.add("paper_patch")

BRIDGE_KINDS.add("table_expand")
MUTATING_KINDS.add("table_expand")
BRIDGE_KINDS.add("table_rows_move")
MUTATING_KINDS.add("table_rows_move")
BRIDGE_KINDS.add("paper_index_create")
MUTATING_KINDS.add("paper_index_create")

BRIDGE_KINDS.add("paper_roots_activate")
MUTATING_KINDS.add("paper_roots_activate")
BRIDGE_KINDS.add("paper_leaders_copy")
MUTATING_KINDS.add("paper_leaders_copy")
BRIDGE_KINDS.add("frame_space_copy")
MUTATING_KINDS.add("frame_space_copy")
BRIDGE_KINDS.add("paper_roots_copy")
MUTATING_KINDS.add("paper_roots_copy")

BRIDGE_KINDS.update({"layout_import","purge_unused","viewport_restore","layout_delete"})
MUTATING_KINDS.update({"layout_import","purge_unused","viewport_restore","layout_delete"})
BRIDGE_KINDS.update({"xref_bind","image_repath"})
BRIDGE_KINDS.add("xref_attach")
MUTATING_KINDS.add("xref_attach")
BRIDGE_KINDS.add("reference_read")
MUTATING_KINDS.update({"xref_bind","image_repath"})

BRIDGE_KINDS.add("block_endpoint_move")
MUTATING_KINDS.add("block_endpoint_move")

BRIDGE_KINDS.add("shared_block_text")
MUTATING_KINDS.add("shared_block_text")

BRIDGE_KINDS.add("model_block_move")
MUTATING_KINDS.add("model_block_move")

BRIDGE_KINDS.add("model_roots_copy")
MUTATING_KINDS.add("model_roots_copy")

BRIDGE_KINDS.add("model_roots_copy_scaled")
MUTATING_KINDS.add("model_roots_copy_scaled")

SUCCESS = {
    "model_roots_copy_scaled":"SAVED_STILL_OPEN",
    "model_roots_copy":"SAVED_STILL_OPEN",
    "model_block_move":"SAVED_STILL_OPEN",
    "shared_block_text":"SAVED_STILL_OPEN",
    "block_endpoint_move":"SAVED_STILL_OPEN",
    "xref_attach":"SAVED_STILL_OPEN","xref_instantiate":"SAVED_STILL_OPEN",
    "image_repath":"SAVED_STILL_OPEN",
    "reference_read":"NATIVE_REFERENCES_READ",
    "xref_bind":"SAVED_STILL_OPEN",
    "linear_dimension_create":"SAVED_STILL_OPEN",
    "dimension_endpoints":"SAVED_STILL_OPEN",
    "model_copy_translate":"SAVED_STILL_OPEN",
    "composing_text":"SAVED_STILL_OPEN",
    "composing_scale":"SAVED_STILL_OPEN",
    "composing_bearing":"SAVED_STILL_OPEN",
    "annotation_layout":"SAVED_STILL_OPEN",
    "dimension_text_move":"SAVED_STILL_OPEN",
    "viewport_restore": "SAVED_STILL_OPEN",
    "layout_import": "SAVED_STILL_OPEN",
    "layout_delete": "SAVED_STILL_OPEN",
    "purge_unused": "SAVED_STILL_OPEN",
    "paper_roots_activate": "SAVED_STILL_OPEN",
    "paper_leaders_copy": "SAVED_STILL_OPEN",
    "frame_space_copy": "SAVED_STILL_OPEN",
    "paper_roots_copy": "SAVED_STILL_OPEN",
    "paper_index_create": "SAVED_STILL_OPEN",
    "table_rows_move": "SAVED_STILL_OPEN",
    "table_expand": "SAVED_STILL_OPEN",
    "paper_patch": "SAVED_STILL_OPEN",
    "coord_update":"SAVED_STILL_OPEN",
    "index_anchor":"SAVED_STILL_OPEN",
    "native_annotation_update":"SAVED_STILL_OPEN",
    "hatch_pattern":"SAVED_STILL_OPEN", "paper_entities_copy":"SAVED_STILL_OPEN",
    "polyline_create":"SAVED_STILL_OPEN", "polyline_edit":"SAVED_STILL_OPEN", "polyline_offset":"SAVED_STILL_OPEN",
    "source_register": "SOURCE_REGISTERED_NO_DRAWING_CHANGE",
    "paper_transform":"SAVED_STILL_OPEN",
    "text_style_import":"SAVED_STILL_OPEN", "text_read":"BOUND_TEXT_READ", "text_format":"SAVED_STILL_OPEN",
    "groundcover_update":"SAVED_STILL_OPEN",
    "table_patch":"SAVED_STILL_OPEN",
    "groundcover_create":"SAVED_STILL_OPEN", "table_read":"BOUND_NATIVE_DETAILS_READ",
    "viewport_freeze":"SAVED_STILL_OPEN","text_patch":"SAVED_STILL_OPEN",
    "coord_create": "SAVED_STILL_OPEN",
    "plant_layers": "SAVED_STILL_OPEN",
    "native_details": "BOUND_NATIVE_DETAILS_READ",
    "viewport_details": "BOUND_NATIVE_DETAILS_READ",
    "inspect": "SCOPED_READ_ONLY_INSPECTION", "page_map": "PAGE_MAP_READ_ONLY",
    "erase": "SAVED_STILL_OPEN", "hatch": "SAVED_STILL_OPEN",
    "transfer": "SAVED_STILL_OPEN", "copy_transform": "SAVED_STILL_OPEN",
    "switch": "CURRENT_SAVED_BEFORE_SWITCH",
    "layer_patch": "SAVED_STILL_OPEN", "paper_copy": "SAVED_STILL_OPEN", "polyline_sync": "SAVED_STILL_OPEN",
    "paper_read": "BOUND_PAPER_READ_ONLY",
    "base_replace": "SAVED_STILL_OPEN",
    "model_import": "SAVED_STILL_OPEN",
    "paper_note": "SAVED_STILL_OPEN", "entity_display": "SAVED_STILL_OPEN",
    "viewport_camera":"SAVED_STILL_OPEN","viewport_layers":"SAVED_STILL_OPEN",
}


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def bounds(value, strict=False):
    check(isinstance(value, list) and len(value) == 4 and all(number(x) for x in value), "BOUNDS: 必须是[minX,minY,maxX,maxY]有限数字")
    check(value[0] <= value[2] and value[1] <= value[3], "BOUNDS_ORDER")
    if strict: check(value[0] < value[2] and value[1] < value[3], "BOUNDS_EMPTY")


def target(value):
    check(isinstance(value, dict) and set(value) == {"handle", "type", "layer", "bounds"}, "TARGET: 需真实handle/type/layer/bounds四项")
    check(isinstance(value["handle"], str) and re.fullmatch(r"[0-9A-Fa-f]+", value["handle"]), "TARGET_HANDLE")
    check(all(isinstance(value[k], str) and value[k] for k in ("type", "layer")), "TARGET_TYPE_LAYER")
    bounds(value["bounds"])


def targets(values, empty=False):
    check(isinstance(values, list) and (values or empty), "TARGET_LIST_EMPTY")
    for value in values: target(value)
    check(len({v["handle"].upper() for v in values}) == len(values), "TARGET_DUPLICATE")


COORD_CREATE_FIELDS = {"template_handle", "expected_template_rotation", "grips", "layer"}
COORD_UPDATE_DISPLAY = {"template_handle", "layout", "layer", "expected", "grips"}
COORD_UPDATE_VALUE = COORD_UPDATE_DISPLAY | {"world_xy"}
COORD_EXPECTED_FIELDS = {"x_value", "y_value", "rotation", "grips"}
COORD_LAYER_FIELDS = {"name", "color"}


def parameter_contract(kind):
    required, optional = KINDS[kind]
    result = {"required":sorted(required), "optional":sorted(optional)}
    if kind == "inspect":
        result.update(width_read={"polyline_widths":True,"width_layers_example":["DGX"],"output":"width_info contains poly_type, width_type_supported (legacy Polyline2d: SimplePoly only), native vertex_widths, defaults for old 2D, layer/entity lineweight, model elevation. Plot overrides and unresolved block inheritance remain separate."},bounds_example={"space":"Model","bounds":[100,200,120,220]},
            scope="未知句柄时直接给模型空间 WCS 矩形；省略 handles 和 view。范围匹配有包围框并与矩形相交的模型根对象。回执 entities 可按层和类型筛选；这是候选清单。")
    if kind == "coord_create":
        result.update(item_fields={"items[]":{"required":sorted(COORD_CREATE_FIELDS),
                      "not_accepted":["layout","world_xy"]},
                      "new_layers[]":{"required":sorted(COORD_LAYER_FIELDS),"optional":["freeze_viewports"]}},
            scope="使用模型空间中实际的三夹点 TDbSymbCoord 作母样。以 grips[0] 取新测点，YX 对应 XValue=Y、YValue=X。layout 和 world_xy 不传。")
    elif kind == "coord_update":
        result.update(item_fields={"items[] (display_only=true)":{"required":sorted(COORD_UPDATE_DISPLAY),
                                   "not_accepted":["world_xy"]},
                      "items[] (display_only=false or omitted)":{"required":sorted(COORD_UPDATE_VALUE)},
                      "items[].expected":{"required":sorted(COORD_EXPECTED_FIELDS)}},
            scope="Model 仅支持 display_only=true 并固定第一个夹点；移动测点或改数值只适用于实际纸空间布局，并显式提供 world_xy。")
    if kind in ("coord_create","coord_update"):
        result["grips"]="三个有限 XYZ 点，依次为测点、折点、文本控制点。两段有长度，夹角为直角或钝角。axis_order 为 YX。"
    return result


def exact_fields(row, required, code, where, optional=()):
    check(isinstance(row,dict), f"{code} at {where}: expected JSON object")
    missing = sorted(required - row.keys())
    extra = sorted(row.keys() - required - set(optional))
    if missing or extra:
        check(False, f"{code} at {where}: missing={missing}, unexpected={extra}, "
                     f"required={sorted(required)}, optional={sorted(optional)}")



def validate_planting_shelf(row, create):
    fields={"layer","expected","side_template","grips"}
    fields.update({"template_handle","up_text","down_text"} if create else {"handle"})
    check(set(row)==fields or (create and set(row)==fields|{"scale"}),"DUAL_SHELF_FIELDS")
    src=row["template_handle" if create else "handle"]
    check(all(isinstance(h,str) and re.fullmatch(r"[a-fA-F0-9]+",h) for h in (src,row["side_template"])),"DUAL_SHELF_HANDLES")
    check(isinstance(row["layer"],str) and row["layer"].strip(),"DUAL_SHELF_LAYER")
    e=row["expected"]
    check(isinstance(e,dict) and set(e)=={"up","down","grips","scale","height","rotation"},"DUAL_SHELF_EXPECTED")
    labels=[e["up"],e["down"],e["height"]]
    if create:
        check(src.upper()==row["side_template"].upper(),"SAME_CREATE_DONOR_REQUIRED")
        labels.extend([row["up_text"],row["down_text"]])
    check(all(isinstance(t,str) and t.strip() and all(ord(c)>=32 for c in t) for t in labels),"DUAL_SHELF_TEXT")
    check(number(e["rotation"]) and all(number(v) and v>0 for v in (e["scale"],row.get("scale",1))),"DUAL_SHELF_SCALE")
    for g,n in ((e["grips"],5),(row["grips"],3)):
        check(isinstance(g,list) and len(g)==n and all(isinstance(p,list) and len(p)==3 and all(number(v) for v in p) for p in g),"DUAL_SHELF_GRIPS")
    g=row["grips"]
    if not create:check(math.dist(e["grips"][2],g[2])<1e-7,"KEEP_SHELF_ANCHOR")
    u=[x-y for x,y in zip(g[1],g[0])];v=[x-y for x,y in zip(g[2],g[0])]
    nu,nv=math.hypot(*u),math.hypot(*v)
    check(nu>1e-6 and nv>1e-6 and abs(u[2])+abs(v[2])<1e-7 and sum(a*b for a,b in zip(u,v))<=1e-8*nu*nv,"ACUTE_OR_EMPTY_SHELF")
    if create or row["side_template"].upper()==src.upper():
        origin=[x-y for x,y in zip(e["grips"][1],e["grips"][0])]
        check(math.hypot(*origin)>1e-6 and sum(x*y for x,y in zip(origin,u))>(1-1e-9)*nu*math.hypot(*origin),"REQUIRE_SAME_SIDE_TEMPLATE")

def validate(kind, params):
    check(kind in KINDS, "UNSUPPORTED_KIND: 先describe；不让CAD试错")
    check(isinstance(params, dict), "PARAMS_OBJECT_REQUIRED")
    required, optional = KINDS[kind]
    check(not (set(params) - required - optional), "UNKNOWN_FIELDS:" + ",".join(sorted(set(params) - required - optional)))
    check(required <= set(params), "MISSING_FIELDS:" + ",".join(sorted(required - set(params))))
    if kind == "model_roots_copy_scaled":
        from .model_roots_copy_scaled import validate as validate_model_roots_copy_scaled
        validate_model_roots_copy_scaled(params)
    elif kind == "model_roots_copy":
        from .model_roots_copy import validate as validate_model_roots_copy
        validate_model_roots_copy(params)
    elif kind == "model_block_move":
        from .model_block_move import validate as validate_model_block_move
        validate_model_block_move(params)
    elif kind == "shared_block_text":
        from .shared_block_text import validate as validate_shared_block_text
        validate_shared_block_text(params)
    elif kind == "block_endpoint_move":
        from .block_endpoint_move import validate as validate_block_endpoint_move
        validate_block_endpoint_move(params)
    elif kind == 'paper_roots_activate':
        from .paper_roots_copy import validate_paper_roots_copy
        validate_paper_roots_copy({'source':'placeholder.dwg','source_layout':params['layout'],'target_layout':params['layout'],'source_targets':params['targets']})
    elif kind == 'frame_space_copy':
        from .frame_space_copy import validate as validate_frame_space_copy
        validate_frame_space_copy(params)
    elif kind == 'paper_roots_copy':
        from .paper_roots_copy import validate_paper_roots_copy
        validate_paper_roots_copy(params)
    elif kind == 'paper_index_create':
        from .paper_index_create import validate_paper_index_create
        validate_paper_index_create(params)
    elif kind == 'table_rows_move':
        from .table_rows_move import validate_table_rows_move
        validate_table_rows_move(params)
    elif kind == 'table_expand':
        from .table_expand import validate_table_expand
        validate_table_expand(params)
    elif kind == 'paper_patch':
        from .paper_patch import validate_paper_patch
        validate_paper_patch(params)
    elif kind == 'source_register':
        check(isinstance(params['path'],str) and params['path'].lower().endswith('.dwg'), 'SOURCE_DWG_REQUIRED')
        check(isinstance(params['expected_sha256'],str) and re.fullmatch('[a-f0-9]{64}',params['expected_sha256']), 'SOURCE_HASH_REQUIRED')
        check(params['role'] in ('garden','planting','reference'), 'SOURCE_ROLE_REQUIRED')
    if kind=='paper_leaders_copy':
        from .paper_roots_copy import validate_paper_roots_copy
        validate_paper_roots_copy(params)
        check(all(t['type']=='TDbSymbMultiLeader' for t in params['source_targets']),'EXACT_NATIVE_MULTILEADERS_ONLY')
        v=params['offset'];check(isinstance(v,list) and len(v)==2 and all(number(x) for x in v),'FINITE_PAPER_OFFSET_REQUIRED')
    if kind in ('xref_attach','xref_instantiate'):
        check(isinstance(params['relative_path'],str) and bool(re.fullmatch(r'\.\\[^\\/:*?"<>|]+\.(?i:dwg)',params['relative_path'])),'SAME_FOLDER_RELATIVE_DWG_REQUIRED')
        check(isinstance(params['xref_sha256'],str) and bool(re.fullmatch(r'[0-9a-f]{64}',params['xref_sha256'])),'XREF_SHA_REQUIRED')
        for key in ('name','layer'):
            check(isinstance(params[key],str) and params[key].strip() and not any(ord(c)<32 or c in '<>/\\":;?*|,=`' for c in params[key]),'EXACT_LOCAL_SYMBOL_NAME_REQUIRED')
        if kind=='xref_instantiate':
            check(isinstance(params['reuse_definition'],str) and bool(re.fullmatch(r'[0-9A-Fa-f]+',params['reuse_definition'])),'EXACT_XREF_DEFINITION_HANDLE_REQUIRED')
            if 'container' in params or 'nested_instance' in params:
                check('container' in params and 'nested_instance' in params,'NESTED_PREDECESSOR_AND_CONTAINER_REQUIRED')
                check(isinstance(params['nested_instance'],str) and bool(re.fullmatch(r'[0-9A-Fa-f]+',params['nested_instance'])),'EXACT_NESTED_INSTANCE_REQUIRED')
                row=params['container'];check(isinstance(row,dict) and set(row)=={'instance','definition','name','path'},'EXACT_CONTAINER_FIELDS_REQUIRED')
                for key in ('instance','definition'):check(isinstance(row[key],str) and bool(re.fullmatch(r'[0-9A-Fa-f]+',row[key])),'EXACT_CONTAINER_HANDLES_REQUIRED')
                for key in ('name','path'):check(isinstance(row[key],str) and row[key].strip() and not any(ord(c)<32 for c in row[key]),'EXACT_CONTAINER_NAME_PATH_REQUIRED')
        if 'remove' in params:
            row=params['remove'];check(isinstance(row,dict) and set(row)=={'instance','definition','name','path'},'EXACT_REMOVE_XREF_FIELDS_REQUIRED')
            for key in ('instance','definition'):
                check(isinstance(row[key],str) and bool(re.fullmatch(r'[0-9A-Fa-f]+',row[key])),'EXACT_REMOVE_XREF_HANDLE_REQUIRED')
            for key in ('name','path'):
                check(isinstance(row[key],str) and bool(row[key].strip()) and not any(ord(c)<32 for c in row[key]),'EXACT_OLD_XREF_NAME_PATH_REQUIRED')
    if kind=='image_repath':
        check(bool(re.fullmatch(r'[0-9A-Fa-f]+',params['definition'])),'IMAGE_DEFINITION_REQUIRED')
        check(isinstance(params['expected_path'],str) and bool(params['expected_path']),'EXACT_IMAGE_OLD_PATH_REQUIRED')
        check(bool(re.fullmatch(r'\.\\[^\\/:*?"<>|]+\.(?i:jpg|jpeg|png|bmp|tif|tiff)',params['relative_path'])),'SAME_FOLDER_RELATIVE_IMAGE_REQUIRED')
        check(bool(re.fullmatch(r'[0-9a-f]{64}',params['image_sha256'])),'IMAGE_SHA_REQUIRED')
    if kind=='xref_bind':
        rows=params['xrefs'];check(isinstance(rows,list) and rows,'EXACT_XREFS_REQUIRED')
        for row in rows:
            check(isinstance(row,dict) and set(row)=={'handle','name','path','sha256'},'EXACT_XREF_FIELDS_REQUIRED')
            check(isinstance(row['handle'],str) and re.fullmatch('[0-9a-fA-F]+',row['handle']),'EXACT_XREF_HANDLE_REQUIRED')
            check(isinstance(row['name'],str) and row['name'].strip() and not any(ord(c)<32 or c in '|*?' for c in row['name']),'EXACT_TOP_LEVEL_XREF_NAME_REQUIRED')
            check(isinstance(row['path'],str) and row['path'].lower().endswith('.dwg') and not any(ord(c)<32 for c in row['path']),'XREF_DWG_PATH_REQUIRED')
            check(isinstance(row['sha256'],str) and re.fullmatch('[0-9a-f]{64}',row['sha256']),'XREF_SHA256_REQUIRED')
        check(len({r['handle'].casefold() for r in rows})==len(rows) and len({r['name'].casefold() for r in rows})==len(rows),'UNIQUE_XREF_HANDLES_NAMES_REQUIRED')
    if kind in ("layout_import","viewport_restore"):
        check(isinstance(params["source"],str) and params["source"].lower().endswith(".dwg"),"SOURCE_DWG_REQUIRED")
        for key in ("source_layout","target_layout"):
            value=params[key]
            check(isinstance(value,str) and value.strip() and value.lower()!="model" and not any(c in value for c in "\r\n*?\"<>/\\|:;="),"EXACT_PAPER_LAYOUT_NAME_REQUIRED")
    if kind=="layout_delete":
        for key in ("layout","replacement_layout"):
            value=params[key]
            check(isinstance(value,str) and value.strip() and value.lower()!="model" and not any(ord(c)<32 or c in '*?"<>/\\|:;=' for c in value),"EXACT_PAPER_LAYOUT_NAME_REQUIRED")
        check(params["layout"].casefold()!=params["replacement_layout"].casefold(),"DISTINCT_REPLACEMENT_LAYOUT_REQUIRED")
    if kind=="viewport_restore":
        check(isinstance(params["source_handle"],str) and re.fullmatch("[0-9a-fA-F]+",params["source_handle"]),"EXACT_VIEWPORT_HANDLE_REQUIRED")
        v=params["offset"];check(isinstance(v,list) and len(v)==2 and all(number(x) for x in v),"FINITE_PAPER_OFFSET_REQUIRED")
    if kind == "switch" and "required_layers" in params:
        names = params["required_layers"]
        check(isinstance(names, list) and bool(names) and all(isinstance(n, str) and bool(n.strip()) and not any(ord(c)<32 or c in "*?" for c in n) for n in names), "EXACT_REQUIRED_LAYER_NAMES")
        check(len({n.casefold() for n in names}) == len(names), "UNIQUE_REQUIRED_LAYERS")
    for key in ("layout", "title_contains", "frame_block_prefix", "grid_block_name", "template", "template_layer", "expected_pattern", "source", "next_path", "source_layout", "target_layout", "target_layer"):
        if key in params: check(isinstance(params[key], str) and params[key].strip(), "EMPTY_FIELD:" + key)
    if kind in ('text_read','text_style_import'):
        if kind=='text_read':check(sum(k in params for k in ('handles','styles','keywords'))==1,'TEXT_READ_HANDLES_OR_STYLES_REQUIRED')
        if 'keywords' in params:check(isinstance(params['keywords'],list) and params['keywords'] and all(isinstance(w,str) and w.strip() for w in params['keywords']) and len(set(params['keywords']))==len(params['keywords']),'UNIQUE_NONEMPTY_KEYWORDS_REQUIRED')
        if 'styles' in params:
            names=params['styles'];check(isinstance(names,list) and (kind=='text_read' or names) and all(isinstance(n,str) and n.strip() and not any(ord(c)<32 for c in n) for n in names) and len({n.casefold() for n in names})==len(names),'UNIQUE_STYLE_NAMES_REQUIRED')
    if kind=='text_format':
        check(isinstance(params['texts'],list) and params['texts'],'TEXT_FORMAT_ITEMS_REQUIRED');seen=set()
        for t in params['texts']:
            check(isinstance(t,dict) and {'handle','layer','text','owner','before','after'}<=set(t)<={'handle','layer','text','owner','before','after','contents','location'},'TEXT_FORMAT_FIELDS')
            check(isinstance(t['handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',t['handle']) and t['handle'].upper() not in seen and isinstance(t['layer'],str) and t['layer'] and isinstance(t['text'],str),'TEXT_FORMAT_IDENTITY');seen.add(t['handle'].upper())
            o=t['owner'];check(isinstance(o,dict) and {'handle','name'}<=set(o)<={'handle','name','instances'} and isinstance(o['handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',o['handle']) and isinstance(o['name'],str) and o['name'],'TEXT_OWNER_IDENTITY')
            refs=o.get('instances',[]);check(isinstance(refs,list) and all(isinstance(h,str) and re.fullmatch(r'[0-9A-Fa-f]+',h) for h in refs) and len({h.upper() for h in refs})==len(refs),'EXACT_TEXT_REFERENCE_SCOPE')
            if 'contents' in t:check(isinstance(t['contents'],str),'TEXT_CONTENTS_STRING_REQUIRED')
            if 'location' in t:check(isinstance(t['location'],list) and len(t['location'])==3 and all(number(v) for v in t['location']),'FINITE_LOCATION_REQUIRED')
            for key in ('before','after'):
                f=t[key];check(isinstance(f,dict) and set(f)=={'style','height','width','attachment','line_spacing_style','line_spacing_factor'},'EXACT_TEXT_FORMAT_FIELDS')
                check(isinstance(f['style'],str) and f['style'] and all(number(f[n]) for n in ('height','width','line_spacing_factor')) and f['height']>0 and f['width']>=0 and .25<=f['line_spacing_factor']<=4 and type(f['attachment']) is int and 1<=f['attachment']<=9 and type(f['line_spacing_style']) is int and f['line_spacing_style'] in (1,2),'INVALID_TEXT_FORMAT')
    elif kind == 'linear_dimension_create':
        check(params['layout']=='Model' and isinstance(params['template_handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',params['template_handle']) and isinstance(params['template_layer'],str) and params['template_layer'].strip(),'LINEAR_DIMENSION_TEMPLATE_REQUIRED')
        grips=params['expected_template_grips'];check(isinstance(grips,list) and len(grips)>=5,'NATIVE_TEMPLATE_GRIPS_REQUIRED')
        for p in grips:check(isinstance(p,list) and len(p)==3 and all(number(v) for v in p),'FINITE_DIMENSION_POINT_REQUIRED')
        rows=params['items'];check(isinstance(rows,list) and rows,'LINEAR_DIMENSION_ITEMS_REQUIRED')
        for row in rows:
            check(isinstance(row,dict) and set(row)=={'start','end','dimension_point','expected_text'},'FIXED_TDIMMP_FIELDS_REQUIRED')
            for k in ('start','end','dimension_point'):
                p=row[k];check(isinstance(p,list) and len(p)==3 and all(number(v) for v in p),'FINITE_DIMENSION_POINT_REQUIRED')
            a,b,s=row['start'],row['end'],row['dimension_point'];check(math.dist(a,b)>1e-7 and abs(a[2]-b[2])<1e-7 and abs(a[2]-s[2])<1e-7 and abs((b[0]-a[0])*(s[1]-a[1])-(b[1]-a[1])*(s[0]-a[0]))>1e-7,'VALID_NATIVE_DIMENSION_POINTS_REQUIRED')
            value=row['expected_text'];check(isinstance(value,str) and re.fullmatch(r'[0-9]+(?:\.[0-9]+)?',value) and math.isfinite(float(value)) and float(value)>0,'POSITIVE_NATIVE_LENGTH_TEXT_REQUIRED')
    elif kind == 'annotation_layout':
        rows=params['layout_edits'];check(isinstance(rows,list) and rows,'LAYOUT_ITEMS_REQUIRED');seen=set()
        for row in rows:
            mode=row.get('mode') if isinstance(row,dict) else None
            check(mode in ('dimension_line','composing'),'LAYOUT_MODE_REQUIRED')
            fields={'handle','layout','layer','mode','expected_grips','displacement'}
            if mode=='composing':fields|={'expected_text','bearing','end'}
            if mode=='composing' and 'text_width' in row:
                fields.add('text_width');check(number(row['text_width']) and row['text_width']>0,'POSITIVE_COMPOSING_TEXT_WIDTH')
            check(set(row)==fields,'EXACT_LAYOUT_FIELDS')
            h=row['handle'];check(isinstance(h,str) and re.fullmatch(r'[0-9A-Fa-f]+',h) and h.upper() not in seen,'UNIQUE_LAYOUT_HANDLES');seen.add(h.upper())
            check(all(isinstance(row[k],str) and row[k].strip() for k in ('layout','layer')),'LAYOUT_OWNER_REQUIRED')
            g=row['expected_grips'];check(isinstance(g,list) and len(g) in ((5,8) if mode=='dimension_line' else (8,)),'LAYOUT_GRIPS_REQUIRED')
            for p in g+[row['displacement']]+([row['bearing'],row['end']] if mode=='composing' else []):check(isinstance(p,list) and len(p)==3 and all(number(v) for v in p),'FINITE_LAYOUT_POINT')
            check(abs(row['displacement'][2])<1e-7,'LAYOUT_XY_REQUIRED')
            if mode=='composing':check(isinstance(row['expected_text'],str) and len(row['expected_text'].split('\r\n'))==4,'COMPOSING_FOUR_LINES_REQUIRED')
    elif kind == 'dimension_text_move':
        rows=params['dimension_texts'];check(isinstance(rows,list) and rows,'DIMENSION_TEXT_TARGETS_REQUIRED');seen=set()
        for row in rows:
            check(isinstance(row,dict) and set(row)=={'handle','layout','layer','expected_grips','text_grip'},'EXACT_DIMENSION_TEXT_FIELDS')
            h=row['handle'];check(isinstance(h,str) and re.fullmatch(r'[0-9A-Fa-f]+',h) and h.upper() not in seen,'UNIQUE_DIMENSION_TEXT_HANDLES');seen.add(h.upper())
            check(all(isinstance(row[k],str) and row[k].strip() for k in ('layout','layer')),'EXACT_DIMENSION_OWNER_REQUIRED')
            g=row['expected_grips'];q=row['text_grip'];check(isinstance(g,list) and len(g) in (5,8),'FIVE_OR_EIGHT_DIMENSION_GRIPS_REQUIRED')
            for p in g+[q]:check(isinstance(p,list) and len(p)==3 and all(number(v) for v in p),'FINITE_DIMENSION_TEXT_POINT')
            u=[g[1][k]-g[0][k] for k in range(3)];length=math.sqrt(sum(x*x for x in u));check(length>1e-7,'LINEAR_DIMENSION_POINTS_REQUIRED');u=[x/length for x in u];d=[q[k]-g[4][k] for k in range(3)];cross=[d[1]*u[2]-d[2]*u[1],d[2]*u[0]-d[0]*u[2],d[0]*u[1]-d[1]*u[0]]
            check(math.dist(q,g[4])>1e-7 and abs(d[2])<1e-7 and math.sqrt(sum(x*x for x in cross))<1e-6,'TEXT_MOVE_PARALLEL_TO_DIMENSION_ONLY')
    elif kind == 'dimension_endpoints':
        rows=params['dimensions'];check(isinstance(rows,list) and rows,'DIMENSION_TARGETS_REQUIRED');seen=set()
        for row in rows:
            check(isinstance(row,dict) and set(row)=={'handle','layout','layer','expected_grips','grip2','grip3'},'EXACT_DIMENSION_ENDPOINT_FIELDS')
            h=row['handle'];check(isinstance(h,str) and re.fullmatch(r'[0-9A-Fa-f]+',h) and h.upper() not in seen,'UNIQUE_DIMENSION_HANDLE_REQUIRED');seen.add(h.upper())
            check(all(isinstance(row[k],str) and row[k].strip() for k in ('layout','layer')),'EXACT_DIMENSION_OWNER_REQUIRED')
            g=row['expected_grips'];check(isinstance(g,list) and len(g)==8,'DIMENSION_EXPECTED_EIGHT_GRIPS_REQUIRED')
            for p in g+[row['grip2'],row['grip3']]:check(isinstance(p,list) and len(p)==3 and all(number(v) for v in p),'FINITE_DIMENSION_POINT_REQUIRED')
            check(math.dist(row['grip2'],row['grip3'])>1e-7,'DISTINCT_SOURCE_POINTS_REQUIRED')
            check(math.dist(g[2],row['grip2'])>1e-7 or math.dist(g[3],row['grip3'])>1e-7,'DIMENSION_ENDPOINT_CHANGE_REQUIRED')
    elif kind == 'model_copy_translate':
        rows=params['targets'];check(isinstance(rows,list) and rows,'MODEL_COPY_TARGETS_REQUIRED')
        for row in rows:target(row)
        check(len({r['handle'].upper() for r in rows})==len(rows),'UNIQUE_MODEL_COPY_TARGETS_REQUIRED')
        d=params['translation'];check(isinstance(d,list) and len(d)==3 and all(number(v) for v in d) and any(abs(v)>1e-10 for v in d),'FINITE_NONZERO_WCS_TRANSLATION_REQUIRED')
    elif kind == 'composing_bearing':
        check(isinstance(params['handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',params['handle']) and all(isinstance(params[k],str) and params[k].strip() for k in ('layout','layer','expected_text')),'COMPOSING_BEARING_IDENTITY_REQUIRED')
        check(len(params['expected_text'].split('\r\n'))==4,'FOUR_LINE_COMPOSING_REQUIRED')
        g=params['expected_grips'];q=params['bearing'];check(isinstance(g,list) and len(g)==8,'COMPOSING_EXPECTED_EIGHT_GRIPS_REQUIRED')
        for p in g+[q]:check(isinstance(p,list) and len(p)==3 and all(number(v) for v in p),'FINITE_BEARING_POINT_REQUIRED')
        d=[q[i]-g[1][i] for i in range(3)];line=[g[2][i]-g[1][i] for i in range(3)];length=math.sqrt(sum(x*x for x in line));move=math.sqrt(sum(x*x for x in d))
        check(length>1e-7 and move>1e-7 and abs(d[2])<1e-7 and abs(sum(d[i]*line[i] for i in range(3))/length)<max(1e-6,move*1e-9) and (-line[1]*d[0]+line[0]*d[1])>0,'BEARING_RAISE_ONLY_REQUIRED')
    elif kind == 'composing_scale':
        check(isinstance(params['handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',params['handle']) and all(isinstance(params[k],str) and params[k].strip() for k in ('layout','layer','expected_text')),'COMPOSING_SCALE_IDENTITY_REQUIRED')
        check(len(params['expected_text'].split('\r\n'))==4,'FOUR_LINE_COMPOSING_REQUIRED')
        check(all(number(params[k]) and params[k]>0 for k in ('before_scale','after_scale')) and params['before_scale']!=params['after_scale'],'POSITIVE_CHANGED_NATIVE_SCALE_REQUIRED')
    elif kind == 'composing_text':
        check(isinstance(params['handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',params['handle']),'EXACT_COMPOSING_HANDLE_REQUIRED')
        check(all(isinstance(params[k],str) and params[k].strip() for k in ('layout','layer','expected_text','replacement')),'COMPOSING_TEXT_IDENTITY_REQUIRED')
        lines=params['expected_text'].split('\r\n');index=params['line_index'];replacement=params['replacement']
        check(len(lines)==4 and type(index) is int and 0<=index<4,'FOUR_LINE_COMPOSING_INDEX_REQUIRED')
        check('\r' not in replacement and '\n' not in replacement and lines[index]!=replacement,'ONE_CHANGED_LOGICAL_LINE_REQUIRED')
    elif kind == 'native_annotation_update':
        rows=params['annotations'];check(isinstance(rows,list) and rows,'ANNOTATION_TARGETS_REQUIRED');seen=set()
        for row in rows:
            required={'handle','type','layout','layer','expected','expected_grips'}
            check(isinstance(row,dict) and required<=set(row)<=required|{'text','text2','scale','up_text','bearing','target_layer','rotation','displacement','text_grip'},'NATIVE_ANNOTATION_FIELDS')
            h=row['handle'];check(isinstance(h,str) and re.fullmatch(r'[0-9A-Fa-f]+',h) and h.upper() not in seen,'UNIQUE_ANNOTATION_HANDLE_REQUIRED');seen.add(h.upper())
            check(all(isinstance(row[k],str) and row[k].strip() for k in ('layout','layer')),'EXACT_ANNOTATION_OWNER_REQUIRED')
            elevation=row['type']=='TDbSymbElevation';arrow=row['type']=='TDbSymbArrow'
            check(elevation or arrow or row['type']=='TDbSymbIndexPointer','SUPPORTED_NATIVE_ANNOTATION_REQUIRED')
            allowed=({'text','scale','rotation','displacement','text_grip'} if elevation else {'text','text2'} if arrow else {'up_text','bearing'})|{'target_layer'}
            check(bool(set(row)&allowed) and (set(row)-required)<=allowed,'NATIVE_ANNOTATION_CHANGE_SCOPE')
            keys={'Text','TextHeight','Scale','LayoutRotation'} if elevation else {'Text','Text2','Height','Scale','LayoutRotation'} if arrow else {'UpText','DownText','Height','Scale','LayoutRotation'}
            e=row['expected'];check(isinstance(e,dict) and set(e)==keys,'EXACT_NATIVE_PROPERTIES_REQUIRED')
            check(number(e['Scale']) and e['Scale']>0 and number(e['LayoutRotation']),'EXPECTED_NATIVE_NUMBERS')
            check(all(isinstance(e[k],str) for k in keys-{'Scale','LayoutRotation'}),'EXPECTED_NATIVE_TEXT_PROPERTIES')
            g=row['expected_grips'];check(isinstance(g,list) and len(g) in ((3,) if elevation else (5,) if arrow else (6,7)),'VERIFIED_ANNOTATION_GRIP_COUNT')
            if not elevation and not arrow and len(g)==7:check('up_text' not in row,'SEVEN_GRIP_BEARING_ONLY')
            points=g+([row['bearing']] if 'bearing' in row else [])+([row['displacement']] if 'displacement' in row else [])+([row['text_grip']] if 'text_grip' in row else [])
            if 'text_grip' in row:check(elevation and row['layout']=='Model' and set(row)-required=={'text_grip'},'MODEL_ELEVATION_TEXT_GRIP_ONLY')
            if 'displacement' in row:check(elevation and row['layout']=='Model' and set(row)-required=={'displacement'},'MODEL_ELEVATION_DISPLACEMENT_ONLY')
            for p in points:check(isinstance(p,list) and len(p)==3 and all(number(v) for v in p),'FINITE_ANNOTATION_POINT_REQUIRED')
            for key in ('text','text2','up_text','target_layer'):
                if key in row:check(isinstance(row[key],str) and row[key].strip(),'NONEMPTY_NATIVE_TEXT')
            if 'scale' in row:check(number(row['scale']) and row['scale']>0,'POSITIVE_NATIVE_SCALE')
            if 'rotation' in row:
                check(number(row['rotation']) and -360<=row['rotation']<=360,'ROTATION_DEGREES_REQUIRED')
                check(not set(row)&{'text','scale','text2','up_text','bearing'},'ELEVATION_ROTATION_ONLY')
    elif kind == 'index_anchor':
        rows=params['indexes'];check(isinstance(rows,list) and rows,'INDEX_TARGETS_REQUIRED');seen=set()
        for row in rows:
            check(isinstance(row,dict) and set(row)=={'handle','layout','layer','expected_grips','anchor'},'INDEX_ANCHOR_FIELDS')
            h=row['handle'];check(isinstance(h,str) and re.fullmatch(r'[0-9A-Fa-f]+',h) and h.upper() not in seen,'UNIQUE_INDEX_HANDLE_REQUIRED');seen.add(h.upper())
            check(all(isinstance(row[k],str) and row[k].strip() for k in ('layout','layer')),'EXACT_INDEX_OWNER_LAYER_REQUIRED')
            grips=row['expected_grips'];check(isinstance(grips,list) and len(grips)==7,'EXPECTED_SEVEN_GRIPS_REQUIRED')
            for point in grips+[row['anchor']]:check(isinstance(point,list) and len(point)==3 and all(number(v) for v in point),'FINITE_INDEX_POINT_REQUIRED')
    elif kind == 'hatch_pattern':
        rows=params['hatches'];check(isinstance(rows,list) and rows,'HATCH_EDITS_REQUIRED')
        for row in rows:
            check(isinstance(row,dict) and {'target','before','after'}<=set(row)<={'target','before','after','layout'},'HATCH_PATTERN_FIELDS')
            if 'layout' in row:check(isinstance(row['layout'],str) and row['layout'].strip(),'EXACT_LAYOUT_NAME_REQUIRED')
            target(row['target']);check(row['target']['type']=='AcDbHatch','NATIVE_HATCH_REQUIRED')
            for key in ('before','after'):
                p=row[key];check(isinstance(p,dict) and set(p)=={'pattern','scale'} and isinstance(p['pattern'],str) and re.fullmatch(r'[A-Za-z0-9_-]+',p['pattern']) and p['pattern'].upper()!='SOLID' and number(p['scale']) and p['scale']>0,'HATCH_PATTERN_SCALE')
        targets([r['target'] for r in rows])
    elif kind == 'groundcover_update':
        check(isinstance(params['items'],list) and params['items'],'UPDATE_ITEMS_REQUIRED');seen=set()
        for row in params['items']:
            if isinstance(row,dict) and "side_template" in row:
                check(all(isinstance(s,dict) and "side_template" in s for s in params["items"]),"SHELF_ONLY_MODEL_BATCH")
                validate_planting_shelf(row,False)
                check(row["handle"].upper() not in seen,"DUPLICATE_UPDATE_TARGET")
                seen.add(row["handle"].upper())
                check(row["side_template"]==row["handle"] or row["side_template"].upper() not in
                      {str(t.get("handle")).upper() for t in params["items"]},"DONOR_IS_ALSO_AN_UPDATE_TARGET")
                continue
            check(isinstance(row,dict) and {'handle','layer','expected'}<=set(row)<={'handle','layer','expected','grips','up_text','down_text','scale','layout','text_grip','rotation','display_delta'},'GROUNDCOVER_UPDATE_FIELDS')
            check(bool({'grips','up_text','down_text','scale','text_grip','rotation','display_delta'}&set(row)),'UPDATE_ACTION_REQUIRED')
            check(isinstance(row['handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',row['handle']) and row['handle'].upper() not in seen,'DUPLICATE_UPDATE_TARGET');seen.add(row['handle'].upper())
            check(isinstance(row['layer'],str) and row['layer'].strip(),'GROUNDCOVER_LAYER_REQUIRED')
            if 'layout' in row:check(isinstance(row['layout'],str) and row['layout'].strip(),'EXACT_LAYOUT_NAME_REQUIRED')
            e=row['expected'];short=isinstance(e,dict) and set(e) in ({'up','down'},{'up','down','scale'}) and 'grips' not in row and 'text_grip' not in row and 'rotation' not in row and 'display_delta' not in row
            check(short or (isinstance(e,dict) and set(e)=={'up','down','height','scale','rotation','grips'}),'GROUNDCOVER_EXPECTED_FIELDS')
            if short:
                check(all(isinstance(e[k],str) for k in ('up','down')),'UPDATE_EXPECTED_TEXT_REQUIRED')
            else:
                check(all(isinstance(e[k],str) for k in ('up','down','height')) and e['height'] and number(e['scale']) and e['scale']>0 and number(e['rotation']),'UPDATE_EXPECTED_TEXT_REQUIRED')
                g=e['grips'];check(isinstance(g,list) and len(g)>=3 and all(isinstance(p,list) and len(p)==3 and all(number(v) for v in p) for p in g),'GROUNDCOVER_GRIPS')
            if 'display_delta' in row:
                check(set(row)<= {'handle','layer','layout','expected','display_delta'},'DISPLAY_MOVE_ONLY_REQUIRED')
                check(len(e['grips'])==5 and bool(e['up'].strip()) and bool(e['down'].strip()),'DUAL_LINE_FULL_EXPECTED_REQUIRED')
                d=row['display_delta'];check(isinstance(d,list) and len(d)==3 and all(number(v) for v in d) and abs(d[2])<1e-8 and sum(v*v for v in d)>1e-16,'NONZERO_PLANAR_DISPLAY_DELTA_REQUIRED')
            if 'rotation' in row:
                check(len(params['items'])==1 and number(row['rotation']) and abs(row['rotation'])<=360 and 'grips' in row and not ({'scale','up_text','down_text','text_grip'}&set(row)),'ROTATION_SINGLE_GEOMETRY_ONLY')
            if 'scale' in row:check(number(row['scale']) and row['scale']>0 and number(e.get('scale')) and e['scale']>0,'POSITIVE_SCALE_AND_EXPECTED_SCALE_REQUIRED')
            for k in ('up_text','down_text'):
                if k in row:check(isinstance(row[k],str) and not any(ord(c)<32 for c in row[k]),'NATIVE_TEXT_STRING_REQUIRED')
            if 'text_grip' in row:
                check(False,'TEXT_GRIP_SUSPENDED_NATIVE_DISPLAY_LINKAGE: use principal grips; independent text control has an unverified display effect')
            if 'grips' in row:
                check(row.get('down_text','')=='','SINGLE_UPTEXT_MOVE_REQUIRED')
                validate('groundcover_create',{'items':[{'template_handle':row['handle'],'layer':row['layer'],'up_text':row.get('up_text',e['up']),'expected':e,'grips':row['grips']}]})
    elif kind == 'table_patch':
        tables=params.get('tables',[])
        if isinstance(tables,list) and any(isinstance(t,dict) and isinstance(t.get('legend_hatches'),list) and any(isinstance(h,dict) and h.get('outline') for h in t['legend_hatches']) for t in tables):
            check(all(isinstance(t,dict) and isinstance(t.get('legend_hatches'),list) and t['legend_hatches'] and all(isinstance(h,dict) and h.get('outline') is True for h in t['legend_hatches']) and not any(t.get(k) for k in ('cells','delete_tail','delete_rows')) for t in tables),'OUTLINE_BATCH_SEPARATE_REQUIRED')
        check(isinstance(params['tables'],list) and params['tables'],'TABLE_PATCH_ITEMS_REQUIRED')
        if any(isinstance(t,dict) and t.get('delete_rows') is not None for t in params['tables']):
            check(all(isinstance(t,dict) and t.get('delete_rows') is not None for t in params['tables']),'ROW_DELETE_BATCH_SEPARATE_REQUIRED')
        seen=set()
        for t in params['tables']:
            required={'handle','layer','row_count','column_count'}
            check(isinstance(t,dict) and required<=set(t)<=required|{'cells','delete_tail','delete_rows','legend_hatches'},'TABLE_PATCH_FIELDS')
            check(isinstance(t['handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',t['handle']) and t['handle'].upper() not in seen and isinstance(t['layer'],str) and t['layer'].strip(),'TABLE_PATCH_IDENTITY');seen.add(t['handle'].upper())
            check(all(type(t[n]) is int and t[n]>0 for n in ('row_count','column_count')),'TABLE_PATCH_SIZE')
            d=t.get('delete_tail');limit=t['row_count']
            deleted=t.get('delete_rows')
            if deleted is not None:
                check(not any(t.get(k) for k in ('cells','delete_tail','legend_hatches')),'ROW_DELETE_SEPARATE_OPERATION_REQUIRED')
                check(isinstance(deleted,dict) and set(deleted)=={'rows','renumber'} and type(deleted['renumber']) is bool,'EXACT_ROW_DELETE_FIELDS')
                check(isinstance(deleted['rows'],list) and deleted['rows'],'DELETE_ROWS_REQUIRED');removed=set()
                for row in deleted['rows']:
                    check(isinstance(row,dict) and set(row)=={'row','before','block_ids'},'EXACT_DELETED_ROW_FIELDS')
                    n=row['row'];check(type(n) is int and 2<=n<t['row_count'] and n not in removed,'UNIQUE_ORIGINAL_DATA_ROWS_REQUIRED');removed.add(n)
                    check(isinstance(row['before'],list) and len(row['before'])==t['column_count'] and all(isinstance(v,str) for v in row['before']),'ROW_EXPECTED_ALL_CELLS')
                    check(isinstance(row['block_ids'],list) and len(row['block_ids'])==t['column_count'] and all(v is None or isinstance(v,str) and re.fullmatch(r'[0-9A-Fa-f]+',v) for v in row['block_ids']),'ROW_EXPECTED_ALL_BLOCKS')
            if d is not None:
                check(isinstance(d,dict) and {'start','count','before'}<=set(d)<={'start','count','before','block_ids'},'EXACT_TAIL_FIELDS')
                check(type(d['start']) is int and type(d['count']) is int and d['start']>=2 and d['count']>0 and d['start']+d['count']==t['row_count'],'EXACT_TAIL_ROWS_REQUIRED')
                check(isinstance(d['before'],list) and len(d['before'])==d['count'] and all(isinstance(row,list) and len(row)==t['column_count'] and all(isinstance(v,str) for v in row) for row in d['before']),'TAIL_EXPECTED_ALL_CELLS');limit=d['start']
            if d is not None and 'block_ids' in d:
                b=d['block_ids'];check(isinstance(b,list) and len(b)==d['count'] and all(isinstance(row,list) and len(row)==t['column_count'] and all(v is None or isinstance(v,str) and re.fullmatch(r'[0-9A-Fa-f]+',v) for v in row) for row in b),'TAIL_BLOCK_MATRIX_REQUIRED')
            legends=t.get('legend_hatches',[]);check(isinstance(legends,list),'LEGEND_HATCH_LIST');hatches=set()
            for h in legends:
                check(isinstance(h,dict) and {'block','handle'}<=set(h)<={'block','handle','rectangle','reload_pattern','pattern_scale','outline','before_color','color'},'LEGEND_HATCH_FIELDS')
                check('rectangle' in h or 'pattern_scale' in h or h.get('reload_pattern') is True or h.get('outline') is True or 'color' in h,'LEGEND_CHANGE_REQUIRED')
                check(all(isinstance(h[k],str) and re.fullmatch(r'[0-9A-Fa-f]+',h[k]) for k in ('block','handle')),'LEGEND_HATCH_IDENTITY')
                check(h['handle'].upper() not in hatches,'DUPLICATE_LEGEND_HATCH');hatches.add(h['handle'].upper())
                if 'color' in h or 'before_color' in h:
                    check(set(h)=={'block','handle','before_color','color'},'COLOR_ONLY_LEGEND_REQUIRED')
                    check(type(h['color']) is int and 1<=h['color']<=255 and type(h['before_color']) is int and 0<=h['before_color']<=256,'EXACT_ACI_COLOR_PAIR_REQUIRED')
                if 'outline' in h:check(h['outline'] is True and set(h)=={'block','handle','outline'},'OUTLINE_ONLY_LEGEND_REQUIRED')
                if 'reload_pattern' in h:check(type(h['reload_pattern']) is bool,'PATTERN_RELOAD_BOOLEAN_REQUIRED')
                if 'pattern_scale' in h:check(number(h['pattern_scale']) and h['pattern_scale']>0,'POSITIVE_PATTERN_SCALE_REQUIRED')
                if 'rectangle' in h:
                    q=h['rectangle'];check(isinstance(q,list) and len(q)==4 and all(number(v) for v in q) and q[2]>q[0] and q[3]>q[1],'LOCAL_RECTANGLE_REQUIRED')
            if any(h.get('outline') for h in legends):check(all(h.get('outline') for h in legends) and not any(t.get(k) for k in ('cells','delete_tail','delete_rows')),'OUTLINE_BATCH_SEPARATE_REQUIRED')
            if any('color' in h or 'before_color' in h for h in legends):
                check(all(isinstance(x,dict) and isinstance(x.get('legend_hatches'),list) and x['legend_hatches'] and all(isinstance(h,dict) and 'color' in h and 'before_color' in h for h in x['legend_hatches']) and not any(x.get(k) for k in ('cells','delete_tail','delete_rows')) for x in tables),'COLOR_BATCH_SEPARATE_REQUIRED')
            cells=t.get('cells',[]);check(isinstance(cells,list) and (cells or d is not None or deleted is not None or legends),'CELL_LIST_REQUIRED');selected=set()
            for c in cells:
                check(isinstance(c,dict) and set(c)=={'row','column','before','after'},'EXACT_CELL_FIELDS')
                check(type(c['row']) is int and type(c['column']) is int and 0<=c['row']<limit and 0<=c['column']<t['column_count'],'CELL_OUT_OF_RETAINED_RANGE')
                key=(c['row'],c['column']);check(key not in selected,'DUPLICATE_CELL');selected.add(key)
                check(isinstance(c['before'],str) and isinstance(c['after'],str) and len(c['after'])<=10000 and '\x00' not in c['after'],'CELL_BEFORE_AFTER_TEXT')
    elif kind == 'paper_transform':
        check(isinstance(params['layout'],str) and params['layout'].strip() and params['layout']!='Model','PAPER_LAYOUT_REQUIRED')
        rows=params['transforms'];check(isinstance(rows,list) and rows,'PAPER_TRANSFORMS_REQUIRED');seen=set()
        for row in rows:
            check(isinstance(row,dict) and set(row)=={'handle','type','layer','before','scale_x','offset_x','offset_y'},'PAPER_TRANSFORM_FIELDS')
            check(isinstance(row['handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',row['handle']) and isinstance(row['layer'],str) and row['layer'].strip(),'PAPER_TRANSFORM_IDENTITY')
            check(row['handle'].upper() not in seen,'DUPLICATE_PAPER_TRANSFORM');seen.add(row['handle'].upper())
            check(row['type'] in ('AcDbPolyline','AcDbHatch'),'PAPER_POLYLINE_SOLID_ONLY')
            check(all(number(row[k]) for k in ('scale_x','offset_x','offset_y')) and row['scale_x']>0,'FINITE_POSITIVE_X_TRANSFORM_REQUIRED')
            g=row['before'];check(isinstance(g,dict) and g.get('kind')==('POLYLINE' if row['type']=='AcDbPolyline' else 'HATCH'),'EXACT_PAPER_GEOMETRY_REQUIRED')
            check(g.get('normal')==[0,0,1] and number(g.get('elevation')),'PAPER_POSITIVE_Z_PLANE_REQUIRED')
            if row['type']=='AcDbPolyline':
                v=g.get('vertices');check(isinstance(v,list) and len(v)>=2 and all(isinstance(p,dict) and number(p.get('bulge')) and abs(p['bulge'])<1e-12 for p in v),'PAPER_STRAIGHT_POLYLINE_REQUIRED')
            else:
                check(g.get('pattern','').upper()=='SOLID' and g.get('associative') is False and isinstance(g.get('loops'),list) and g['loops'],'PAPER_NONASSOCIATIVE_SOLID_REQUIRED')
    elif kind in ('viewport_freeze','text_patch'):
        check(isinstance(params['layout'],str) and params['layout'].strip(),'EXACT_LAYOUT_REQUIRED')
        if kind=='viewport_freeze':check(params['layout']!='Model','PAPER_LAYOUT_REQUIRED')
        rows=params['freezes' if kind=='viewport_freeze' else 'texts'];check(isinstance(rows,list) and rows,'PATCH_ROWS_REQUIRED');seen=set()
        for row in rows:
            fields={'handle','layer','before','after'} if kind=='viewport_freeze' else {'handle','layer','type','position','before','after'}
            extra={'name_style','scale_style','name_height','scale_height','text_style','text_height','text_width_factor'} if kind=='text_patch' else set()
            check(isinstance(row,dict) and fields<=set(row)<=fields|extra,'PATCH_FIELDS')
            check(isinstance(row['handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',row['handle']) and isinstance(row['layer'],str) and row['layer'].strip(),'PATCH_IDENTITY')
            key=(row['handle'].upper(),row['layer']) if kind=='viewport_freeze' else row['handle'].upper();check(key not in seen,'DUPLICATE_PATCH');seen.add(key)
            if kind=='viewport_freeze':check(type(row['before']) is bool and type(row['after']) is bool,'FREEZE_BOOLEAN_REQUIRED')
            else:
                check(row['type'] in ('AcDbText','AcDbMText','TDbDrawingName','TDbText') and isinstance(row['before'],str) and isinstance(row['after'],str) and row['after'] and not any(ord(c)<32 for c in row['after']),'TEXT_PATCH_CONTENT')
                p=row['position'];check(isinstance(p,list) and len(p)==3 and all(number(v) for v in p),'TEXT_POSITION_REQUIRED')
                for k in ('name_height','scale_height'):
                    if k in row:check(row['type']=='TDbDrawingName' and isinstance(row[k],str) and bool(re.fullmatch(r'(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)',row[k])) and number(float(row[k])) and float(row[k])>0,'POSITIVE_NATIVE_TITLE_HEIGHT_REQUIRED')
                for k in ('name_style','scale_style'):
                    if k in row:check(row['type']=='TDbDrawingName' and isinstance(row[k],str) and row[k].strip() and not any(ord(c)<32 for c in row[k]),'NATIVE_TITLE_STYLE_REQUIRED')
                if 'text_style' in row:check(row['type']=='AcDbText' and isinstance(row['text_style'],str) and row['text_style'].strip() and not any(ord(c)<32 for c in row['text_style']),'DBTEXT_STYLE_REQUIRED')
                if 'text_height' in row:check(row['type']=='AcDbText' and number(row['text_height']) and row['text_height']>0,'POSITIVE_DBTEXT_HEIGHT_REQUIRED')
                if 'text_width_factor' in row:check(row['type']=='AcDbText' and number(row['text_width_factor']) and row['text_width_factor']>0,'POSITIVE_DBTEXT_WIDTH_FACTOR_REQUIRED')
    elif kind == "groundcover_create":
        check(isinstance(params['items'],list) and params['items'],'GROUNDCOVER_ITEMS_REQUIRED')
        for row in params['items']:
            if isinstance(row,dict) and "side_template" in row:
                check(all(isinstance(s,dict) and "side_template" in s for s in params["items"]),"SHELF_ONLY_MODEL_BATCH")
                validate_planting_shelf(row,True)
                continue
            check(isinstance(row,dict) and set(row)=={'template_handle','layer','up_text','expected','grips'},'GROUNDCOVER_FIELDS')
            check(isinstance(row['template_handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',row['template_handle']) and isinstance(row['layer'],str) and row['layer'].strip() and isinstance(row['up_text'],str) and row['up_text'].strip() and not any(ord(c)<32 for c in row['up_text']),'GROUNDCOVER_IDENTITY_TEXT')
            e=row['expected'];check(isinstance(e,dict) and set(e)=={'up','down','height','scale','rotation','grips'},'GROUNDCOVER_EXPECTED_FIELDS')
            check(isinstance(e['up'],str) and e['up'] and e['down']=='' and isinstance(e['height'],str) and e['height'] and number(e['scale']) and e['scale']>0 and number(e['rotation']),'SINGLE_UPTEXT_TEMPLATE_REQUIRED')
            for pts,n in [(e['grips'],4),(row['grips'],3)]:check(isinstance(pts,list) and len(pts)==n and all(isinstance(p,list) and len(p)==3 and all(number(v) for v in p) for p in pts),'GROUNDCOVER_GRIPS')
            g=row['grips'];u=[a-b for a,b in zip(g[1],g[0])];v=[a-b for a,b in zip(g[2],g[0])];nu=math.hypot(*u);nv=math.hypot(*v);check(nu>1e-6 and nv>1e-6 and abs(sum(a*b for a,b in zip(u,v))/(nu*nv))<1e-7,'ORTHOGONAL_LEADER_REQUIRED')
    elif kind == 'coord_update':
        check(type(params.get('display_only',False)) is bool,'BOOLEAN_DISPLAY_ONLY_REQUIRED')
        display_only=params.get('display_only',False)
        check(params['axis_order']=='YX' and isinstance(params['items'],list) and params['items'],'YX_COORD_ITEMS_REQUIRED');seen=set()
        for i,row in enumerate(params['items']):
            where=f"items[{i}]"
            if not display_only and isinstance(row,dict) and str(row.get("layout","")).casefold()=="model":
                check(False, f'EXACT_PAPER_LAYOUT_REQUIRED / MODEL_UPDATE_DISPLAY_ONLY at {where}.layout: Model 只支持调显示且第一个夹点固定；改数值须取实际纸空间对象。')
            exact_fields(row,COORD_UPDATE_DISPLAY if display_only else COORD_UPDATE_VALUE,'PAPER_COORD_UPDATE_FIELDS',where)
            h=row['template_handle'];check(isinstance(h,str) and re.fullmatch(r'[0-9A-Fa-f]+',h) and h.upper() not in seen,'UNIQUE_COORD_UPDATE_HANDLES');seen.add(h.upper())
            check(all(isinstance(row[k],str) and row[k].strip() for k in ('layout','layer')),f'EXACT_PAPER_LAYOUT_REQUIRED at {where}')
            e=row['expected'];exact_fields(e,COORD_EXPECTED_FIELDS,'EXPECTED_COORD_VALUES_REQUIRED',where+'.expected')
            check(all(number(e[k]) for k in ('x_value','y_value','rotation')),f'EXPECTED_COORD_VALUES_REQUIRED at {where}.expected')
            if not display_only:
                w=row['world_xy'];check(isinstance(w,list) and len(w)==2 and all(number(v) for v in w),f'EXPLICIT_WORLD_XY_REQUIRED at {where}.world_xy')
            for label,g in (('expected.grips',e['grips']),('grips',row['grips'])):check(isinstance(g,list) and len(g)==3 and all(isinstance(p,list) and len(p)==3 and all(number(v) for v in p) for p in g),f'THREE_FINITE_GRIPS at {where}.{label}')
            if display_only:check(row['grips'][0]==e['grips'][0],f'DISPLAY_ONLY_MEASURE_POINT_FIXED at {where}.grips[0]')
            g=row['grips'];u=[a-b for a,b in zip(g[0],g[1])];v=[a-b for a,b in zip(g[2],g[1])];nu=math.hypot(*u);nv=math.hypot(*v);check(nu>1e-6 and nv>1e-6,f'ZERO_LENGTH_LEADER at {where}.grips');dot=sum(a*b for a,b in zip(u,v))/(nu*nv);check(-1+1e-8<dot<=1e-8,f'LEADER_MUST_BE_RIGHT_OR_OBTUSE at {where}.grips')
    elif kind == "coord_create":
        check(params['axis_order']=='YX' and isinstance(params['items'],list) and params['items'],'YX_COORD_ITEMS_REQUIRED')
        for i,row in enumerate(params['items']):
            where=f"items[{i}]"
            exact_fields(row,COORD_CREATE_FIELDS,'COORD_ITEM_FIELDS',where)
            check(isinstance(row['template_handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',row['template_handle']) and number(row['expected_template_rotation']) and isinstance(row['layer'],str) and row['layer'].strip(),'COORD_TEMPLATE_AND_LAYER')
            g=row['grips'];check(isinstance(g,list) and len(g)==3 and all(isinstance(p,list) and len(p)==3 and all(number(v) for v in p) for p in g),f'THREE_FINITE_GRIPS at {where}.grips')
            u=[a-b for a,b in zip(g[0],g[1])];v=[a-b for a,b in zip(g[2],g[1])];nu=math.hypot(*u);nv=math.hypot(*v);check(nu>1e-6 and nv>1e-6,f'ZERO_LENGTH_LEADER at {where}.grips')
            dot=sum(a*b for a,b in zip(u,v))/(nu*nv);check(-1+1e-8<dot<=1e-8,f'LEADER_MUST_BE_RIGHT_OR_OBTUSE at {where}.grips')
        if 'new_layers' in params:
            layers=params['new_layers'];check(isinstance(layers,list) and layers,'COORD_LAYERS_REQUIRED')
            names=set()
            for i,layer in enumerate(layers):
                exact_fields(layer,COORD_LAYER_FIELDS,'COORD_LAYER_FIELDS',f'new_layers[{i}]',{'freeze_viewports'})
                name=layer['name'];check(isinstance(name,str) and name.strip() and name not in ('0','Defpoints') and name not in names and any(i['layer']==name for i in params['items']),'ONLY_USED_COORD_LAYER_ALLOWED');names.add(name)
                check(type(layer['color']) is int and 1<=layer['color']<=255,'COORD_LAYER_ACI')
                vp=layer.get('freeze_viewports',[]);check(isinstance(vp,list) and all(isinstance(h,str) and re.fullmatch(r'[0-9A-Fa-f]+',h) for h in vp) and len(set(h.upper() for h in vp))==len(vp),'COORD_FREEZE_VIEWPORTS')
    elif kind == "plant_layers":
        check(isinstance(params["roles"],list) and params["roles"],"ROLES_REQUIRED")
        seen=set()
        for row in params["roles"]:
            check(isinstance(row,dict) and set(row)=={"layer","color","targets"} and isinstance(row["layer"],str) and row["layer"].strip() and row["layer"] not in ("0","Defpoints"),"ROLE_LAYER_FIELDS")
            check(isinstance(row["color"],int) and not isinstance(row["color"],bool) and 1<=row["color"]<=255,"ROLE_LAYER_COLOR")
            targets(row["targets"])
            for t in row["targets"]:
                check(t["type"] in ("AcDbBlockReference","AcDbCircle") and t["handle"].upper() not in seen,"ROLE_TYPE_OR_DUPLICATE")
                seen.add(t["handle"].upper())
    elif kind in ("native_details","viewport_details","table_read") or (kind=="text_read" and "handles" in params):
        if kind=="viewport_details":check(isinstance(params["layers"],list) and params["layers"] and all(isinstance(n,str) and n.strip() for n in params["layers"]),"EXACT_LAYER_NAMES_REQUIRED")
        check(isinstance(params["handles"],list) and params["handles"] and all(isinstance(h,str) and re.fullmatch(r"[0-9A-Fa-f]+",h) for h in params["handles"]),"HANDLES_REQUIRED")
        check(len({h.upper() for h in params["handles"]})==len(params["handles"]),"DUPLICATE_HANDLES")
    elif kind == "inspect":
        check(type(params.get("polyline_widths",False)) is bool,"BOOLEAN_POLYLINE_WIDTHS_REQUIRED")
        if "width_layers" in params:
            layers=params["width_layers"]
            check(params.get("polyline_widths") and isinstance(layers,list) and layers and all(isinstance(n,str) and n.strip() for n in layers),"WIDTH_LAYERS_REQUIRE_POLYLINE_WIDTHS")
        check(params["space"] == "Model", "INSPECT_SPACE: 本适配器只按模型WCS查询；纸空间用page_map；不能把DCS/ViewCenter当WCS")
        check(bool(params.get("handles")) or params.get("bounds") is not None, "SCOPED_INSPECTION_REQUIRED: x/y/width/height不是查询边界")
        if "handles" in params:
            check(isinstance(params["handles"], list) and all(isinstance(h, str) and re.fullmatch(r"[0-9A-Fa-f]+", h) for h in params["handles"]), "HANDLES_INVALID")
        if "bounds" in params: bounds(params["bounds"], strict=True)
        if "view" in params:
            view = params["view"]
            check(isinstance(view, dict) and set(view) == {"x", "y", "width", "height", "layout"}, "VIEW_FIELDS")
            check(isinstance(view["layout"], str) and 0 < len(view["layout"].strip()) <= 255 and not any(ord(c) < 32 for c in view["layout"]) and all(number(view[k]) for k in ("x", "y", "width", "height")) and view["width"] > 0 and view["height"] > 0, "VIEW_INVALID")
    elif kind == "erase":
        rows=params['targets'];check(isinstance(rows,list) and rows,'TARGET_LIST_EMPTY')
        if any(isinstance(t,dict) and 'block' in t for t in rows):
            check(all(isinstance(t,dict) and set(t)=={'handle','block','text'} for t in rows),'BLOCK_TEXT_TARGET_FIELDS')
            for t in rows:check(isinstance(t['handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',t['handle']) and isinstance(t['block'],str) and t['block'] and isinstance(t['text'],str),'BLOCK_TEXT_IDENTITY')
            check(len({t['handle'].upper() for t in rows})==len(rows),'TARGET_DUPLICATE')
        else:targets(rows)
    elif kind == "layer_patch":
        rows=params["layers"]
        check(isinstance(rows,list) and 0<len(rows)<=64,"LAYER_PATCH_LIST")
        for row in rows:
            check(isinstance(row,dict) and set(row)=={"name","before","after"} and isinstance(row["name"],str) and row["name"].strip(),"EXACT_LAYER_PATCH_FIELDS")
            for key in ("before","after"):
                flags=row[key]
                check(isinstance(flags,dict) and {"on","frozen"}<=set(flags) and set(flags)<={"on","frozen","color"} and all(type(flags[k]) is bool for k in ("on","frozen")),"EXACT_LAYER_FLAGS")
                if 'color' in flags:check(type(flags['color']) is int and 1<=flags['color']<=255,'LAYER_COLOR_INVALID')
            check(('color' in row['before'])==('color' in row['after']),'COLOR_BEFORE_AFTER_REQUIRED')
        check(len({r["name"].casefold() for r in rows})==len(rows),"DUPLICATE_LAYER")
    elif kind == "paper_read":
        check(params["source_layout"]!="Model","PAPER_LAYOUT_REQUIRED")
        check(isinstance(params["handles"],list) and 0<len(params["handles"])<=128 and all(isinstance(h,str) and re.fullmatch(r"[0-9A-Fa-f]+",h) for h in params["handles"]),"PAPER_HANDLES_REQUIRED")
    elif kind in ("paper_copy", "paper_note", "paper_entities_copy"):
        check(params["source_layout"]!="Model" and params["target_layout"]!="Model","PAPER_LAYOUT_REQUIRED")
        target(params["source_frame"]);targets(params["source_targets"]);targets(params["target_frames"])
        check(params["source_frame"]["type"]=="AcDbBlockReference" and all(t["type"]=="AcDbBlockReference" for t in params["target_frames"]),"EXACT_FRAME_BLOCKS_REQUIRED")
        check(all(t["type"] in ({"AcDbText","AcDbMText","TDbText","AcDbLine","AcDbPolyline","TDbSymbCoord","TDbSymbMultiLeader"} if kind=="paper_entities_copy" else {"AcDbText","AcDbMText","TDbText"}) for t in params["source_targets"]),"ONLY_NATIVE_TEXT_NOTES_SUPPORTED")
        if kind=='paper_note':
            check(len(params['source_targets'])==1 and isinstance(params['note_text'],str) and 0<len(params['note_text'])<=1000 and not any(ord(c)<32 for c in params['note_text']),'SINGLE_PLAIN_NOTE_REQUIRED')
    elif kind=='entity_display':
        rows=params['entities'];check(isinstance(rows,list) and rows,'ENTITY_DISPLAY_REQUIRED')
        for row in rows:
            check(isinstance(row,dict) and {'target','before_color','target_layer','color'}<=set(row)<={'target','before_color','target_layer','color','definition','before_linetype_scale','linetype_scale','polyline_width'},'ENTITY_DISPLAY_FIELDS')
            target(row['target'])
            entity_type=row['target']['type']
            root_layer_only=entity_type in ('AcDbText','AcDbRotatedDimension','AcDbCircle','AcDbPoint','AcDbRasterImage','AcDbSpline') or (entity_type=='AcDbBlockReference' and 'definition' not in row)
            width_edit="polyline_width" in row
            if width_edit:
                w=row["polyline_width"]
                keys={"before","after"} | ({"default_start","default_end"} if entity_type=="AcDb2dPolyline" else set())
                check(entity_type in ("AcDbPolyline","AcDb2dPolyline") and isinstance(w,dict) and set(w)==keys,"WIDTH_FIELDS_OR_TYPE")
                check(row["target_layer"]==row["target"]["layer"] and row["color"]==row["before_color"] and not {"definition","linetype_scale","before_linetype_scale"}&set(row),"WIDTH_EDIT_ONLY")
                check(isinstance(w["before"],list) and len(w["before"])>=2 and all(isinstance(pair,list) and len(pair)==2 and all(number(x) and x>=0 for x in pair) for pair in w["before"]),"WIDTH_EXPECTED_PER_VERTEX")
                check(all(number(w[k]) and w[k]>=0 for k in keys-{"before"}),"WIDTH_NONNEGATIVE_REQUIRED")
            check(width_edit or root_layer_only or entity_type in ('AcDbPolyline','AcDbArc','AcDbLine','AcDbHatch','TDbSymbCoord','AcDbBlockReference'),'DISPLAY_NATIVE_TYPE_UNSUPPORTED')
            if root_layer_only:
                check('definition' not in row and row['color']==row['before_color'] and not {'before_linetype_scale','linetype_scale'}&set(row),'ROOT_DISPLAY_LAYER_ONLY')
            if row['target']['type']=='TDbSymbCoord':check('definition' not in row and row['color']==row['before_color'] and not {'before_linetype_scale','linetype_scale'}&set(row),'COORD_DISPLAY_LAYER_ONLY')
            check(('before_linetype_scale' in row)==('linetype_scale' in row),'LINETYPE_SCALE_BEFORE_AFTER_REQUIRED')
            if 'linetype_scale' in row:check(all(number(row[k]) and row[k]>0 for k in ('before_linetype_scale','linetype_scale')),'POSITIVE_FINITE_LINETYPE_SCALE_REQUIRED')
            check(isinstance(row['target_layer'],str) and row['target_layer'].strip(),'DISPLAY_TARGET_LAYER_REQUIRED')
            check(all(type(row[k]) is int and 0<=row[k]<=256 for k in ('before_color','color')),'DISPLAY_COLOR_INVALID')
        targets([row['target'] for row in rows])
        definitions=params.get('definitions',[]);check(isinstance(definitions,list),'DISPLAY_DEFINITIONS_LIST')
        for d in definitions:
            check(isinstance(d,dict) and {'handle','name','instances'}<=set(d)<={'handle','name','instances','space'},'DISPLAY_DEFINITION_FIELDS')
            check(d.get('space','model') in ('model','paper'),'DISPLAY_REFERENCE_SPACE')
            check(isinstance(d['handle'],str) and re.fullmatch(r'[0-9A-Fa-f]+',d['handle']) and isinstance(d['name'],str) and d['name'],'DISPLAY_DEFINITION_IDENTITY')
            refs=d['instances'];check(isinstance(refs,list) and refs and all(isinstance(h,str) and re.fullmatch(r'[0-9A-Fa-f]+',h) for h in refs) and len(set(h.upper() for h in refs))==len(refs),'EXACT_DEFINITION_INSTANCES_REQUIRED')
        owners={d['handle'].upper() for d in definitions};check(len(owners)==len(definitions),'DUPLICATE_DISPLAY_DEFINITION')
        used=set()
        for row in rows:
            if 'definition' in row:
                check(isinstance(row['definition'],str) and row['definition'].upper() in owners,'DISPLAY_DEFINITION_NOT_DECLARED');used.add(row['definition'].upper())
        check(used==owners,'UNUSED_DISPLAY_DEFINITION')
        new=params.get('new_layers',[]);check(isinstance(new,list),'NEW_LAYERS_LIST')
        for row in new:check(isinstance(row,dict) and set(row)=={'name','color'} and isinstance(row['name'],str) and row['name']!='0' and row['name'].strip() and type(row['color']) is int and 1<=row['color']<=255,'NEW_LAYER_FIELDS')
        check(len({row['name'].casefold() for row in new})==len(new),'DUPLICATE_NEW_LAYER')
        check({row['name'].casefold() for row in new}<={row['target_layer'].casefold() for row in rows},'NEW_LAYER_NOT_USED_BY_TARGETS')
    elif kind in ('viewport_camera','viewport_layers'):
        check(params['source_layout']!='Model' and params['target_layout']!='Model','PAPER_VIEWPORT_LAYOUT_REQUIRED')
        check(isinstance(params['pairs'],list) and params['pairs'],'VIEWPORT_PAIRS_REQUIRED')
        for pair in params['pairs']:
            optional={'world_offset','custom_scale'} if kind=='viewport_camera' else set()
            check(isinstance(pair,dict) and {'source','target'}<=set(pair) and set(pair)<={'source','target'}|optional,'VIEWPORT_PAIR_FIELDS')
            for key in ('source','target'):target(pair[key]);check(pair[key]['type']=='AcDbViewport','NATIVE_VIEWPORT_REQUIRED')
            if 'world_offset' in pair:
                value=pair['world_offset']
                check(isinstance(value,list) and len(value)==3 and all(type(v) in (int,float) and math.isfinite(v) for v in value) and value[2]==0,'PLAN_WORLD_OFFSET_REQUIRED')
            if 'custom_scale' in pair:check(type(pair['custom_scale']) in (int,float) and math.isfinite(pair['custom_scale']) and pair['custom_scale']>0,'POSITIVE_CAMERA_SCALE_REQUIRED')
        targets([p['target'] for p in params['pairs']])
        if kind=='viewport_layers':
            rows=params['layer_pairs'];protected=params['protected_layers']
            check(isinstance(rows,list) and rows and isinstance(protected,list) and all(isinstance(x,str) and x for x in protected),'LAYER_MAPPING_AND_PROTECTION_REQUIRED')
            for row in rows:
                check(isinstance(row,dict) and {'source','target'}<=set(row) and set(row)<={'source','target','color','frozen','transparency_alpha'} and all(isinstance(row[k],str) and row[k] for k in ('source','target')),'LAYER_MAPPING_FIELDS')
                if 'color' in row:check(type(row['color']) is int and 0<=row['color']<=256,'VIEWPORT_COLOR_INVALID')
                if 'frozen' in row:check(type(row['frozen']) is bool,'VIEWPORT_FREEZE_INVALID')
                if 'transparency_alpha' in row:check(type(row['transparency_alpha']) is int and 0<=row['transparency_alpha']<=255,'VIEWPORT_TRANSPARENCY_ALPHA_INVALID')
            check(len({row['target'].casefold() for row in rows})==len(rows),'DUPLICATE_TARGET_LAYER')
            check(not ({row['target'].casefold() for row in rows}&{x.casefold() for x in protected}),'PROTECTED_PLANT_LAYER_SELECTED')
    elif kind == "polyline_create":
        rows=params['creations']
        if not isinstance(rows,list) or not rows: raise ValueError('creations required')
        for row in rows:
            if set(row)!={'template','closed','vertices'} or type(row['closed']) is not bool: raise ValueError('exact template, closed, vertices required')
            targets([row['template']])
            vertices=row['vertices']
            if not isinstance(vertices,list) or len(vertices)<(3 if row['closed'] else 2): raise ValueError('too few vertices')
            for v in vertices:
                if not isinstance(v,list) or len(v)!=5 or any(type(n) not in (int,float) or not math.isfinite(n) for n in v) or min(v[3:])<0: raise ValueError('explicit finite OCS x,y,bulge,widths required')
            for a,b in zip(vertices,vertices[1:]+(vertices[:1] if row['closed'] else [])):
                if a[:2]==b[:2]: raise ValueError('zero length segment')
    elif kind in ("polyline_edit","polyline_offset"):
        rows=params['edits' if kind=='polyline_edit' else 'offsets']
        check(isinstance(rows,list) and rows,'POLYLINE_OPERATIONS_REQUIRED')
        for row in rows:
            fields={'target','expected_closed','vertices'} if kind=='polyline_edit' else {'target','distance'}
            check(isinstance(row,dict) and set(row)==fields,'POLYLINE_OPERATION_FIELDS')
            target(row['target']);check(row['target']['type']=='AcDbPolyline','NATIVE_POLYLINE_REQUIRED')
            if kind=='polyline_offset':
                check(number(row['distance']) and row['distance']!=0,'FINITE_NONZERO_OFFSET_REQUIRED')
            else:
                check(type(row['expected_closed']) is bool,'EXPECTED_CLOSED_REQUIRED')
                v=row['vertices']
                check(isinstance(v,list) and len(v)>=(3 if row['expected_closed'] else 2),'VERTEX_COUNT')
                check(all(isinstance(x,list) and len(x)==5 and all(number(y) for y in x) and x[3]>=0 and x[4]>=0 for x in v),'VERTEX_DATA')
                check(all(v[i][:2]!=v[(i+1)%len(v)][:2] for i in range(len(v) if row['expected_closed'] else len(v)-1)),'ZERO_LENGTH_SEGMENT')
        if kind=='polyline_edit':targets([r['target'] for r in rows])
    elif kind == "polyline_sync":
        check(isinstance(params["pairs"],list) and params["pairs"],"POLYLINE_PAIRS_REQUIRED")
        for pair in params["pairs"]:
            check(isinstance(pair,dict) and {"source","target"}<=set(pair)<={"source","target","preserve_target_endpoints"},"POLYLINE_PAIR_FIELDS")
            ends=pair.get('preserve_target_endpoints',[])
            check(isinstance(ends,list) and all(isinstance(x,str) and x in ('start','end') for x in ends) and len(set(ends))==len(ends),'ENDPOINT_NAMES')
            for t in (pair['source'],pair['target']):
                target(t);check(t["type"]=="AcDbPolyline","ONLY_NATIVE_MODEL_LWPOLYLINE_SUPPORTED")
        targets([p["target"] for p in params["pairs"]])
    elif kind in ("base_replace","model_import"):
        if kind=="model_import":
            check(isinstance(params['old_targets'],list) and len(params['old_targets'])==1 and params['old_targets'][0].get('type')=='AcDbBlockReference','MODEL_IMPORT_REQUIRES_ONE_OLD_XREF')
            colors=params.get('unused_layer_colors',[])
            check(isinstance(colors,list),'UNUSED_LAYER_COLOR_POLICY_LIST')
            for row in colors:
                check(isinstance(row,dict) and set(row)=={'name','before_color','source_color'} and isinstance(row['name'],str) and row['name'].strip() and row['name'].casefold() not in ('0','defpoints'),'EXACT_UNUSED_LAYER_COLOR_FIELDS')
                check(all(type(row[k]) is int and 1<=row[k]<=255 for k in ('before_color','source_color')) and row['before_color']!=row['source_color'],'EXPLICIT_ACI_COLOR_CHANGE_REQUIRED')
            check(len({row['name'].casefold() for row in colors})==len(colors),'UNIQUE_UNUSED_LAYER_COLOR_POLICIES')
            rebuild=params.get('rebuild_xrefs',[]);check(isinstance(rebuild,list) and len(rebuild)<=1,'ONE_EXPLICIT_RETAINED_XREF_REBUILD')
            for ref in rebuild:
                check(isinstance(ref,dict) and set(ref)=={'instance','definition','name','path','sha256'},'EXACT_RETAINED_XREF_REBUILD_FIELDS')
                for k in ('instance','definition'):check(isinstance(ref[k],str) and bool(re.fullmatch(r'[0-9A-Fa-f]+',ref[k])),'EXACT_REBUILD_HANDLES')
                check(any(x['handle'].upper()==ref['instance'].upper() and x['type']=='AcDbBlockReference' for x in params['protected_targets']),'REBUILD_INSTANCE_MUST_BE_PROTECTED')
                check(isinstance(ref['name'],str) and ref['name'].strip() and isinstance(ref['path'],str) and bool(re.fullmatch(r'\.\\[^\\/:*?"<>|]+\.(?i:dwg)',ref['path'])) and bool(re.fullmatch(r'[0-9a-f]{64}',ref['sha256'])),'EXACT_REBUILD_NAME_PATH_SHA')
        targets(params['source_targets']);targets(params['old_targets'],empty=True);targets(params['protected_targets'],empty=True)
        targets(params['deferred_targets'],empty=True)
        protected={t['handle'].upper():t for t in params['protected_targets']}
        check(all(t['handle'].upper() in protected and t==protected[t['handle'].upper()] for t in params['deferred_targets']),'DEFERRED_MUST_MATCH_PROTECTED')
        check(not ({t['handle'].upper() for t in params['old_targets']} & {t['handle'].upper() for t in params['protected_targets']}),'OLD_PROTECTED_COLLISION')
        selected={t['handle'].upper() for t in params['source_targets']}
        check(isinstance(params.get('source_groups',[]),list),'SOURCE_GROUPS_LIST')
        for group in params.get('source_groups',[]):
            check(isinstance(group,dict) and set(group)=={'name','handles'} and isinstance(group['name'],str) and group['name'] and isinstance(group['handles'],list) and group['handles'],'SOURCE_GROUP_FIELDS')
            check(all(isinstance(h,str) and h.upper() in selected for h in group['handles']) and len(set(h.upper() for h in group['handles']))==len(group['handles']),'GROUP_MEMBER_NOT_COPIED')
    elif kind == "transfer":
        targets(params["old_targets"], empty=True); targets(params["source_targets"])
    elif kind == "copy_transform":
        check(isinstance(params["pairs"], list) and params["pairs"], "PAIRS_EMPTY")
        all_targets = []
        for pair in params["pairs"]:
            check(isinstance(pair, dict) and set(pair) == {"source_grid", "source_frame", "target_frame"}, "PAIR_FIELDS")
            all_targets.extend(pair.values())
            for value in pair.values(): target(value)
            g, f, t = (pair[k]["bounds"] for k in ("source_grid", "source_frame", "target_frame"))
            check(abs(t[0] - f[0]) <= .001, "COPY_DISPLACEMENT_NOT_VERTICAL")
            def contains(a, b): return b[0]>=a[0]-.001 and b[1]>=a[1]-.001 and b[2]<=a[2]+.001 and b[3]<=a[3]+.001
            check(contains(f, g), "COPY_SOURCE_OUTSIDE_FRAME")
            moved = [g[i] + t[i % 2] - f[i % 2] for i in range(4)]
            check(contains(t, moved), "COPY_TARGET_OUTSIDE_FRAME")
        targets(all_targets)
    elif kind == "hatch":
        check(re.fullmatch(r"[0-9A-Fa-f]+", params["template"]), "TEMPLATE_HANDLE")
        if "expected_color" in params: check(type(params["expected_color"]) is int and 0 <= params["expected_color"] <= 256, "COLOR_INVALID")
        if "replace_target" in params: target(params["replace_target"])
        check(isinstance(params["parts"], list) and params["parts"], "HATCH_PARTS_EMPTY")
        for part in params["parts"]:
            check(isinstance(part, dict) and set(part) == {"loops"} and isinstance(part["loops"], list) and part["loops"], "HATCH_LOOPS_EMPTY")
            for loop in part["loops"]:
                check(isinstance(loop, list) and len(loop) >= 3, "CLOSED_LOOP_TOO_SHORT")
                for point in loop:
                    check(isinstance(point, list) and len(point) in (2, 3) and all(number(v) for v in point), "LOOP_POINT_INVALID")


# Operation-specific effects and boundaries consumed by the existing describe command.
OPERATION_CONTRACTS = {'inspect': {'native_handler': 'InspectRegion', 'effect': 'read objects; optionally set view', 'scope': 'Model WCS; view uses its layout coordinates', 'completion': 'native inspection receipt; actual image requires capture'}, 'page_map': {'native_handler': 'PageMap', 'effect': 'read layout frames, viewport and grid identities', 'scope': 'named layout, declared block/title selectors', 'completion': 'mapping receipt; semantic sheet pairing remains project work'}, 'erase': {'native_handler': 'EraseExact', 'effect': 'erase exact checked entities and save', 'scope': 'handle/type/layer/bounds identity in bound isolated drawing', 'completion': 'SaveModified receipt plus affected-object and visual review'}, 'hatch': {'native_handler': 'HatchWorkplane', 'effect': 'create hatches from explicit loops/template and save', 'scope': 'provided loops and optional exact replacement target', 'completion': 'SaveModified receipt; source area and overlap still require project checks'}, 'transfer': {'native_handler': 'TransferExact', 'effect': 'clone exact source entities to current model; remove specified old targets; save', 'scope': 'allowlisted source in same session, model space only', 'completion': 'SaveModified receipt; allowlisting does not establish correct engineering source'}, 'copy_transform': {'native_handler': 'CopyTransform', 'effect': 'copy grids vertically between matched frames and save', 'scope': 'same layout, vertical displacement only; not general copying', 'completion': 'SaveModified receipt; drawing source remains a separate project judgment'}, 'switch': {'native_source': 'NativeDocumentSwitchV1.cs', 'native_handler': 'SwitchNative', 'effect': 'protect current document and native-open allowlisted next document without a second live ResolveXrefs', 'scope': 'same private host and session; optional required_layers names; default native layer 0', 'completion': 'protected save receipt plus identity-bound .opened.json and newer native state; early save alone is incomplete'}, 'close': {'native_handler': 'CloseSafely', 'effect': 'protect document and request task-host exit', 'scope': 'bound task document and authorized lifecycle action', 'completion': 'lifecycle protection receipt AND process actually exited; not ordinary READY'}}

OPERATION_CONTRACTS.update({
'plant_layers': {'native_source':'PlantLayerSplitV1.cs','native_handler':'Apply','effect':'isolate selected static symbol definitions per role and assign instance layer','scope':'exact INSERT/CIRCLE list; preserve other users, original definitions, transforms and nonplot children; dynamic, attributed or nested blocks need another adapter','completion':'native save/reopen of instances, clones and preserved originals; engineering category mapping remains execution/review'},
'native_details': {'native_source':'NativeDetailsReadV1.cs','native_handler':'Read','effect':'read native Tianzheng grips, values and in-memory display parts','scope':'exact handles in current bound document; no save or mutation','completion':'native receipt with values, unavailable fields explicit and unchanged source'},
'paper_note': {'native_source':'BoundCadEditsV6.cs','native_handler':'ApplyPaperCopies','effect':'clone one native text template and set explicit single-line text at matched frame positions','scope':'DBText/MText/TDbText; original source unchanged; exact frame identities','completion':'native save/reopen text readback; engineering wording and layout require execution/review'},
'entity_display': {'native_source':'EntityDisplayOpsV1.cs','native_handler':'Apply','effect':'set exact entity layer/ACI; optional definitions identifies ordinary block children and every affected model reference','scope':'root model entities by default; block children require definition handle/name and complete model-instance handles; preserve geometry, widths, Z, other children and instance transforms','completion':'native save/reopen then execution/reviewer validation on affected sheets'},
'viewport_camera': {'native_source':'BoundViewportOpsV5.cs','native_handler':'Apply','effect':'copy only source view target/direction/center/twist/scale; retain target paper window, clip, lock and frozen layers','scope':'exact source/target AcDbViewport identities and explicit paper layouts','completion':'saved native readback and actual affected sheets; source pairing is engineering input'},
'viewport_layers': {'native_source':'BoundViewportOpsV5.cs','native_handler':'Apply','effect':'map baseline per-viewport freeze and overrides onto explicitly named new layers; optional exact frozen/color replaces baseline values','scope':'exact viewport and layer pairs; protected plant layers excluded; global layer flags unchanged; named plot-style overrides require explicit mapping and stop','completion':'saved native readback plus actual affected sheets; 5m/2m use must be chosen by execution/review'},
'base_replace': {'native_source':'BaseReplaceV3.cs','native_handler':'Build','effect':'classify all target model entities; remove exact old base, PU unused definitions, clone latest source with isolated definitions, rebuild groups, save/reopen and activate candidate','scope':'explicit source/old/protected identities including true zero bounds; preserves paper objects; source/target hashes bound automatically','completion':'native complete mapping, protected checks, save/reopen and active candidate; per-viewport new-layer visibility sync and engineering coverage require self-check/review'},
'layer_patch': {'native_source': 'BoundCadEditsV6.cs', 'native_handler': 'ApplyLayers', 'effect': 'set exact global layer on/frozen/optional ACI with before-state assertions; save/reopen', 'scope': 'current bound drawing; global flags and ACI only; no per-viewport change', 'completion': 'Exact receipt; affected native readback and actual sheet review still required'},
'paper_read': {'native_source': 'BoundCadEditsV1.cs', 'native_handler': 'ReadPaper', 'effect': 'read native note text parts from exact source-layout handles', 'scope': 'approved source; no drawing mutation or switching', 'completion': 'Exact receipt; affected native readback and actual sheet review still required'},
'paper_copy': {'native_source': 'BoundCadEditsV6.cs', 'native_handler': 'ApplyPaperCopies', 'effect': 'clone whole native notes to corresponding paper-space frame positions; save', 'scope': 'approved source; DBText/MText/TDbText only; equal-size frames; translation only', 'completion': 'Exact receipt; affected native readback and actual sheet review still required'},
'polyline_sync': {'native_source': 'BoundCadEditsV1.cs', 'native_handler': 'ApplyPolylineGeometry', 'effect': 'copy complete source LWPOLYLINE geometry onto existing target; save', 'scope': 'model space only; preserve target handle, layer and display properties', 'completion': 'Exact receipt; affected native readback and actual sheet review still required'},
})

OPERATION_CONTRACTS["viewport_details"]={"native_source":"NativeDetailsReadV1.cs","native_handler":"ReadViewports","effect":"read exact viewport freeze and display overrides","scope":"named viewports and layers in current drawing; no save or mutation","completion":"native source-bound receipt; absent layers explicit"}

OPERATION_CONTRACTS["coord_create"]={"native_source":"NativeCoordCreateV1.cs","native_handler":"Apply","effect":"clone whole native coordinate templates, move 3 grips, explicitly update X/Y and save","scope":"current model TDbSymbCoord with verified YX axis; existing or explicitly declared destination layer with selected viewport freezes; original templates unchanged","completion":"saved native root plus measured values/grips/display; sheet positioning remains execution/review"}

OPERATION_CONTRACTS["viewport_freeze"]={"native_source":"PresentationPatchV1.cs","native_handler":"Apply","effect":"set exact per-viewport layer freeze in current document without switching drawings","scope":"explicit paper layout, viewport/layer and before/after state; preserve global layers and cameras","completion":"native save/reopen and scoped readback"}
OPERATION_CONTRACTS["text_patch"]={"native_source":"PresentationPatchV1.cs","native_handler":"Apply","effect":"replace native paper DBText/MText in place","scope":"exact handle/type/layer/position/old text; preserve formatting and other objects","completion":"native save/reopen and actual sheet review"}

OPERATION_CONTRACTS["groundcover_create"]={"native_source":"NativeGroundcoverCreateV1.cs","native_handler":"Apply","effect":"clone intact native single-branch upper-text groundcover leader; set UpText then sequentially move elbow/bearing/anchor","scope":"current model template, 4 verified grips including native text control; no lower text; native two-segment topology verified; explicit 90-degree targets","completion":"saved native root and actual properties/grips; placement, area/source and sheet expression belong to execution/review"}
OPERATION_CONTRACTS["table_read"]={"native_source":"NativeDetailsReadV1.cs","native_handler":"ReadTables","effect":"read AcDbTable row/column indexed TextString cells","scope":"exact current handles; 0-based rows and columns; no writing or total calculations","completion":"bound read-only receipt; engineering quantities not inferred"}
OPERATION_CONTRACTS["inspect"].update(native_source="NativeViewV1.cs",native_handler="Run")
OPERATION_CONTRACTS["hatch"].update(native_source="HatchWorkplaneV2.cs",native_handler="Run")
OPERATION_CONTRACTS["text_patch"]["effect"]="replace paper DBText/MText or native TDbDrawingName.NameText in place"
OPERATION_CONTRACTS["paper_transform"]={"native_source":"PaperTransformOpsV1.cs","native_handler":"Apply","effect":"per-object native paper coordinate edits: x'=scale_x*x+offset_x, y'=y+offset_y, Z unchanged","scope":"params {layout,transforms:[{handle,type,layer,before,scale_x,offset_x,offset_y}]}; before is the complete geometry object from the current native geometry read. Positive X scale, +Z plane; straight AcDbPolyline or non-associative SOLID AcDbHatch with LINE loops only. All original geometries checked before any write; preserve native handles, display, widths, Z and unselected objects. No universal affine transform or arc conversion.","completion":"native save/reopen exact geometry and properties verified; engineering targets and sheet review remain with execution/review"}

OPERATION_CONTRACTS["table_patch"]={"native_source":"NativeTablePatchV1.cs","native_handler":"Apply","effect":"patch exact AcDbTable TextString cells after whole-batch before-state checks; rebuild native table cache; save and reopen-verify","scope":"0-based row/column; exact handle/layer/dimensions; reject fields, formulas, linked or block-content targets; optional exact tail removal with all old cell texts and block IDs; delete_rows:{rows:[{row:original zero-based data row,before:all old cell texts,block_ids:all original block handles or null}],renumber:boolean} deletes selected middle rows in descending original order; optional renumber changes only column 0 data-row serials; separate batch without cells/delete_tail/legend_hatches; rejects data-row merges; optional legend_hatches:[{block,handle,rectangle:[xmin,ymin,xmax,ymax]}] changes only named block-local Z0 nonassociative hatch loops, preserves patterns and siblings, refreshes automatic cell fitting; optional reload_pattern:true explicitly reloads same named native pattern at local origin, preserving scale/angle/color but replacing old pattern definitions; optional pattern_scale:positive changes only native PatternScale; rectangle is optional for scale-only edits and existing loops stay unchanged; cells may be omitted for legend-only edits; no row insertion or merging","completion":"saved cells, retained formats/legends/geometry and native cache verified; engineering contents and actual sheet review remain execution/review"}

OPERATION_CONTRACTS["groundcover_update"]={"native_source":"NativeGroundcoverCreateV1.cs","native_handler":"Update","effect":"update native leader in place: optional UpText/DownText, native Scale with expected original scale, or single-upper-text 90-degree grips; unchanged fields retained","scope":"current TDbSymbMultiLeader and read-back expected values/grips; text-only keeps first 3 geometry grips; no clone/delete; native text-control grips may update with text","completion":"native text, geometry and style save/reopen verified; engineering wording and placement belong to execution/review"}
OPERATION_CONTRACTS['groundcover_update']['dual_line_display']='Optional display_delta=[dx,dy,0] is a separate display-only mode: full current five-grip expected, both text lines nonempty, native two-segment single-anchor topology and g2 dot verified. g0/g1 and both text followers translate, g2 stays fixed. No text/scale/rotation/grips/text_grip combination; layout explicit for paper space. Not a generic five-grip move.'
OPERATION_CONTRACTS['table_patch']['scope']+='; color-only legend_hatches:[{block,handle,before_color:0..256,color:1..255}] requires explicit original ACI/ByLayer/ByBlock and target ACI. Separate color-only batch, no cell/row/geometry/pattern edits; reject RGB originals or references outside the selected table and its native cache. Preserve full patterns, loops, siblings, cell content/format/scale and table geometry; refresh table cache and verify save/reopen.'
OPERATION_CONTRACTS["text_read"]={"native_source":"NativeTextFormatV1.cs","native_handler":"Read","effect":"read text/format, exact entity bounds and block-reference scope","scope":"current handles or approved source; no switching/save; bounds null if native extents unavailable","completion":"source-bound native read-only receipt; block-local bounds can be passed directly to erase for that exact child"}
OPERATION_CONTRACTS["text_format"]={"native_source":"NativeTextFormatV1.cs","native_handler":"Apply","effect":"set MText format; optional Contents removes inline formatting only if native plain_text remains identical; optional explicit location","scope":"exact text/owner/before format; shared references collected and protected internally, optional supplied instances checked; static non-xref definitions","completion":"plain text, unselected objects and reference transforms preserved; native save/reopen verified; actual sheet expression belongs to execution/review"}

OPERATION_CONTRACTS['erase']['scope']='generic exact handle/type/layer/bounds; block text alternatively uses only handle/block/text, automatically preserves sibling entities and references'
OPERATION_CONTRACTS['groundcover_update']['scope']='text-only: handle/layer/expected up+down and new strings; geometry/style captured and retained internally. Grip moves keep their existing explicit geometry contract.'
OPERATION_CONTRACTS['text_read']['completion']='native read-only receipt; reference identities retained, large transformation snapshots stay inside native protection checks'

OPERATION_CONTRACTS['text_read']['scope']='choose exactly one: handles for object content, styles for native style properties (empty list lists all), or keywords for actual Model/Paper nested local block and attribute text search (matches include instance chains; inspect scan_complete/errors); optional approved source, no mutation or save; DBPoint reads native Position XYZ directly without explode'

OPERATION_CONTRACTS["text_style_import"]={"native_source":"NativeTextStylesV1.cs","native_handler":"Import","effect":"reuse equivalent native render properties or clone source style; never replace an existing definition","scope":"approved source and exact style names; import mapping returns actual target names; no entity edits","completion":"existing styles protected, native save/reopen checked"}

OPERATION_CONTRACTS["text_patch"]["scope"]="exact paper text identity; TDbDrawingName optionally sets name_style, scale_style, name_height, scale_height independently; omitted fields, native content, anchor, spacing, Scale and shared style definitions preserved. Glyph width and derived scale-text x can change naturally with font."

OPERATION_CONTRACTS["text_patch"]["scope"] += " AcDbText also accepts optional text_style:string text_height:positive number and text_width_factor:positive number; omitted fields, content, native justification/anchor, layer and shared styles preserved. For center/right justification the computed start point follows glyph metrics; actual alignment anchor stays fixed. Use before=after for format-only edits."

OPERATION_CONTRACTS["table_read"]["effect"]="read native table cells and content/cell/table-style inheritance with provenance; preserve raw null style and height; text_styles maps native font records. Unresolved fonts add representative rendered_samples from an isolated database of the exact saved input, without replacing raw fields or inferring all cells; legend_sample identifies a native Block cell. No production table decomposition or writes."
OPERATION_CONTRACTS['source_register']={'native_source':'NativeSourceRegisterV1.cs','native_handler':'Run','effect':'register an explicitly selected same-session DWG and digest in the existing host; no open/save/switch','scope':'path, expected_sha256, role(garden/planting/reference); no replacing an existing differing registration','completion':'native unchanged-document receipt; then use existing switch/transfer. Registration is not engineering approval.'}
OPERATION_CONTRACTS['polyline_sync']['scope'] += '; optional pair.preserve_target_endpoints:["start","end"] retains specified original target endpoint point/bulge/start_width/end_width at new first/last index. Requires both open and same normal/elevation; other vertices from source. This does not fit curves or prove tangent continuity. Omit for unchanged whole-source behavior.'

OPERATION_CONTRACTS['polyline_edit']={'native_source':'PolylineGeometryV1.cs','native_handler':'Replace','effect':'update exact model LWPOLYLINE vertices in target OCS; preserve handle, display, normal/elevation, thickness and closed state','scope':'edits[].target, expected_closed, vertices=[[x,y,bulge,start_width,end_width],...]; widths explicit, no fitting/tangent inference','completion':'saved receipt includes before/after; execution/review checks shape and connections'}
OPERATION_CONTRACTS['polyline_offset']={'native_source':'PolylineGeometryV1.cs','native_handler':'OffsetCurves','effect':'native GetOffsetCurves on exact model LWPOLYLINE, append ALL returned curves; source unchanged','scope':'offsets[].target,distance (finite nonzero signed native drawing units); source properties inherited; no trimming or choosing one result','completion':'saved receipt with signed distance and all output handles/types/geometry; signed distance does not imply engineering inside/outside'}

OPERATION_CONTRACTS['hatch_pattern']={'native_source':'HatchPatternPatchV1.cs','native_handler':'Apply','effect':'set native predefined pattern name/scale on exact existing model HATCH','scope':'hatches:[{target:{handle,type,layer,bounds},before:{pattern,scale},after:{pattern,scale}}]; preserves boundary loops, islands, area, association, origin, angle, layer and display; no replacement hatch or engineering scale inference','completion':'native receipt and protected geometry; isolated save/reopen tested, real sheet appearance belongs to execution/review'}

OPERATION_CONTRACTS['groundcover_update']['scope'] += '; optional items[].layout selects an exact existing paper Layout owner; omitted means Model. Grips remain that owner native coordinates, no viewport conversion; topology/identity/non-target guards unchanged.'

OPERATION_CONTRACTS['polyline_create']={'native_source':'PolylineGeometryV1.cs','native_handler':'CreateCurves','effect':'create separate native model LWPOLYLINE objects; exact template supplies display and OCS plane; source unchanged','scope':'creations:[{template:{handle,type,layer,bounds},closed:false,vertices:[[x,y,bulge,start_width,end_width],...]}]; no fitting, implicit joining or inferred side','completion':'saved receipt returns each new identity and full geometry; execution/review validates engineering connections'}

OPERATION_CONTRACTS['paper_entities_copy']={'native_source':'BoundCadEditsV1.cs','native_handler':'ApplyPaperCopies','effect':'clone exact paper-space line/polyline/text/native coordinate entities between equal-size named frames, translation only','scope':'same parameters as paper_copy; no grid generation or implicit scaling; exact layout/type/layer/bounds required; preserves whole native coordinate','completion':'saved copied identities, source unchanged; natural layout correctness by execution/review'}

OPERATION_CONTRACTS['groundcover_update']['scope'] += '; geometry moves reread native followers and skip satisfied grips. Four-grip single-upper leaders: 0 baseline, 1 ledge, 2 anchor; text follows baseline/ledge. Fourth grip is not a text translation control; text_grip is rejected.'

OPERATION_CONTRACTS['groundcover_update']['scope'] += '; optional rotation in degrees [-360,360], one exact item with full expected four grips and explicit three target grips; cannot combine text/scale edits. Native LayoutRotation applied before principal grips; original displayed text/font/height/width and entity style retained.'

OPERATION_CONTRACTS['hatch_pattern']['scope'] += '; optional hatches[].layout selects the exact existing paper owner, omitted means Model. Scale remains in that space; caller supplies paper/model equivalence. Three-loop paper hatch and wrong-owner rollback saved/reopened.'

OPERATION_CONTRACTS['index_anchor']={'native_source':'IndexAnchorV1.cs','native_handler':'Apply','effect':'move native landing-circle center once; line contact follows automatically','scope':'indexes:[{handle,layout,layer,expected_grips:[[x,y,z],...7],anchor:[x,y,z]}]; TDbSymbIndexPointer with verified single landing circle and seven grips; control 2, follower 3. Preserve text, index number, symbol, style and other five grips. No caller-supplied follower move, no decomposition, no viewport conversion. Other index topologies are not implied.','completion':'saved receipt returns actual linked grips and control move count; real source isolated save/reopen verified; engineering placement remains execution/review'}

OPERATION_CONTRACTS['paper_entities_copy']['scope'] += '; TDbSymbMultiLeader supported as one native object. Exact source 2384A same-frame copy saved/reopened: text, native grips and geometry retained; no exploding or re-creating leader parts.'

OPERATION_CONTRACTS['entity_display']['scope'] += '; optional paired before_linetype_scale and linetype_scale set exact positive finite entity LinetypeScale; omitted retains current value. Whole batch checks old values before writes; geometry, linetype name, lineweight, visibility/transparency and untargeted objects remain protected.'

OPERATION_CONTRACTS['coord_update']={'native_source':'NativeCoordUpdateV1.cs','native_handler':'Apply','effect':'update the same paper TDbSymbCoord: three paper grips plus full-precision real world X/Y; no clone','scope':'axis_order YX; items:[{template_handle,layout,layer,expected:{x_value,y_value,rotation,grips},world_xy:[E,N],grips:[[paper_x,paper_y,z],...3]}]. Native XValue=N,YValue=E, never derived from paper grip. Preserve original native style, cross, layers, unrelated entities/viewports; single measured cross and two label topology tested. No projection or engineering point selection inside module.','completion':'exact native values, generated labels and grips verified; actual full-document isolated save/reopen tested; placement engineering stays execution/review'}

OPERATION_CONTRACTS['coord_update']['scope'] += '; Fallback only: user prefers native coordinate re-annotation or verified Tianzheng dynamic annotation for changing the measured point. Old non-updating grip samples did not establish dynamic mode state. Do not default to hand-computing paper/world positions, and do not redo already-correct saved work.'

OPERATION_CONTRACTS["native_annotation_update"]={'native_source': 'NativeAnnotationUpdateV1.cs', 'native_handler': 'Apply', 'effect': 'in-place native elevation Text/Scale, six-grip index UpText/g1 bearing, five-grip Arrow Text/Text2; optional single-object target_layer', 'scope': 'annotations rows require handle/type/layout/layer, expected original native properties and expected_grips. Elevation keys Text/TextHeight/Scale/LayoutRotation (3 grips); Index keys UpText/DownText/Height/Scale/LayoutRotation (6 or verified 7 grips); Arrow keys Text/Text2/Height/Scale/LayoutRotation (5 grips). For model-space three-grip elevation only, text_grip:[x,y,z] independently moves g2 with g0/g1, value and style fixed; no mixed edits, same Z plane, graphical proximity checked by executor. For model-space three-grip elevation only, displacement:[dx,dy,dz] performs an explicit rigid translation and cannot combine other changes; value/style and all relative grips stay unchanged. The executor must establish the corresponding measured road point first. Optional text/scale for elevation, or rotation (absolute LayoutRotation degrees [-360,360], elevation only, cannot combine text/scale). Rotation preserves true grip0 and rigidly rotates all three native grips; expected LayoutRotation is the old angle, rotation is the requested angle. Optional up_text/bearing for six-grip index; seven-grip single-landing-circle index supports bearing only (no up_text), with native topology check. bearing is absolute g1 target: g0/g4/g5/g6 follow, g2 stays fixed, g3 follows radially. Other seven-grip topologies are rejected. Optional text/text2 for arrow; optional target_layer for each. Target layer must exist; layer states and unselected entities stay unchanged. Native anchors, index references and styles protected. No decomposition or engineering inference.', 'completion': 'native properties/grips/reference/style plus isolated save-reopen and original CLI verified; engineering and visual acceptance remains execution/review'}

OPERATION_CONTRACTS["paper_patch"]={"native_source":"NativePaperPatchV1.cs","native_handler":"Apply","effect":"exact paper root display properties or erase selected roots; no automatic deduplication","scope":"items require layout/handle/type/layer/action; display uses explicit before/after color, linetype or linetype_scale pairs; erase supports floating viewports and native block roots including owned attributes; viewport clip must be selected together; model, block definitions, paper viewport 1 and layout deletion are excluded","completion":"exact native readback, unselected entity guard, retained paper snapshot and save/reopen; design selection and graphical review remain execution/review"}

OPERATION_CONTRACTS["entity_display"]["scope"] += "; definitions optional space=paper requires every static reference to be in paper layouts, complete instance handles; supports explicit nested block-reference child color without editing its definition or contents; omitted space retains model-only behavior"
OPERATION_CONTRACTS['entity_display']['scope'] += '; exact model TDbSymbCoord supports layer-only transfer: color equals before_color, no definition or linetype-scale fields. Preserve native X/Y, every grip, text format and rendered text/leader geometry; same snapshot is checked after native save/reopen. Use existing viewport_freeze separately for per-view visibility.'

OPERATION_CONTRACTS["table_expand"]={"native_source":"NativeTableExpandV1.cs","native_handler":"Apply","effect":"insert explicit empty columns into native table, format widths/heights/font and optionally position, patch explicit text cells; preserve original data/legend columns in order","scope":"tables require handle/layout/layer/row_count/column_count, column_map (original zero-based indices in order, null=new), column_widths and row_heights. Optional text_height/title_height/text_style/position/cells, cell_alignment=MiddleCenter, row_height_mode=exact(default)|at_least, legend_fits=[{row,column,block,fit_ratio}]. Legend cells use result coordinates and stable existing block IDs; 0<fit_ratio<1; native AutoFit is measured then disabled. at_least reports actual/minimum row heights without shrinking fonts. Full first-row title merge or unmerged table only; no row reorder, formula/data links or invented specifications; existing legend blocks preserved","completion":"native data/legend mapping, geometry orientation and unselected roots protected; save-reopen verified; engineering contents and graphic acceptance remain execution/review"}
OPERATION_CONTRACTS['table_rows_move']={'native_source':'NativeTableRowsMoveV1.cs','native_handler':'Apply','effect':'native whole-row copy then descending deletion using original indices; preserve values, legend blocks and cell formatting','scope':'source_table/target_table:{handle,layout,layer,row_count,column_count}; same column count/schema. rows are original zero-based data rows >=2 in desired insertion order; insert_before is original target row; renumber boolean explicitly renumbers column0 from data row2. No formulas/links or merged data rows. Quantities/area units remain caller responsibility.','completion':'save-reopen, row mapping/content/legend/style/height/column-width and unselected entity guards; engineering validation belongs to execution/review'}
OPERATION_CONTRACTS['viewport_camera']['scope'] += '; optional pair.world_offset=[dx,dy,0] translates plan camera ViewTarget in WCS; optional pair.custom_scale fixes scale with target ViewHeight=paper Height/scale; omitted values retain source. Does not move paper window.'
OPERATION_CONTRACTS['paper_patch']['scope'] += '; action=move with offset:[dx,dy] translates selected paper roots together, including native TDbText/TDbDrawingName, block owned attributes and floating viewport/clip pair; viewport camera/scale/freeze/lock unchanged. System paper viewport browsing state excluded from save comparison; floating views remain checked.'

OPERATION_CONTRACTS["paper_index_create"]={"native_source":"NativePaperIndexCreateV1.cs","native_handler":"Apply","effect":"create closed straight paper polylines plus whole TDbSymbDrawingIndex clones; preserve all old objects","scope":"layout, boundary_template/index_template:{handle,layer}, expected_index_label, items:[{key,vertices:[[x,y],...],position:[center_x,center_y],index_label,drawing_label?}]; paper XY; no camera projection or inferred geometry; native uniform boundary width and index styles inherited","completion":"new root handles, exact labels/grips/vertices, template preservation and native save/reopen; engineering placement by execution/review"}

OPERATION_CONTRACTS["paper_roots_copy"]={"native_source":"NativePaperRootsCopyV1.cs","native_handler":"Copy","effect":"WblockClone explicit paper roots at original coordinates; no model transfer or erase","scope":"source, source_layout, target_layout, source_targets:[{handle,type,layer}], frozen_layer_pairs?:[{source,target}]; exact explicit layer aliases, otherwise same names only; include each viewport clip root; existing target layout required; names mangled on collision","completion":"root/dependency map, viewport geometry and native properties preserved, target existing entities protected, save/reopen; execution/review confirm sheet contents"}

OPERATION_CONTRACTS["paper_roots_activate"]={"native_source":"NativePaperRootsCopyV1.cs","native_handler":"Activate","effect":"turn on exact floating viewports and refresh exact paper roots; no geometry change","scope":"layout, targets:[{handle,type,layer}]","completion":"native enabled viewport, unchanged geometry, save/reopen; actual GUI checked by execution/review"}

OPERATION_CONTRACTS["layout_import"]={"native_source":"NativeLayoutOpsV1.cs","native_handler":"Run","effect":"import entire named source layout at original paper coordinates into a NEW named layout; preserve model and old layouts","scope":"approved source DWG, exact source_layout and unique target_layout; no resize, transform or automatic deletion","completion":"native command and saved receipt; actual viewport display checked by execution/review"}
OPERATION_CONTRACTS["purge_unused"]={"native_source":"NativeLayoutOpsV1.cs","native_handler":"Purge","effect":"AutoCAD native purge of unused named definitions; no erase of referenced model or paper objects","scope":"current bound isolated working copy; no entity cleanup by inference","completion":"saved receipt; cleanup of old paper entities is a separate existing paper_patch action"}

OPERATION_CONTRACTS["layout_import"]["workflow"]="另存过程稿保护旧数据，清旧并PU后原生整套导入；不要求逐根映射或重新分幅。保存后执行整理文字/专用页/视口图层并直接送校审。"

OPERATION_CONTRACTS["viewport_restore"]={"native_source":"NativeViewportRestoreV1.cs","native_handler":"Apply","effect":"Restore one rectangular 2D native viewport from approved protected DWG into existing target paper layout using source center+offset, dimensions, camera/scale/twist/lock and same-name frozen layers. No source edits or model transfer.","scope":"source/source_layout/source_handle/target_layout/offset:[dx,dy]. Not clipped or perspective views; no layer-name mapping or per-viewport layer override migration. Missing frozen layer names are absent in target and are not created. Whole layouts use existing layout_import.","completion":"native fields/save-reopen; execution/review checks actual display"}
OPERATION_CONTRACTS["paper_patch"]["scope"] += "; move optional target_layout transfers non-viewport native entities between existing paper layouts with original handles. Associative hatch boundaries move together. copy clones a native block insert and owned attributes, reusing its same-DWG definition, or an exact native TDbSymbNorthThumb with full native shape retained; source unchanged, optional target_layout, offset required. Cross-layout viewport uses viewport_restore."
OPERATION_CONTRACTS["coord_update"]["scope"] += "; optional display_only:true supports Model or paper space, omits world_xy; fixes first grip and all X/Y values and original style, adjusts only display grips."

OPERATION_CONTRACTS["layout_import"]["workflow"]="用户2026-11-09确认：新建布局，再原生复制已有布局/视口/图框，复制后调整。layout_import 用 AutoCAD -LAYOUT Template 一次完成整布局原位复制到新布局；先沿此入口，不要求为常规复制逐视口转属、重建或计算映射。过程稿保护原数据，后续用现有文字和图层入口整理。"

OPERATION_CONTRACTS["paper_patch"]["scope"] += "; action=resize only rectangular orthographic floating viewport: exact before_width/before_height and new positive width/height; center, scale, view target/center/direction/twist, frozen layers, lock and clip identity preserved; ViewHeight follows new paper height/scale. Empty native layout viewport lists are initialized in the private document with prior layout/tilemode restored; system viewport still rejected. Resize cannot include move/display fields."

OPERATION_CONTRACTS["layout_delete"]={"native_source":"NativeLayoutDeleteV1.cs","native_handler":"DeleteLayout","effect":"Delete one exact inactive paper layout using LayoutManager.DeleteLayout; no purge or model deletion.","scope":"layout and replacement_layout must exist, be distinct and not Model. If old layout is current, first activate the verified replacement through existing view entry. Migration acceptance is execution/review responsibility.","completion":"retained entity write guard, root handles, relative tab order, plot fields and non-system viewport fields checked before/after and save/reopen; actual migration completeness remains execution/review"}
OPERATION_CONTRACTS["table_patch"]["scope"]+="; outline:true is a separate outline-only batch of exact hatch-only block definitions. Derive one closed native polyline from the existing single rectangular Z0 nonassociative hatch loop; inherit hatch display properties. Existing hatch/pattern and explicit table fit scales remain unchanged. Existing outlines or mixed edits reject before write."

OPERATION_CONTRACTS["paper_leaders_copy"]={"native_source":"NativePaperRootsCopyV1.cs","native_handler":"LeadersRun","effect":"Append caller-selected intact TDbSymbMultiLeader paper roots by native WblockCloneObjects, then native XY displacement. Preserve all grip topology, UpText/DownText, height/scale/rotation and display properties.","scope":"approved source and exact paper layouts; source_targets require exact handle/type/layer; finite offset:[dx,dy]. Only TDbSymbMultiLeader, no viewports, frame blocks, deletion, scale/rotation or layer mapping. Existing broad paper_roots_copy HOLD remains in force.","completion":"native cross-DWG ownership, all grips, properties, existing-entity guard and save/reopen verified; execution/review verifies displayed position and actual engineering content"}

OPERATION_CONTRACTS["composing_text"]={"native_source":"NativeComposingTextV1.cs","native_handler":"Run","effect":"Replace one logical line through native TDbSymbComposing.Text; no decomposition","scope":"One exact handle/layout/layer; expected_text is the full four-line CRLF original; zero-based line_index; one-line replacement. Protect actual four landing circles, source style and all unselected entities.","completion":"Runtime native field verification plus saved DWG readback. Reused Text method is compiled; first natural integration is not preclaimed as CAD acceptance."}

OPERATION_CONTRACTS["model_copy_translate"]={"native_source":"NativeModelCopyV1.cs","native_handler":"Apply","effect":"Native same-document DeepClone of exact model entities followed by one WCS displacement; no source deletion","scope":"targets: handle/type/layer/bounds; translation:[dx,dy,dz] nonzero. Caller selects every intended member; no inferred design or cross-document transfer.","completion":"Inverse translation shape check, source/non-target protection, native saved DWG readback; first actual use remains to be verified."}
OPERATION_CONTRACTS["text_patch"]["scope"]+=" Model is supported through the same exact identity/native setter; selected model texts are read back and unselected entities are guarded. Viewport freeze remains paper-only."

OPERATION_CONTRACTS["composing_scale"]={"native_source":"NativeComposingTextV1.cs","native_handler":"Run","effect":"Native Scale property only; preserve four actual anchor centers, text and font style","scope":"One exact composing handle/layout/layer; full expected four-line text; before_scale and after_scale. No whole-entity geometric scaling or inferred grip moves.","completion":"Native scalar, centers, normalized font and saved DWG readback. Actual first use pending."}
OPERATION_CONTRACTS["composing_bearing"]={"native_source":"NativeComposingTextV1.cs","native_handler":"Run","effect":"Raise native composing support/text with g1; keep all four actual landing circles fixed","scope":"One four-line/eight-grip TDbSymbComposing; exact handle/layout/layer/text/all grips. bearing is desired g1 WCS point, translated only in positive local normal direction. Native anchor recognition confirms g0,g5,g6,g7; secondary anchor order may change, spatial one-to-one match required. No whole-object move or user-supplied grip indices.","completion":"All eight native grips, unchanged four full landing-circle geometries, text/style and unselected entities, plus saved native readback. First actual use remains pending until receipt."}

OPERATION_CONTRACTS["dimension_endpoints"]={"native_source":"NativeDimensionEndpointsV1.cs","native_handler":"Apply","effect":"Native g2/g3 endpoint edit with measured eight-grip straight-dimension linkage; no text override or replacement","scope":"dimensions rows: exact handle/layout/layer, all expected_grips, caller-specified absolute grip2 and grip3. Validate g0/g1 axis projection, g4 midpoint projection, g5/g7 source displacement and g6 midpoint displacement; preserve dimension-line/text normal positions, all native texts/default flags, DimStyle and Scale. This repair is not new-length generation; use proven native TDimMP for new dimensions.","completion":"Native endpoint and protected-point readback, non-target write guard and saved DWG readback. Engineering point selection remains with executor."}
OPERATION_CONTRACTS['linear_dimension_create']={'native_source':'NativeLinearDimensionCreateV1.cs','native_handler':'Run','effect':'Fixed native TDimMP start/end/dimension-point command in bound modal document context; no arbitrary Lisp or text override.','scope':'Model layout only; exact template handle/layer/grips; inherit current template Scale, DimStyle, ScaleFactors, LayoutRotation and display layer/style; items contain WCS start/end/dimension_point and expected_text as native readback condition. Existing entities protected.','completion':'One new TDbDimension2 per item; native measured endpoints and text; save and side-database native readback. New transport first use remains pending until actual receipt; layout acceptance is separate.'}

OPERATION_CONTRACTS["dimension_text_move"]={"native_source":"NativeDimensionTextMoveV1.cs","native_handler":"Apply","effect":"Move native straight dimension g4 parallel to its dimension line; no text override","scope":"dimension_texts array of exact handle/layout/layer/expected_grips/text_grip. Only measured five/eight-grip straight templates. All other grips, real measurement/native values/style stay fixed.","completion":"Same requested changes first validated in disposable source database without saving, then current bound document applies and saves with native readback. A failed memory preflight rejects before live writes."}

OPERATION_CONTRACTS["xref_bind"]={"native_source":"NativeXrefBindV1.cs","native_handler":"Bind","effect":"Explicit all-xref binding only; never a default packaging or terrain-reference step. Database.BindXrefs(ids,false) creates local blocks with renamed dependent symbols; it does not preserve original layer names.","scope":"Use only when the current task explicitly requires binding every DWG xref in this drawing. xrefs:[{handle,name,path,sha256}] must cover that exact set; same-session source files; nested or unresolved xrefs rejected before writing. A request about standard-sheet references or portable delivery does not authorize binding garden/planting terrain. Images are preserved, not embedded or repathed.","completion":"Zero DWG xrefs verifies this explicit bind operation only, not delivery completeness. Root transforms, layer display, viewport cameras/freeze/overrides and image paths are saved-readback verified. Current terrain delivery requires resolved native XREFs with original names; graphical acceptance stays execution/review."}

OPERATION_CONTRACTS["reference_read"]={"native_source":"NativeReferenceReadV1.cs","native_handler":"Read","effect":"Read current DWG external references and raster image definitions/instances including stored path, relative resolution, ActiveFileName and IsLoaded. No load/repath/save.","scope":"No params; current bound document; includes nested local block image instances. Metadata does not establish final viewport visibility.","completion":"Native read-only receipt; actual final-folder open and image display remain execution/review acceptance."}

OPERATION_CONTRACTS["image_repath"]={"native_source":"NativeImageRepathV1.cs","native_handler":"Repath","effect":"Change one exact raster definition to an existing hash-bound same-folder relative image, load and save","scope":"definition/expected_path/relative_path/image_sha256; image instances and other definitions preserved","completion":"Native exact active-file load, stored relative path save/reopen and same image geometry; final-folder visible display remains execution/review."}

OPERATION_CONTRACTS["annotation_layout"]={"native_source":"NativeAnnotationLayoutV1.cs","native_handler":"Apply","effect":"Native normal movement of dimension line; translate four-landing composing along support then set bearing/end","scope":"layout_edits array: mode dimension_line or composing; exact handle/layout/layer/expected_grips/displacement, composing also expected_text/bearing/end. Preserve dimensions source grips and all values; composing landing geometry translates only along bearing with text/style unchanged.","completion":"Exact plan first exercised in disposable source database; current native results and saved readback verified. Layout and correct source-layers remain execution/review responsibility."}

OPERATION_CONTRACTS["xref_attach"]={"native_source":"NativeXrefAttachV1.cs","native_handler":"AttachExact","effect":"Native same-folder DWG AttachXref at WCS origin, unit scale, zero rotation; never bind","scope":"relative_path/xref_sha256/name/layer; optional remove:{instance,definition,name,path}, exact single model instance only. Layer must already exist locally. Same-name replacement allowed only for the exact removed definition.","completion":"Protected snapshot, current resolved reference and transform, local roots/layouts preservation and saved readback. Final-folder actual reopening and graphics remain execution/review."}

OPERATION_CONTRACTS["frame_space_copy"]={"native_source":"NativeFrameSpaceCopyV1.cs","native_handler":"CopyFrames","effect":"Clone explicit paper frame roots to Model using caller-supplied similarity transforms; no source save or old-frame deletion","scope":"source_layout, source_targets handle/type/layer, source_origin XYZ, placements point XYZ/positive scale/rotation radians; exact target_layout Model. Preserve original layer names; reject conflicting same-name layer appearance.","completion":"native root mapping, existing entity protection, unchanged source hashes and saved output; pre-save shape record retained; independent host reopen and actual sheet review required (writer receipt does not claim reopen)"}

OPERATION_CONTRACTS["block_endpoint_move"]={"native_source":"NativeBlockEndpointMoveV1.cs","native_handler":"BlockEndpointMove","effect":"Single transaction translates explicit block and straight two-vertex pipe start by same WCS vector; fixed far endpoint and native metadata","scope":"Caller-selected block/pipe handle/type/layer/bounds, exact start/far endpoint and signed proposal hash; no engineering correspondence inference","completion":"Atomic rollback self-test, live invariants, saved native target readback; actual document reopen and engineering review remain execution/review"}

OPERATION_CONTRACTS["shared_block_text"]={"native_source":"NativeSharedBlockTextV1.cs","native_handler":"SharedBlockText","effect":"Atomic exact DBText/MText contents in local static shared block definitions","scope":"explicit owner handles/names, instance set, type/layer and old/new literal text; source hash required","completion":"native fixture rollback test, original style/anchor and instance preservation, saved native text readback; actual reopen/visual review remains execution/review"}

OPERATION_CONTRACTS["model_block_move"]={"native_source":"NativeModelBlockMoveV1.cs","native_handler":"ModelBlockMove","effect":"Exact model-space block displacement using hash-bound verified NativePaperPatchV17 Move primitive","scope":"One caller-selected block, XY offset, isolated input plus distinct protected original path/hash; no pipe edit","completion":"Block matrix/attribute checks in reused primitive, native saved readback, original protected file unchanged; whole block+pipe correspondence verified after separate polyline_edit by execution/review"}

OPERATION_CONTRACTS["model_roots_copy"]={"native_source":"NativeModelRootsCopyV1.cs","native_handler":"ModelRootsCopy","effect":"Native same-DWG DeepClone of explicit model block/DBText/MText roots to caller-provided XY offsets; no block definition Explode","scope":"targets handle/type/layer/bounds; offsets arrays [dx,dy], max100; distinct protected checkpoint path/hash; no engineering positions, page numbers, cross-DWG import, rotation or scaling inferred","completion":"Original selected and unrelated roots preserved; block definition/matrix/attributes checked before displacement; verified native Move primitive; save/readback; first one-placement independent-copy real reopen required before batch acceptance"}

OPERATION_CONTRACTS["model_roots_copy_scaled"]={"native_source":"NativeModelRootsScaledCopyV1.cs","native_handler":"ModelRootsCopy","effect":"Same-DWG native block/plain-text clones uniformly scaled about explicit WCS base, then translated by caller XY offsets; Pnew=B+s*(P-B)+(dx,dy,0)","scope":"Original model_roots_copy targets/offsets/protected checkpoint plus required scale>0 and base_point XYZ. No rotation, page scale inference, cross-DWG import or block definition Explode. Scattered text instances scale in geometry; original style definitions and text content remain.","completion":"Copy invariants, explicit native scale matrix and attribute/text geometry checks, source/unrelated-root protection, native saved readback; isolated one-copy real reopen and execution/review before further use"}

OPERATION_CONTRACTS['model_import']={'native_source':'BaseReplaceV3.cs','native_dependencies':['CadCloneLayerNamesV1.cs','NativeProtectedTextV1.cs'],'native_handler':'ImportRun','effect':'native original-position import of selected local model roots; remove exact declared old roots/xrefs; preserve layer names without global purge','scope':'source/source_targets/old_targets/protected_targets/deferred_targets classify target model; no source xref roots; same-name layer style conflict rejects instead of renaming or overwriting existing layers; retained terrain references and existing viewport layer styles protected','completion':'native side-save/readback and ordinary native activation without second live ResolveXrefs; imported-content display and exclusions remain executor/reviewer owned'}

OPERATION_CONTRACTS['xref_instantiate']={'native_source':'NativeXrefAttachV1.cs','native_handler':'InstantiateExisting','effect':'create one WCS model instance of an exact already-present resolved xref definition, without attaching or renaming another definition','scope':'relative_path/xref_sha256/name/existing local layer/reuse_definition exact handle; definition must have zero live instances and its loaded file match the declared hash; preserves existing roots/layouts/styles and source file','completion':'native save/readback then use actual returned instance identity in the next selected-copy protection set; source engineering role supplied by writer'}

OPERATION_CONTRACTS['model_import']['scope']+='; optional unused_layer_colors:[{name,before_color,source_color}] admits only exact ACI differences after native proof that the original unlocked/noncurrent layer is unused by all existing entities and attributes; keep original ID/name and all viewport overrides, reject other differences'
OPERATION_CONTRACTS['xref_instantiate']['scope']='relative_path/xref_sha256/name/existing local layer/reuse_definition exact handle; no direct/layout/multiple references; optionally one exact nested_instance plus full container identity of its unique WCS model xref owner. Add one direct Model instance, retain nested predecessor until model_import removes that declared container; source file and name preserved.'

OPERATION_CONTRACTS["entity_display"]["scope"] += "; root TEXT, rotated dimension, circle, point, raster image, spline and block instance can move layers with original color. Definition-child edits still require complete definition scope."

for _kind in ("groundcover_create","groundcover_update"):
    OPERATION_CONTRACTS[_kind]["side_template"]="Five-grip two-row native callout. Use an actual donor facing the requested side. Check both text rows after placement and reopen."
