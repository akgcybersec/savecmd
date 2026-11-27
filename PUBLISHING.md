# Publishing savecmd

Step-by-step for getting savecmd into the places people install from. Do them
in this order; each is independent after PyPI.

## 0. Tag a release

```bash
git tag v1.0.0
git push origin v1.0.0
```

Then on GitHub: **Releases → Draft a new release → pick tag v1.0.0 → Publish**.
This gives you a downloadable source tarball at
`https://github.com/akgcybersec/savecmd/archive/refs/tags/v1.0.0.tar.gz`, which
the Homebrew and AUR recipes point at.

## 1. PyPI — the main channel (`pipx install savecmd`)

Reaches every Linux distro and macOS. Two ways:

### Option A — automated (recommended): Trusted Publishing

No tokens to manage. The included workflow `.github/workflows/publish.yml`
publishes automatically whenever you push a `v*` tag.

One-time setup on PyPI:
1. Register/log in at <https://pypi.org>.
2. **Account settings → Publishing → Add a pending publisher**:
   - PyPI project name: `savecmd`
   - Owner: `akgcybersec`  ·  Repository: `savecmd`
   - Workflow name: `publish.yml`  ·  Environment: `pypi`
3. Push a tag (step 0) — the Action builds and uploads.

### Option B — manual, from your machine

```bash
python3 -m pip install --upgrade build twine
python3 -m build
python3 -m twine upload dist/*     # prompts for a PyPI API token
```

Create the token at **PyPI → Account → API tokens**. After this, anyone can:

```bash
pipx install savecmd
```

## 2. Snap — Ubuntu Software store listing

Gives you a GUI listing in the Ubuntu store. `packaging/snapcraft.yaml` is ready.

```bash
sudo snap install snapcraft --classic
cp packaging/snapcraft.yaml snapcraft.yaml      # snapcraft expects it at the root
snapcraft                                        # builds savecmd_1.0.0_amd64.snap
snapcraft login
snapcraft register savecmd                       # claim the name
snapcraft upload --release=stable savecmd_*.snap
```

Note: the snap uses **classic confinement** (savecmd stores data in the dotfile
dir `~/.savecmd` and integrates with your shell), so the Snap Store team must
approve it before public release — request it in the upload's review thread or
at <https://forum.snapcraft.io> under "store-requests".

## 3. AUR — Arch/Manjaro (`yay -S savecmd`)

`packaging/PKGBUILD` is ready. After tagging the release:

```bash
# fill in the real checksum first
curl -L https://github.com/akgcybersec/savecmd/archive/refs/tags/v1.0.0.tar.gz | sha256sum
# edit packaging/PKGBUILD: replace sha256sums=('SKIP') with that value

git clone ssh://aur@aur.archlinux.org/savecmd.git aur-savecmd
cp packaging/PKGBUILD aur-savecmd/
cd aur-savecmd
makepkg --printsrcinfo > .SRCINFO
git add PKGBUILD .SRCINFO
git commit -m "savecmd 1.0.0"
git push
```

(Needs an AUR account with your SSH key added.)

## 4. Homebrew — Linux + macOS (`brew install`)

Hosted in a personal tap. `packaging/savecmd.rb` is ready.

1. Create a GitHub repo named **`homebrew-savecmd`**.
2. Add the formula at `Formula/savecmd.rb` (fill in the tarball `sha256` — see
   the comment at the top of the file).
3. Users install with:

```bash
brew install akgcybersec/savecmd/savecmd
```

## 5. Ubuntu PPA / official apt — later

A Launchpad PPA (`apt install` on Ubuntu) needs full Debian packaging and a
Launchpad account; the official Ubuntu/Debian archive additionally needs a
Debian maintainer to sponsor the package. Worth doing only once the tool has
real users — PyPI already serves Ubuntu users via `pipx` in the meantime.

## Releasing a new version

1. Bump `version` in `pyproject.toml`, `packaging/snapcraft.yaml`,
   `packaging/PKGBUILD` (`pkgver`), `packaging/savecmd.rb` (`url`), and
   `__version__` in `savecmd.py`.
2. Commit, then `git tag vX.Y.Z && git push origin vX.Y.Z`.
3. PyPI publishes via the Action; update the Snap/AUR/Homebrew recipes and their
   checksums.
