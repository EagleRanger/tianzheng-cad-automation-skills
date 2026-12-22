"""Compile the optional .NET Framework adapters on the receiver. Does not open CAD."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
GRID = SKILLS / "cad-dimension-annotation/scripts/grid_runtime"
REVIEW = SKILLS / "cad-check-review"
PLANT = HERE / "plant_print/native"
RIVER = HERE / "river_notes"
SDK_FILES = ("AcCoreMgd.dll", "AcDbMgd.dll", "AcMgd.dll")
GROUPS = {
    REVIEW/"scripts/section_native/native": [GRID/"GridNative.cs", REVIEW/"scripts/section_native/SectionNative.cs"],
    GRID: [GRID/"GridNative.cs", GRID/"ExistingRepair.cs"],
    GRID.parent/"layout_native": [GRID/"GridNative.cs", RIVER/"native/River.cs", GRID.parent/"layout_native/LayoutEdits.cs"],
    PLANT: [PLANT/f for f in ("GridNative.cs","ExistingRepair.cs","NativeGroundcoverCreateV1.cs","PlantLayout.cs")]
        + [REVIEW/"runtime"/f for f in ("CadAdapterContractV1.cs","NativeDimensionStateV1.cs",
            "NativeDetailsReadV1.cs","NativeGeometryReadV1.cs","CadValueCompareV1.cs")],
    RIVER/"native": [RIVER/"native/River.cs"],
    RIVER/"textnative": [RIVER/"textnative/ViewText.cs"],
    REVIEW/"scripts/pavinghost": [REVIEW/"scripts/pavinghost/SharedPaving.cs"],
    SKILLS/"cad-layout-sheet/scripts/north": [SKILLS/"cad-layout-sheet/scripts/north/NorthSheet.cs"],
}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def build(config, compiler, apply):
    cfg=json.loads(config.read_bytes())
    exe=Path(cfg['acad']).resolve(strict=True)
    arx=Path(cfg['arx']).resolve(strict=True)
    if exe.name.lower()!='acad.exe' or not cfg['modules'] or not cfg['profile'].strip():
        raise ValueError('Missing CAD or profile configuration')
    if cfg['plot_command']!='CADSKILLPLOT' or any(c in cfg['profile'] for c in '\r\n"'):
        raise ValueError('Check profile and plot_command in the supplied configuration')
    for mod in cfg['modules']:
        if Path(mod).name!=mod or Path(mod).suffix.lower()!='.arx' or not (arx/mod).is_file():
            raise ValueError('Missing receiver ARX: '+mod)
    sdk=[exe.parent/f for f in SDK_FILES]
    for f in [exe,compiler,*sdk]:
        if not f.is_file():raise FileNotFoundError(f)
    flags=[str(compiler),'/nologo','/target:library','/optimize+','/reference:System.Web.Extensions.dll']
    flags.extend('/reference:'+str(f) for f in sdk)
    def compile_dll(dst, sources):
        dst.parent.mkdir(parents=True,exist_ok=True)
        subprocess.run([*flags,'/out:'+str(dst),*map(str,sources)],check=True,timeout=120)
        return sha(dst)
    with tempfile.TemporaryDirectory(prefix="cad-receiver-")as d:
        work=Path(d)
        outputs={}
        proof=work/'PlotHost.dll'
        compile_dll(proof,[HERE/'SheetProof.cs'])
        for folder,sources in GROUPS.items():
            target=work/folder.relative_to(SKILLS)
            dll=target/'GridNative.dll'
            digest=compile_dll(dll,sources)
            inputs={p.name:sha(p)for p in sources}
            record={'sources':inputs,'sdk':sha(sdk[1]),'assembly':digest,'sha':digest,
                    'plot_sha256':sha(proof),'host_config_sha256':sha(config)}
            if len(sources)==1:record['source']=next(iter(inputs.values()))
            metadata=target/('repair-build.json' if folder==GRID else 'build.json')
            metadata.write_text(json.dumps(record,indent=2),encoding='utf-8')
            for name,src in [('GridNative.dll',dll),('PlotHost.dll',proof),
                             ('host.json',config),(metadata.name,metadata)]:
                outputs[folder/name]=src
        # The index commands run in an independently registered V736 session.
        index = REVIEW/"scripts/section_native/SectionIndex.cs"
        target = work/"SectionIndex.dll"
        compile_dll(target,[index])
        outputs[index.with_suffix(".dll")]=target
        if apply:
            collisions=[str(p) for p in outputs if p.exists()]
            if collisions:raise FileExistsError('Use a clean installation. No files written: '+str(collisions))
            created=[]
            try:
                for path,src in outputs.items():
                    path.parent.mkdir(parents=True,exist_ok=True)
                    with path.open('xb')as f,src.open('rb')as r:
                        created.append(path)
                        shutil.copyfileobj(r,f)
                    if sha(path)!=sha(src):raise ValueError('Copy failed: '+str(path))
            except BaseException:
                for p in created:p.unlink(missing_ok=True)
                raise
        return dict(status='installed' if apply else 'compile_only',cad_started=False,
                    adapters=[str(p.relative_to(SKILLS))for p in GROUPS],proof_adapter=True,section_index=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host',type=Path,required=True,help='Local copy of host.example.json with target-specific values')
    parser.add_argument('--compiler',type=Path,default=Path(os.environ.get('WINDIR','C:/Windows'))/'Microsoft.NET/Framework64/v4.0.30319/csc.exe')
    parser.add_argument('--apply',action='store_true',help='Install compiled modules into a clean receiver tree')
    args=parser.parse_args()
    print(json.dumps(build(args.host,args.compiler,args.apply),ensure_ascii=False,indent=2))
