"""Prepare a small in-place edit from the existing saved native readback. No CAD launch."""
import argparse
import json
import os
import tempfile
import math
from pathlib import Path
import re
import sys

SYSTEM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYSTEM/"runtime"))
from cad_runtime.protocol import validate

PA = "TDbSymbMultiLeader"
DIM = "TDbDimension2"
FIELDS = {"TDbSymbElevation":("Text","TextHeight","Scale","LayoutRotation"),
          "TDbSymbIndexPointer":("UpText","DownText","Height","Scale","LayoutRotation"),
          "TDbSymbArrow":("Text","Text2","Height","Scale","LayoutRotation")}
PROPS = {"text":"Text","text2":"Text2","up_text":"UpText","down_text":"DownText","scale":"Scale",
         "rotation":"LayoutRotation"}


def version(doc):
    sha=doc.get("drawing_sha256") or doc.get("sha256") or doc.get("sha")
    if not isinstance(sha,str) or not re.fullmatch(r"[a-fA-F0-9]{64}",sha):
        raise ValueError("缺保存版本指纹")
    return sha.lower()


def records(doc,wanted=None):
    rows=doc.get("roots",doc.get("rows"))
    if not isinstance(rows,list):
        raise ValueError("需要原生对象清单 roots 或 rows")
    result={}
    for row in rows:
        key=str(row.get("h") or row.get("handle") or "").upper()
        if not key or (wanted is not None and key not in wanted):
            continue
        if key in result:
            raise ValueError("同版句柄不唯一："+key)
        result[key]=row
    return result


def describe(row, owner=None):
    cls=row.get("rx") or row.get("native_type") or row.get("type") or (PA if row.get("kind")=="PA" else None)
    props=dict(row.get("properties") or row.get("props") or {})
    if isinstance(row.get("text"),dict):
        props.update(row["text"])
    if row.get("kind")=="PA" and "word" in row:
        props["UpText"]=row["word"]
    return cls,row.get("layout") or owner,row.get("layer") or (row.get("role") if row.get("kind")=="PA" else None),row.get("grips") or row.get("points"),props


def same(a,b):
    if isinstance(a,(list,tuple)) and isinstance(b,(list,tuple)):
        return len(a)==len(b) and all(same(x,y) for x,y in zip(a,b))
    if type(a) in (float,int) and type(b) in (float,int):
        return math.isclose(a,b,rel_tol=0,abs_tol=1e-8)
    return a==b


def diff_edits(source,request):
    if version(source)!=version(request):
        raise ValueError("返修要求与原生读回版本不一致，先定位当前稿")
    edits=request["edits"]
    wanted={str(e[k]).upper() for e in edits for k in ("handle","sample_handle") if e.get(k)}
    wanted.update(str(h).upper() for e in edits for h in e.get("group_handles",[]))
    objs=records(source,wanted)
    if not edits: raise ValueError("缺返修对象")
    seen=set(); batches={}; keep=[]; holds=[]; rebuild=[]
    for edit in edits:
        h=edit["handle"].upper()
        if h in seen: raise ValueError("返修对象重复："+h)
        seen.add(h)
        try:
            cls,owner,layer,grips,props=describe(objs[h],request.get("layout"))
            if not owner or not layer or not cls:raise ValueError("补本对象的归属、类及图层")
            want=dict(edit.get("set",{}))
            template=edit.get("sample_handle")
            if template:
                donor=objs[template.upper()]
                sample,_,_,_,styles=describe(donor,request.get("layout"))
                if not edit.get("same_role_basis"):
                    raise ValueError("先落实同角色、同纸面尺度的母样")
                donor_grips = describe(donor,request.get("layout"))[3]
                different_shape = (edit.get("topology_must_match_sample") is True and grips and donor_grips
                                   and len(grips)!=len(donor_grips))
                if cls!=sample or different_shape:
                    if not edit.get("source_controls") or not edit.get("group_handles"):
                        raise ValueError("需核原测点、源段及完整组成员才可局部重建")
                    if h not in {k.upper() for k in edit["group_handles"]} or any(k.upper() not in objs for k in edit["group_handles"]):
                        raise ValueError("组成员与本版原生句柄不一致")
                    rebuild.append({"handle":h,"sample":template,"group_handles":edit["group_handles"],
                                    "source_controls":edit["source_controls"],"status":"REBUILD_CANDIDATE"})
                    continue
                for field in edit.get("copy",[]):
                    if field!="scale" or field in want:raise ValueError("母样仅复制已适配的样式字段，字位与数值按本件")
                    want[field]=styles[PROPS[field]]
            if not want:raise ValueError("缺目标属性")
            current={field:(grips[4] if field=="text_grip" and cls==DIM and grips and len(grips) in (5,8)
                            else props.get(PROPS.get(field))) for field in want}
            if any(v is None for v in current.values()):raise ValueError("补本句柄当前属性或走同型尺寸专项")
            delta={k:v for k,v in want.items() if not same(v,current[k])}
            if not delta:
                keep.append(h);continue
            if cls==PA:
                kind,key="groundcover_update","items"
                if set(delta)-{"up_text","down_text","scale"}:raise ValueError("PA 字向及几何变更走 planting write")
                expected={}
                for k in ("up","down"):
                    value=props.get(k.title()+"Text",edit.get("expected",{}).get(k))
                    if value is None:raise ValueError("只补缺失的原上／下行属性，或给明确母样前值供原生入口核对")
                    expected[k]=value
                if "scale" in delta:expected["scale"]=props["Scale"]
                item=dict(handle=h,layer=layer,expected=expected,**delta)
                if owner!="Model": item["layout"]=owner
            elif cls==DIM and set(delta)=={"text_grip"}:
                # This old actuator only translates along the measured line.
                # It cannot move the dimension body or flip a native centred slot.
                raise ValueError("禁用顺线滑字。按原测端重排尺寸本体，文字只取线上或线下正中")
            elif cls in FIELDS:
                kind,key="native_annotation_update","annotations"
                item=dict(handle=h,type=cls,layout=owner,layer=layer,
                          expected={k:props[k] for k in FIELDS[cls]},expected_grips=grips,**delta)
            else:
                raise ValueError("此类型或字段走原注册专项；尺寸局部调位用 dimension-repair")
            validate(kind,{key:[item]})
            # Each proposed component in this group is supported by the registered native protocol.
            batches.setdefault((kind,key),[]).append(item)
        except (KeyError,TypeError,IndexError,ValueError) as exc:
            holds.append({"handle":h,"reason":str(exc)})
    jobs=[]
    for (kind,key),items in batches.items():
        groups=[[i] for i in items] if kind=="native_annotation_update" and any("rotation" in i for i in items) else [items]
        for group in groups:
            params={key:group};validate(kind,params)
            jobs.append({"kind":kind,"params":params})
    return {"status":"PARTIAL" if holds or rebuild else "PLANNED","input_sha256":version(source),
            "keep":keep,"batches":jobs,"rebuild":rebuild,"targeted_read":holds,
            "changed_handles":[i["handle"] for job in jobs for rows in job["params"].values() for i in rows]}


def verify_pa_rename(before,after,request,save):
    # Only this single-upper, four-grip native topology has a verified fourth follower.
    cursor=version(before)
    seen={cursor}
    for receipt in save if isinstance(save,list) else [save]:
        if (receipt.get("from") or receipt.get("input_sha256"))!=cursor or receipt.get("status")!="SAVED":
            raise ValueError("保存回执未接上前版")
        cursor=version(receipt)
        if cursor in seen:raise ValueError("保存链重复版本")
        seen.add(cursor)
    if cursor!=version(after):raise ValueError("实际读回与最后保存版不符")
    plan=diff_edits(before,request)
    wanted={e["handle"].upper() for e in request["edits"]}
    a,b=records(before,wanted),records(after,wanted);issues=[];checked=[]
    for edit in request["edits"]:
        h=edit["handle"].upper()
        try:
            cl,own,layer,old,p=describe(a[h],request.get("layout"))
            ct,nown,nlayer,new,q=describe(b[h],request.get("layout"))
            if (cl!=PA or ct!=PA or (own,layer)!=(nown,nlayer) or len(old)!=4 or len(new)!=4
                    or set(edit.get("set",{}))!={"up_text"} or edit.get("copy") or edit.get("sample_handle")
                    or p.get("DownText",edit.get("expected",{}).get("down"))!=""
                    or q.get("DownText",edit.get("expected",{}).get("down"))!=""):
                raise ValueError("按该类型和本次改动复核，不适用单上行PA改字快验")
            differences=[label for label,x,y in zip(("折点","承托末端","真锚"),old[:3],new[:3]) if not same(x,y)]
            if q.get("UpText")!=edit["set"]["up_text"]:
                differences.append("上行文字")
            if differences:
                raise ValueError("同版值有差异：" + "、".join(differences))
            checked.append(h)
        except (KeyError,ValueError,TypeError) as exc: issues.append({"handle":h,"reason":str(exc)})
    return {"status":"LOCAL_RECHECK" if issues or plan["targeted_read"] else "NATIVE_TEXT_AND_CONTROLS_MATCH",
            "checked":checked,"issues":issues,"targeted_read":plan["targeted_read"],
            "next":"字宽变化处在当前幅联查邻字、引线及关联苗表；其余已验项按原范围复用"}


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("readback",type=Path);cli.add_argument("request",type=Path)
    cli.add_argument("--out",type=Path,help="输出可供现有 submit 直接读取的版本绑定参数")
    cli.add_argument("--after",type=Path);cli.add_argument("--save-receipt",type=Path)
    args=cli.parse_args()
    if bool(args.after)!=bool(args.save_receipt):cli.error("--after 与 --save-receipt 配对使用")
    try:
        old=json.loads(args.readback.read_bytes());req=json.loads(args.request.read_bytes())
        result=verify_pa_rename(old,json.loads(args.after.read_bytes()),req,json.loads(args.save_receipt.read_bytes())) if args.after else diff_edits(old,req)
        if args.out:
            if args.after:raise ValueError("保存复核不生成修改参数")
            args.out.mkdir(exist_ok=True,parents=True)
            result["packet_files"]=[]
            for i,batch in enumerate(result["batches"],1):
                path=args.out/(str(i)+"-"+batch["kind"]+".json")
                raw=json.dumps({"annotation_repair":dict(batch,input_sha256=version(old))},
                               ensure_ascii=False,indent=2).encode("utf8")
                if path.exists():
                    if path.read_bytes()!=raw:raise ValueError("目标目录包含其它参数："+str(path))
                else:
                    with tempfile.NamedTemporaryFile(dir=args.out,delete=False) as stream:
                        tmp=Path(stream.name)
                        stream.write(raw)
                    try:
                        try:os.link(tmp,path)
                        except FileExistsError:
                            if path.read_bytes()!=raw:raise ValueError("参数文件已由其它作业写入")
                    finally:tmp.unlink(missing_ok=True)
                result["packet_files"].append(str(path))
    except (ValueError,TypeError,KeyError,OSError,IndexError) as exc:
        result={"status":"TARGETED_READ_NEEDED","error":str(exc)}
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["status"] in ("PLANNED","NATIVE_TEXT_AND_CONTROLS_MATCH") else 2


if __name__=="__main__":
    sys.exit(main())
