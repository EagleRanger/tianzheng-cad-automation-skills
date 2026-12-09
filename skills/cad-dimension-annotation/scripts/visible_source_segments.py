"""Planar LINE/bulge visibility on an unrotated, unclipped rectangular viewport.
Only locates source candidates. Assignment and shared-edge identity require engineering evidence.
"""
import math

def visible(a,b,bulge,box):
    x0,y0,x1,y1=box
    def inside(x,y):return x0<=x<=x1 and y0<=y<=y1
    if inside(*a) or inside(*b):return True
    x,y=a;dx=b[0]-x;dy=b[1]-y
    if not bulge:
        lo,hi=0.,1.
        for start,delta,mn,mx in ((x,dx,x0,x1),(y,dy,y0,y1)):
            if delta==0:
                if not mn<=start<=mx:return False
                continue
            t,u=sorted(((mn-start)/delta,(mx-start)/delta))
            lo=max(lo,t);hi=min(hi,u)
        return lo<=hi
    shift=(1-bulge*bulge)/(4*bulge)
    cx=x+dx/2-dy*shift;cy=y+dy/2+dx*shift
    radius=math.hypot(x-cx,y-cy);sweep=4*math.atan(bulge)
    start=math.atan2(y-cy,x-cx)
    def on_arc(px,py):
        return ((math.atan2(py-cy,px-cx)-start)*math.copysign(1,sweep))%(2*math.pi)<=abs(sweep)+1e-12
    for px in (x0,x1):
        disc=radius**2-(px-cx)**2
        if disc>=0:
            for py in (cy-math.sqrt(disc),cy+math.sqrt(disc)):
                if y0<=py<=y1 and on_arc(px,py):return True
    for py in (y0,y1):
        disc=radius**2-(py-cy)**2
        if disc>=0:
            for px in (cx-math.sqrt(disc),cx+math.sqrt(disc)):
                if x0<=px<=x1 and on_arc(px,py):return True
    return False
