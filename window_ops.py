"""Window chrome, toast notifications, keyboard shortcuts, and system-tray helpers."""

import ctypes
import os
import re
import socket
import sys
import tempfile
import threading
import tkinter as tk

import customtkinter as ctk

import i18n
import tray as _tray


SINGLE_INSTANCE_MUTEX = "Local\\TunnelScout_SingleInstance_Mutex"
WAKEUP_PORT_FILE = os.path.join(tempfile.gettempdir(), "tunnelscout_wakeup.port")


def acquire_single_instance(mutex_name=SINGLE_INSTANCE_MUTEX):
    """Acquire a Windows named mutex so only one GUI copy runs at a time.

    Returns the mutex handle on success, a truthy sentinel off-Windows/under pytest, or None if
    another live TunnelScout instance already holds the lock.
    """
    if os.environ.get("PYTEST_CURRENT_TEST") or sys.platform != "win32" or not hasattr(ctypes, "windll"):
        return True
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, mutex_name)
    if not handle:
        return True
    ERROR_ALREADY_EXISTS = 183
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return handle


def release_single_instance(handle):
    """Releases a previously acquired Windows named mutex handle."""
    if handle is None or isinstance(handle, bool):
        return
    if sys.platform == "win32" and hasattr(ctypes, "windll"):
        try:
            ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            pass


def start_instance_wakeup_listener(app, port_file=WAKEUP_PORT_FILE):
    """Listen on loopback so a duplicate launch brings the running/tray window to the front."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        sock.listen(4)
        port = sock.getsockname()[1]
        with open(port_file, "w", encoding="utf-8") as f:
            f.write(str(port))
    except OSError:
        return None

    def _serve():
        while True:
            try:
                conn, _ = sock.accept()
            except OSError:
                break
            try:
                data = conn.recv(64)
                if b"SHOW" in data and hasattr(app, "post") and hasattr(app, "show_from_tray"):
                    app.post(app.show_from_tray)
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    threading.Thread(target=_serve, name="TunnelScoutWakeup", daemon=True).start()
    return (sock, port_file)


def stop_instance_wakeup_listener(server):
    """Shut down the loopback wakeup socket and clean up its port file."""
    if not server:
        return
    sock, port_file = server
    try:
        sock.close()
    except OSError:
        pass
    try:
        if port_file and os.path.exists(port_file):
            os.remove(port_file)
    except OSError:
        pass


def signal_existing_instance(port_file=WAKEUP_PORT_FILE):
    """Ask an already-running instance (including one minimized to tray) to show its window."""
    try:
        with open(port_file, "r", encoding="utf-8") as f:
            port = int(f.read().strip())
        if port <= 0:
            return False
        with socket.create_connection(("127.0.0.1", port), timeout=1.0) as s:
            s.sendall(b"SHOW\n")
        return True
    except (OSError, ValueError):
        return False


def toast(app, host, msg, kind="info", action=None, action_text=None, ms=4000):
    """Shows a non-blocking corner notification banner."""
    if app._toast is not None:
        try:
            app._toast.destroy()
        except tk.TclError:
            pass
    color = {"info": host.ACCENT, "success": host.GOOD, "error": host.BAD, "warn": host.WARN}.get(kind, host.ACCENT)
    banner = ctk.CTkFrame(app, fg_color=host.INPUT, corner_radius=10, border_width=1, border_color=host.BORDER_2)
    ctk.CTkFrame(banner, fg_color=color, width=4, height=1, corner_radius=2).pack(
        side=host.start(), fill="y", padx=host.pads(10, 0), pady=10
    )
    host.label(banner, msg, 12, wraplength=360).pack(side=host.start(), padx=12, pady=10)

    def close():
        try:
            banner.destroy()
        except tk.TclError:
            pass

    if action:
        host.ghost_button(
            banner,
            action_text,
            lambda: (action(), close()),
            width=max(90, app.text_width(action_text, host.sans(12)) + 28),
            height=28,
            fg_color=host.INPUT,
        ).pack(side=host.start(), padx=host.pads(0, 10))
    if i18n.RTL:
        banner.place(relx=0.0, rely=1.0, x=24, y=-24, anchor="sw")
    else:
        banner.place(relx=1.0, rely=1.0, x=-24, y=-24, anchor="se")
    banner.lift()
    banner.bind("<Button-1>", lambda _e: close())
    app._toast = banner
    if ms:
        app.after(int(ms), close)


def bind_shortcuts(app):
    """Binds global application shortcuts."""
    app.bind("<Control-Return>", lambda _e: app.start_job())
    app.bind("<F5>", lambda _e: app.start_job())
    app.bind("<Escape>", lambda _e: app.stop_job())
    app.bind_all("<KeyPress>", app._on_shortcut, add="+")


def _focus_active_search(app):
    """Focus Starred search when already viewing Starred, otherwise switch to Results search."""
    if getattr(app, "view", None) == "Starred" and hasattr(app, "entry_starred_search"):
        app.entry_starred_search.focus_set()
    else:
        app.set_view("Results")
        app.entry_search.focus_set()


def on_shortcut(app, host, event):
    """Dispatches Ctrl+letter shortcuts by virtual-key code across keyboard layouts."""
    if not (event.state & 0x4):
        return None
    action = app.SHORTCUT_KEYS.get(event.keycode)
    if action is None:
        return None
    try:
        if event.widget.winfo_toplevel() is not app:
            return None
    except AttributeError:
        pass
    focused = app.focus_get()
    if action == "find" and (host.is_text_widget(event.widget) or host.is_text_widget(focused)):
        return None
    {
        "export": app.export_csv,
        "save": app.ask_profile_name,
        "locations": app.open_location_picker,
        "sidebar": app.toggle_sidebar,
        "find": lambda: _focus_active_search(app),
    }[action]()
    return "break"


def restore_window(app):
    """Restores the saved window geometry string when valid."""
    geo = app.config_data.get("window") or ""
    if re.fullmatch(r"\d+x\d+[+-]-?\d+[+-]-?\d+", geo):
        try:
            app.geometry(geo)
        except tk.TclError:
            pass


def get_tray(app, host):
    """Lazily creates and returns the native system-tray controller."""
    tray = app.__dict__.get("_tray")
    if tray is None:
        tray_mod = getattr(host, "_tray", _tray)
        tray = tray_mod.TrayController(
            dispatch=app.post,
            icon_path=host._icon_path("tunnelscout.ico"),
            labels={
                "show": host.vis(host.t("tray_show")),
                "quick_find": host.vis(host.t("tray_quick_find")),
                "disconnect": host.vis(host.t("tray_disconnect")),
                "exit": host.vis(host.t("tray_exit")),
            },
            callbacks={
                "show": app.show_from_tray,
                "quick_find": app._tray_quick_find,
                "disconnect": app.disconnect_vpn,
                "exit": app.quit_from_tray,
            },
        )
        app._tray = tray
    return tray


def update_tray_tooltip(app, host, conn_text):
    """Updates the tray hover tooltip when the tray icon is active."""
    tray = app.__dict__.get("_tray")
    if tray is not None:
        tip = f"{host.APP_NAME} · {host.t('connected_chip', x=conn_text)}" if conn_text else host.APP_NAME
        tray.update_tooltip(tip)


def show_from_tray(app):
    """Restores and focuses the main window from the system tray without an unpainted flash."""
    faded = False
    try:
        app.attributes("-alpha", 0.0)
        faded = True
    except Exception:
        pass
    try:
        app.deiconify()
        app.update_idletasks()
        tinter = getattr(app, "_tint_self", None)
        if callable(tinter):
            tinter()
        app.update()
    except Exception:
        pass
    if faded:
        try:
            app.attributes("-alpha", 1.0)
        except Exception:
            pass
    try:
        app.lift()
        app.focus_force()
    except Exception:
        pass
    if callable(getattr(app, "refresh_windscribe_state", None)):
        app.refresh_windscribe_state(delay_ms=150)


def tray_quick_find(app):
    """Restores the window from tray and starts Quick Find."""
    app.show_from_tray()
    app.start_quick_find()


def quit_from_tray(app):
    """Exits the application cleanly from the system-tray menu."""
    app.on_close(force=True)


def on_close(app, host, force=False):
    """Minimizes to tray when enabled or cleans up workers, watchdog, and exits."""
    tray_mod = getattr(host, "_tray", _tray)
    want_tray = (
        not force
        and not app.__dict__.get("_updating")
        and not app.__dict__.get("relaunch")
        and not os.environ.get("PYTEST_CURRENT_TEST")
        and bool(getattr(app, "sw_tray", None) and app.sw_tray.get())
        and tray_mod.is_supported()
    )
    if want_tray:
        tray = app._get_tray()
        if tray.start():
            app._update_tray_tooltip(app.__dict__.get("connected_to"))
            if hasattr(app, "log_message"):
                app.log_message("Minimized to system tray (right-click tray icon -> Exit to quit).", "INFO")
            app.withdraw()
            return
    app._end_quick_find()
    # Ask first, tear down second. cleanup() drops _cli_out_path and force-removes the
    # Docker containers this run is using, so calling it before the question left a user who
    # answered "No" with a run whose pool had just been destroyed under it.
    if app.worker.running:
        if not host.ask_yes_no(app, host.t("quit"), host.t("quit_q")):
            return
        app.worker.stop_event.set()
    try:
        app.worker.cleanup()
    except Exception:
        pass
    if app.__dict__.get("_watchdog") is not None:
        app._disarm_watchdog()
    tray = app.__dict__.get("_tray")
    if tray is not None:
        try:
            tray.stop()
        except Exception:
            pass
    try:
        if app.state() == "normal":
            app.config_data["window"] = app.geometry()
        app.save_all_config()
    except Exception as e:
        print(f"Close Error: {e}")
    app.destroy()
