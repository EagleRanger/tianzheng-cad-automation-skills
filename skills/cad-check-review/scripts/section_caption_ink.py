"""Verify caption glyphs below sectional dimensions in a native square-on paper window.
Input includes one record for each expected plan segment. Native heights, endpoints and
the associated print are bound by the calling drawing revision. No drawing writes.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import fitz
MM=25.4/72
def verify_pdf(page,spec):
    if page.rotation or abs(page.rect.width-spec['sheet_mm'][0]/MM)>1 or abs(page.rect.height-spec['sheet_mm'][1]/MM)>1:
        raise ValueError('normalize plot rotation and page size before verification')
    if not spec['segments']:raise ValueError('missing segment schedule')
    paths=page.get_cdrawings()
    strokes=[(p['rect'],p['width']/2) for p in paths if p.get('color') and max(p['color'])<.35 and p.get('width')]
    seen=set();results=[]
    for seg in spec['segments']:
        if seg['id'] in seen:raise ValueError('duplicate segment')
        seen.add(seg['id'])
        x,xend=sorted(seg['extent_pt']);y=seg['bar_pt']
        found=[(r[1],w) for r,w in strokes if abs(r[1]-r[3])<.05 and abs(r[1]-y)<.85
            and r[0]<=x+.85 and r[2]>=xend-.85]
        row=dict(id=seg['id'],actual=''.join(s['text']for s in seg['lines']),expected=seg['text'],issues=[],ink=[])
        if row['actual']!=row['expected'] or not seg['lines']:row['issues'].append('caption_mismatch')
        if not found:row['issues'].append('unverified_dimension_bar')
        lower=max((p+w for p,w in found),default=None)
        for i,word in enumerate(seg['lines']):
            l,t,r,b=word['bbox_pt']
            height=word['height_model']*spec['paper_per_model']
            if abs(height-word['reference_mm'])>spec['height_tolerance_mm']:row['issues'].append('wrong_paper_height')
            # A glyph may be built from many open SHX strokes. Do not count
            # the bar, the vertical extension lines or the ticks as text.
            pieces=[(z,w)for z,w in strokes if z[0]>=l-.85 and z[2]<=r+.85 and z[1]>=t-.85 and z[3]<=b+.85
                and z[2]-z[0] < (b-t)*1.5 and (z[3]-z[1]>.01 or z[2]-z[0]>.1)]
            if not pieces:row['issues'].append('missing_glyph_evidence');continue
            top=min(z[1]-w for z,w in pieces);bottom=max(z[3]+w for z,w in pieces)
            a=min(z[0]-w for z,w in pieces);d=max(z[2]+w for z,w in pieces)
            gap=(top-lower)*MM if lower is not None else None
            if gap is not None and gap<spec['minimum_gap_mm']:row['issues'].append('bar_or_line_overlap' if i==0 else 'row_collision')
            if min(a-x,xend-d)<0:row['issues'].append('outside_own_interval')
            if (bottom-top)*MM<height*.64:row['issues'].append('incomplete_glyph_extent')
            row['ink'].append(dict(h=word['h'],line=i+1,text=word['text'],nominal_mm=round(height,4),
                measured_mm=round((bottom-top)*MM,4),gap_mm=None if gap is None else round(gap,4),
                side_margin_mm=round(min(a-x,xend-d)*MM,4)))
            lower=bottom
        results.append(row)
    return results

def run(plan):
    checks=[]
    if not plan['sheets']:raise ValueError('no assigned sheets')
    for sheet in plan['sheets']:
        pdf=Path(sheet['pdf'])
        if hashlib.sha256(pdf.read_bytes()).hexdigest()!=sheet['sha256']:raise ValueError('print changed')
        with fitz.open(pdf) as doc:
            results=verify_pdf(doc[sheet['page']-1],sheet)
            checks.extend(dict(code=sheet['code'],**r) for r in results)
    return dict(segments=len(checks),lines=sum(len(x['ink'])for x in checks),
                flagged=sum(bool(x['issues']) for x in checks),rows=checks)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--input',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();q=run(json.loads(a.input.read_bytes()))
    with a.out.open('x',encoding='utf8')as f:json.dump(q,f,ensure_ascii=False,indent=2)
    print({k:q[k]for k in ('segments','lines','flagged')})
    raise SystemExit(2 if q['flagged']else 0)
