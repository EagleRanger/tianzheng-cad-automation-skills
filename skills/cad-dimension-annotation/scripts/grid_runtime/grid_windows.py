import ctypes as c
from ctypes import wintypes as w
def private_windows(desktop, pid):
    """Observe only the requested test PID on the private desktop, without activating it."""
    user = c.WinDLL("user32", use_last_error=True)
    callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    user.EnumDesktopWindows.argtypes = [w.HANDLE, callback, w.LPARAM]
    user.EnumChildWindows.argtypes = [w.HWND, callback, w.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    user.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
    user.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
    user.IsWindowVisible.argtypes = [w.HWND]
    user.GetDlgCtrlID.argtypes = [w.HWND]
    user.GetWindowRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
    user.SendMessageTimeoutW.argtypes = [
        w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT, w.UINT, c.POINTER(c.c_size_t),
    ]
    user.SendMessageTimeoutW.restype = w.LPARAM
    windows = []

    def class_name(hwnd):
        value = c.create_unicode_buffer(128)
        user.GetClassNameW(hwnd, value, len(value))
        return value.value

    @callback
    def visit(hwnd, _):
        owner = w.DWORD()
        user.GetWindowThreadProcessId(hwnd, c.byref(owner))
        if owner.value != pid or not user.IsWindowVisible(hwnd):
            return True
        title = c.create_unicode_buffer(300)
        user.GetWindowTextW(hwnd, title, len(title))
        window = {"hwnd": int(hwnd), "class": class_name(hwnd), "title": title.value}
        children = []

        @callback
        def child(control, __):
            kind = class_name(control)
            if not user.IsWindowVisible(control):
                return True
            rect = w.RECT()
            user.GetWindowRect(control, c.byref(rect))
            item = {"hwnd": int(control), "class": kind, "id": user.GetDlgCtrlID(control),
                    "rect": [rect.left, rect.top, rect.right, rect.bottom]}
            caption = c.create_unicode_buffer(256)
            result = c.c_size_t()
            # WM_GETTEXT for static labels and buttons only. Edit fields are omitted.
            if kind in ("Static", "Button") and user.SendMessageTimeoutW(
                    control, 13, len(caption), c.addressof(caption), 2, 70, c.byref(result)
            ) and caption.value:
                item["text"] = caption.value
            children.append(item)
            return len(children) < (90 if window["title"].startswith("批量打印") else 40)

        if window["class"] == "#32770" or window["title"] == "布置填充":
            user.EnumChildWindows(hwnd, child, 0)
            window["controls"] = children
        windows.append(window)
        return True

    user.EnumDesktopWindows(desktop, visit, 0)
    return windows
