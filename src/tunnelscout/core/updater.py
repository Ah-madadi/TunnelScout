"""Cross-platform release checker, SHA-256 verifier, and installer/self-updater for TunnelScout v2."""

from __future__ import annotations

import csv
import enum
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

from tunnelscout.constants import RELEASES_LATEST_API, RELEASES_PAGE_URL
from tunnelscout.core.network import build_ssl_context

USER_AGENT = "TunnelScout-updater"
MAX_DOWNLOAD_BYTES = 260 * 1024 * 1024
CHUNK = 65536
_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


class InstallKind(str, enum.Enum):
    WINDOWS_INNO = "windows_inno"
    WINDOWS_PORTABLE = "windows_portable"
    LINUX_APPIMAGE = "linux_appimage"
    LINUX_DEB = "linux_deb"
    MACOS_APP = "macos_app"
    SOURCE = "source"


def parse_version(tag: Any) -> tuple[int, int, int] | None:
    if not isinstance(tag, str):
        return None
    m = _VERSION_RE.match(tag.strip())
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def is_newer(remote: Any, current: Any) -> bool:
    r, c = parse_version(remote), parse_version(current)
    return bool(r and c and r > c)


def detect_install_kind(
    *,
    frozen: bool | None = None,
    system: str | None = None,
    exe_path: str | None = None,
    env: dict[str, str] | None = None,
) -> InstallKind:
    is_frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    if not is_frozen:
        return InstallKind.SOURCE
    sys_name = system or platform.system()
    exe = exe_path or sys.executable
    env_map = os.environ if env is None else env
    exe_dir = Path(exe).resolve().parent

    if sys_name == "Windows":
        if (exe_dir / "unins000.exe").is_file() or (exe_dir / "unins001.exe").is_file():
            return InstallKind.WINDOWS_INNO
        return InstallKind.WINDOWS_PORTABLE

    if sys_name == "Linux":
        if env_map.get("APPIMAGE"):
            return InstallKind.LINUX_APPIMAGE
        norm = str(exe).replace("\\", "/")
        if norm.startswith(("/opt/", "/usr/")):
            return InstallKind.LINUX_DEB
        return InstallKind.LINUX_APPIMAGE

    if sys_name == "Darwin":
        return InstallKind.MACOS_APP

    return InstallKind.SOURCE


def preferred_asset_names(
    kind: InstallKind,
    system: str | None = None,
    machine: str | None = None,
) -> list[str]:
    sys_name = system or platform.system()
    arch = machine or platform.machine()
    is_arm = arch.lower() in ("arm64", "aarch64")

    if kind == InstallKind.WINDOWS_INNO:
        return ["TunnelScout-Setup-windows-x64.exe", "TunnelScout-windows-x64-portable.zip"]
    if kind == InstallKind.WINDOWS_PORTABLE:
        return ["TunnelScout-windows-x64-portable.zip", "TunnelScout-windows-x64.zip"]
    if kind == InstallKind.LINUX_APPIMAGE:
        return [f"TunnelScout-linux-{'arm64' if is_arm else 'x64'}.AppImage"]
    if kind == InstallKind.LINUX_DEB:
        return [f"TunnelScout-linux-{'arm64' if is_arm else 'x64'}.deb"]
    if kind == InstallKind.MACOS_APP:
        return [f"TunnelScout-macos-{'arm64' if is_arm else 'x64'}.dmg"]
    if sys_name == "Windows":
        return ["TunnelScout-Setup-windows-x64.exe"]
    return []


def select_release_asset(
    release: dict[str, Any],
    kind: InstallKind,
    system: str | None = None,
    machine: str | None = None,
) -> tuple[str | None, str | None]:
    """Return `(asset_name, download_url)` matching *kind* and architecture."""
    assets = {a.get("name"): a.get("browser_download_url") for a in (release.get("assets") or []) if isinstance(a, dict)}
    for name in preferred_asset_names(kind, system=system, machine=machine):
        if name in assets and assets[name]:
            return name, assets[name]
    return None, None


def find_checksums_url(release: dict[str, Any]) -> str | None:
    for asset in release.get("assets") or []:
        if isinstance(asset, dict) and asset.get("name") == "SHA256SUMS.txt":
            return asset.get("browser_download_url")
    return None


def parse_sha256sums(text: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest, fname = parts[0].lower(), parts[1].lstrip("* ").strip()
        if re.fullmatch(r"[0-9a-f]{64}", digest) and fname:
            mapping[os.path.basename(fname)] = digest
    return mapping


def verify_sha256(file_path: Path | str, expected_hex: str) -> bool:
    if not expected_hex:
        return False
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower() == expected_hex.strip().lower()


def _http_get(url: str, timeout: float) -> bytes:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=timeout, context=build_ssl_context()) as resp:
        return resp.read()


def fetch_latest(
    timeout: float = 8.0,
    url: str = RELEASES_LATEST_API,
    fetcher: Callable[[str, float], bytes] | None = None,
) -> dict[str, Any] | None:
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


def check_for_update(
    current_version: str,
    timeout: float = 8.0,
    url: str = RELEASES_LATEST_API,
    fetcher: Callable[[str, float], bytes] | None = None,
) -> tuple[dict[str, Any] | None, str]:
    data = fetch_latest(timeout=timeout, url=url, fetcher=fetcher)
    if data is None:
        return None, "unreachable"
    remote, current = parse_version(data.get("tag_name")), parse_version(current_version)
    if remote is None or current is None:
        return None, "unreachable"
    if remote > current:
        return data, "newer"
    return None, "same" if remote == current else "older"


_URL_TOKEN_RE = re.compile(
    r"(\[[^\]]*\]\([^)\s]+\)|<https?://[^>]+>|(?P<bare>https?://[^\s<>)\]]+))"
)
_GH_COMPARE_RE = re.compile(r"^https://github\.com/[^/\s]+/[^/\s]+/compare/(.+)$")


def format_release_markdown(text: str) -> str:
    """Wrap bare URLs so Qt6's MD4C parser never truncates GitHub compare links on `...`."""

    def _replace(match: re.Match[str]) -> str:
        bare = match.group("bare")
        if not bare:
            return match.group(0)
        url = bare.rstrip(".,;:")
        suffix = bare[len(url):]
        cmp_match = _GH_COMPARE_RE.match(url)
        if cmp_match:
            return f"[{cmp_match.group(1)}]({url}){suffix}"
        return f"<{url}>{suffix}"

    return _URL_TOKEN_RE.sub(_replace, text or "")


def release_notes(data: dict[str, Any] | None, limit: int = 2400) -> str:
    body = ((data or {}).get("body") or "").strip()
    if len(body) > limit:
        trailing_compare = ""
        lines = body.splitlines()
        if lines and "/compare/" in lines[-1]:
            trailing_compare = lines[-1].strip()
        budget = max(0, limit - (len(trailing_compare) + 5 if trailing_compare else 3))
        cut = body[:budget].rstrip()
        ws = cut.rfind(" ")
        if ws > budget // 2:
            cut = cut[:ws].rstrip()
        body = f"{cut}...\n\n{trailing_compare}" if trailing_compare else f"{cut}..."
    return format_release_markdown(body)


def _is_safe_member(name: str) -> bool:
    if not name or name.startswith(("/", "\\")):
        return False
    if re.match(r"^[A-Za-z]:", name):
        return False
    parts = re.split(r"[\\/]+", name)
    return not any(p == ".." for p in parts)


def download_asset(
    url: str,
    target_path: Path | str,
    timeout: float = 90.0,
    fetcher: Callable[[str, float], bytes] | None = None,
    limit: int = MAX_DOWNLOAD_BYTES,
    on_progress: Callable[[int, int], None] | None = None,
) -> bool:
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(target) + ".part")
    try:
        if fetcher is not None:
            blob = fetcher(url, timeout)
            if not blob or len(blob) > limit:
                return False
            tmp.write_bytes(blob)
            os.replace(tmp, target)
            if on_progress is not None:
                on_progress(len(blob), len(blob))
            return True

        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        total = 0
        with urllib.request.urlopen(req, timeout=timeout, context=build_ssl_context()) as resp, open(tmp, "wb") as f:
            try:
                content_len = int(resp.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                content_len = 0
            while True:
                chunk = resp.read(CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise ValueError(f"download exceeded {limit} bytes")
                f.write(chunk)
                if on_progress is not None:
                    on_progress(total, content_len)
        if total == 0:
            raise ValueError("empty download")
        os.replace(tmp, target)
        return True
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def download_and_verify_release_asset(
    asset_name: str,
    asset_url: str,
    sums_url: str | None,
    *,
    on_progress: Callable[[int, int], None] | None = None,
    on_verifying: Callable[[], None] | None = None,
    fetcher: Callable[[str, float], bytes] | None = None,
) -> tuple[bool, Path | None, str]:
    """Download a release asset into a private temp dir and fail-closed on SHA-256 verification."""
    safe_name = Path(str(asset_name or "")).name
    if not safe_name or safe_name in (".", "..") or not asset_url:
        return False, None, "invalid asset"
    if not sums_url:
        return False, None, "missing checksums"

    stage_dir = Path(tempfile.mkdtemp(prefix="tunnelscout_upd_"))
    dest = stage_dir / safe_name
    sums_path = stage_dir / "SHA256SUMS.txt"
    ok = False
    try:
        if not download_asset(asset_url, dest, fetcher=fetcher, on_progress=on_progress):
            return False, None, "download failed"
        if on_verifying is not None:
            on_verifying()
        if not download_asset(sums_url, sums_path, timeout=20.0, fetcher=fetcher):
            return False, None, "checksums download failed"
        mapping = parse_sha256sums(sums_path.read_text(encoding="utf-8", errors="replace"))
        expected = mapping.get(safe_name)
        if not expected:
            return False, None, "missing checksum entry"
        if not verify_sha256(dest, expected):
            return False, None, "checksum mismatch"
        ok = True
        return True, dest, ""
    except OSError as exc:
        return False, None, str(exc)
    finally:
        sums_path.unlink(missing_ok=True)
        if not ok:
            shutil.rmtree(stage_dir, ignore_errors=True)


def safe_extract_zip(zip_path: Path | str, dest_dir: Path | str) -> bool:
    """Safely extract a zip archive preventing zip-slip path traversal."""
    dest = Path(dest_dir)
    try:
        with zipfile.ZipFile(zip_path) as zf:
            if zf.testzip() is not None:
                return False
            names = zf.namelist()
            if not names or not all(_is_safe_member(n) for n in names):
                return False
            dest.mkdir(parents=True, exist_ok=True)
            dest_root = dest.resolve()
            for info in zf.infolist():
                out = (dest / info.filename).resolve()
                if not out.is_relative_to(dest_root):
                    return False
                if info.is_dir():
                    out.mkdir(parents=True, exist_ok=True)
                else:
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as src, open(out, "wb") as dst:
                        shutil.copyfileobj(src, dst)
            return True
    except (zipfile.BadZipFile, OSError, RuntimeError):
        return False


def _clean_relaunch_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    for var in ("_MEIPASS2", "_PYI_APPLICATION_HOME_DIR", "_PYI_ARCHIVE_FILE", "_PYI_PARENT_PROCESS_LEVEL"):
        env.pop(var, None)
    return env


def can_self_update(kind: InstallKind | None = None, app_dir: Path | str | None = None) -> bool:
    k = kind or detect_install_kind()
    if k == InstallKind.SOURCE:
        return False
    if k in (InstallKind.WINDOWS_INNO, InstallKind.WINDOWS_PORTABLE):
        return True
    if k == InstallKind.LINUX_APPIMAGE:
        appimg = os.environ.get("APPIMAGE")
        if appimg:
            return os.access(Path(appimg).parent, os.W_OK)
        folder = Path(app_dir or Path(sys.executable).parent)
        return os.access(folder, os.W_OK)
    if k == InstallKind.LINUX_DEB:
        return True  # Downloads .deb and launches pkexec/installer
    if k == InstallKind.MACOS_APP:
        bundle = _find_macos_app_bundle(app_dir)
        return bundle is not None and os.access(bundle.parent, os.W_OK)
    return False


def _find_macos_app_bundle(exe_or_dir: Path | str | None = None) -> Path | None:
    p = Path(exe_or_dir or sys.executable).resolve()
    for parent in [p, *p.parents]:
        if parent.name.endswith(".app") and parent.is_dir():
            return parent
    return None


def apply_downloaded_update(
    artifact_path: Path | str,
    kind: InstallKind | None = None,
    relaunch: bool = True,
) -> tuple[bool, str]:
    """Stage or launch platform-specific update replacement. Returns `(ok, message_or_mode)`."""
    k = kind or detect_install_kind()
    path = Path(artifact_path)
    if not path.is_file():
        return False, "missing artifact"

    if k == InstallKind.WINDOWS_INNO:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        args = [str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
        if relaunch:
            args.append("/LAUNCHAFTERUPDATE")
        subprocess.Popen(
            args,
            creationflags=flags,
            env=_clean_relaunch_env(),
            close_fds=True,
        )
        return True, "inno_launched"

    if k == InstallKind.WINDOWS_PORTABLE:
        app_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else path.parent
        stage_dir = Path(tempfile.mkdtemp(prefix="ts_stage_"))
        if not safe_extract_zip(path, stage_dir):
            return False, "invalid zip"
        # Handle either TunnelScout/... (onedir) or flat TunnelScout.exe
        payload_dir = stage_dir / "TunnelScout" if (stage_dir / "TunnelScout" / "TunnelScout.exe").is_file() else stage_dir
        script = _write_windows_dir_swap_script(payload_dir, app_dir, relaunch=relaunch, cleanup_dir=stage_dir)
        if not script:
            return False, "could not write swap script"
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(
            ["cmd", "/c", str(script)],
            creationflags=flags,
            env=_clean_relaunch_env(),
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True, "portable_swap_launched"

    if k == InstallKind.LINUX_APPIMAGE:
        target = Path(os.environ.get("APPIMAGE") or sys.executable).resolve()
        try:
            os.chmod(path, 0o755)
            os.replace(path, target)
            if relaunch:
                subprocess.Popen(
                    [str(target)],
                    cwd=str(target.parent),
                    env=_clean_relaunch_env(),
                    start_new_session=True,
                    close_fds=True,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            return True, "appimage_replaced"
        except OSError as exc:
            return False, str(exc)

    if k == InstallKind.LINUX_DEB:
        if shutil.which("pkexec"):
            subprocess.Popen(["pkexec", "apt-get", "install", "-y", str(path)], start_new_session=True)
            return True, "deb_pkexec_launched"
        return False, f"Install manually: sudo apt install {path}"

    if k == InstallKind.MACOS_APP:
        bundle = _find_macos_app_bundle()
        if not bundle:
            return False, "not inside .app bundle"
        script = _write_macos_dmg_swap_script(path, bundle, relaunch=relaunch)
        subprocess.Popen(["/bin/sh", str(script)], start_new_session=True, close_fds=True)
        return True, "macos_dmg_swap_launched"

    return False, "unsupported install kind"


def _write_windows_dir_swap_script(
    payload_dir: Path,
    app_dir: Path,
    relaunch: bool = True,
    cleanup_dir: Path | None = None,
) -> Path | None:
    pid = os.getpid()
    script = Path(tempfile.gettempdir()) / f"tunnelscout_update_{pid}.cmd"
    target_exe = app_dir / "TunnelScout.exe"
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "setlocal",
        f'set "PID={pid}"',
        f'set "SRC={payload_dir}"',
        f'set "DST={app_dir}"',
        ":wait",
        '%SystemRoot%\\System32\\tasklist.exe /FI "PID eq %PID%" /NH 2>nul | %SystemRoot%\\System32\\find.exe "%PID%" >nul && (%SystemRoot%\\System32\\PING.EXE -n 2 127.0.0.1 >nul & goto wait)',
        'robocopy "%SRC%" "%DST%" /E /IS /IT /R:10 /W:1 >nul 2>&1',
        'rmdir /S /Q "%SRC%" >nul 2>&1',
    ]
    if cleanup_dir is not None and cleanup_dir.resolve() != payload_dir.resolve():
        lines.append(f'rmdir /S /Q "{cleanup_dir}" >nul 2>&1')
    if relaunch:
        lines.append(f'start "" "{target_exe}"')
    lines.append('(goto) 2>nul & del "%~f0"')
    try:
        script.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
        return script
    except OSError:
        return None


def _write_macos_dmg_swap_script(dmg_path: Path, target_bundle: Path, relaunch: bool = True) -> Path:
    pid = os.getpid()
    script = Path(tempfile.gettempdir()) / f"tunnelscout_update_{pid}.sh"
    mnt = Path(tempfile.mkdtemp(prefix="ts_dmg_"))
    q_dmg = shlex.quote(str(dmg_path))
    q_target = shlex.quote(str(target_bundle))
    q_old = shlex.quote(f"{target_bundle}.old")
    q_mnt = shlex.quote(str(mnt))
    q_script = shlex.quote(str(script))
    lines = [
        "#!/bin/sh",
        f"while kill -0 {pid} 2>/dev/null; do sleep 0.4; done",
        f"hdiutil attach {q_dmg} -mountpoint {q_mnt} -nobrowse -quiet || exit 1",
        f'SRC_APP=$(find {q_mnt} -maxdepth 2 -name "*.app" | head -n 1)',
        'if [ -n "$SRC_APP" ]; then',
        f'  rm -rf {q_old} && mv {q_target} {q_old} && ditto "$SRC_APP" {q_target} && rm -rf {q_old}',
        "fi",
        f"hdiutil detach {q_mnt} -quiet || true",
        f"rmdir {q_mnt} 2>/dev/null || true",
    ]
    if relaunch:
        lines.append(f"open -n {q_target}")
    lines.append(f"rm -f {q_script}")
    script.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(script, 0o755)
    return script


def close_other_windows_instances(exclude_pids: set[int] | None = None) -> int:
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return 0
    target = os.path.normcase(os.path.abspath(sys.executable))
    exclude = exclude_pids or {os.getpid(), os.getppid()}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        fast = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq TunnelScout.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=flags,
        ).stdout
    except Exception:
        return 0
    pids = []
    for row in csv.reader(fast.splitlines()):
        if len(row) >= 2 and row[1].strip().isdigit():
            pid = int(row[1].strip())
            if pid not in exclude:
                pids.append(pid)
    if not pids:
        return 0
    ps = "Get-CimInstance Win32_Process -Filter \"Name='TunnelScout.exe'\" | ForEach-Object { \"$($_.ProcessId)|$($_.ExecutablePath)\" }"
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=flags,
        ).stdout
    except Exception:
        return 0
    closed = 0
    for line in out.splitlines():
        if "|" not in line:
            continue
        pid_s, exe_p = line.split("|", 1)
        if pid_s.strip().isdigit() and os.path.normcase(os.path.abspath(exe_p.strip())) == target:
            pid = int(pid_s.strip())
            if pid not in exclude:
                try:
                    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=5, creationflags=flags)
                    closed += 1
                except Exception:
                    pass
    return closed


__all__ = [
    "InstallKind",
    "RELEASES_PAGE_URL",
    "apply_downloaded_update",
    "can_self_update",
    "check_for_update",
    "close_other_windows_instances",
    "detect_install_kind",
    "download_and_verify_release_asset",
    "download_asset",
    "fetch_latest",
    "find_checksums_url",
    "format_release_markdown",
    "is_newer",
    "parse_sha256sums",
    "parse_version",
    "preferred_asset_names",
    "release_notes",
    "safe_extract_zip",
    "select_release_asset",
    "verify_sha256",
]
