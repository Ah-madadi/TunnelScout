#!/usr/bin/env python3
"""Generate or verify Winget, Homebrew Cask, and AUR manifests from APP_VERSION + SHA256SUMS.txt.

Usage:
    python tools/render_manifests.py
    python tools/render_manifests.py --check
    python tools/render_manifests.py --version 2.0.1 --checksums packaging/SHA256SUMS.txt
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CHECKSUMS = ROOT / "packaging" / "SHA256SUMS.txt"
INNO_ISS = ROOT / "packaging" / "windows" / "TunnelScout.iss"
REPO_URL = "https://github.com/Ah-madadi/TunnelScout"
PKG_ID = "Ah-madadi.TunnelScout"
PUBLISHER = "Amir Hossein Madadi"
LICENSE_SPDX = "AGPL-3.0-or-later"
SHORT_DESC = "Find the Windscribe servers, protocols, and speeds that actually work on your network."
WINGET_SCHEMA_VERSION = "1.28.0"
PRIVACY_URL = f"{REPO_URL}/blob/main/PRIVACY.md"

ARCH_DEPENDS = (
    "glibc",
    "libglvnd",
    "libx11",
    "libxkbcommon",
    "libxkbcommon-x11",
    "xcb-util-cursor",
    "xcb-util-wm",
    "xcb-util-image",
    "xcb-util-keysyms",
    "xcb-util-renderutil",
    "libxcb",
    "dbus",
    "fontconfig",
)


def read_app_version() -> str:
    init_py = (ROOT / "src" / "tunnelscout" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', init_py, re.MULTILINE)
    if not match:
        raise SystemExit("Could not parse APP_VERSION from src/tunnelscout/__init__.py")
    return match.group(1)


def read_inno_product_code() -> str:
    text = INNO_ISS.read_text(encoding="utf-8")
    match = re.search(r"^AppId=\{\{([^}]+)\}", text, re.MULTILINE)
    if not match:
        raise SystemExit(f"Could not parse AppId from {INNO_ISS}")
    return f"{{{match.group(1)}}}_is1"


def parse_checksums(path: Path) -> dict[str, str]:
    sums: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        digest, name = parts[0].lower(), parts[-1].lstrip("*")
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise SystemExit(f"Invalid SHA256 digest in {path}: {raw}")
        sums[name] = digest
    return sums


def render_winget_version(version: str) -> str:
    return (
        f"# yaml-language-server: $schema=https://aka.ms/winget-manifest.version.{WINGET_SCHEMA_VERSION}.schema.json\n"
        "\n"
        f"PackageIdentifier: {PKG_ID}\n"
        f"PackageVersion: {version}\n"
        "DefaultLocale: en-US\n"
        "ManifestType: version\n"
        f"ManifestVersion: {WINGET_SCHEMA_VERSION}\n"
    )


def render_winget_installer(version: str, sha256_win: str, product_code: str) -> str:
    url = f"{REPO_URL}/releases/download/v{version}/TunnelScout-Setup-windows-x64.exe"
    return (
        f"# yaml-language-server: $schema=https://aka.ms/winget-manifest.installer.{WINGET_SCHEMA_VERSION}.schema.json\n"
        "\n"
        f"PackageIdentifier: {PKG_ID}\n"
        f"PackageVersion: {version}\n"
        "InstallerType: inno\n"
        "Scope: user\n"
        "InstallModes:\n"
        "  - interactive\n"
        "  - silent\n"
        "  - silentWithProgress\n"
        "UpgradeBehavior: install\n"
        f"ProductCode: '{product_code}'\n"
        "Installers:\n"
        "  - Architecture: x64\n"
        f"    InstallerUrl: {url}\n"
        f"    InstallerSha256: {sha256_win.upper()}\n"
        "ManifestType: installer\n"
        f"ManifestVersion: {WINGET_SCHEMA_VERSION}\n"
    )


def render_winget_locale(version: str) -> str:
    return (
        f"# yaml-language-server: $schema=https://aka.ms/winget-manifest.defaultLocale.{WINGET_SCHEMA_VERSION}.schema.json\n"
        "\n"
        f"PackageIdentifier: {PKG_ID}\n"
        f"PackageVersion: {version}\n"
        "PackageLocale: en-US\n"
        f"Publisher: {PUBLISHER}\n"
        f"PublisherUrl: {REPO_URL}\n"
        f"PublisherSupportUrl: {REPO_URL}/issues\n"
        f"PrivacyUrl: {PRIVACY_URL}\n"
        f"Author: {PUBLISHER}\n"
        "PackageName: TunnelScout\n"
        f"PackageUrl: {REPO_URL}\n"
        f"License: {LICENSE_SPDX}\n"
        f"LicenseUrl: {REPO_URL}/blob/main/LICENSE\n"
        f"Copyright: Copyright (c) 2026 {PUBLISHER}\n"
        f"ShortDescription: {SHORT_DESC}\n"
        "Description: >-\n"
        "  TunnelScout is a cross-platform PySide6 desktop app that drives the official\n"
        "  Windscribe CLI to test servers, protocols, ports, ping, packet loss, and real\n"
        "  HTTPS throughput, ranking the most reliable routes for restricted networks.\n"
        "Moniker: tunnelscout\n"
        "Tags:\n"
        "  - vpn\n"
        "  - windscribe\n"
        "  - network\n"
        "  - diagnostics\n"
        "  - proxy\n"
        "  - tunnel\n"
        f"ReleaseNotesUrl: {REPO_URL}/releases/tag/v{version}\n"
        "ManifestType: defaultLocale\n"
        f"ManifestVersion: {WINGET_SCHEMA_VERSION}\n"
    )


def render_homebrew_cask(version: str, sha256_arm64: str, sha256_x64: str) -> str:
    return (
        'cask "tunnelscout" do\n'
        '  arch arm: "arm64", intel: "x64"\n'
        "\n"
        f'  version "{version}"\n'
        f'  sha256 arm:   "{sha256_arm64.lower()}",\n'
        f'         intel: "{sha256_x64.lower()}"\n'
        "\n"
        f'  url "{REPO_URL}/releases/download/v#{{version}}/TunnelScout-macos-#{{arch}}.dmg"\n'
        '  name "TunnelScout"\n'
        '  desc "Find the Windscribe servers, protocols, and speeds that actually work"\n'
        f'  homepage "{REPO_URL}"\n'
        "\n"
        "  livecheck do\n"
        "    url :url\n"
        "    strategy :github_latest\n"
        "  end\n"
        "\n"
        '  app "TunnelScout.app"\n'
        "\n"
        "  zap trash: [\n"
        '    "~/Library/Application Support/TunnelScout",\n'
        '    "~/Library/Preferences/com.ahmadadi.tunnelscout.plist",\n'
        "  ]\n"
        "\n"
        "  caveats <<~EOS\n"
        "    TunnelScout requires the official Windscribe desktop app (windscribe-cli).\n"
        "    Because this macOS bundle is currently ad-hoc signed, if Gatekeeper blocks launch run:\n"
        "      xattr -dr com.apple.quarantine /Applications/TunnelScout.app\n"
        "  EOS\n"
        "end\n"
    )


def render_aur_pkgbuild(version: str, sha256_x64: str, sha256_arm64: str) -> str:
    deps = " ".join(f"'{d}'" for d in ARCH_DEPENDS)
    return (
        f"# Maintainer: {PUBLISHER} <{REPO_URL}>\n"
        "pkgname=tunnelscout-bin\n"
        f"pkgver={version}\n"
        "pkgrel=1\n"
        f'pkgdesc="{SHORT_DESC}"\n'
        "arch=('x86_64' 'aarch64')\n"
        f'url="{REPO_URL}"\n'
        f"license=('{LICENSE_SPDX}')\n"
        f"depends=({deps})\n"
        "optdepends=('windscribe-v2-bin: official Windscribe desktop client and CLI')\n"
        "provides=('tunnelscout')\n"
        "conflicts=('tunnelscout')\n"
        "options=('!strip')\n"
        f'source_x86_64=("{REPO_URL}/releases/download/v${{pkgver}}/TunnelScout-linux-x64.deb")\n'
        f'source_aarch64=("{REPO_URL}/releases/download/v${{pkgver}}/TunnelScout-linux-arm64.deb")\n'
        f"sha256sums_x86_64=('{sha256_x64.lower()}')\n"
        f"sha256sums_aarch64=('{sha256_arm64.lower()}')\n"
        "\n"
        "package() {\n"
        '  local data_tar\n'
        '  data_tar=$(find "${srcdir}" -maxdepth 1 -name "data.tar.*" -print -quit)\n'
        '  bsdtar -xf "${data_tar}" -C "${pkgdir}"\n'
        '  chmod 755 "${pkgdir}/opt/tunnelscout/TunnelScout"\n'
        "}\n"
    )


def render_aur_srcinfo(version: str, sha256_x64: str, sha256_arm64: str) -> str:
    dep_lines = "\n".join(f"\tdepends = {d}" for d in ARCH_DEPENDS)
    return (
        "pkgbase = tunnelscout-bin\n"
        f"\tpkgdesc = {SHORT_DESC}\n"
        f"\tpkgver = {version}\n"
        "\tpkgrel = 1\n"
        f"\turl = {REPO_URL}\n"
        "\tarch = x86_64\n"
        "\tarch = aarch64\n"
        f"\tlicense = {LICENSE_SPDX}\n"
        f"{dep_lines}\n"
        "\toptdepends = windscribe-v2-bin: official Windscribe desktop client and CLI\n"
        "\tprovides = tunnelscout\n"
        "\tconflicts = tunnelscout\n"
        "\toptions = !strip\n"
        f"\tsource_x86_64 = {REPO_URL}/releases/download/v{version}/TunnelScout-linux-x64.deb\n"
        f"\tsha256sums_x86_64 = {sha256_x64.lower()}\n"
        f"\tsource_aarch64 = {REPO_URL}/releases/download/v{version}/TunnelScout-linux-arm64.deb\n"
        f"\tsha256sums_aarch64 = {sha256_arm64.lower()}\n"
        "\n"
        "pkgname = tunnelscout-bin\n"
    )


def build_outputs(version: str, sums: dict[str, str]) -> dict[Path, str]:
    required = (
        "TunnelScout-Setup-windows-x64.exe",
        "TunnelScout-macos-arm64.dmg",
        "TunnelScout-macos-x64.dmg",
        "TunnelScout-linux-x64.deb",
        "TunnelScout-linux-arm64.deb",
    )
    missing = [name for name in required if name not in sums]
    if missing:
        raise SystemExit(f"Missing required checksum entries: {', '.join(missing)}")

    product_code = read_inno_product_code()
    winget_dir = ROOT / "packaging" / "winget" / "manifests" / "a" / "Ah-madadi" / "TunnelScout" / version

    return {
        winget_dir / f"{PKG_ID}.yaml": render_winget_version(version),
        winget_dir / f"{PKG_ID}.installer.yaml": render_winget_installer(
            version, sums["TunnelScout-Setup-windows-x64.exe"], product_code
        ),
        winget_dir / f"{PKG_ID}.locale.en-US.yaml": render_winget_locale(version),
        ROOT / "packaging" / "homebrew" / "Casks" / "tunnelscout.rb": render_homebrew_cask(
            version, sums["TunnelScout-macos-arm64.dmg"], sums["TunnelScout-macos-x64.dmg"]
        ),
        ROOT / "packaging" / "aur" / "PKGBUILD": render_aur_pkgbuild(
            version, sums["TunnelScout-linux-x64.deb"], sums["TunnelScout-linux-arm64.deb"]
        ),
        ROOT / "packaging" / "aur" / ".SRCINFO": render_aur_srcinfo(
            version, sums["TunnelScout-linux-x64.deb"], sums["TunnelScout-linux-arm64.deb"]
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render or check TunnelScout distribution manifests.")
    parser.add_argument("--version", default="", help="Release version (defaults to APP_VERSION)")
    parser.add_argument("--checksums", type=Path, default=DEFAULT_CHECKSUMS, help="Path to SHA256SUMS.txt")
    parser.add_argument("--check", action="store_true", help="Verify manifests match without writing")
    args = parser.parse_args(argv)

    version = args.version or read_app_version()
    sums = parse_checksums(args.checksums)
    outputs = build_outputs(version, sums)

    if args.check:
        stale: list[str] = []
        for path, expected in outputs.items():
            rel = path.relative_to(ROOT).as_posix()
            if not path.is_file():
                stale.append(f"MISSING: {rel}")
            elif path.read_text(encoding="utf-8") != expected:
                stale.append(f"STALE:   {rel}")
        if stale:
            print("\n".join(stale), file=sys.stderr)
            return 1
        print(f"manifests ok ({len(outputs)} files for v{version})")
        return 0

    for path, content in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
        print(f"wrote {path.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
