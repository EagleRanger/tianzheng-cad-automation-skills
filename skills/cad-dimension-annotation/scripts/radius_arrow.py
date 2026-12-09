"""Radius production recipe and paper-space proof of a filled arrow on its own leader."""
import math

NATIVE_RECIPE = {"command":"TDIMRAD","native_class":"TDbRadiusDim","head":"filled_arrow",
                 "source":"finite_arc","free_end":"align_outer_radius_text_edge",
                 "arrow_fraction":0.5,"arrow_station_basis":"finite_arc_length"}

def arrow_check(tip, free_end, filled_triangles, leader_segments, tolerance):
    """Inputs are sheet-local vectors for the visible object/crop, in a single paper unit.
    tolerance is the established coordinate registration error of this view.
    A native point or a line width alone cannot prove the plotted arrow shape.
    """
    if not math.isfinite(tolerance) or tolerance<0:
        raise ValueError("Invalid sheet registration tolerance")
    length=math.dist(tip,free_end)
    if not math.isfinite(length) or length<=tolerance:
        return {"status":"unresolved_rod"}
    u=((free_end[0]-tip[0])/length,(free_end[1]-tip[1])/length)
    def project(point,origin):
        dx,dy=point[0]-origin[0],point[1]-origin[1]
        return dx*u[0]+dy*u[1],-dx*u[1]+dy*u[0]
    hits=[]
    for tri in filled_triangles:
        if len(tri)!=3:continue
        for i,apex in enumerate(tri):
            error=math.dist(apex,tip)
            if error>tolerance:continue
            a,b=project(tri[(i+1)%3],apex),project(tri[(i+2)%3],apex)
            if min(a[0],b[0])<=tolerance or max(a[0],b[0])>length+tolerance:continue
            if a[1]*b[1]>=0 or abs(a[0]-b[0])>2*tolerance or abs(a[1]+b[1])>2*tolerance:continue
            # Require actual collinear rod ink reaching the tip or the triangle's base.
            base=((tri[(i+1)%3][0]+tri[(i+2)%3][0])/2,(tri[(i+1)%3][1]+tri[(i+2)%3][1])/2)
            rod=False
            for edge in leader_segments:
                for start,stop in (edge,edge[::-1]):
                    along,across=project(stop,start)
                    if min(math.dist(start,apex),math.dist(start,base))<=tolerance and along>tolerance and abs(across)<=2*tolerance:
                        rod=True;break
                if rod:break
            if rod:hits.append(dict(tip_error=error,head_length=(a[0]+b[0])/2,head_width=abs(a[1]-b[1])))
    return {"status":"visible_arrow" if len(hits)==1 else ("ambiguous_arrow" if hits else "no_verified_arrow"),
            "matches":hits}


def pdf_vectors(pdf_file, page_number=0):
    """Extract straight leader edges and genuinely filled three-corner paths, in PDF points."""
    import fitz
    triangles=[];segments=[]
    with (fitz.open(stream=pdf_file,filetype="pdf") if isinstance(pdf_file,bytes) else fitz.open(pdf_file)) as doc:
        page=doc[page_number]
        for path in page.get_drawings():
            edges=[(tuple(item[1]),tuple(item[2])) for item in path["items"] if item[0]=="l"]
            if path.get("color") is not None:
                segments.extend(edges)
            if path.get("fill") is None or len(edges)!=len(path["items"]) or not edges:continue
            points=list(dict.fromkeys(p for edge in edges for p in edge))
            if len(points)==3 and all(a[1]==b[0] for a,b in zip(edges,edges[1:])):
                triangles.append(points)
    return triangles,segments


def _inspect_pdf(pdf_file, objects, tolerance, expected_digest=None):
    import hashlib
    from pathlib import Path
    data=Path(pdf_file).read_bytes()
    digest=hashlib.sha256(data).hexdigest()
    if expected_digest is not None and digest!=expected_digest:
        raise ValueError("Plot fingerprint mismatch")
    triangles,segments=pdf_vectors(data)
    results=[]
    for obj in objects:
        head=arrow_check(obj["tip_pdf"],obj["free_end_pdf"],triangles,segments,tolerance)
        results.append(dict(head,handle=obj["handle"],view=obj["view"],pdf_sha256=digest))
    return results


def audit_pdf_batch(pdf_file, page_sha256, objects, tolerance):
    if not isinstance(page_sha256,str) or len(page_sha256)!=64:
        raise ValueError("Expected a plot fingerprint")
    return _inspect_pdf(pdf_file,objects,tolerance,page_sha256)


def _bind_native(native_receipt,drawing_sha256,source_tip_tolerance):
    if (not isinstance(drawing_sha256,str) or len(drawing_sha256)!=64
        or any(c not in "0123456789abcdef" for c in drawing_sha256.lower())
        or native_receipt.get("sha256")!=drawing_sha256
        or not math.isfinite(source_tip_tolerance) or source_tip_tolerance<0):
        raise ValueError("Expected a bound native readback and point tolerance")


def _tip_evidence(row,tolerance):
    from road_chain_layout import arc_station_point, nearest_arc_station
    arc=row.get("source_arc")
    actual=distance=mid_error=target_error=None
    target=row.get("radius_station_fraction")
    if arc:
        start,end,sweep=arc["start"][:2],arc["end"][:2],arc["signed_sweep"]
        point=row["arrow"][:2]
        if not all(math.isfinite(n) for n in (*start,*end,*point)):
            raise ValueError("Non-finite source or arrow coordinates")
        actual,distance=nearest_arc_station(start,end,sweep,point)
        mid=arc_station_point(start,end,sweep)
        if mid is not None:
            mid_error=math.dist(point,mid)
            if target is not None:
                target_error=math.dist(point,arc_station_point(start,end,sweep,target))
    source_error=row.get("arrow_on_source_error_m")
    on_source=(distance is not None and distance<=tolerance and
               (source_error is None or (type(source_error) in (int,float) and 0<=source_error<=tolerance)))
    return dict(actual_arc_fraction=actual,finite_arc_error=distance,midpoint_error=mid_error,
                midpoint_verified=None if mid_error is None else mid_error<=tolerance,
                source_tip_verified=on_source,
                station_verified=on_source and (target is None or target_error<=tolerance))


def audit_native_stations(native_receipt,drawing_sha256,source_tip_tolerance):
    """Geometry-only readback. No plotting or paper-appearance claim."""
    _bind_native(native_receipt,drawing_sha256,source_tip_tolerance)
    return [dict(view=r["sheet"],handle=r["h"],source=r["source"],segment=r["segment"],
                 type=r["type"],drawing_sha256=drawing_sha256,**_tip_evidence(r,source_tip_tolerance))
            for r in native_receipt["results"]]


def audit_saved_plot(native_receipt, plot_receipt, drawing_sha256, views, tolerance, source_tip_tolerance,
                     require_arc_midpoint=None):
    """Verify selected sheets. The old midpoint switch is accepted on stored jobs; midpoint is diagnostic."""
    import re
    from pathlib import Path
    _bind_native(native_receipt,drawing_sha256,source_tip_tolerance)
    status=plot_receipt.get("status","")
    if plot_receipt.get("sha256")!=drawing_sha256 or not re.fullmatch(r"PLOTTED(?:_[0-9]+)?",status):
        raise ValueError("Expected a successful plot receipt from the same save")
    pages=plot_receipt["completed"] if "completed" in plot_receipt else plot_receipt["pages"]
    plots={p["code"]:p for p in pages}
    if not plots or len(plots)!=len(pages) or not views:
        raise ValueError("Expected distinct named output sheets and selected views")
    evidence=[]
    for view,frame in views.items():
        if frame.get("sha256")!=drawing_sha256 or view not in plots:
            raise ValueError("View transform is not bound to this saved sheet")
        a,b,c,d,tx,ty=frame["wcs_to_pdf_points"]
        if not all(math.isfinite(v) for v in (a,b,c,d,tx,ty)) or a*d==b*c:
            raise ValueError("Invalid view transform")
        def transform(xy):return (a*xy[0]+b*xy[1]+tx,c*xy[0]+d*xy[1]+ty)
        objects=[]
        for row in native_receipt["results"]:
            if row["sheet"]!=frame["native_sheet"]:continue
            objects.append(dict(handle=row["h"],view=view,tip_pdf=transform(row["arrow"]),free_end_pdf=transform(row["end"]),
                                source=row["source"],segment=row["segment"],type=row.get("type"),
                                **_tip_evidence(row,source_tip_tolerance)))
        if not objects:continue
        page=plots[view]
        pdf=Path(page.get("output") or page["file"])
        printed=_inspect_pdf(pdf,objects,tolerance,page.get("pdf_sha256"))
        for obj,proof in zip(objects,printed):
            proof["drawing_sha256"]=drawing_sha256
            evidence.append(dict(view=view,source=obj["source"],segment=obj["segment"],role="radius",handle=obj["handle"],
                type=obj["type"],source_tip_verified=obj["source_tip_verified"],midpoint_verified=obj["midpoint_verified"],
                actual_arc_fraction=obj["actual_arc_fraction"],station_verified=obj["station_verified"],
                arrow_proof=proof,evidence=str(pdf),
                verified=obj["type"]=="TDbRadiusDim" and obj["station_verified"] and proof["status"]=="visible_arrow"))
    return evidence


if __name__=="__main__":
    import argparse,json
    from pathlib import Path
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request",type=Path)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--native-stations",action="store_true",help="Check saved radius grips on finite source arcs without plotting")
    mode.add_argument("--saved-batch",action="store_true",help="Bind native source/handle and print to the same saved sheet and emit audit_depth rows")
    args=parser.parse_args()
    checker=audit_native_stations if args.native_stations else (audit_saved_plot if args.saved_batch else audit_pdf_batch)
    print(json.dumps(checker(**json.loads(args.request.read_bytes())),ensure_ascii=False))
