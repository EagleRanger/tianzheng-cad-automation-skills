"""Reuse a verified local save or evidence file by identity. Cache loss only costs a hash."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile


_CACHE = Path(tempfile.gettempdir()) / "codex-cad-file-identity-v1"
_DOTNET_EPOCH_TICKS = 621355968000000000


def _identity(path, info):
    # Include file ID and birth time so an in-place replacement is not mistaken for a saved file.
    birth = getattr(info, "st_birthtime_ns", None)
    if birth is None:
        birth = info.st_ctime_ns
    return [os.path.normcase(str(path)), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, birth]


def _slot(key):
    if (not key[2] or key[0].startswith(("//",chr(92)*2)) or
            (key[3]<65536 and not key[0].endswith(".dwg"))):
        return None
    return _CACHE / (hashlib.sha256(os.fsencode(key[0])).hexdigest()[:3]+".json")


def _store(slot, key, value, source):
    if slot is None: return False
    temp = None
    try:
        slot.parent.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=slot.parent, delete=False, mode="w", encoding="utf8") as f:
            temp=Path(f.name)
            json.dump([key,value,source],f,separators=(",",":"))
        os.replace(temp,slot)
        return True
    except OSError:
        return False
    finally:
        if temp is not None:
            try: temp.unlink(missing_ok=True)
            except OSError: pass


def remember_native_save(path, expected, stamp):
    """Called by the bound writer only after its original save receipt and live state agree."""
    if os.name!="nt" or not isinstance(stamp,dict) or not re.fullmatch(r"[a-fA-F0-9]{64}",str(expected)):
        return False
    try:
        path=Path(path).resolve(strict=True)
        info=path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size<=0: return False
        key=_identity(path,info)
        # FileInfo UTC ticks are 100 ns. No float/datetime timezone conversion.
        actual=(info.st_size,info.st_mtime_ns//100+_DOTNET_EPOCH_TICKS,key[5]//100+_DOTNET_EPOCH_TICKS)
        if actual!=tuple(stamp.get(k) for k in ("size_bytes","last_write_utc_ticks","created_utc_ticks")): return False
        slot=_slot(key)
        if slot is None: return False
        return _store(slot,key,expected.lower(),"native_save")
    except OSError:
        return False


def verify(path, expected, *, fresh=False):
    """An intermediate local read may inherit an exact stamp. A forced read always checks the bytes."""
    path=Path(path).resolve(strict=True)
    expected=str(expected).lower()
    if not re.fullmatch(r"[0-9a-f]{64}",expected): raise ValueError("缺少已绑定的 SHA-256")
    info=path.stat()
    if not stat.S_ISREG(info.st_mode): raise ValueError("需要已保存的普通文件")
    key=_identity(path,info)
    slot=_slot(key)
    if slot is not None and not fresh:
        try:
            proof=json.loads(slot.read_bytes())
            if (isinstance(proof,list) and len(proof)==3 and proof[0]==key and proof[1]==expected
                    and proof[2] in ("native_save","sha256")):
                return {"matches":True,"basis":proof[2]+"_stamp","bytes_read":0}
        except (OSError,ValueError,UnicodeError):
            pass
    with path.open("rb") as f:
        if _identity(path,os.fstat(f.fileno()))!=key: raise ValueError("核验期间文件已更换")
        observed=hashlib.file_digest(f,"sha256").hexdigest()
        if _identity(path,os.fstat(f.fileno()))!=key or _identity(path,path.stat())!=key:
            raise ValueError("核验期间文件已变化")
    if observed==expected: _store(slot,key,observed,"sha256")
    return {"matches":observed==expected,"basis":"sha256","bytes_read":info.st_size}
