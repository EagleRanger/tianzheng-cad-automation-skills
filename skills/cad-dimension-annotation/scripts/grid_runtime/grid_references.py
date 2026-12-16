"""Inventory drawing-relative file references once. Preserve their relative layout in each private directory."""
from pathlib import Path, PureWindowsPath
import hashlib,json,os,shutil,subprocess

READER=Path(__file__).with_suffix('.ps1')
ALLOWED={'.dwg','.png','.jpg','.jpeg','.tif','.tiff','.bmp','.gif','.webp','.pdf','.dgn','.jp2','.ecw','.sid'}
def library():
    explicit=os.getenv('CAD_ACADSHARP_DLL')
    if explicit:return Path(explicit)
    local=READER.parent/'ACadSharp.dll'
    if local.is_file():return local
    return Path(os.getenv('TEMP',''))/'cad-section-read-acadsharp-3.6.51/pkg/lib/net8.0/ACadSharp.dll'

def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def stamp(p):
    r=p.stat()
    return (r.st_dev,r.st_ino,r.st_size,r.st_mtime_ns)

def inspect(p):
    exe=shutil.which('pwsh')
    dll=library()
    if not exe or not dll.is_file():
        raise ValueError('缺参照读图器。提供已核同版 --references 清单或配置 pwsh 与 CAD_ACADSHARP_DLL。')
    try:
        z=subprocess.run([exe,'-NoProfile','-NonInteractive','-File',str(READER),str(dll),str(p)],
                         capture_output=True,timeout=60)
    except subprocess.TimeoutExpired as e:raise ValueError('读取参照超时 '+str(p))from e
    if z.returncode:raise ValueError('参照读回失败 '+str(p)+' '+z.stderr.decode('utf8','replace')[-225:])
    doc=json.loads(z.stdout)
    if Path(doc['drawing']).resolve()!=p or not isinstance(doc['references'],list):
        raise ValueError('参照清单与读取对象不符')
    return doc

def relative(base,where,raw):
    rel=PureWindowsPath(raw)
    if rel.is_absolute() and not str(raw).startswith(('\\\\','//')):
        absolute=Path(raw)
        if not absolute.is_relative_to(base) or absolute.resolve()!=absolute:
            raise ValueError('绝对参照超出指定源目录 '+str(raw))
        folder_relative=os.path.relpath(absolute,where)
        rel=PureWindowsPath(folder_relative)
        raw=folder_relative
    if (not str(raw).strip() or rel.anchor or ':' in str(raw) or rel.suffix.lower() not in ALLOWED
            or any(x.endswith((' ','.')) and x!='..' for x in rel.parts)):
        raise ValueError('请核绝对路径或不支持的相对参照 '+str(raw))
    here=where.joinpath(*rel.parts)
    absolute=Path(os.path.abspath(here))
    if not absolute.is_relative_to(base) or absolute.resolve()!=absolute:
        raise ValueError('参照超出源目录或经过链接 '+str(here))
    key=absolute.relative_to(base).as_posix()
    if key.casefold() in ('input.dwg','saved.dwg','input.bak'):
        raise ValueError('参照与阶段保留文件重名 '+key)
    return key

class Dependencies:
    def __init__(self,source,revision,manifest=None,reader=None):
        self.source=source.resolve(strict=True)
        self.base=self.source.parent
        self.revision=revision
        self.files={};self.stamps={};self.warn=[];self.issues=[];self.seen={self.source}
        self.reader=reader or inspect
        self.method='dwg';self.absolute=[]
        if manifest:
            registered=json.loads(Path(manifest).read_bytes())
            if registered.get('source_sha256')!=revision or not isinstance(registered.get('relative_dependencies'),dict):
                raise ValueError('所给参照清单未绑定本版源图')
            if not reader and (not library().is_file() or not shutil.which('pwsh')):
                self.method='declared'
                for name in registered['relative_dependencies']:self.add(self.base,name,False)
            else:self.collect(self.source)
            expected={relative(self.base,self.base,n):v for n,v in registered['relative_dependencies'].items()}
            if self.files!=expected:self.issues.append('参照清单与本次原生文件或指纹不符')
        else:self.collect(self.source)

    def collect(self,p):
        before=stamp(p)
        result=self.reader(p)
        if stamp(p)!=before:raise ValueError('读图过程中原件变化 '+str(p))
        for h in result.get('orphans',[]):
            self.warn.append(dict(file=str(p),handle=h,reason='图像对象无已绑定定义，不能推算文件名'))
        for name in result['references']:self.add(p.parent,name,True)

    def add(self,folder,raw,recurse):
        try:key=relative(self.base,folder,raw)
        except ValueError as e:self.issues.append(str(e));return
        p=self.base/key
        if PureWindowsPath(raw).is_absolute():self.absolute.append(str(p))
        if p==self.source:self.issues.append('循环引用主图 '+str(p));return
        if p in self.seen:return
        self.seen.add(p)
        if not p.is_file():self.issues.append('缺少相对参照 '+str(p));return
        self.stamps[key]=stamp(p);self.files[key]=digest(p)
        if recurse and p.suffix.lower()=='.dwg':self.collect(p)

    def record(self):
        return dict(source_sha256=self.revision,relative_dependencies=self.files,
                    method=self.method,warnings=self.warn,issues=self.issues,absolute_source_links=self.absolute)

    def confirm(self):
        if self.issues:raise ValueError('；'.join(self.issues))
        for key,old in self.stamps.items():
            p=self.base/key
            if p.resolve()!=p or stamp(p)!=old:raise ValueError('参照已变化，重新核版本 '+str(p))

    def stage(self,folder):
        self.confirm()
        folder=folder.resolve(strict=True)
        staged={}
        for name,expected in self.files.items():
            dest=folder/name
            if dest.resolve()!=dest or not dest.is_relative_to(folder):
                raise ValueError('目标参照越界 '+str(dest))
            if dest.exists() and (not dest.is_file() or digest(dest)!=expected):
                raise ValueError('目标同名参照内容不同，保留原件 '+str(dest))
        for name,expected in self.files.items():
            dest=folder/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            if not dest.exists():
                with dest.open('xb') as out,(self.base/name).open('rb') as original:
                    shutil.copyfileobj(original,out,1024*1024)
                if digest(dest)!=expected:raise ValueError('隔离参照校验失败 '+name)
            staged[name]=stamp(dest)
        self.confirm()
        return staged

    def postcheck(self,folder,staged):
        self.confirm()
        for name,before in staged.items():
            if stamp(folder/name)!=before:raise ValueError('隔离参照在运行中变化 '+name)

    def validate_prior(self,folder):
        self.confirm()
        for name,expected in self.files.items():
            p=folder/name
            if p.resolve()!=p or not p.is_file() or digest(p)!=expected:
                raise ValueError('原保存点参照缺失或变化 '+str(p))
