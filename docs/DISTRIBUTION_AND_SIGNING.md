# Distribution & Free Code Signing Guide (Winget / Homebrew / AUR / SignPath)

این راهنما مراحل عملی انتشار رسمی TunnelScout روی **Winget**، **Homebrew Tap**، **AUR** و دریافت **امضای کد رایگان ویندوز از SignPath Foundation** را توضیح می‌دهد.

---

## 1. Free Windows Code Signing (SignPath Foundation)

### Prerequisites (already satisfied by this repo)
- Pure OSI-approved license: **`AGPL-3.0-or-later`** ([LICENSE](../LICENSE)) — no commercial dual-licensing.
- Public Code Signing Policy page: [docs/CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md) (linked from `README.md`).
- Public GitHub repository built exclusively via GitHub Actions: `.github/workflows/build.yml`.

### Step-by-step Application
1. Push the current changes (`LICENSE`, `TRADEMARK.md`, `docs/CODE_SIGNING_POLICY.md`, updated `README.md`) to `main`.
2. Apply at **https://signpath.org/apply** (select Open Source project, enter `https://github.com/Ah-madadi/TunnelScout` and link `https://github.com/Ah-madadi/TunnelScout/blob/main/docs/CODE_SIGNING_POLICY.md`).
3. Once approved, inside SignPath Dashboard:
   - Connect the GitHub App to `Ah-madadi/TunnelScout`.
   - Create a project (e.g. slug: `tunnelscout`) and a release signing policy (`release-signing`).
   - Add two artifact configurations:
     - `windows-exe` (signs `TunnelScout.exe` inside the ZIP/bundle)
     - `windows-installer` (signs `TunnelScout-Setup-windows-x64.exe`)
4. Add these **GitHub Repository Secrets**:
   - `SIGNPATH_API_TOKEN`
   - `SIGNPATH_ORGANIZATION_ID`
   - `SIGNPATH_PROJECT_SLUG`
   - `SIGNPATH_SIGNING_POLICY_SLUG`
5. After approval, add this step to the `build` job of `.github/workflows/build.yml` right after generating the Windows installer (only runs on release tags):

```yaml
      - name: Sign Windows installer via SignPath Foundation
        if: runner.os == 'Windows' && startsWith(github.ref, 'refs/tags/v2.')
        uses: SignPath/github-action-submit-signing-request@v2
        with:
          api-token: '${{ secrets.SIGNPATH_API_TOKEN }}'
          organization-id: '${{ secrets.SIGNPATH_ORGANIZATION_ID }}'
          project-slug: '${{ secrets.SIGNPATH_PROJECT_SLUG }}'
          signing-policy-slug: '${{ secrets.SIGNPATH_SIGNING_POLICY_SLUG }}'
          github-artifact-id: '${{ steps.upload_unsigned.outputs.artifact-id }}'
          wait-for-completion: true
          output-artifact-directory: 'signed-artifacts'
```

*(Note: verify `artifact-configuration-slug` and `upload-artifact` step IDs against the latest `SignPath/github-action-submit-signing-request@v2` README when enabling.)*

---

## 2. Winget (`microsoft/winget-pkgs`)

Manifests are generated under:
`packaging/winget/manifests/a/Ah-madadi/TunnelScout/<version>/`

### Validate locally (Windows)
```powershell
winget validate --manifest packaging\winget\manifests\a\Ah-madadi\TunnelScout\2.0.0
```

### Submit PR to `microsoft/winget-pkgs`
**Option A — `wingetcreate` (recommended):**
```powershell
winget install Microsoft.WingetCreate
wingetcreate submit packaging\winget\manifests\a\Ah-madadi\TunnelScout\2.0.0
```

**Option B — Manual fork PR:**
1. Fork `https://github.com/microsoft/winget-pkgs`.
2. Copy `packaging/winget/manifests/a/Ah-madadi/TunnelScout/<version>/` into `manifests/a/Ah-madadi/TunnelScout/<version>/` in the fork.
3. Open a PR titled `New package: Ah-madadi.TunnelScout version 2.0.0` (or `New version: ...` for updates).

---

## 3. Homebrew Cask Tap (`Ah-madadi/homebrew-tap`)

Because official `homebrew-cask` requires repository notability (typically 75+ GitHub stars), publish a dedicated tap so macOS users can install immediately:

1. Create a public GitHub repo named **`Ah-madadi/homebrew-tap`**.
2. Copy `packaging/homebrew/Casks/tunnelscout.rb` to `Casks/tunnelscout.rb` in that repo and push.
3. Users install and upgrade via:
   ```bash
   brew install --cask Ah-madadi/tap/tunnelscout
   ```
4. For future releases, update `Casks/tunnelscout.rb` from the output of `tools/render_manifests.py`.

---

## 4. AUR (`tunnelscout-bin` for Arch Linux)

1. Create an account on **https://aur.archlinux.org/** and add your SSH public key.
2. Clone the empty package repository:
   ```bash
   git clone ssh://aur@aur.archlinux.org/tunnelscout-bin.git
   cd tunnelscout-bin
   ```
3. Copy `packaging/aur/PKGBUILD` and `packaging/aur/.SRCINFO` into the repo.
4. Commit and push:
   ```bash
   git add PKGBUILD .SRCINFO
   git commit -m "Initial upload: tunnelscout-bin 2.0.0"
   git push origin master
   ```
5. Arch users install via `yay -S tunnelscout-bin` or `paru -S tunnelscout-bin`.

---

## 5. Updating Manifests on Future Releases (`v2.0.1+`)

After a new GitHub Release tag finishes building on all 5 platforms, download its `SHA256SUMS.txt` into `packaging/SHA256SUMS.txt` and run:

```bash
python tools/render_manifests.py --version 2.0.1 --checksums packaging/SHA256SUMS.txt
python tools/render_manifests.py --version 2.0.1 --checksums packaging/SHA256SUMS.txt --check
```

Note: When tagging a release after changing `packaging/pyinstaller/TunnelScout.spec`, `build_dmg.sh`, `build_deb.sh`, or `build_appimage.sh` (e.g. `v2.0.1`), remember to bump `APP_VERSION` in `src/tunnelscout/__init__.py` and `pyproject.toml` first so all manifests stay in sync.
