# Distribution & Free Code Signing Guide (Winget / Homebrew / AUR / SignPath)

این راهنما مراحل عملی انتشار رسمی TunnelScout روی **Winget**، **Homebrew Tap**، **AUR** و دریافت **امضای کد رایگان ویندوز از SignPath Foundation** را توضیح می‌دهد.

---

## 1. Free Windows Code Signing (SignPath Foundation)

### Prerequisites (already satisfied by this repo)
- Pure OSI-approved license: **`AGPL-3.0-or-later`** ([LICENSE](../LICENSE)) — no commercial dual-licensing.
- Public Code Signing Policy page: [docs/CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md) (linked from `README.md`).
- Public GitHub repository built exclusively via GitHub Actions: `.github/workflows/build.yml`.

### Current Status (SignPath Foundation)
- All technical, license, and policy prerequisites are satisfied (`AGPL-3.0-or-later`, public `CODE_SIGNING_POLICY.md`, MFA/2FA enabled on `Ah-madadi`, GitHub Actions-only builds).
- The initial SignPath Foundation application was reviewed and not yet approved purely due to early-stage public visibility signals (stars, forks, contributors, external references).
- Re-apply at **https://signpath.org/apply** after establishing broader distribution and community adoption (Winget, Homebrew Tap, AUR, external discussions/articles).
- The opt-in signing workflow step is already wired into `.github/workflows/build.yml` behind `vars.ENABLE_SIGNPATH == 'true'` so normal releases remain green until approved.

### Step-by-step Activation (Once Approved)
1. Inside SignPath Dashboard:
   - Connect the GitHub App to `Ah-madadi/TunnelScout`.
   - Create a project (e.g. slug: `tunnelscout`) and a release signing policy (`release-signing`).
   - Add artifact configuration(s) (default slug expected by workflow: `windows-installer`, overridable via `SIGNPATH_ARTIFACT_CONFIG_SLUG`).
2. Add these **GitHub Repository Secrets**:
   - `SIGNPATH_API_TOKEN`
   - `SIGNPATH_ORGANIZATION_ID`
   - `SIGNPATH_PROJECT_SLUG`
   - `SIGNPATH_SIGNING_POLICY_SLUG`
3. Set the **GitHub Repository Variable** `ENABLE_SIGNPATH` = `true` to enable signing on future `v2.*` release tags (no workflow edits needed).

---

## 2. Winget (`microsoft/winget-pkgs`)

Manifests are generated under:
`packaging/winget/manifests/a/Ah-madadi/TunnelScout/<version>/`

### Validate locally (Windows)
```powershell
winget validate --manifest packaging\winget\manifests\a\Ah-madadi\TunnelScout\2.0.8
```

### Submit PR to `microsoft/winget-pkgs`
**Option A — `wingetcreate` (recommended):**
```powershell
winget install Microsoft.WingetCreate
wingetcreate submit packaging\winget\manifests\a\Ah-madadi\TunnelScout\2.0.8
```

**Option B — Manual fork PR:**
1. Fork `https://github.com/microsoft/winget-pkgs`.
2. Copy `packaging/winget/manifests/a/Ah-madadi/TunnelScout/<version>/` into `manifests/a/Ah-madadi/TunnelScout/<version>/` in the fork.
3. Open a PR titled `New package: Ah-madadi.TunnelScout version 2.0.8` (or `New version: ...` for updates).

> **Current status:** Manifests are synced through **`2.0.8`**; initial submission PR `microsoft/winget-pkgs#516761` (`2.0.3`) is open/pending.

---

## 3. Homebrew Cask Tap (`Ah-madadi/homebrew-tap`) — Live

Because official `homebrew-cask` requires repository notability (typically 75+ GitHub stars), TunnelScout publishes a dedicated tap (currently synced to **`v2.0.8`**):

1. Repository: **`https://github.com/Ah-madadi/homebrew-tap`** (`Casks/tunnelscout.rb`).
2. Users install and upgrade via:
   ```bash
   brew install --cask Ah-madadi/tap/tunnelscout
   ```
3. For future releases, update `Casks/tunnelscout.rb` from the output of `tools/render_manifests.py`.

---

## 4. AUR (`tunnelscout-bin` for Arch Linux)

> **Current status:** `packaging/aur/PKGBUILD` and `.SRCINFO` are synced through **`2.0.8`**. Initial upload is pending Arch Linux reopening new AUR account registration.

1. Create an account on **https://aur.archlinux.org/** (once registration reopens) and add your SSH public key.
2. Clone the empty package repository:
   ```bash
   git clone ssh://aur@aur.archlinux.org/tunnelscout-bin.git
   cd tunnelscout-bin
   ```
3. Copy `packaging/aur/PKGBUILD` and `packaging/aur/.SRCINFO` into the repo.
4. Commit and push:
   ```bash
   git add PKGBUILD .SRCINFO
   git commit -m "Initial upload: tunnelscout-bin 2.0.8"
   git push origin master
   ```
5. Arch users install via `yay -S tunnelscout-bin` or `paru -S tunnelscout-bin`.

---

## 5. Updating Manifests on Future Releases (`v2.0.9+`)

After a new GitHub Release tag finishes building on all 5 platforms, download its `SHA256SUMS.txt` into `packaging/SHA256SUMS.txt` and run:

```bash
python tools/render_manifests.py --version 2.0.8 --checksums packaging/SHA256SUMS.txt
python tools/render_manifests.py --version 2.0.8 --checksums packaging/SHA256SUMS.txt --check
```

Note: When tagging a release after changing `packaging/pyinstaller/TunnelScout.spec`, `build_dmg.sh`, `build_deb.sh`, or `build_appimage.sh`, remember to bump `APP_VERSION` in `src/tunnelscout/__init__.py` and `pyproject.toml` first so all manifests stay in sync.
