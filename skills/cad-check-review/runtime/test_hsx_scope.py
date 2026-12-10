import json
from cad_runtime.protocol import validate
from cad_runtime.common import ClientError
from cad_runtime.migration import plan
from cad_runtime.bound_edits import needed_display_entry

def run():
    for cls in ("AcDbText","AcDbRotatedDimension","AcDbCircle","AcDbPoint","AcDbRasterImage","AcDbSpline","AcDbBlockReference","AcDbPolyline","AcDb2dPolyline"):
        row={"target":{"type":cls,"handle":"123","layer":"0","bounds":[0,0,1,1]},"target_layer":"new","color":256,"before_color":256}
        if "Polyline" in cls:
            row.update(target_layer="0",polyline_width={"before":[[1,1],[2,2]],"after":0})
            if cls=="AcDb2dPolyline":row["polyline_width"].update(default_start=1,default_end=1)
        params={"entities":[row]};validate("entity_display",params)
        assert needed_display_entry("entity_display",params)=="HLCADENTITYDISPLAYV31"
        try:validate("entity_display",{"entities":[dict(row,color=3)]})
        except ClientError:pass
        else:raise AssertionError("unexpected recolor")
    params={"space":"Model","bounds":[0,0,2,2],"polyline_widths":True,"width_layers":["DGX"]}
    validate("inspect",params);assert needed_display_entry("inspect",params)=="HLCADNATIVEVIEWV3"
    try: validate("inspect",dict(params,polyline_widths=False))
    except ClientError:pass
    else:raise AssertionError("layer filter accepted without width query")
    assert plan(selected_kind="inspect")["routes"][0]["entry"]=="HLCADNATIVEVIEWV3"
    return {"status":"passed","cases":"root layer-only, width-only, stale-module detection, wrong-color rejection"}
if __name__=="__main__":print(json.dumps(run()))
