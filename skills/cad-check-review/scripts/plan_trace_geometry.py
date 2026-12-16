"""Small deterministic geometry helpers for approved-plan tracing; no CAD IO.

Pixel controls use (u,v), v down; world coordinates use (x,y), y up.
Offsets are LEFT of the directed primitive. The caller must identify which
side is road interior; this module never infers semantic roles from color.
"""
import math


def similarity(pixel_controls, world_controls):
    if len(pixel_controls) != len(world_controls) or len(pixel_controls) < 3:
        raise ValueError('at least three matched controls required')
    p = [complex(u, -v) for u, v in pixel_controls]
    q = [complex(x, y) for x, y in world_controls]
    pc, qc = sum(p)/len(p), sum(q)/len(q)
    pp = [z-pc for z in p]
    den = sum(abs(z)**2 for z in pp)
    if den == 0 or max(abs((a.conjugate()*b).imag) for a in pp for b in pp) < 1e-8:
        raise ValueError('controls must span two dimensions')
    c = sum(a.conjugate()*(b-qc) for a, b in zip(pp, q))/den
    if abs(c) < 1e-12:
        raise ValueError('degenerate scale')
    t = qc-c*pc
    residual = [abs(c*a+t-b) for a, b in zip(p, q)]
    return dict(a=c.real, b=c.imag, tx=t.real, ty=t.imag,
                scale=abs(c), rotation_rad=math.atan2(c.imag,c.real),
                fit_residual=residual)


def transform(model, pixel):
    z = complex(model['a'],model['b'])*complex(pixel[0],-pixel[1])
    return (z.real+model['tx'],z.imag+model['ty'])


def check_controls(model, pixels, worlds):
    """Compute residuals of supplied pairs; their independent provenance is checked separately."""
    if len(pixels) != len(worlds) or not pixels:
        raise ValueError('paired independent check controls required')
    return [math.dist(transform(model,p),q) for p,q in zip(pixels,worlds)]


def measured_left_offset(origin, tangent, observed, *, station_tolerance):
    """Positive on the directed WCS left. Use a confirmed homologous point on this station normal."""
    if not all(len(p)==2 and all(math.isfinite(a) for a in p) for p in (origin,tangent,observed)):
        raise ValueError("finite planar coordinates required")
    tx,ty=tangent
    d=math.hypot(tx,ty)
    if d<1e-10 or not math.isfinite(station_tolerance) or station_tolerance<0:
        raise ValueError("invalid tangent or station tolerance")
    dx,dy=observed[0]-origin[0],observed[1]-origin[1]
    if abs(dx*tx+dy*ty)/d>station_tolerance:
        raise ValueError("wrong normal station; verify source and direction")
    side=(tx*dy-ty*dx)/d
    if abs(side)<1e-10:
        raise ValueError("no distinguishable side")
    return side


def offset_line(start, end, left_distance):
    dx,dy = end[0]-start[0],end[1]-start[1]
    length=math.hypot(dx,dy)
    if length < 1e-12:
        raise ValueError('zero-length line')
    nx,ny=-dy/length,dx/length
    return [(p[0]+left_distance*nx,p[1]+left_distance*ny) for p in (start,end)]


def offset_arc(center, radius, start_angle, sweep, left_distance):
    if radius <= 0 or abs(sweep) < 1e-12 or abs(sweep) >= 2*math.pi:
        raise ValueError('invalid arc')
    r=radius-math.copysign(1,sweep)*left_distance
    if r <= 0:
        raise ValueError('offset collapses or reverses arc; resolve locally')
    def point(a):
        return (center[0]+r*math.cos(a),center[1]+r*math.sin(a))
    return dict(center=list(center),radius=r,sweep=sweep,
                start=point(start_angle),end=point(start_angle+sweep),
                bulge=math.tan(sweep/4))


def road_distances(width, curb, interior_side):
    if width <= 2*curb or curb < 0 or interior_side not in (-1,1):
        raise ValueError('invalid width, curb or interior side')
    return dict(reference_edge=0.0, center=interior_side*width/2,
                opposite_edge=interior_side*width,
                reference_curb=interior_side*curb,
                opposite_curb=interior_side*(width-curb))


def append_tangent_line(vertices, target, closed=False, angular_tolerance=1e-6):
    """Append an explicit straight tangent extension to an OPEN native polyline.

    AutoCAD offsets can retain nonzero bulge on the last vertex of an open
    polyline. It is inactive until another vertex is appended. Copying it
    activates a spurious arc; clear it before appending a straight segment.
    Existing real arc bulges and positions are preserved byte-for-number.
    """
    if closed or len(vertices)<2:
        raise ValueError('requires an open curve with a real last segment')
    result=[dict(v) for v in vertices]
    a,b=result[-2:]
    dx,dy=b['x']-a['x'],b['y']-a['y']
    ex,ey=target[0]-b['x'],target[1]-b['y']
    if math.hypot(dx,dy)<1e-10 or math.hypot(ex,ey)<1e-10:
        raise ValueError('degenerate original or extension segment')
    tangent=math.atan2(dy,dx)+2*math.atan(a['bulge'])
    difference=(math.atan2(ey,ex)-tangent+math.pi)%(2*math.pi)-math.pi
    if abs(difference)>angular_tolerance:
        raise ValueError('target is not on the forward tangent; do not force endpoint')
    result[-1]['bulge']=0.0
    result.append({'x':float(target[0]),'y':float(target[1]),'bulge':0.0})
    return result


def self_test():
    p=[(0,0),(120,10),(20,70),(150,100)]
    known=dict(a=.12*math.cos(.2),b=.12*math.sin(.2),tx=518500,ty=2916400)
    q=[transform(known,x) for x in p]
    model=similarity(p,q)
    independent=check_controls(model,[(50,40)],[transform(known,(50,40))])
    assert max(model['fit_residual']+independent)<1e-8
    # Position shift must not be mistaken for a scale or local shape change.
    shifted=[(x+1.2,y-.4) for x,y in q]
    moved=similarity(p,shifted)
    assert abs(moved['scale']-model['scale'])<1e-10
    distances=road_distances(2,.15,1)
    assert offset_line((0,0),(10,0),distances['center'])==[(0,1),(10,1)]
    assert distances['opposite_edge']==2 and distances['opposite_curb']==1.85
    a=offset_arc((0,0),10,0,math.pi/2,2)
    b=offset_arc((0,0),10,0,-math.pi/2,2)
    assert a['radius']==8 and b['radius']==12
    assert abs(a['bulge']-math.tan(math.pi/8))<1e-12
    assert road_distances(1.2,.15,-1)['center']==-.6
    rejected=0
    for call in [lambda:offset_arc((0,0),1,0,math.pi/2,2),
                 lambda:similarity([(0,0),(1,0),(2,0)],[(0,0),(1,0),(2,0)]),
                 lambda:offset_line((0,0),(0,0),1)]:
        try: call()
        except ValueError: rejected+=1
    assert rejected==3
    return dict(status='FORMULAS_CHECKED_NOT_CAD_PRODUCTION',
                fit_residual_max=max(model['fit_residual']),
                independent_check_residual=independent,
                checks=['similarity_and_y_flip','independent_control',
                        'translation_preserves_scale','line_offset',
                        'ccw_and_cw_arc_offset','width_and_curb','invalid_inputs'],
                limits='No source edge extraction, junction trim, native CAD write or image acceptance tested.')


def check_saved_road_axis(case):
    from road_endpoint_contacts import audit_road_axes
    from trace_outline_audit import bound_file, bound_json

    drawing = bound_file(case["drawing"])
    native = bound_json(case["native"])
    version = case["drawing"]["sha256"]
    native_version = native.get("drawing_sha256") or native.get("sha256") or native.get("sha")
    if native.get("status") not in ("READ", "READ_ONLY", "SAVED", "VERIFIED"):
        raise ValueError("Need native readback of a saved drawing")
    if native_version:
        if native_version != version:
            raise ValueError("Native geometry belongs to another saved drawing version")
    else:
        # Readback commands that omit the hash identify the separately verified reopened file.
        bound_file({"path": native["document"], "sha256": version})
    result = audit_road_axes(case["routes"], native["curves"], **case["tolerances"])
    return {**result, "drawing_sha256": version, "drawing": str(drawing),
            "native_sha256": case["native"]["sha256"]}


if __name__ == '__main__':
    import json,sys
    checks = {'--check-registration': 'trace_registration',
              '--check-road-axis': 'road_axis_source_coverage'}
    if len(sys.argv)==4 and sys.argv[1] in checks:
        from pathlib import Path
        from trace_outline_audit import registration_audit
        check = registration_audit if sys.argv[1] == '--check-registration' else check_saved_road_axis
        try:
            audit=check(json.loads(Path(sys.argv[2]).read_bytes()))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            audit={"audit":checks[sys.argv[1]],"verified":False,"input_error":str(exc)}
        Path(sys.argv[3]).write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps({"audit":audit["audit"],"verified":audit["verified"]}))
        raise SystemExit(0 if audit["verified"] else 1)
    if sys.argv[1:] != ['--self-test']:
        raise SystemExit('Use --self-test, --check-registration IN OUT, or --check-road-axis IN OUT.')
    print(json.dumps(self_test(),ensure_ascii=False,indent=2))
