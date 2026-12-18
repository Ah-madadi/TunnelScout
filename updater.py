"""Checking for and staging a newer TunnelScout release.

Deliberately free of Tk: everything here is a pure function or a small class that a test can drive
with a fake fetcher, so the safety-critical half (what gets written where) is verifiable offline.

Nothing in this module ever touches config.json, windscribe_results.db or tunnelscout.log. The only
file it writes is the staged binary, and on Windows the swap happens in a detached script after the
app has exited - see `stage_windows_swap`.
"""
import csv
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

RELEASES_LATEST = "https://api.github.com/repos/Ah-madadi/TunnelScout/releases/latest"
RELEASES_PAGE = "https://github.com/Ah-madadi/TunnelScout/releases/latest"
USER_AGENT = "TunnelScout-updater"
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024      # a real archive is ~14 MB; far larger is not ours

# Asset name -> (system, machine) as platform reports them. build.yml names its artifacts by
# platform, so this table is the only place that mapping exists.
_ASSETS = {
    "TunnelScout-windows-x64.zip": ("Windows", ("AMD64", "x86_64", "X86_64")),
    "TunnelScout-linux-x64.zip": ("Linux", ("x86_64", "AMD64")),
    "TunnelScout-linux-arm64.zip": ("Linux", ("aarch64", "arm64")),
    "TunnelScout-macos-x64.zip": ("Darwin", ("x86_64", "AMD64")),
    "TunnelScout-macos-arm64.zip": ("Darwin", ("arm64", "aarch64")),
}

_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def parse_version(tag):
    """'v1.5.0' or '1.5.0' -> (1, 5, 0), or None when it is not a release version.

    Returns None rather than raising: a tag like `v1.5.0-rc1` is not something to offer a user, and
    the caller wants to treat that as "no update" instead of as an error.
    """
    if not isinstance(tag, str):
        return None
    m = _VERSION_RE.match(tag.strip())
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(remote, current):
    """True only when `remote` is strictly newer. An unparseable tag is never an update."""
    r, c = parse_version(remote), parse_version(current)
    return bool(r and c and r > c)


def asset_name(system=None, machine=None):
    """The build.yml artifact for this machine, or None when we do not build for it."""
    system = system or platform.system()
    machine = machine or platform.machine()
    for name, (want_system, want_machines) in _ASSETS.items():
        if system == want_system and machine in want_machines:
            return name
    return None


def binary_name(system=None):
    """What the executable is called inside the archive."""
    return "TunnelScout.exe" if (system or platform.system()) == "Windows" else "TunnelScout"


def fetch_latest(timeout=8, url=RELEASES_LATEST, fetcher=None):
    """The newest release as a dict, or None. Never raises: a censored network is the normal case.

    On the networks this app exists for, api.github.com is often unreachable until the VPN is up,
    so "could not check" has to be an ordinary answer rather than an exception.
    """
    fetch = fetcher or _http_get
    try:
        raw = fetch(url, timeout)
    except Exception:
        return None
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except Exception:
        return None
    if not isinstance(data, dict) or not data.get("tag_name"):
        return None
    return data


def _http_get(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                              "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def check(current_version, timeout=8, url=RELEASES_LATEST, fetcher=None):
    """(release dict or None, reason).

    `release` is only returned when it is strictly newer than `current_version`. `reason` is one of
    "newer", "same", "older", "unreachable" - the caller decides what to show, and a quiet check
    shows nothing at all for anything but "newer".
    """
    data = fetch_latest(timeout=timeout, url=url, fetcher=fetcher)
    if data is None:
        return None, "unreachable"
    remote, current = parse_version(data.get("tag_name")), parse_version(current_version)
    if remote is None or current is None:
        return None, "unreachable"
    if remote > current:
        return data, "newer"
    return None, "same" if remote == current else "older"


def release_notes(data, limit=1200):
    """A short, plain-text summary for the confirmation dialog."""
    body = (data or {}).get("body") or ""
    body = body.strip()
    if len(body) > limit:
        body = body[:limit].rstrip() + "..."
    return body


# ---------------------------------------------------------------------------
# Downloading and unpacking
# ---------------------------------------------------------------------------

def _is_safe_member(name):
    """False for a zip member that would escape the extraction directory.

    Zip slip: a member named `..\\..\\Windows\\System32\\x.dll`, or one with an absolute path, can
    write anywhere the process can. The archives are ours, but the code that trusts an archive
    because "we made it" is the code that gets exploited.
    """
    if not name or name.startswith(("/", "\\")):
        return False
    if re.match(r"^[A-Za-z]:", name):
        return False
    parts = re.split(r"[\\/]+", name)
    return not any(p == ".." for p in parts)


CHUNK = 65536


def download_asset(url, target_path, timeout=60, fetcher=None, limit=MAX_DOWNLOAD_BYTES):
    """Downloads to `target_path`. True on success, False otherwise. Never raises.

    `limit` is a guard against a wrong URL returning something enormous; a release archive is
    around 14 MB.

    The real network path streams in chunks instead of `resp.read()`: the whole archive in RAM is
    14 MB of a machine that is busy running a VPN client, and the oversized guard then works
    while the download is in progress rather than after it has already been paid for.
    `fetcher` (the tests) still returns the body in one piece - a fake response has nothing to
    stream.
    """
    tmp = target_path + ".part"
    try:
        if fetcher is not None:
            return _write_atomically(fetcher(url, timeout), tmp, target_path, limit)
        return _stream_atomically(url, tmp, target_path, timeout, limit)
    except Exception:
        _discard(tmp)
        return False


def _write_atomically(blob, tmp, target_path, limit):
    """The whole body in hand, as a fake fetcher gives it."""
    if not blob or len(blob) > limit:
        return False
    with open(tmp, "wb") as f:
        f.write(blob)
    os.replace(tmp, target_path)
    return True


def _stream_atomically(url, tmp, target_path, timeout, limit):
    """64 KB at a time, aborting the moment the size stops looking like our release."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    total = 0
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(tmp, "wb") as f:
        while True:
            chunk = resp.read(CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise ValueError(f"download exceeded {limit} bytes")
            f.write(chunk)
    if total == 0:
        raise ValueError("empty download")
    os.replace(tmp, target_path)
    return True


def _discard(path):
    """A failed download must not leave a .part file behind."""
    try:
        os.remove(path)
    except OSError:
        pass


def extract_binary(zip_path, dest_path, system=None, extra_names=("locations.json",)):
    """Pulls the executable (and optionally the server list) out of the archive.

    Returns (ok, extracted: list of names). Rejects an archive where any member is unsafe, rather
    than extracting the safe part of it: a tampered archive is not a thing to partially trust.
    """
    want = binary_name(system)
    wanted = {want} | set(extra_names or ())
    try:
        with zipfile.ZipFile(zip_path) as zf:
            bad = zf.testzip()
            if bad is not None:
                return False, []
            names = zf.namelist()
            if not names or not all(_is_safe_member(n) for n in names):
                return False, []
            members = {os.path.basename(n): n for n in names}
            if want not in members:
                return False, []

            got = []
            for name in wanted:
                if name not in members:
                    continue
                out_path = os.path.join(os.path.dirname(dest_path) or ".", name)
                if name == want:
                    out_path = dest_path
                with zf.open(members[name]) as src, open(out_path, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                if os.path.getsize(out_path) == 0:
                    os.remove(out_path)
                    return False, []
                got.append(name)
            return True, got
    except (zipfile.BadZipFile, OSError, RuntimeError):
        return False, []


def stage(zip_bytes=None, zip_path=None, app_dir=None, system=None):
    """Downloads+unpacks in one step, or unpacks an archive already on disk.

    Returns (staged_binary_path, extracted_names) or (None, []). Everything lands next to a `.new`
    suffix so a half-finished update can never be mistaken for the running app.
    """
    system = system or platform.system()
    app_dir = app_dir or os.path.dirname(sys.executable if getattr(sys, "frozen", False)
                                        else os.path.abspath(__file__))
    staged = os.path.join(app_dir, binary_name(system) + ".new")
    archive = zip_path
    temp_archive = None
    try:
        if archive is None:
            if not zip_bytes:
                return None, []
            fd, temp_archive = tempfile.mkstemp(prefix="ts_update_", suffix=".zip")
            os.close(fd)
            with open(temp_archive, "wb") as f:
                f.write(zip_bytes)
            archive = temp_archive
        ok, got = extract_binary(archive, staged, system=system)
        return (staged, got) if ok else (None, [])
    finally:
        if temp_archive:
            try:
                os.remove(temp_archive)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Applying the update
# ---------------------------------------------------------------------------

def cleanup_stale_files(app_dir=None, temp_dir=None):
    """Removes what a previous update attempt left behind. Best effort, never raises.

    A staged `.new` binary and a swap script both outlive the process that wrote them when the
    user closes the app mid-update. Left alone they accumulate, and a *script* is worse than
    clutter: it is still running, spinning on a PID that will never come back, so the window stays
    up for ever. Deleting its file does not stop it - the shell has already read it. So the script
    is killed first, then removed.

    It touches nothing else: config.json, windscribe_results.db, tunnelscout.log and
    locations.json are the user's, and are never candidates here.
    """
    removed = []
    if app_dir is None and getattr(sys, "frozen", False):
        app_dir = os.path.dirname(sys.executable)
    if app_dir:
        staged = os.path.join(app_dir, binary_name() + ".new")
        try:
            os.remove(staged)
            removed.append(staged)
        except OSError:
            pass            # not there, or still held open: both are fine

    folder = temp_dir or tempfile.gettempdir()
    try:
        names = os.listdir(folder)
    except OSError:
        names = []
    current = os.getpid()
    for name in names:
        if not (name.startswith("tunnelscout_update_") and name.endswith(".cmd")):
            continue
        try:
            pid = int(name[len("tunnelscout_update_"):-len(".cmd")])
        except ValueError:
            continue
        if pid == current:
            continue        # ours, and this process is still using it

        # The script for that PID is still executing, waiting for a process that is long gone.
        kill_script_for(pid, folder)
        try:
            os.remove(os.path.join(folder, name))
            removed.append(name)
        except OSError:
            pass
    return removed


def _script_pids(pid, folder=None):
    """The cmd.exe processes running tunnelscout_update_<pid>.cmd. Empty when there are none.

    PowerShell rather than wmic: wmic is deprecated and absent from current Windows 11 images, and
    a probe that silently returned nothing is worse than one that fails loudly.
    """
    if os.name != "nt":
        return []
    marker = f"tunnelscout_update_{pid}.cmd"
    ps = ("Get-CimInstance Win32_Process -Filter \"Name='cmd.exe'\" | "
          "Where-Object { $_.CommandLine -like '*" + marker + "*' } | "
          "Select-Object -ExpandProperty ProcessId")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                             capture_output=True, text=True, timeout=25,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except Exception:
        return []
    found = []
    for line in out.splitlines():
        line = line.strip()
        if line.isdigit():
            found.append(int(line))
    return found


def kill_script_for(pid, folder=None):
    """Stops the orphaned swap script for `pid` and its children. Returns how many were killed.

    Never touches the app itself - only the cmd.exe that carries that script's name - so a running
    TunnelScout with a recycled PID is not a candidate.
    """
    killed = 0
    for cmd_pid in _script_pids(pid, folder):
        try:
            subprocess.run(["taskkill", "/PID", str(cmd_pid), "/T", "/F"],
                           capture_output=True, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            killed += 1
        except Exception:
            pass
    return killed


def can_self_update(system=None, app_dir=None):
    """A frozen build can replace itself when its install folder is writable; source runs cannot."""
    if not getattr(sys, "frozen", False):
        return False
    sys_name = system or platform.system()
    if sys_name == "Windows":
        return True
    if sys_name in ("Linux", "Darwin"):
        folder = app_dir or os.path.dirname(sys.executable)
        return bool(folder and os.access(folder, os.W_OK))
    return False


def _clean_relaunch_env():
    """Clear one-file bootloader vars so a newly launched child unpacks cleanly."""
    env = os.environ.copy()
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    for var in ("TCL_LIBRARY", "TK_LIBRARY", "_MEIPASS2", "_PYI_APPLICATION_HOME_DIR",
                "_PYI_ARCHIVE_FILE", "_PYI_PARENT_PROCESS_LEVEL"):
        env.pop(var, None)
    return env


def apply_posix_update(staged_binary, app_dir=None, system=None, relaunch=True):
    """Atomically replace the running Linux/macOS binary and optionally relaunch it."""
    if not staged_binary or not os.path.exists(staged_binary):
        return False
    sys_name = system or platform.system()
    app_dir = app_dir or os.path.dirname(sys.executable)
    target = os.path.join(app_dir, binary_name(sys_name))
    try:
        os.chmod(staged_binary, 0o755)
        os.replace(staged_binary, target)
    except OSError:
        return False
    if relaunch:
        try:
            subprocess.Popen(
                [target],
                cwd=app_dir,
                env=_clean_relaunch_env(),
                start_new_session=True,
                close_fds=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            return False
    return True


def stage_windows_swap(staged_binary, app_dir=None, pid=None, relaunch=True):
    """Writes the detached script that swaps the exe once this process has exited.

    Windows will not let a running executable be replaced, so the swap cannot happen in-process.
    The script waits for our PID to disappear, moves the staged file over the old one, and starts
    the new build. It deletes itself at the end.

    Returns the script path, or None when it could not be written.
    """
    app_dir = app_dir or os.path.dirname(sys.executable)
    pid = os.getpid() if pid is None else int(pid)
    target = os.path.join(app_dir, "TunnelScout.exe")
    if not os.path.exists(staged_binary):
        return None

    script = os.path.join(tempfile.gettempdir(), f"tunnelscout_update_{pid}.cmd")
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "setlocal",
        "rem Written by TunnelScout. Waits for the running app to exit, then swaps the exe.",
        f'set "TARGET={target}"',
        f'set "STAGED={staged_binary}"',
        f'set "LOCKFLAG={target}.swap_locked"',
        f'set "PID={pid}"',
        'del /F /Q "%LOCKFLAG%" >nul 2>&1',
        ":wait",
        # Absolute paths: on a machine with Git for Windows on PATH, `find` resolves to the
        # MSYS one and the test fails with "find: no such file or directory". This script runs
        # under cmd, so it asks for cmd's tools by name.
        # find.exe exits 0 while the PID is STILL in the list, so `is_running` true means keep
        # waiting. It used `||`, which loops when the PID is gone and falls through while it is
        # alive - exactly backwards, and the dead-PID case would never finish.
        "call :is_running && ( call :sleep & goto wait )",
        "rem The bootloader and some AV products hold the exe open for a moment after exit.",
        "set TRIES=0",
        ":swaploop",
        'move /Y "%STAGED%" "%TARGET%" >nul 2>&1',
        "if not errorlevel 1 goto swapped",
        "set /a TRIES+=1",
        "if %TRIES% GEQ 15 goto giveup",
        "call :sleep",
        "goto swaploop",
        ":giveup",
        "rem Could not replace it (e.g. another instance locked the exe). Flag for next launch.",
        'echo locked> "%LOCKFLAG%" 2>nul',
        ":swapped",
        "goto :after_subs",
        "",
        ":is_running",
        "rem exit code 0 means the PID is still in the task list",
        '%SystemRoot%\\System32\\tasklist.exe /FI "PID eq %PID%" /NH 2>nul | %SystemRoot%\\System32\\find.exe "%PID%" >nul',
        "exit /b %errorlevel%",
        "",
        ":sleep",
        "rem ping, not timeout: timeout refuses to run when stdin is redirected, which it is",
        "rem here (the app launches this script with stdin=DEVNULL) and exits in 40 ms with",
        "rem Input redirection is not supported - so the wait loop span at full speed.",
        "%SystemRoot%\\System32\\PING.EXE -n 2 127.0.0.1 >nul 2>&1",
        "exit /b 0",
        ":after_subs",
    ]
    if relaunch:
        lines.append('start "" "%TARGET%"')
    lines += [
        '(goto) 2>nul & del "%~f0"',
    ]
    try:
        with open(script, "w", encoding="utf-8", newline="\r\n") as f:
            f.write("\n".join(lines) + "\n")
        return script
    except OSError:
        return None


def launch_swap(script_path, detached=True):
    """Starts the swap script. False when it could not be started."""
    if not script_path or not os.path.exists(script_path):
        return False
    flags = 0
    if detached and os.name == "nt":
        # CREATE_NO_WINDOW, not DETACHED_PROCESS. Detached leaves cmd.exe with no console at
        # all, and then every console tool it starts misbehaves - the live test showed a
        # visible window appearing and `find` sitting in it for ever. No-window still hides it
        # from the user but keeps a console the child processes can use.
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | \
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
    # The script starts a NEW TunnelScout. A one-file build unpacks itself to a temp folder that
    # is deleted when this process exits, and the child would inherit that folder's Tcl/Tk paths
    # and fail to start - the same trap main.restart() already handles.
    env = _clean_relaunch_env()
    try:
        subprocess.Popen(["cmd", "/c", script_path], creationflags=flags, env=env,
                         close_fds=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def consume_swap_lock_warning(app_dir=None):
    """Return True (and clear flag) when the last Windows swap failed due to a file lock."""
    if app_dir is None:
        if not getattr(sys, "frozen", False):
            return False
        app_dir = os.path.dirname(sys.executable)
    flag = os.path.join(app_dir, binary_name() + ".swap_locked")
    if not os.path.isfile(flag):
        return False
    try:
        os.remove(flag)
    except OSError:
        pass
    return True


def _other_instance_pids(target_exe, exclude_pids):
    """Return PIDs of other running TunnelScout.exe processes for the exact *target_exe* path."""
    if os.name != "nt":
        return []
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        fast = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {binary_name()}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=5, creationflags=flags,
        ).stdout
    except Exception:
        return []
    candidate_pids = set()
    for row in csv.reader(fast.splitlines()):
        if len(row) >= 2 and row[1].strip().isdigit():
            pid = int(row[1].strip())
            if pid not in exclude_pids:
                candidate_pids.add(pid)
    if not candidate_pids:
        return []

    ps = (
        f"Get-CimInstance Win32_Process -Filter \"Name='{binary_name()}'\" | "
        "ForEach-Object { \"$($_.ProcessId)|$($_.ExecutablePath)\" }"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=15, creationflags=flags,
        ).stdout
    except Exception:
        return []

    target_norm = os.path.normcase(os.path.abspath(target_exe))
    matched = []
    for line in out.splitlines():
        if "|" not in line:
            continue
        pid_s, exe_path = line.split("|", 1)
        pid_s = pid_s.strip()
        exe_path = exe_path.strip()
        if not pid_s.isdigit() or not exe_path:
            continue
        pid = int(pid_s)
        if pid in exclude_pids:
            continue
        if os.path.normcase(os.path.abspath(exe_path)) == target_norm:
            matched.append(pid)
    return matched


def close_other_instances(app_dir=None, exclude_pids=None, timeout=2.0):
    """Close other running TunnelScout.exe windows sharing *app_dir* so an update swap can succeed."""
    if os.name != "nt":
        return 0
    if app_dir is None:
        if not getattr(sys, "frozen", False):
            return 0
        app_dir = os.path.dirname(sys.executable)
    target = os.path.join(app_dir, binary_name())
    exclude = {os.getpid(), os.getppid()} if exclude_pids is None else {int(p) for p in exclude_pids}
    pids = _other_instance_pids(target, exclude)
    if not pids:
        return 0

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    for pid in pids:
        try:
            subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True, timeout=5, creationflags=flags)
        except Exception:
            pass

    deadline = time.monotonic() + max(0.0, float(timeout))
    remaining = pids
    while time.monotonic() < deadline:
        time.sleep(0.2)
        remaining = _other_instance_pids(target, exclude)
        if not remaining:
            return len(pids)

    for pid in remaining:
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=5, creationflags=flags)
        except Exception:
            pass
    if remaining:
        time.sleep(0.3)
    return len(pids)
