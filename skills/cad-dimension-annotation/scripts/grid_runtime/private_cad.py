"""Run a new CAD process on a private Windows desktop without switching to it."""

import ctypes as c
from ctypes import wintypes as w
import subprocess
from time import monotonic
import uuid


class StartupInfo(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR),
        ("title", w.LPWSTR), ("x", w.DWORD), ("y", w.DWORD),
        ("width", w.DWORD), ("height", w.DWORD), ("columns", w.DWORD),
        ("rows", w.DWORD), ("fill", w.DWORD), ("flags", w.DWORD),
        ("show", w.WORD), ("reserved_size", w.WORD),
        ("reserved_bytes", w.LPVOID), ("stdin", w.HANDLE), ("stdout", w.HANDLE),
        ("stderr", w.HANDLE),
    ]


class ProcessInfo(c.Structure):
    _fields_ = [
        ("process", w.HANDLE), ("thread", w.HANDLE),
        ("pid", w.DWORD), ("tid", w.DWORD),
    ]


def _manual_dialogs(exe):
    # A separate desktop/profile still shares the current user's FixedProfile.
    from pathlib import Path
    import winreg as reg
    app = Path(exe).resolve()
    if app.name.lower() != 'acad.exe':
        return None
    base = r'SOFTWARE\Autodesk\AutoCAD'
    def children(key):
        with reg.OpenKey(reg.HKEY_LOCAL_MACHINE, key) as k:
            return [reg.EnumKey(k, i) for i in range(reg.QueryInfoKey(k)[0])]
    matched = []
    for release in children(base):
        if not release.startswith('R'):
            continue
        root = base + chr(92) + release
        for product in children(root):
            if not product.startswith('ACAD-'):
                continue
            key = root + chr(92) + product
            with reg.OpenKey(reg.HKEY_LOCAL_MACHINE, key) as k:
                try:
                    loc = reg.QueryValueEx(k, 'AcadLocation')[0]
                except FileNotFoundError:
                    continue
            if (Path(loc) / 'acad.exe').resolve() == app:
                matched.append(key)
    if len(matched) != 1:
        raise RuntimeError(f'Cannot identify unique AutoCAD profile for {app}')
    key = matched[0] + r'\FixedProfile\General Configuration'
    names = ('FileDialog', 'CommandDialogs')
    with reg.OpenKey(reg.HKEY_CURRENT_USER, key, 0, reg.KEY_QUERY_VALUE | reg.KEY_SET_VALUE) as k:
        before = {n: reg.QueryValueEx(k, n) for n in names}
        if any(kind != reg.REG_DWORD for _, kind in before.values()):
            raise RuntimeError('Unexpected dialog registry type')
        for n in names:
            if before[n][0] != 1:
                reg.SetValueEx(k, n, 0, reg.REG_DWORD, 1)
        after = {n: reg.QueryValueEx(k, n)[0] for n in names}
        if any(v != 1 for v in after.values()):
            raise RuntimeError(f'CAD dialog restore failed: {after}')
        return dict(key=key, before={n: before[n][0] for n in names}, after=after)


def run_private(exe, arguments, cwd, overrides, timeout, on_start, observe=None):
    audit = {'start': _manual_dialogs(exe)}
    try:
        result = _run_private(exe, arguments, cwd, overrides, timeout, on_start, observe)
    finally:
        audit['exit'] = _manual_dialogs(exe)
    if audit['start'] is not None:
        result['manual_dialogs'] = audit
    return result


def _run_private(exe, arguments, cwd, overrides, timeout, on_start, observe=None):
    user = c.WinDLL("user32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    user.CreateDesktopW.argtypes = [w.LPCWSTR, w.LPCWSTR, w.LPVOID, w.DWORD, w.DWORD, w.LPVOID]
    user.CreateDesktopW.restype = w.HANDLE
    user.CloseDesktop.argtypes = [w.HANDLE]
    user.GetForegroundWindow.restype = w.HWND
    user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    kernel.CreateProcessW.argtypes = [
        w.LPCWSTR, w.LPWSTR, w.LPVOID, w.LPVOID, w.BOOL, w.DWORD, w.LPVOID,
        w.LPCWSTR, c.POINTER(StartupInfo), c.POINTER(ProcessInfo),
    ]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    kernel.WaitForSingleObject.restype = w.DWORD
    kernel.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
    kernel.GetExitCodeProcess.argtypes = [w.HANDLE, c.POINTER(w.DWORD)]
    kernel.GetExitCodeProcess.restype = w.BOOL

    import os
    environment = dict(os.environ, **overrides)
    environment_block = c.create_unicode_buffer(
        "\0".join(f"{key}={value}" for key, value in sorted(environment.items())) + "\0"
    )
    desktop_name = f"KCYD_QA_{uuid.uuid4().hex[:12]}"
    desktop = user.CreateDesktopW(desktop_name, None, None, 0, 0x01FF, None)
    if not desktop:
        raise c.WinError(c.get_last_error())

    foreground = user.GetForegroundWindow()
    foreground_pids = set()
    def observe_foreground():
        owner = w.DWORD()
        user.GetWindowThreadProcessId(user.GetForegroundWindow(), c.byref(owner))
        if owner.value:
            foreground_pids.add(owner.value)
    observe_foreground()
    setup = StartupInfo(size=c.sizeof(StartupInfo), desktop=desktop_name, flags=1, show=4)
    process = ProcessInfo()
    command = c.create_unicode_buffer(subprocess.list2cmdline([str(exe), *map(str, arguments)]))
    try:
        # CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT
        if not kernel.CreateProcessW(
            str(exe), command, None, None, False, 0x08000400, environment_block,
            str(cwd), c.byref(setup), c.byref(process)
        ):
            raise c.WinError(c.get_last_error())
        on_start({"pid": process.pid, "desktop": desktop_name})
        deadline = monotonic() + timeout if timeout is not None else None
        while True:
            remaining = deadline - monotonic() if deadline is not None else None
            interval = (min(remaining, 0.5) if remaining is not None else 0.5) if observe else remaining
            wait_ms = max(0, int(interval * 1000)) if interval is not None else 0xFFFFFFFF
            wait = kernel.WaitForSingleObject(process.process, wait_ms)
            if wait != 258 or (deadline is not None and monotonic() >= deadline):
                break
            observe_foreground()
            if observe:
                observe(desktop, process.pid)
        if wait not in (0, 258):
            raise c.WinError(c.get_last_error())
        if wait == 258:
            # The handle identifies only the process created above, using a disposable drawing.
            if not kernel.TerminateProcess(process.process, 124):
                raise c.WinError(c.get_last_error())
            if kernel.WaitForSingleObject(process.process, 10000) != 0:
                raise RuntimeError("Could not confirm exit of the private test process")
        result = w.DWORD()
        if not kernel.GetExitCodeProcess(process.process, c.byref(result)):
            raise c.WinError(c.get_last_error())
        observe_foreground()
        return {
            "pid": process.pid, "desktop": desktop_name, "exit_code": result.value,
            "exited": True, "timed_out": wait == 258, "foreground_unchanged": foreground == user.GetForegroundWindow(),
            "private_cad_observed_foreground": process.pid in foreground_pids,
        }
    finally:
        if process.process:
            if kernel.WaitForSingleObject(process.process, 0) == 258:
                kernel.TerminateProcess(process.process, 124)
                kernel.WaitForSingleObject(process.process, 10000)
            kernel.CloseHandle(process.thread)
            kernel.CloseHandle(process.process)
        user.CloseDesktop(desktop)
