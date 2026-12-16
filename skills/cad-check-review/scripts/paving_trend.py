import numpy as np,math
def scan(src,base,path):
    # Traverse normal profiles across the current edge, selecting continuous green and ignoring joints.
    from fit_source_edges import dense
    if src.shape[1::-1]!=tuple(base["shape"]):raise ValueError("raster dimensions changed")
    ref=dense(path,.025,.00002)
    u,v=np.array([base['u'],base['v']]);w,h=base['shape']
    P=np.linalg.inv(np.array([u,v]))*[w,-h]
    def clr(xy):
        pt=np.rint((xy-base['origin'])@P+[0,h]).astype(int)
        if not np.all((pt>=0)&(pt<[w,h])):raise ValueError('edge sample outside plate')
        b,g,r=src[pt[...,1],pt[...,0],:3].astype(float).T
        return ((g-b>42)&(g-r>10)&(r<198)).astype(float)
    step=min(np.linalg.norm(u)/w,np.linalg.norm(v)/h)
    t=np.r_[0,np.linalg.norm(np.diff(ref,axis=0),axis=1).cumsum()]
    out=[]
    for st in np.arange(.25,t[-1]-.14,step):
        i=min(len(t)-2,int(np.searchsorted(t,st)))
        a=ref[i];d=ref[min(i+6,len(ref)-1)]-ref[max(0,i-6)];d/=np.linalg.norm(d)
        n=np.array([-d[1],d[0]])
        delta=np.arange(-1.9,1.9,step*.32)
        colors=np.mean([clr(a+delta[:,None]*n+d*l)for l in np.arange(-2,3)*step],axis=0)
        test=[]
        for j in np.flatnonzero((delta>=-1.12)&(delta<=1.12)):
            l=colors[j-14:j].mean();r=colors[j:j+14].mean()
            if l<.38 and r>.65:
                test.append((r-l-abs(delta[j])*.055,j))
        if test:
            score,j=max(test)
            out.append([*(a+n*(delta[j]-step*.16)),score,st])
    return np.array(out)
def arc(x,y,b):
    d=y-x
    c=(x+y)*.5+np.array([-d[1],d[0]])*(1-b*b)/(4*b)
    return c, np.linalg.norm(x-c)

def smooth(path,samples,budget=.2,minradius=None):
    """Try a straight span, one arc, then two arcs meeting at a common tangent.
    Work relative to the shared chord to avoid loss of precision on survey coordinates.
    """
    from fit_source_edges import dense
    from shapely import LineString,points,distance
    path=np.array(path,float);samples=np.array(samples,float)
    if len(samples)<12 or not np.isfinite(samples).all():raise ValueError('not enough continuous visible evidence')
    start=path[0,:2];end=path[-1,:2];length=np.linalg.norm(end-start)
    if not length>.1 or budget<=0:raise ValueError('invalid span or tolerance')
    axis=(end-start)/length;frame=np.array([axis,[-axis[1],axis[0]]])
    local=(samples[:,:2]-start)@frame.T/length
    x,y=local.T
    if x.min()>.14 or x.max()<.86 or np.max(np.diff(np.sort(x)))>.18 or np.min(np.diff(x))<-.10:
        raise ValueError('partial or reversing guide')
    floor=minradius or length*.35
    def error(v):
        curve=LineString(dense(v,.02,.00001))
        if not curve.is_simple:raise ValueError('self-intersection')
        err=distance(points(samples[:,:2]),curve)
        return dict(p90=float(np.percentile(err,90)),peak=float(err.max()),mean=float(err.mean()))
    def good(stats):return stats['p90']<=budget and stats['peak']<=1.6*budget
    old=error(path);line=np.array([[*start,0],[*end,0]])
    def res(v,stats):return dict(vertices=v.tolist(),before=old,after=stats,segments=len(v)-1)
    straight=error(line)
    if good(straight):return res(line,straight)
    def residual(x0,y0,x1,y1,b):
        dx=x1-x0;dy=y1-y0
        if abs(b)<1.e-7:return np.abs((x-x0)*dy-(y-y0)*dx)/math.hypot(dx,dy)*length
        f=(1-b*b)/(4*b);cx=.5*(x0+x1)-dy*f;cy=.5*(y0+y1)+dx*f
        return np.abs(np.hypot(x-cx,y-cy)-math.hypot(x0-cx,y0-cy))*length
    b=min(np.linspace(-.6,.6,801),key=lambda b:np.sum(np.minimum(residual(0.,0.,1.,0.,b),2*budget)**2))
    one=line.copy();one[0,2]=b
    err1=error(one)
    if abs(b)<1e-8 or length*(1+b*b)>=4*abs(b)*floor:
        if good(err1):return res(one,err1)
    ref=dense(path,.015,.000002)-start
    cross=lambda v: np.sum(v[:-1,0]*v[1:,1]-v[:-1,1]*v[1:,0])*.5
    area0=cross(ref)
    def sector(c,turn):
        if abs(turn)<1.e-4:return c*c*turn/6
        return c*c*(2*turn-math.sin(2*turn))/(8*math.sin(turn)**2)
    def candidate(q):
        x1,y1,tan=q
        if not (.22<=x1<=.78) or abs(y1)>.4:return (1.e6,)
        alpha=tan-math.atan2(y1,x1);beta=math.atan2(-y1,1-x1)-tan
        if max(abs(alpha),abs(beta))>.96:return (1.e6,)
        s1=math.tan(alpha*.5);s2=math.tan(beta*.5)
        c1=math.hypot(x1,y1)*length;c2=math.hypot(1-x1,y1)*length
        if c1*(1+s1*s1)<4*abs(s1)*floor or c2*(1+s2*s2)<4*abs(s2)*floor:return (1.e6,)
        f=residual(0.,0.,x1,y1,s1);g=residual(x1,y1,1.,0.,s2)
        sep=(x-x1)*math.cos(tan)+(y-y1)*math.sin(tan)
        err=np.where(sep<0,f,g)
        area=-.5*y1*length**2+sector(c1,alpha)+sector(c2,beta)
        area_bias=(area-area0)/length
        score=np.mean(np.minimum(err,2*budget)**2)+.10*np.max(err)**2+0.6*area_bias**2+.14*np.partition(err,int(.90*len(err)))[int(.90*len(err))]**2
        return score,s1,s2
    # Ordered evidence seeds join candidates. Refine only the best few, without touching the ends.
    seeds=[]
    for f in np.linspace(.24,.76,18):
        g=float(np.median(y[abs(x-f)<.10]))
        if not math.isfinite(g):continue
        for h in g+np.arange(-3,4)*budget/length:
            for direction in np.linspace(-.85,.85,29):
                p=np.array([f,h,direction]);seeds.append((candidate(p)[0],p))
    if not seeds:raise ValueError('missing midspan evidence')
    trials=[]
    for _,p in sorted(seeds,key=lambda r:r[0])[:14]:
        step=np.array([.04,.015,.04])
        for n in range(28):
            q=min([p,*[p+d for d in np.r_[np.diag(step),-np.diag(step)]]],key=lambda c:candidate(c)[0])
            if np.array_equal(q,p):step*=.53
            p=q
        trials.append((candidate(p),p))
    ans,join=min(trials,key=lambda x:x[0][0])
    if len(ans)<3:raise ValueError('no smooth pair')
    c=start+join[:2]@frame*length
    v=np.array([[*start,ans[1]],[*c,ans[2]],[*end,0.]])
    stats=error(v)
    if not good(stats):raise ValueError('fit outside visible budget '+str(stats))
    return dict(res(v,stats),one_arc=err1)
