"""Unit tests for distribution manifests, AGPLv3/trademark files, SignPath policy, and spec pruning."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _manifest_version() -> str:
    cask = (ROOT / "packaging" / "homebrew" / "Casks" / "tunnelscout.rb").read_text(encoding="utf-8")
    match = re.search(r'^  version "([^"]+)"$', cask, re.MULTILINE)
    assert match is not None, "Could not parse version from Homebrew Cask"
    return match.group(1)


def test_render_manifests_check_passes():
    version = _manifest_version()
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "render_manifests.py"), "--version", version, "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_winget_manifests_match_inno_and_version():
    version = _manifest_version()
    winget_dir = ROOT / "packaging" / "winget" / "manifests" / "a" / "Ah-madadi" / "TunnelScout" / version
    version_yml = (winget_dir / "Ah-madadi.TunnelScout.yaml").read_text(encoding="utf-8")
    installer_yml = (winget_dir / "Ah-madadi.TunnelScout.installer.yaml").read_text(encoding="utf-8")
    locale_yml = (winget_dir / "Ah-madadi.TunnelScout.locale.en-US.yaml").read_text(encoding="utf-8")

    iss_text = (ROOT / "packaging" / "windows" / "TunnelScout.iss").read_text(encoding="utf-8")
    iss_match = re.search(r"^AppId=\{\{([^}]+)\}", iss_text, re.MULTILINE)
    assert iss_match is not None
    expected_code = f"{{{iss_match.group(1)}}}_is1"

    assert f"PackageVersion: {version}" in version_yml
    assert "ManifestVersion: 1.28.0" in version_yml
    assert "ManifestVersion: 1.28.0" in installer_yml
    assert "ManifestVersion: 1.28.0" in locale_yml
    assert f"ProductCode: '{expected_code}'" in installer_yml
    sha_match = re.search(r"InstallerSha256:\s*([A-F0-9]{64})", installer_yml)
    assert sha_match is not None
    assert "License: AGPL-3.0-or-later" in locale_yml
    assert "PrivacyUrl: https://github.com/Ah-madadi/TunnelScout/blob/main/PRIVACY.md" in locale_yml
    assert (ROOT / "PRIVACY.md").is_file()


def test_homebrew_cask_and_aur_consistency():
    version = _manifest_version()
    cask = (ROOT / "packaging" / "homebrew" / "Casks" / "tunnelscout.rb").read_text(encoding="utf-8")
    assert f'version "{version}"' in cask
    assert re.search(r'arm:\s*"[0-9a-f]{64}"', cask)
    assert re.search(r'intel:\s*"[0-9a-f]{64}"', cask)
    assert 'app "TunnelScout.app"' in cask

    pkgbuild = (ROOT / "packaging" / "aur" / "PKGBUILD").read_text(encoding="utf-8")
    srcinfo = (ROOT / "packaging" / "aur" / ".SRCINFO").read_text(encoding="utf-8")
    assert f"pkgver={version}" in pkgbuild
    assert f"pkgver = {version}" in srcinfo
    assert "options=('!strip')" in pkgbuild
    assert "license=('AGPL-3.0-or-later')" in pkgbuild
    assert "license = AGPL-3.0-or-later" in srcinfo
    x64_sum = re.search(r"sha256sums_x86_64=\('([0-9a-f]{64})'\)", pkgbuild)
    arm_sum = re.search(r"sha256sums_aarch64=\('([0-9a-f]{64})'\)", pkgbuild)
    assert x64_sum and f"sha256sums_x86_64 = {x64_sum.group(1)}" in srcinfo
    assert arm_sum and f"sha256sums_aarch64 = {arm_sum.group(1)}" in srcinfo


def test_license_trademark_signpath_and_spec_pruning():
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in license_text
    assert "Version 3, 19 November 2007" in license_text

    trademark_text = (ROOT / "TRADEMARK.md").read_text(encoding="utf-8")
    assert "TunnelScout" in trademark_text and "AGPL-3.0-or-later" in trademark_text

    policy_text = (ROOT / "docs" / "CODE_SIGNING_POLICY.md").read_text(encoding="utf-8")
    assert "SignPath.io" in policy_text and "SignPath Foundation" in policy_text
    assert "AGPL-3.0-or-later" in policy_text
    assert "MFA/2FA" in policy_text and "GET /advisory" in policy_text and "windscribe-cli" in policy_text

    spec_text = (ROOT / "packaging" / "pyinstaller" / "TunnelScout.spec").read_text(encoding="utf-8")
    assert 'elif SYS == "Darwin":' in spec_text and "tunnelscout.icns" in spec_text
    assert "VSVersionInfo" in spec_text and "version=version_info" in spec_text
    for needle in ('"qtpdf"', '"qtqml"', '"qtquick"', '"qtprintsupport"'):
        assert needle in spec_text
