"""Machine dependencies, separate from project drawings and live sessions.

Inspection only: this module never installs software, starts CAD or changes the registry.
"""
from __future__ import annotations
import os
import ctypes
from ctypes import wintypes
from pathlib import Path
import re
import sys
from .common import check, ClientError
from .storage import read

# Autodesk release / managed SDK families. Year is a selector, never proof of a binary.
RELEASES = {2015:(20,0), 2016:(20,1), 2017:(21,0), 2018:(22,0), 2019:(23,0),
            2020:(23,1), 2021:(24,0), 2022:(24,1), 2023:(24,2), 2024:(24,3),
            2025:(25,0), 2026:(25,1), 2027:(26,0)}
def backend_name(year):
    return f"autocad{year}-tarch20v10"

def release_year(selector):
    value = str(selector).lower()
    for year in RELEASES:
        if value in (str(year), backend_name(year)):
            return year
    check(False, "ENV_BACKEND_UNVALIDATED: " + value)

PATH_KEYS = ("acad_exe", "tianzheng_sys", "trusted_dll_dir", "powershell_exe",
             "python_exe", "capture_script", "compiler")
OTHER_KEYS = ("schema_version", "backend", "com_progid", "manual_dialog_registry")
ARX = ("tch_kernal.arx", "tch_utility.arx", "tch_pipewire.arx", "tch_pipebase.arx",
       "tch_initstart.arx", "tch_common.arx", "tch3_kernal.arx")
REFS = ("acdbmgd.dll", "acmgd.dll", "accoremgd.dll")

def binary_version(path):
    """Read PE product version without launching the application (CAD file version differs)."""
    if os.name != "nt": return None
    version=ctypes.WinDLL("version", use_last_error=True)
    version.GetFileVersionInfoSizeW.argtypes=[wintypes.LPCWSTR,ctypes.POINTER(wintypes.DWORD)]
    version.GetFileVersionInfoW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p]
    version.VerQueryValueW.argtypes=[ctypes.c_void_p,wintypes.LPCWSTR,ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(wintypes.UINT)]
    size=version.GetFileVersionInfoSizeW(str(path),None)
    if not size:return None
    data=ctypes.create_string_buffer(size)
    if not version.GetFileVersionInfoW(str(path),0,size,data):return None
    pointer=ctypes.c_void_p();length=wintypes.UINT()
    if not version.VerQueryValueW(data,"\\",ctypes.byref(pointer),ctypes.byref(length)) or length.value<24:return None
    info=ctypes.cast(pointer,ctypes.POINTER(wintypes.DWORD))
    if info[0]!=0xFEEF04BD:return None
    return [info[4]>>16,info[4]&65535,info[5]>>16,info[5]&65535]

def first_existing(paths):
    return next((str(Path(p).resolve()) for p in paths if Path(p).exists()), None)

def installed_hosts():
    """Read the 64-bit Autodesk installation registry; also check the usual install paths."""
    import winreg
    program = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
    hosts = {}
    for year, (major, minor) in RELEASES.items():
        usual = program / f"Autodesk/AutoCAD {year}/acad.exe"
        paths = {}
        if usual.is_file():
            paths[usual.resolve()] = []
        key = rf"SOFTWARE\Autodesk\AutoCAD\R{major}.{minor}"
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as root:
                for idx in range(winreg.QueryInfoKey(root)[0]):
                    sku = winreg.EnumKey(root, idx)
                    if not re.fullmatch(r"ACAD-[0-9A-F]+:[0-9A-F]+", sku, re.I):
                        continue
                    try:
                        with winreg.OpenKey(root, sku) as sub:
                            exe = Path(winreg.QueryValueEx(sub, "AcadLocation")[0]) / "acad.exe"
                    except OSError:
                        continue
                    if exe.is_file():
                        paths.setdefault(exe.resolve(), []).append(sku)
        except OSError:
            pass
        for exe, skus in paths.items():
            if tuple((binary_version(exe) or ())[:2]) == (major, minor):
                hosts[str(exe)] = {"year":year, "acad_exe":str(exe), "skus":skus}
    return list(hosts.values())


def registered_server(progid):
    import winreg
    try:
        clsid = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, progid + r"\CLSID")
        command = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\LocalServer32")
    except OSError:
        return None
    match = re.match(r'^\s*(?:"([^"]+\.exe)"|(.+?\.exe))(?:\s|$)', os.path.expandvars(command), re.I)
    return Path(match[1] or match[2]).resolve() if match else None


def discover(runtime_dir, backend=None, acad_exe=None, tianzheng_sys=None):
    home = Path.home()
    win = Path(os.environ.get("WINDIR", "C:/Windows"))
    program = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
    appdata = Path(os.environ.get("APPDATA", home / "AppData/Roaming"))
    codex = Path(os.environ.get("CODEX_HOME", home / ".codex"))
    hosts = installed_hosts() if os.name == "nt" else []
    year = release_year(backend) if backend is not None else None
    if acad_exe is not None:
        exe = Path(acad_exe).resolve()
        abi = tuple((binary_version(exe) or ())[:2])
        detected = next((y for y, v in RELEASES.items() if v == abi), None)
        check(exe.name.lower() == "acad.exe" and detected and year in (None, detected), "ENV_EXECUTABLE_ABI_MISMATCH")
        year = detected
        hosts = [h for h in hosts if Path(h["acad_exe"]) == exe] or [{"year":year,"acad_exe":str(exe),"skus":[]}]
    if year is not None:
        hosts = [h for h in hosts if h["year"] == year]
    check(len(hosts) <= 1, "ENV_SELECT_HOST: use discover --backend YEAR or --acad-exe PATH: " + ", ".join(h["acad_exe"] for h in hosts))
    host = hosts[0] if hosts else None
    check(year or host, "ENV_HOST_NOT_FOUND: specify --backend YEAR or --acad-exe PATH")
    year = year or host["year"]
    major, minor = RELEASES[year]
    progids = [f"AutoCAD.Application.{major}.{minor}", f"AutoCAD.Application.{major}"]
    progid = next((p for p in progids if host and os.name == "nt" and registered_server(p) == Path(host["acad_exe"])), progids[-1])
    sku = host["skus"][0] if host and len(host["skus"]) == 1 else None
    registry = rf"HKCU:\Software\Autodesk\AutoCAD\R{major}.{minor}\{sku}\FixedProfile\General Configuration" if sku else None
    roots = [Path("D:/Tangent"), Path("C:/Tangent"), program/"Tangent"]
    variants = (root / name / f"sys{major}x64" for root in roots for name in ("TArchT20V10","TArch20V10"))
    return {
        "schema_version": 1, "backend": backend_name(year),
        "acad_exe": host["acad_exe"] if host else None,
        "tianzheng_sys": str(Path(tianzheng_sys).resolve()) if tianzheng_sys else first_existing(variants),
        "trusted_dll_dir": first_existing([appdata / "Tangent/TArch20V10/sys"]),
        "powershell_exe": first_existing([win / "System32/WindowsPowerShell/v1.0/powershell.exe"]),
        "python_exe": str(Path(sys.executable).resolve()),
        "capture_script": first_existing([Path(runtime_dir) / "vendor/cad_capture_compat.ps1",
                                          codex / "skills/cad-check-review/scripts/cad_capture_compat.ps1"]),
        "compiler": first_existing([win / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"]),
        "com_progid": progid, "manual_dialog_registry": registry,
    }


def validate_identity(data):
    year = release_year(data["backend"])
    major, minor = RELEASES[year]
    check(data["com_progid"] in (f"AutoCAD.Application.{major}",f"AutoCAD.Application.{major}.{minor}"),
          "ENV_COM_ABI_UNVALIDATED")
    hive = rf"HKCU:\Software\Autodesk\AutoCAD\R{major}.{minor}"
    key = data.get("manual_dialog_registry") or ""
    check(re.fullmatch(re.escape(hive) + r"\\ACAD-[0-9a-f]+:[0-9a-f]+\\FixedProfile\\General Configuration", key, re.I),
          "ENV_REGISTRY_SCOPE: supply the selected product and locale key for " + hive)
    return major, minor

def load_profile(path):
    path = Path(path).resolve()
    data = read(path)
    check(isinstance(data, dict), "ENV_PROFILE_OBJECT_REQUIRED")
    check(set(data) == set(PATH_KEYS + OTHER_KEYS), "ENV_PROFILE_FIELDS")
    check(data["schema_version"] == 1, "ENV_SCHEMA_UNSUPPORTED")
    validate_identity(data)
    for key in PATH_KEYS:
        value = data[key]
        check(isinstance(value, str) and value.strip(), "ENV_PATH_MISSING:" + key)
        p = Path(os.path.expandvars(value)).expanduser()
        data[key] = str((p if p.is_absolute() else path.parent / p).resolve())
    return data

def doctor(data):
    problems = []
    if os.name != "nt": problems.append("Windows required for this backend")
    if sys.version_info < (3, 11): problems.append("Python 3.11 or newer required")
    if sys.maxsize <= 2**32: problems.append("64-bit Python required")
    for key in PATH_KEYS:
        value = data.get(key)
        p = Path(value) if value else None
        directory = key in ("tianzheng_sys", "trusted_dll_dir")
        if not p or not (p.is_dir() if directory else p.is_file()): problems.append("Missing " + key)
    if data.get("tianzheng_sys"):
        problems += ["Missing ARX: " + n for n in ARX if not (Path(data["tianzheng_sys"]) / n).is_file()]
    if data.get("acad_exe"):
        problems += ["Missing managed reference: " + n for n in REFS if not (Path(data["acad_exe"]).parent / n).is_file()]
    actual_version=binary_version(data["acad_exe"]) if data.get("acad_exe") and Path(data["acad_exe"]).is_file() else None
    major, minor = RELEASES[release_year(data["backend"])]
    try:
        validate_identity(data)
    except ClientError as exc:
        problems.append(str(exc))
    if actual_version is None or actual_version[:2] != [major, minor]:
        problems.append(f"AutoCAD binary ABI is not verified as {major}.{minor}")
    if data.get("acad_exe") and os.name == "nt" and registered_server(data["com_progid"]) != Path(data["acad_exe"]).resolve():
        problems.append("COM registration does not identify the selected acad.exe")
    if data.get("tianzheng_sys") and Path(data["tianzheng_sys"]).name.lower() != f"sys{major}x64":
        problems.append(f"Tianzheng native modules must match sys{major}x64")
    if major >= 25:
        problems.append("This host requires a modern .NET build adapter; the shipped compiler targets .NET Framework")
    return {"status": "DEPENDENCIES_FOUND" if not problems else "DEPENDENCIES_INCOMPLETE",
            "backend": data.get("backend"), "acad_product_version":actual_version, "issues": problems,
            "starts_cad": False, "installs_software": False,
            "boundary": "Dependency presence only. Licensing, module loading, save/reopen and actual CAD images require a target-machine isolated acceptance run."}
