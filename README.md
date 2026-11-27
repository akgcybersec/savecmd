# savecmd

[![PyPI](https://img.shields.io/pypi/v/savecmd.svg)](https://pypi.org/project/savecmd/)
[![Python](https://img.shields.io/pypi/pyversions/savecmd.svg)](https://pypi.org/project/savecmd/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Platform](https://img.shields.io/badge/platform-linux%20%7C%20macOS-lightgrey.svg)

Save shell commands you like and recall them later with a hotkey — from a
small, searchable terminal picker, organized into groups.

Pipe a command into `savecmd` (or press a hotkey) to save it; press **Ctrl-G**
to pop up a list, filter it, and drop the command straight onto your prompt.

- **Zero dependencies** — a single Python file, standard library only.
- **Keeps the command, not its output** — a shell hook saves the command line
  you actually ran, while its output still prints as normal.
- **Groups** — sort commands into `git`, `docker`, `recon`, whatever you like,
  and tab between them in the picker.
- **Portable** — export your whole library to JSON and import it on another box.

> Linux and macOS (the picker uses `curses`). Python 3.8+.

## Install

With [pipx](https://pipx.pypa.io) (recommended — works on Linux and macOS):

```bash
pipx install savecmd
```

Or, with no packaging at all, drop the single file on your `PATH`:

```bash
curl -o ~/.local/bin/savecmd https://raw.githubusercontent.com/akgcybersec/savecmd/main/savecmd.py
chmod +x ~/.local/bin/savecmd
```

The `curl` one-liner works today; `pipx install savecmd` works once the package
is published to PyPI. Snap, AUR and Homebrew recipes live in
[`packaging/`](packaging/) — see [PUBLISHING.md](PUBLISHING.md).

## Set up the hotkeys

Add one line to your shell rc file, then open a new terminal:

```bash
# ~/.zshrc
eval "$(savecmd --init zsh)"
```

```bash
# ~/.bashrc
eval "$(savecmd --init bash)"
```

This binds:

| Key | Action |
|-----|--------|
| **Ctrl-G** | open the picker; the chosen command is inserted at your cursor |
| **Alt-S** | save whatever is currently on the command line |

The zsh integration also adds a hook so that `some command | savecmd` saves
`some command` (not its output). On bash, pipe-saving isn't available — use
`savecmd "command"` or Alt-S instead.

## Saving

```bash
ls -la | grep txt | savecmd            # saves the command (zsh); output still prints
savecmd "git log --oneline | head"     # save a command given as an argument
savecmd -g git "git status -sb"        # save into the "git" group
```

`echo "literal text" | savecmd` saves the quoted text, not the `echo`.

## Recalling

Press **Ctrl-G**, or:

```bash
savecmd                 # open the picker, print the choice to stdout
savecmd -g recon        # open the picker on just one group
```

### Picker keys

| Key | Action | Key | Action |
|-----|--------|-----|--------|
| ↑ ↓ / j k | move | Tab / ← → | switch group |
| PgUp PgDn | page | `/` | filter (type to search) |
| g / G | top / bottom | `@name` | filter to a group |
| Enter | insert the command | m | move to a group |
| d | delete | ? | help |
| q / Esc | cancel | | |

## Managing

```bash
savecmd --list [-g GROUP]              # list everything, or one group
savecmd --groups                       # list groups and their sizes
savecmd --recent [N]                   # the N most recent (default 10)
savecmd --search QUERY [-g GROUP]      # search
savecmd --delete                       # delete one (or press d in the picker)
savecmd --rename-group OLD NEW         # rename a group (merges if NEW exists)
savecmd --clear                        # delete everything
```

### Groups

A group is created the moment you put a command in it — there's no separate
"create group" step. Save into one with `-g NAME`, or press `m` in the picker.
Names are normalized (`Web Recon` → `web-recon`). A group disappears when its
last command leaves it.

## Export / import

```bash
savecmd --export cmds.json             # back up the whole library as JSON
savecmd --export cmds.json -g ad       # export just one group
savecmd --import cmds.json             # merge a JSON export (keeps groups + counts)
savecmd --import cheatsheet.txt -g ad  # import a plain file, one command per line
```

Importing never creates duplicates, and a plain-text import without `-g`
leaves the groups of existing commands untouched.

## Storage

Everything lives in `~/.savecmd/pipes.json` — a plain JSON file you can read,
back up, or edit by hand. The directory is `0700` and the file `0600` (private
to you). Writes are atomic, so an interrupted save never corrupts the file; if
the file is ever found corrupt, it's moved aside to `pipes.corrupt` rather than
overwritten.

## Security

- **savecmd never executes your commands.** It only stores text and prints the
  one you pick, so your shell can insert it at the cursor — you review it and
  press Enter yourself. There is no `subprocess`, `eval`, `os.system`, or
  `shell=True` anywhere in the code.
- **Terminal-control bytes are stripped** (ESC, CR, bell, NUL and friends) when
  a command is saved or imported, and defanged again when the list is drawn, so
  a crafted entry can't inject escape sequences into your terminal. Tab and
  newline are kept, since they're valid in real commands.
- **Commands are length-capped** (8192 chars) and the store is capped at 1000
  entries, so a bad pipe or import can't bloat the file unboundedly.
- **Imports are treated as untrusted data**: non-string groups, bad use-counts
  and malformed records are coerced or skipped, never trusted blindly.
- The one place shell code is generated — `savecmd --init` — emits a fixed
  snippet with the executable path passed through `shlex.quote`.

## License

MIT — see [LICENSE](LICENSE).
