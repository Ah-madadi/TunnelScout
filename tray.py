"""Native system-tray controller for TunnelScout.

On Windows this uses ctypes against User32/Shell32 (`Shell_NotifyIconW`) so builds stay zero-dep;
on unsupported platforms or headless test runs it degrades cleanly to a safe no-op.
"""

import ctypes
import os
import sys
import threading

IS_WINDOWS = sys.platform == "win32"

WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_NULL = 0x0000

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040
IDI_APPLICATION = 32512

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080
TPM_RIGHTBUTTON = 0x0002

CMD_SHOW = 1001
CMD_QUICK_FIND = 1002
CMD_DISCONNECT = 1003
CMD_EXIT = 1004


def is_supported():
    """True when the host supports the zero-dependency native system tray."""
    return IS_WINDOWS and hasattr(ctypes, "windll")


class TrayController:
    """Thread-safe system tray icon and popup menu delegating actions onto the UI queue."""

    def __init__(self, dispatch, icon_path="", labels=None, callbacks=None):
        self._dispatch = dispatch
        self._icon_path = icon_path or ""
        self._labels = dict(labels or {})
        self._callbacks = dict(callbacks or {})
        self._tooltip = "TunnelScout"
        self._hwnd = None
        self._hicon = None
        self._thread = None
        self._running = False
        self._ready = threading.Event()
        self._lock = threading.RLock()
        self._wndproc_ref = None

    @property
    def running(self):
        return self._running

    def update_labels(self, labels):
        with self._lock:
            self._labels.update(labels or {})

    def start(self, wait_timeout=1.5):
        """Start the Win32 message-only tray thread if supported and not already active."""
        if not is_supported():
            return False
        with self._lock:
            if self._running and self._thread and self._thread.is_alive():
                return True
            self._ready.clear()
            self._running = True
            self._thread = threading.Thread(target=self._run_loop, name="TunnelScoutTray", daemon=True)
            self._thread.start()
        self._ready.wait(timeout=wait_timeout)
        return self._hwnd is not None

    def update_tooltip(self, text):
        """Updates the hover tooltip on the tray icon safely from any thread."""
        self._tooltip = (text or "TunnelScout")[:120]
        if not self._hwnd or not is_supported():
            return False
        try:
            self._modify_icon()
            return True
        except Exception:
            return False

    def stop(self):
        """Remove the tray icon and stop the Win32 message thread."""
        with self._lock:
            self._running = False
            hwnd = self._hwnd
            self._hwnd = None
        if hwnd and is_supported():
            # Remove the shell icon synchronously using the captured hwnd before posting WM_CLOSE,
            # because _make_nid() without an explicit hwnd would see self._hwnd=None during teardown
            # and leave a ghost tray icon in Windows Explorer's overflow area.
            try:
                shell32 = ctypes.windll.shell32
                nid = self._make_nid(hwnd=hwnd)
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            except Exception:
                pass
            try:
                user32 = ctypes.windll.user32
                WM_CLOSE = 0x0010
                user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=1.0)

    def trigger(self, action):
        """Invoke a registered action safely via the UI thread dispatcher."""
        cb = self._callbacks.get(action)
        if cb and self._dispatch:
            try:
                self._dispatch(cb)
            except Exception:
                pass

    # ---------------- Win32 implementation ----------------
    def _make_nid(self, hwnd=None):
        from ctypes import wintypes

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HICON),
                ("szTip", ctypes.c_wchar * 128),
            ]

        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd if hwnd is None else hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self._hicon
        nid.szTip = self._tooltip[:127]
        return nid

    def _modify_icon(self):
        shell32 = ctypes.windll.shell32
        nid = self._make_nid()
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def _load_icon(self):
        user32 = ctypes.windll.user32
        if self._icon_path and os.path.isfile(self._icon_path):
            # Pick the native small tray size (16px @ 100% DPI, 24px @ 150%) straight from .ico
            cx = user32.GetSystemMetrics(49) or 16
            cy = user32.GetSystemMetrics(50) or 16
            h = user32.LoadImageW(None, self._icon_path, IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
            if not h:
                h = user32.LoadImageW(None, self._icon_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
            if h:
                return h
        return user32.LoadIconW(None, IDI_APPLICATION)

    def _show_menu(self):
        user32 = ctypes.windll.user32
        from ctypes import wintypes

        menu = user32.CreatePopupMenu()
        if not menu:
            return
        try:
            with self._lock:
                labels = dict(self._labels)
            user32.AppendMenuW(menu, MF_STRING, CMD_SHOW, labels.get("show", "Show TunnelScout"))
            user32.AppendMenuW(menu, MF_STRING, CMD_QUICK_FIND, labels.get("quick_find", "Quick Find"))
            user32.AppendMenuW(menu, MF_STRING, CMD_DISCONNECT, labels.get("disconnect", "Disconnect"))
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, CMD_EXIT, labels.get("exit", "Exit"))

            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(self._hwnd)
            cmd = user32.TrackPopupMenu(
                menu, TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON,
                pt.x, pt.y, 0, self._hwnd, None,
            )
            user32.PostMessageW(self._hwnd, WM_NULL, 0, 0)
            action = {
                CMD_SHOW: "show",
                CMD_QUICK_FIND: "quick_find",
                CMD_DISCONNECT: "disconnect",
                CMD_EXIT: "exit",
            }.get(cmd)
            if action:
                self.trigger(action)
        finally:
            user32.DestroyMenu(menu)

    def _run_loop(self):
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        shell32 = ctypes.windll.shell32

        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [
                ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
            ]

        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT

        def wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_TRAYICON:
                ev = lparam & 0xFFFF
                if ev in (WM_LBUTTONDBLCLK, WM_LBUTTONUP):
                    self.trigger("show")
                elif ev == WM_RBUTTONUP:
                    self._show_menu()
                return 0
            if msg == WM_DESTROY:
                try:
                    nid = self._make_nid(hwnd=hwnd)
                    shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
                except Exception:
                    pass
                hicon = self._hicon
                self._hicon = None
                if hicon:
                    try:
                        user32.DestroyIcon(hicon)
                    except Exception:
                        pass
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = f"TunnelScoutTray_{os.getpid()}_{id(self)}"

        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        user32.RegisterClassW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(0, cls_name, "TunnelScoutTray", 0, 0, 0, 0, 0, None, None, hinst, None)
        self._hwnd = hwnd
        self._hicon = self._load_icon()
        if hwnd:
            nid = self._make_nid()
            shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
        self._ready.set()

        if not hwnd:
            self._running = False
            return

        msg = wintypes.MSG()
        while self._running and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        self._running = False
