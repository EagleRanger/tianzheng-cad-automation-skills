"""Use the registered Minjiang common-band rule. All inputs are in the same model units."""
import json
import math
import os
import sys
from functools import lru_cache
from pathlib import Path

@lru_cache(maxsize=1)
def rules():
    index=Path(__file__).resolve().parents[2]/"cad-check-review/references/cad-method-index.json"
    root_override=os.environ.get("CAD_AUTOMATION_ROOT")
    library=json.loads(index.read_bytes())["library_root"]
    root=(Path(root_override) if root_override else index.parents[2]/library.removeprefix("@skills/") if library.startswith("@skills/") else Path(library))
    sys.path.insert(0,str(root/"scripts"))
    from annotation_layout_formula import load_vector_layout_formula, quantified_common_band_h
    config=load_vector_layout_formula(root/"config/annotation_vector_layout_formula_v2.json")
    ladder=tuple(json.loads((root/"config/annotation_quantized_layout_formula_v5.json").read_bytes())
                 ["runtime_quantized_layout"]["base_band"]["candidate_bands_h"])
    return config.quantified_common_band,ladder,quantified_common_band_h

def band_options(height, edge_distance, *, source_width=0., thickness=None, measured_center_offset=None, outside_reference_h=None):
    """edge_distance is measured to the actual chosen road edge; width is stroke width only."""
    thickness=height if thickness is None else thickness
    if not all(map(math.isfinite,(height,edge_distance,source_width,thickness))) or edge_distance<0:
        raise ValueError("Invalid physical band inputs")
    rule,ladder,solve=rules()
    raw,first=solve(text_height=height,source_width=source_width,target_text_radial_thicknesses=(thickness,),
                    rule=rule,candidate_bands_h=ladder)
    if measured_center_offset is not None:
        if not math.isfinite(measured_center_offset):raise ValueError("Invalid signed native text offset")
        near=measured_center_offset-thickness/2
        far=measured_center_offset+thickness/2
        # B + near - W/2 >= source clearance. For outside text the thickness
        # is not in the intervening space; for between-text retain the historical minimum.
        requirement=max(rule.minimum_band_h,(source_width/2+rule.source_visible_edge_gap_h*height-near)/height)
        if far<=0:requirement=max(raw,requirement)
        if near>=0:
            # The space between the visible source edge and the dimension line is empty.
            edge_offset_h = source_width / (2 * height)
            requirement = edge_offset_h + 1.0
            candidates = set(ladder)
            candidates.add(requirement)
            if outside_reference_h is not None:
                if not math.isfinite(outside_reference_h) or outside_reference_h <= 0:
                    raise ValueError("Invalid outside-text reference band")
                candidates.add(edge_offset_h + outside_reference_h)
            ladder = sorted(candidates)
        if near<0<far:return []  # Moving the entire dimension cannot fix self-overlap.
        return [(k,edge_distance+k*height) for k in ladder if k+1e-9>=requirement]
    return [(k,edge_distance+k*height) for k in ladder if k>=first]

def text_sides(height, thickness, measured_center_offset=None):
    """Signed offsets in the outward normal from source to dimension line, not screen Y.
    Without a verified native position, screen BOTH possible text envelopes; this is prediction only.
    """
    if measured_center_offset is not None:
        if not math.isfinite(measured_center_offset):raise ValueError("Unreadable native text offset")
        return (measured_center_offset,)
    rule,_,_=rules()
    clearance=rule.text_dimension_gap_h*height+thickness/2
    return (-clearance,clearance)

def audit_side(edge, band, text_near, text_far, height):
    """Inputs are projected native glyph edges, along the source-to-line normal."""
    if not all(map(math.isfinite,(edge,band,text_near,text_far,height))) or height<=0 or text_near>text_far:
        raise ValueError("Invalid projected geometry")
    side="between" if text_far<=band else ("outside" if text_near>=band else "crosses_line")
    line_gap=band-text_far if side=="between" else text_near-band
    return dict(side=side,source_gap_h=(text_near-edge)/height,line_gap_h=line_gap/height,
                order_clear=side!="crosses_line" and text_near>=edge)


def native_text_relation(row, glyph_points=None):
    """Recover the native signed gap. Actual ink can establish clearance; AABB is screening only."""
    first,last=row.get("first"),row.get("last")
    band=row.get("band")
    if row.get("type")=="AcDbAlignedDimension" and (not first or not last or not band):
        grips=row.get("grips",[])
        if len(grips)>=4:first,last,band=grips[0],grips[1],grips[2]
    if not first or not last or not band or not row.get("text"):return None
    label=max(row["text"],key=lambda item:len(item.get("content","")))
    x0,y0,x1,y1=label["box"];center=((x0+x1)/2,(y0+y1)/2)
    points=glyph_points or [(x0,y0),(x1,y0),(x1,y1),(x0,y1)]
    if row.get("center") is not None:
        origin=row["center"];radius=math.dist(first,origin);rd=math.dist(band,origin)
        sign=1 if rd>=radius else -1
        signed=lambda p:sign*(math.dist(p,origin)-rd)
        minimum=min(signed(q) for q in points);maximum=max(signed(q) for q in points)
        if not glyph_points:
            closest=(min(max(origin[0],x0),x1),min(max(origin[1],y0),y1))
            minimum=min(minimum,signed(closest));maximum=max(maximum,signed(closest))
        offset=abs(rd-radius)
    else:
        dx,dy=last[0]-first[0],last[1]-first[1];length=math.hypot(dx,dy)
        if length<=0:return None
        ux,uy=-dy/length,dx/length
        d=(band[0]-first[0])*ux+(band[1]-first[1])*uy
        sign=1 if d>=0 else -1;offset=abs(d)
        signed=lambda p:sign*((p[0]-band[0])*ux+(p[1]-band[1])*uy)
        minimum=min(signed(q) for q in points);maximum=max(signed(q) for q in points)
    return dict(height=label["height"],offset=offset,band_side=sign,
                center_offset=(minimum+maximum)/2 if glyph_points else signed(center),
                side="between" if maximum<=0 else ("outside" if minimum>=0 else "check_native_ink"),
                radial_thickness=maximum-minimum if glyph_points else label["height"],
                evidence="ink" if glyph_points else "native_text_box_screen")


def retarget_arc_text_anchor(native, new_radius, new_unit):
    """Carry the native signed line-to-text anchor vector in the arc's radial/tangential frame."""
    center,old,text=native["center"],native["band"],native["text_anchor"]
    old_radius=math.dist(center,old)
    if old_radius<=0 or new_radius<=0:raise ValueError("Degenerate arc text frame")
    u=[(v-c)/old_radius for v,c in zip(old,center)]
    du,dv=text[0]-old[0],text[1]-old[1]
    normal=du*u[0]+dv*u[1];tangent=-du*u[1]+dv*u[0]
    x,y=new_unit
    if not math.isclose(math.hypot(x,y),1.,abs_tol=1e-7):raise ValueError("Unit direction required")
    return (center[0]+(new_radius+normal)*x-tangent*y,
            center[1]+(new_radius+normal)*y+tangent*x)

def readback_bands(row,selected_sign,edge_distance,height,*,outside_reference_h=None):
    native=native_text_relation(row)
    if native is None:raise ValueError("Native text and measured line needed")
    delta=native["center_offset"]*native["band_side"]*selected_sign if native["side"]!="check_native_ink" else None
    return band_options(height,edge_distance,thickness=height,measured_center_offset=delta,outside_reference_h=outside_reference_h)
