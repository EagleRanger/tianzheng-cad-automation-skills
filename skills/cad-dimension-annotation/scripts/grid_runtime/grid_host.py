"""Dedicated native session. Only the immutable input copy goes into CAD."""
import ctypes, hashlib, json, os, shutil, time
from pathlib import Path
from private_cad import run_private
from grid_windows import private_windows
from grid_references import Dependencies

ROOT=Path(__file__).resolve().parent
def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b""): h.update(block)
    return h.hexdigest()

def write(path,data):
    temporary=path.with_suffix(path.suffix+'.part')
    temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    temporary.replace(path)

def load(path):
    return json.loads(path.read_bytes())

def run_stage(source,folder,area,*,plan=None,plot=False,references=None,stage_only=False,existing=None):
    """Never switch the user's desktop or issue keyboard, COM or focus input."""
    day=time.monotonic()
    folder.mkdir(parents=True,exist_ok=False)
    protected=sha(source)
    refs=references or Dependencies(Path(source),protected)
    staged=refs.stage(folder)
    temp=folder/'input.dwg'
    shutil.copyfile(source,temp)
    if sha(temp)!=protected:raise ValueError('隔离副本校验失败')
    write(folder/'references.json',dict(input_sha256=protected,**refs.record()))
    if stage_only:
        refs.postcheck(folder,staged)
        return load(folder/'references.json')
    if not (ROOT/'host.json').is_file():raise ValueError('原生模块尚未绑定，请先按仓库说明配置接收机')
    cfg=load(ROOT/'host.json')
    exe=Path(cfg['acad'])
    arx=Path(cfg['arx'])
    if not stage_only and any(not f.is_file() for f in [exe,ROOT/'GridNative.dll',ROOT/'PlotHost.dll',*[arx/m for m in cfg['modules']]]):
        raise ValueError('当前安装没有完整的天正原生后台适配器')
    def quoted(path):
        val=path.as_posix()
        if any(c in val for c in '"\r\n'):raise ValueError('Invalid path')
        return '"'+val+'"'
    lines=[]
    for lib in cfg['modules']:lines+=['_.ARX','_L',quoted(arx/lib)]
    if existing is not None:
        write(folder/'existing.json',dict(existing,sha=protected))
    lines+=['_.NETLOAD',quoted(ROOT/'GridNative.dll'),'CADREPAIRREAD' if existing is not None else 'GRIDSCAN']
    if plot:lines+=['_.NETLOAD',quoted(ROOT/'PlotHost.dll'),cfg['plot_command']]
    # Only a write stage changes the DWG flag. A reopened proof must observe the saved value.
    if plan:lines+=['(setvar "LWDISPLAY" 0)','CADREPAIRWRITE' if existing is not None else 'GRIDWRITE']
    # Let queued plot / SaveAs callbacks drain before normal QUIT. No changes to the profile.
    quit_delay=5500 if plot and existing and len(existing.get('sheets') or [])>=16 else 1000
    if plot:lines+=['_.DELAY',str(quit_delay)]
    lines+=['_.QUIT','_N','']
    # Input is a disposable copy. Only SaveAs from GRIDWRITE can be a stage result.
    scr=folder/'entry.scr'
    scr.write_bytes(('\r\n'.join(lines)).encode('gbk'))
    env={'CAD_GRID_RUN':str(folder),'CAD_GRID_AREA':area,'CAD_GRID_SHA':protected,'YTX_PLANT_JOB':str(folder)}
    if existing is not None:env['CAD_REPAIR_SCOPE']=sha(folder/'existing.json')
    started={};seen=set();cached={}
    def read_once(name):
        path=folder/name
        if name not in cached:
            raw=path.read_bytes()
            cached[name]=(json.loads(raw),hashlib.sha256(raw).hexdigest())
        return cached[name][0]
    def observe(desk,pid):
        for w in private_windows(desk,pid):
            if w['class']=='#32770' and w['title']=='日积月累' and w['hwnd'] not in seen:
                seen.add(w['hwnd'])
                ctypes.windll.user32.PostMessageW(w['hwnd'],0x10,0,0)
        if not plan or started or not (folder/'native.json').is_file():return
        try:
            data=read_once('native.json')
            if plot and data.get('status')=='READ':read_once('proof.json')
        except (OSError,ValueError):
            return
        started['read_s']=time.monotonic()-day
        try:
            if data['status']!='READ' or data['sha256']!=protected:raise ValueError(str(data.get('error','wrong version')))
            marks=plan(data,folder)
            if not marks and existing is not None:
                started['no_change']=True
                (folder/'stop').touch()
                return
            if not marks:raise ValueError("Empty scope")
            write(folder/'job.json',dict(sha=protected,marks=marks))
        except Exception as error:
            started['error']=type(error).__name__+': '+str(error)
            (folder/'stop').touch()
        started['planning_s']=time.monotonic()-day-started['read_s']
    result=run_private(exe,[temp,'/nologo','/p',cfg['profile'],'/b',scr],arx,env,255,
                       lambda x:write(folder/'started.json',x),observe=observe)
    write(folder/'host.json',dict(input_sha256=protected,elapsed_s=time.monotonic()-day,quit_delay_ms=quit_delay if plot else 0,result=result,**started))
    if result['timed_out'] or result['private_cad_observed_foreground'] or sha(source)!=protected:
        raise ValueError('宿主或输入异常，保留现场')
    if started.get("error"):raise ValueError(started["error"])
    refs.postcheck(folder,staged)
    for name,(_,digest) in cached.items():
        if sha(folder/name)!=digest:raise ValueError('执行期间证据变化 '+name)
    inspection=read_once('native.json')
    if inspection['status']!='READ' or inspection['sha256']!=protected:
        raise ValueError(inspection.get('error','原生回读版本不一致'))
    if plot:
        result_pdf=read_once('proof.json')
        if result_pdf.get('sha256')!=protected or [s['code'] for s in result_pdf['pages']]!=[s['code'] for s in inspection['plots']]:
            raise ValueError("输出图幅与本版回读不符")
    if not plan or started.get('no_change'):return inspection
    out=load(folder/'write.json')
    if out['status']!='SAVED' or out['input']!=protected or sha(folder/'saved.dwg')!=out['sha256']:
        raise ValueError(str(out.get('failed') or out.get('error'))[:600])
    return folder/'saved.dwg'
