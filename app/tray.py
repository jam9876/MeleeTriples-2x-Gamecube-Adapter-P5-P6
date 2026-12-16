"""The icon by the clock, for when the window is minimized to the tray.

It lives on a thread of its own, so its menu can never hold up the window. The window calls
show() and hide(), and reads what was clicked from .events: "open" or "close".
"""
import ctypes
import queue
import threading
from ctypes import wintypes

CLASS_NAME = "GameCubeXboxTrayWindow"
WM_DESTROY, WM_CLOSE, WM_LBUTTONUP, WM_RBUTTONUP = 0x0002, 0x0010, 0x0202, 0x0205
WM_ICON, WM_SHOW_ICON, WM_HIDE_ICON, WM_OPEN = 0x8001, 0x8002, 0x8003, 0x8004
MENU_OPEN, MENU_CLOSE = 1, 2

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WndClass(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HANDLE),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


class NotifyIcon(ctypes.Structure):          # NOTIFYICONDATAW
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HANDLE),
                ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", ctypes.c_ubyte * 16), ("hBalloonIcon", wintypes.HANDLE)]


user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
user32.RegisterClassW.argtypes = (ctypes.POINTER(WndClass),)
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                   wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID)
user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
user32.DestroyWindow.argtypes = (wintypes.HWND,)
user32.FindWindowW.restype = wintypes.HWND
user32.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
user32.LoadImageW.restype = wintypes.HANDLE
user32.LoadImageW.argtypes = (wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                              wintypes.UINT)
user32.LoadIconW.restype = wintypes.HANDLE
user32.LoadIconW.argtypes = (wintypes.HINSTANCE, ctypes.c_void_p)
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = (wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR)
user32.SetMenuDefaultItem.argtypes = (wintypes.HMENU, wintypes.UINT, wintypes.UINT)
user32.TrackPopupMenu.argtypes = (wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.HWND, ctypes.c_void_p)
user32.DestroyMenu.argtypes = (wintypes.HMENU,)
user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
user32.DispatchMessageW.argtypes = (ctypes.POINTER(wintypes.MSG),)
shell32.Shell_NotifyIconW.argtypes = (wintypes.DWORD, ctypes.POINTER(NotifyIcon))


def open_running_copy():
    """If the app is already open (maybe in the tray), bring that one up. True if there is one."""
    window = user32.FindWindowW(CLASS_NAME, None)
    if not window:
        return False
    process = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(window), ctypes.byref(process))
    user32.AllowSetForegroundWindow(process)
    return bool(user32.PostMessageW(window, WM_OPEN, 0, 0))


class Tray:
    def __init__(self, icon_path, tip):
        self.events = queue.Queue()
        self.icon_path, self.tip = icon_path, tip
        self.window = None
        self.shown = False
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(3)

    # ---- called by the window -------------------------------------------------------------
    def show(self, tip):
        """Put the icon by the clock. False if the tray isn't available."""
        self.tip = tip
        return self._ask(WM_SHOW_ICON)

    def hide(self):
        self._ask(WM_HIDE_ICON)

    def close(self):
        if self.window:
            user32.PostMessageW(self.window, WM_CLOSE, 0, 0)
            self._thread.join(2)

    def _ask(self, message):
        if not self.window:
            return False
        answered = self._answered = threading.Event()
        user32.PostMessageW(self.window, message, 0, 0)
        answered.wait(2)
        return self.shown

    # ---- on its own thread ----------------------------------------------------------------
    def _run(self):
        self._proc = WNDPROC(self._on_message)          # kept alive as long as the window
        instance = kernel32.GetModuleHandleW(None)
        kind = WndClass(lpfnWndProc=self._proc, hInstance=instance, lpszClassName=CLASS_NAME)
        user32.RegisterClassW(ctypes.byref(kind))
        self._restarted = user32.RegisterWindowMessageW("TaskbarCreated")
        self.window = user32.CreateWindowExW(0, CLASS_NAME, None, 0, 0, 0, 0, 0, None, None, instance, None)
        size = user32.GetSystemMetrics(49)              # small icon size at this display scale
        self._icon = (user32.LoadImageW(None, self.icon_path, 1, size, size, 0x10)
                      or user32.LoadIconW(None, 32512))
        self._ready.set()
        message = wintypes.MSG()
        while self.window and user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(message))
        user32.UnregisterClassW(CLASS_NAME, wintypes.HINSTANCE(instance))

    def _notify(self, action):
        data = NotifyIcon(cbSize=ctypes.sizeof(NotifyIcon), hWnd=self.window, uID=1, uFlags=7,
                          uCallbackMessage=WM_ICON, hIcon=self._icon, szTip=self.tip[:127])
        return bool(shell32.Shell_NotifyIconW(action, ctypes.byref(data)))

    def _on_message(self, window, message, wparam, lparam):
        if message == WM_SHOW_ICON:
            self.shown = self._notify(1 if self.shown else 0)
            self._answered.set()
        elif message == WM_HIDE_ICON:
            if self.shown:
                self._notify(2)
            self.shown = False
            self._answered.set()
        elif message == WM_OPEN:
            self.events.put("open")
        elif message == WM_ICON:
            if lparam == WM_LBUTTONUP:
                self.events.put("open")
            elif lparam == WM_RBUTTONUP:
                self._menu(window)
        elif message == WM_CLOSE:
            if self.shown:
                self._notify(2)
            self.shown = False
            user32.DestroyWindow(window)
        elif message == WM_DESTROY:
            self.window = None
            user32.PostQuitMessage(0)
        elif message == getattr(self, "_restarted", None) and self.shown:
            self._notify(0)                             # Explorer restarted: its tray starts out empty
        else:
            return user32.DefWindowProcW(window, message, wparam, lparam)
        return 0

    def _menu(self, window):
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, 0, MENU_OPEN, "Open")
        user32.AppendMenuW(menu, 0, MENU_CLOSE, "Close")
        user32.SetMenuDefaultItem(menu, MENU_OPEN, 0)
        where = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(where))
        user32.SetForegroundWindow(window)              # so clicking elsewhere dismisses the menu
        picked = user32.TrackPopupMenu(menu, 0x0182, where.x, where.y, 0, window, None)
        user32.DestroyMenu(menu)
        if picked:
            self.events.put("open" if picked == MENU_OPEN else "close")
