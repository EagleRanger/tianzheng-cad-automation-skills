"""Cheap sanity check for a real editing canvas, before accepting its semantic witnesses."""
from functools import lru_cache
from pathlib import Path
import os
import shutil
import subprocess


def bounds(rect, w, h):
    if not rect:
        inset=min(20,min(w,h)//40)  # Ignore a window border around an otherwise empty canvas.
        return (inset,inset,w-inset,h-inset)
    if (len(rect)!=4 or any(type(n) is not int for n in rect)
            or not (0 <= rect[0] < rect[2] <= w and 0 <= rect[1] < rect[3] <= h)):
        raise ValueError("编辑画布裁切范围无效")
    return rect


@lru_cache(maxsize=32)
def canvas_has_drawing(path, digest, rect=()):
    # The outer receipt has already checked digest against these file bytes.
    try:
        from PIL import Image
    except ImportError:
        if os.name!="nt":
            raise ValueError("缺本机图像解码器，编辑画布待验")
        shell=shutil.which("pwsh") or shutil.which("powershell")
        if not shell:
            raise ValueError("缺 Windows 图像解码入口")
        script=Path(__file__).with_name("measure_cad_canvas.ps1")
        args=[shell,"-NoProfile","-NonInteractive","-File",str(script),str(path)]
        if rect: args.extend(map(str,rect))
        result=subprocess.run(args,capture_output=True,timeout=20,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if result.returncode:raise ValueError("编辑画布图像无法解码")
        return result.stdout.strip()==b"1"
    with Image.open(path) as im:
        region=bounds(rect,*im.size)
        # Composite transparent pixels, so hidden RGB cannot turn an empty screenshot into evidence.
        rgba=im.crop(region).convert("RGBA")
        shown=Image.new("RGB",rgba.size,"white")
        shown.paste(rgba,mask=rgba.getchannel("A"))
        return any(lo!=hi for lo,hi in shown.getextrema())
