"""Frameless native window for the 寻栖 desktop app (Edge WebView2 via pywebview).

The window has no operating-system title bar. The page draws its own slim brand bar
and window controls, which talk back to this process through ``window.pywebview.api``
(minimize / maximize / close). Drag the window by its brand bar (``easy_drag``).

Usage:  python scripts/app_window.py [--url http://127.0.0.1:8000/]
"""
from __future__ import annotations

import argparse
import sys


# The window object lives in a module-level global, NOT as an attribute of the
# exposed api object.  pywebview builds ``window.pywebview.api`` by walking the
# attributes of the ``js_api`` object and *recursing into any non-callable object*
# that carries a ``__module__`` (see webview/util.py:get_functions).  Storing the
# heavy Window object on the api instance made that walk recurse into the whole
# Window graph and abort, so no methods were ever injected.  Keeping _Api free of
# object attributes exposes the four plain methods correctly.
_WINDOW = None
_MAXIMIZED = False
_RESTORE = None


class _Api:
    """Exposed to the page as ``window.pywebview.api``."""

    # -- window controls -------------------------------------------------
    def minimize(self) -> bool:
        if _WINDOW is not None:
            _WINDOW.minimize()
        return True

    def toggle_maximize(self) -> bool:
        global _MAXIMIZED, _RESTORE
        if _WINDOW is None:
            return False
        try:
            import webview

            screen = webview.screens[0]
            if not _MAXIMIZED:
                _RESTORE = (_WINDOW.x, _WINDOW.y, _WINDOW.width, _WINDOW.height)
                _WINDOW.move(screen.x, screen.y)
                _WINDOW.resize(screen.width, screen.height)
                _MAXIMIZED = True
            else:
                if _RESTORE:
                    x, y, w, h = _RESTORE
                    _WINDOW.move(x, y)
                    _WINDOW.resize(w, h)
                _MAXIMIZED = False
        except Exception:  # pragma: no cover - best effort only
            return False
        return True

    def close(self) -> bool:
        if _WINDOW is not None:
            _WINDOW.destroy()
        return True

    def is_desktop(self) -> bool:
        return True


def _set_app_user_model_id() -> None:
    """Give the pythonw-hosted window its own taskbar identity so Windows shows
    the app icon instead of the default Python one (best effort)."""
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Xunqi.Desktop.App")
    except Exception:  # pragma: no cover - best effort only
        pass


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000/")
    args = parser.parse_args(argv)
    _set_app_user_model_id()

    try:
        import webview
    except Exception as error:  # pragma: no cover - dependency guard
        sys.stderr.write("pywebview unavailable: %s\n" % error)
        return 2

    global _WINDOW
    api = _Api()
    window = webview.create_window(
        "寻栖",
        args.url,
        width=1280,
        height=880,
        min_size=(1000, 700),
        frameless=True,
        easy_drag=True,
        resizable=True,
        background_color="#FFF9F0",
        js_api=api,
    )
    _WINDOW = window
    webview.start(_apply_native_chrome, (window,), debug=False)
    return 0


def _apply_native_chrome(window) -> None:
    """Give the frameless window rounded corners and the app icon (best effort)."""
    try:
        import ctypes
        import os
        import time

        user32 = ctypes.windll.user32

        # Resolve the top-level window handle. pywebview's ``native.Handle`` is
        # not always exposed on every runtime, so fall back to locating the
        # window by its title ("寻栖").
        hwnd = 0
        native = getattr(window, "native", None)
        handle = getattr(native, "Handle", None)
        if handle is not None:
            try:
                hwnd = int(handle.ToInt64())
            except Exception:
                hwnd = 0
        if not hwnd:
            user32.FindWindowW.restype = ctypes.c_void_p
            user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
            for _ in range(60):
                found = user32.FindWindowW(None, "寻栖")
                if found:
                    hwnd = int(found)
                    break
                time.sleep(0.1)
        if not hwnd:
            return

        # Windows 11: DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2
        preference = ctypes.c_int(2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 33, ctypes.byref(preference), ctypes.sizeof(preference)
        )

        # Apply the app icon through Win32 so the taskbar button and title bar use
        # launcher\\xunqi.ico rather than the default Python interpreter icon.
        icon_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "launcher", "xunqi.ico"
        )
        if not os.path.exists(icon_path):
            return
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        LR_DEFAULTSIZE = 0x0040
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        ICON_SMALL2 = 2
        GCLP_HICON = -14
        GCLP_HICONSM = -34
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.LoadImageW.argtypes = [
            ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint,
            ctypes.c_int, ctypes.c_int, ctypes.c_uint,
        ]
        user32.SendMessageW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p,
        ]
        user32.SetClassLongPtrW.restype = ctypes.c_void_p
        user32.SetClassLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]

        user32.GetSystemMetrics.restype = ctypes.c_int
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        cx_big = user32.GetSystemMetrics(11) or 32   # SM_CXICON
        cy_big = user32.GetSystemMetrics(12) or 32   # SM_CYICON
        cx_sm = user32.GetSystemMetrics(49) or 16    # SM_CXSMICON
        cy_sm = user32.GetSystemMetrics(50) or 16    # SM_CYSMICON
        hicon_big = user32.LoadImageW(None, icon_path, IMAGE_ICON, cx_big, cy_big, LR_LOADFROMFILE)
        if not hicon_big:
            hicon_big = user32.LoadImageW(
                None, icon_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
            )
        hicon_small = user32.LoadImageW(None, icon_path, IMAGE_ICON, cx_sm, cy_sm, LR_LOADFROMFILE)
        if not hicon_small:
            hicon_small = user32.LoadImageW(None, icon_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        if hicon_big:
            user32.SendMessageW(ctypes.c_void_p(hwnd), WM_SETICON, ctypes.c_void_p(ICON_BIG), ctypes.c_void_p(hicon_big))
            user32.SetClassLongPtrW(ctypes.c_void_p(hwnd), GCLP_HICON, ctypes.c_void_p(hicon_big))
        if hicon_small:
            user32.SendMessageW(ctypes.c_void_p(hwnd), WM_SETICON, ctypes.c_void_p(ICON_SMALL), ctypes.c_void_p(hicon_small))
            user32.SendMessageW(ctypes.c_void_p(hwnd), WM_SETICON, ctypes.c_void_p(ICON_SMALL2), ctypes.c_void_p(hicon_small))
            user32.SetClassLongPtrW(ctypes.c_void_p(hwnd), GCLP_HICONSM, ctypes.c_void_p(hicon_small))
    except Exception:
        pass


if __name__ == "__main__":
    raise SystemExit(main())
