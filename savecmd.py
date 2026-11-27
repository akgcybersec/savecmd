#!/usr/bin/env python3
"""
savecmd - save shell commands you like, recall them later with a hotkey.

Setup (once), add to ~/.zshrc:
    eval "$(savecmd --init zsh)"          # bash: eval "$(savecmd --init bash)"

Saving:
    <any command> | savecmd              save the command itself (zsh hook),
                                         its output still prints as normal
    <any command> | savecmd -g net       ...into the group "net"
    savecmd "ls -la | grep txt"          save a command given as an argument
    savecmd -g git "git log --oneline"   ...into a group
    Alt-S                                save whatever is on the command line

Recalling:
    Ctrl-G                               open the picker, Enter inserts the
                                         command at the cursor
    savecmd                              open the picker, print the choice
    savecmd -g pentest                   open the picker on one group

Managing:
    savecmd --list [-g GROUP]            list saved commands, by group
    savecmd --groups                     list groups and their sizes
    savecmd --rename-group OLD NEW       rename a group (merges if NEW exists)
    savecmd --recent [N] [-g GROUP]      show the N most recent (default 10)
    savecmd --search QUERY [-g GROUP]    search saved commands
    savecmd --delete                     delete one (or press d in the picker)
    savecmd --clear                      delete everything
    savecmd --export [FILE] [-g GROUP]   export to FILE (or stdout) as JSON
    savecmd --import FILE [-g GROUP]     merge in a JSON export, or a plain
                                         file of one command per line

Picker keys:
    ↑/↓ j/k     move              Tab / ←→    switch group
    /           filter            @name       filter to a group (in search)
    Enter       select            m           move to a group
    d           delete            ?           help
    q / Esc     cancel

Storage: ~/.savecmd/pipes.json
"""

import argparse
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

__version__ = "1.0.0"

STORAGE_DIR = Path.home() / ".savecmd"
STORAGE_FILE = STORAGE_DIR / "pipes.json"
MAX_ENTRIES = 1000
ALL = "all"
UNGROUPED = "ungrouped"

# Set by the zsh preexec hook from --init: the full command line being run.
LINE_ENV = "SAVECMD_LINE"

# savecmd never executes stored text — it only stores it and prints it for the
# shell to insert, which you then review before pressing Enter. But a saved
# command can still carry terminal-control bytes (ESC, CR, bell, NUL) that
# corrupt the screen when the list is drawn, so we strip those on the way in
# and defang them again on the way out. Tab and newline are kept: they are
# legitimate in a shell command (heredocs, multi-line loops).
MAX_CMD_LEN = 8192
_CTRL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def clean_command(s):
    """Strip terminal-control characters a shell command should never contain."""
    return _CTRL_CHARS.sub("", s)


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def load_pipes():
    try:
        data = json.loads(STORAGE_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except OSError as e:
        print(f"savecmd: cannot read {STORAGE_FILE}: {e}", file=sys.stderr)
        return []
    except json.JSONDecodeError as e:
        # Don't silently return [] — the next save would overwrite a file that
        # may still be hand-recoverable. Set it aside instead of losing it.
        backup = STORAGE_FILE.with_suffix(".corrupt")
        try:
            os.replace(STORAGE_FILE, backup)
            print(f"savecmd: {STORAGE_FILE} was corrupt; kept a copy at {backup}",
                  file=sys.stderr)
        except OSError:
            print(f"savecmd: {STORAGE_FILE} is corrupt ({e})", file=sys.stderr)
        return []
    if not isinstance(data, list):
        return []
    return [p for p in data if isinstance(p, dict) and isinstance(p.get("pipe"), str)]


def save_pipes(pipes):
    """Write atomically and privately: a crash never leaves a half-written
    store, and other users on the box can't read your saved commands."""
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(STORAGE_DIR, 0o700)
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(dir=STORAGE_DIR, prefix=".pipes.", suffix=".json")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(pipes, f, indent=2, ensure_ascii=False)
        os.replace(tmp, STORAGE_FILE)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def norm_group(name):
    """'Web Recon ' -> 'web-recon'; empty/'ungrouped'/non-string -> None."""
    if not isinstance(name, str):
        return None
    name = re.sub(r"\s+", "-", clean_command(name).strip().lower())
    return None if name in ("", UNGROUPED, ALL) else name


def group_of(entry):
    return entry.get("group") or UNGROUPED


def set_group(entry, group):
    group = norm_group(group)
    if group:
        entry["group"] = group
    else:
        entry.pop("group", None)


def all_groups(pipes):
    """Named groups alphabetically, 'ungrouped' last if anything is in it."""
    named = sorted({p["group"] for p in pipes if p.get("group")})
    if any(not p.get("group") for p in pipes):
        named.append(UNGROUPED)
    return named


def in_group(pipes, group):
    if group in (None, ALL):
        return list(pipes)
    return [p for p in pipes if group_of(p) == group]


def add_pipe(pipe, quiet=False, group=None):
    """Save a command. Re-saving moves it to the top; keeps its group and
    use count unless a new group is given."""
    pipe = clean_command(pipe).strip()
    if not pipe:
        print("savecmd: nothing to save", file=sys.stderr)
        return 1
    if len(pipe) > MAX_CMD_LEN:
        print(f"savecmd: command too long ({len(pipe)} chars > {MAX_CMD_LEN}), "
              "not saved", file=sys.stderr)
        return 1

    pipes = load_pipes()
    old = next((p for p in pipes if p["pipe"] == pipe), None)
    pipes = [p for p in pipes if p["pipe"] != pipe]
    entry = {
        "pipe": pipe,
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "used_count": old.get("used_count", 0) if old else 0,
    }
    set_group(entry, group if group is not None else (old or {}).get("group"))
    pipes.insert(0, entry)
    save_pipes(pipes[:MAX_ENTRIES])
    if not quiet:
        where = f" [{entry['group']}]" if entry.get("group") else ""
        print(f"savecmd: saved{where}: {one_line(pipe)}", file=sys.stderr)
    return 0


def mark_used(pipes, entry):
    count = entry.get("used_count", 0)
    entry["used_count"] = (count if isinstance(count, int) and count >= 0 else 0) + 1
    pipes.remove(entry)
    pipes.insert(0, entry)
    save_pipes(pipes)


def one_line(s):
    """Collapse to a single safe line for display (defangs any control bytes)."""
    return _CTRL_CHARS.sub("", s).replace("\n", " ⏎ ").replace("\t", " ")


# ---------------------------------------------------------------------------
# `cmd | savecmd`: recover the command from the shell hook
# ---------------------------------------------------------------------------

# "...  | savecmd [args]" at the end of the line (also "|&", path to savecmd)
_TRAILING_SAVECMD = re.compile(r"\|&?\s*(?:\S*/)?savecmd(?:\.py)?(?:\s[^|]*)?\s*$")
_LITERAL_PRODUCERS = ("echo ", "printf ", "cat <<", "cat<<")


def command_from_shell_line():
    """
    Return the upstream command if the current shell line is `X | savecmd`,
    or None if we can't tell (hook not installed, or run from a script).
    """
    line = os.environ.get(LINE_ENV, "").strip()
    m = _TRAILING_SAVECMD.search(line)
    if not m:
        return None
    upstream = line[: m.start()].strip()
    # `echo "ls | grep foo" | savecmd` means "save this text", not "save echo".
    # But `printf ... | sort | savecmd` is a real pipeline worth saving.
    if upstream.startswith(_LITERAL_PRODUCERS) and _is_single_command(upstream):
        return None
    return upstream or None


def _is_single_command(cmd):
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        return not any(set(tok) <= set("|&;") for tok in lex)
    except ValueError:
        return False


def save_from_stdin(group=None):
    upstream = command_from_shell_line()
    if upstream is not None:
        # Save first, then pass the output through so the command still
        # behaves normally (works for long-running commands too).
        rc = add_pipe(upstream, group=group)
        try:
            shutil.copyfileobj(sys.stdin.buffer, sys.stdout.buffer)
            sys.stdout.flush()
        except (BrokenPipeError, KeyboardInterrupt):
            pass
        return rc

    data = sys.stdin.read().strip()
    if not data:
        print("savecmd: nothing on stdin to save", file=sys.stderr)
        return 1
    if data.count("\n") >= 20 or len(data) > 4000:
        print(
            "savecmd: stdin looks like command output, not a command.\n"
            "  To save a command by piping it (`cmd | savecmd`), enable the hook:\n"
            "    eval \"$(savecmd --init zsh)\"   # in ~/.zshrc\n"
            '  Or pass it as an argument: savecmd "cmd"',
            file=sys.stderr,
        )
        return 1
    return add_pipe(data, group=group)


# ---------------------------------------------------------------------------
# Picker (curses, drawn on /dev/tty so it works inside $(...))
# ---------------------------------------------------------------------------

HELP_LINES = [
    "savecmd picker",
    "",
    "  ↑ ↓  j k        move",
    "  PgUp PgDn       page",
    "  g G             top / bottom",
    "  Tab ← →         switch group  (Shift-Tab goes back)",
    "  /               filter (Enter selects; Esc keeps filter, Esc again clears)",
    "  /@net ssh       filter to group 'net', then by 'ssh'",
    "  Enter           insert the command",
    "  m               move the command to a group (Tab completes)",
    "  d               delete the highlighted command",
    "  q  Esc          cancel",
    "",
    "  press any key to go back",
]


def pick_pipe(group=None):
    """Show the picker; print the chosen command to stdout. 0 = chosen."""
    pipes = load_pipes()
    if not pipes:
        print(
            "savecmd: nothing saved yet. Try:  ls -la | savecmd",
            file=sys.stderr,
        )
        return 1
    group = norm_group(group) or (UNGROUPED if group == UNGROUPED else None)

    try:
        import curses  # noqa: F401
        tty_ok = os.path.exists("/dev/tty")
    except ImportError:
        tty_ok = False

    if tty_ok:
        try:
            choice, changed = _run_on_tty(lambda scr: _picker(scr, pipes, group))
        except OSError:
            # no controlling terminal
            choice, changed = _simple_menu(in_group(pipes, group)), False
    else:
        choice, changed = _simple_menu(in_group(pipes, group)), False

    if choice is None:
        if changed:
            save_pipes(pipes)
        return 1

    mark_used(pipes, choice)
    out = choice["pipe"]
    sys.stdout.write(out + ("\n" if sys.stdout.isatty() else ""))
    sys.stdout.flush()
    return 0


def _run_on_tty(fn):
    """
    Run a curses app on /dev/tty even when stdout is captured by $(...).
    curses always uses fds 0/1, so temporarily point them at the terminal.
    """
    import curses

    os.environ.setdefault("ESCDELAY", "25")  # make Esc respond instantly
    tty_fd = os.open("/dev/tty", os.O_RDWR)
    sys.stdout.flush()
    saved_in, saved_out = os.dup(0), os.dup(1)
    try:
        os.dup2(tty_fd, 0)
        os.dup2(tty_fd, 1)
        return curses.wrapper(fn)
    finally:
        os.dup2(saved_in, 0)
        os.dup2(saved_out, 1)
        for fd in (saved_in, saved_out, tty_fd):
            os.close(fd)


def _split_query(query):
    """'@pen nmap' -> ('pen', 'nmap'); 'nmap' -> (None, 'nmap')."""
    q = query.lower().lstrip()
    if q.startswith("@"):
        head, _, rest = q[1:].partition(" ")
        return head, rest.strip()
    return None, q.strip()


def _picker(stdscr, pipes, start_group=None):
    """Returns (selected entry or None, whether pipes was modified)."""
    import curses

    try:
        curses.curs_set(0)
    except curses.error:
        pass
    stdscr.keypad(True)

    sel_attr = curses.A_REVERSE
    accent = curses.A_BOLD
    dim = curses.A_DIM
    tag_attr = curses.A_DIM
    if curses.has_colors():
        try:
            curses.start_color()
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_CYAN)
            curses.init_pair(2, curses.COLOR_CYAN, -1)
            curses.init_pair(3, curses.COLOR_YELLOW, -1)
            sel_attr = curses.color_pair(1) | curses.A_BOLD
            accent = curses.color_pair(2) | curses.A_BOLD
            tag_attr = curses.color_pair(3)
        except curses.error:
            pass

    query = ""
    searching = False
    show_help = False
    confirm_delete = False
    moving = False
    move_buf = ""
    msg = ""
    changed = False
    cur = 0
    top = 0
    tab_name = start_group or ALL

    def put(y, x, text, attr=0):
        h, w = stdscr.getmaxyx()
        if 0 <= y < h and 0 <= x < w:
            try:
                stdscr.addnstr(y, x, text, w - x - (1 if y == h - 1 else 0), attr)
            except curses.error:
                pass

    while True:
        tabs = [ALL] + all_groups(pipes)
        if tab_name not in tabs:
            tab_name = ALL
        tab = tabs.index(tab_name)

        qgroup, qtext = _split_query(query)
        view = in_group(pipes, tab_name)
        if qgroup is not None:
            view = [p for p in view if group_of(p).startswith(qgroup)]
        if qtext:
            view = [p for p in view
                    if qtext in p["pipe"].lower() or qtext in group_of(p)]

        h, w = stdscr.getmaxyx()
        rows = max(1, h - 4)
        cur = max(0, min(cur, len(view) - 1))
        if cur < top:
            top = cur
        elif cur >= top + rows:
            top = cur - rows + 1
        top = max(0, min(top, max(0, len(view) - rows)))

        # ---- draw ----
        stdscr.erase()
        put(0, 0, " savecmd ", sel_attr)
        put(0, 10, f"{len(view)} shown · {len(pipes)} saved", dim)

        # group tab bar; scroll it so the active tab is always visible
        labels = [f" {t} {len(in_group(pipes, t))} " for t in tabs]
        first = 0
        while sum(len(l) + 1 for l in labels[first: tab + 1]) > w - 1 and first < tab:
            first += 1
        x = 0
        if first:
            put(1, 0, "‹", dim)
            x = 1
        for i in range(first, len(tabs)):
            if x >= w - 1:
                break
            put(1, x, labels[i], sel_attr if i == tab else dim)
            x += len(labels[i]) + 1
        put(2, 0, "─" * w, dim)

        show_tags = tab_name == ALL
        if show_help:
            for i, line in enumerate(HELP_LINES[:rows]):
                put(3 + i, 2, line, accent if i == 0 else 0)
        elif not view:
            put(3, 2, "no matches" if (query or tab_name != ALL) else "empty", dim)
        else:
            num_w = len(str(len(view)))
            for row, entry in enumerate(view[top: top + rows]):
                i = top + row
                uses = entry.get("used_count", 0)
                tag = f"{entry['group']} " if show_tags and entry.get("group") else ""
                tail = f" {uses}×" if uses else ""
                text = one_line(entry["pipe"])
                prefix = f"{'❯' if i == cur else ' '} {i + 1:>{num_w}}  "
                room = w - len(prefix) - len(tag) - len(tail) - 1
                if len(text) > room:
                    text = text[: max(0, room - 1)] + "…"
                y = 3 + row
                if i == cur:
                    put(y, 0, (prefix + tag + text).ljust(w - len(tail)) + tail, sel_attr)
                else:
                    put(y, 0, prefix)
                    put(y, len(prefix), tag, tag_attr)
                    put(y, len(prefix) + len(tag), text)
                    put(y, w - len(tail) - 1, tail, dim)

        if moving:
            now = group_of(view[cur]) if view else UNGROUPED
            put(h - 1, 0, " move to group: ", sel_attr)
            put(h - 1, 16, move_buf + "▏", accent)
            put(h - 1, 18 + len(move_buf),
                f"(now: {now} · Tab completes · Enter saves · empty = ungrouped · Esc cancels)", dim)
        elif confirm_delete and view:
            put(h - 1, 0, f" delete '{one_line(view[cur]['pipe'])[:40]}'? y/n ", sel_attr)
        elif msg:
            put(h - 1, 0, " " + msg, accent)
        elif searching or query:
            put(h - 1, 0, "/", accent)
            put(h - 1, 1, query + ("▏" if searching else ""))
        else:
            put(h - 1, 0, " enter select · tab group · / filter · m move · d delete · ? help · q quit", dim)
        stdscr.refresh()
        msg = ""

        # ---- input ----
        try:
            ch = stdscr.get_wch()
        except KeyboardInterrupt:
            return None, changed
        except curses.error:
            continue
        key = ch if isinstance(ch, int) else ord(ch) if len(ch) == 1 else -1
        text_ch = ch if isinstance(ch, str) else None

        if key == curses.KEY_RESIZE:
            continue
        if show_help:
            show_help = False
            continue
        if confirm_delete:
            confirm_delete = False
            if text_ch in ("y", "Y") and view:
                pipes.remove(view[cur])
                changed = True
                save_pipes(pipes)
                if not pipes:
                    return None, changed
            continue
        if moving:
            if key in (curses.KEY_ENTER, 10, 13):
                moving = False
                if view:
                    entry = view[cur]
                    set_group(entry, move_buf)
                    changed = True
                    save_pipes(pipes)
                    msg = f"moved to {group_of(entry)}"
            elif key == 27:
                moving = False
            elif key == 9:  # Tab: complete to an existing group
                hits = [g for g in all_groups(pipes)
                        if g != UNGROUPED and g.startswith(move_buf.lower())]
                if hits:
                    move_buf = hits[(hits.index(move_buf) + 1) % len(hits)] \
                        if move_buf in hits else hits[0]
            elif key in (curses.KEY_BACKSPACE, 127, 8):
                move_buf = move_buf[:-1]
            elif key == 21:
                move_buf = ""
            elif text_ch and text_ch.isprintable():
                move_buf += text_ch
            continue

        # keys that work in both normal and search mode
        if key in (curses.KEY_ENTER, 10, 13):
            return (view[cur] if view else None), changed
        if key in (curses.KEY_UP, 16):          # ↑, Ctrl-P
            cur -= 1
            continue
        if key in (curses.KEY_DOWN, 14):        # ↓, Ctrl-N
            cur += 1
            continue
        if key == curses.KEY_PPAGE:
            cur -= rows
            continue
        if key == curses.KEY_NPAGE:
            cur += rows
            continue
        if key in (9, curses.KEY_RIGHT):        # Tab, →
            tab_name, cur, top = tabs[(tab + 1) % len(tabs)], 0, 0
            continue
        if key in (curses.KEY_BTAB, curses.KEY_LEFT):  # Shift-Tab, ←
            tab_name, cur, top = tabs[(tab - 1) % len(tabs)], 0, 0
            continue

        if searching:
            if key == 27:                       # Esc: stop typing, keep filter
                searching = False               # (Esc again clears it)
            elif key in (curses.KEY_BACKSPACE, 127, 8):
                if query:
                    query, cur = query[:-1], 0
                else:
                    searching = False
            elif key == 21:                     # Ctrl-U
                query, cur = "", 0
            elif text_ch and text_ch.isprintable():
                query, cur = query + text_ch, 0
            continue

        if key == 27 and query:                 # Esc clears a filter first
            query, cur = "", 0
            continue
        if key in (27, ord("q"), 3):            # Esc, q, Ctrl-C
            return None, changed
        if text_ch == "k":
            cur -= 1
        elif text_ch == "j":
            cur += 1
        elif text_ch == "g" or key == curses.KEY_HOME:
            cur = 0
        elif text_ch == "G" or key == curses.KEY_END:
            cur = len(view) - 1
        elif text_ch == "/":
            searching = True
        elif text_ch == "@":
            searching, query = True, "@"
        elif text_ch == "d" and view:
            confirm_delete = True
        elif text_ch == "m" and view:
            moving, move_buf = True, ""
        elif text_ch in ("?", "h", "H"):
            show_help = True


def _simple_menu(pipes):
    """Numbered fallback when curses isn't usable. Talks on stderr."""
    err = sys.stderr
    if not pipes:
        print("savecmd: nothing in that group", file=err)
        return None
    print("\nSaved commands:\n", file=err)
    for i, p in enumerate(pipes, 1):
        tag = f"[{p['group']}] " if p.get("group") else ""
        print(f"  {i:>3}. {tag}{one_line(p['pipe'])}", file=err)
    try:
        err.write("\nNumber (Enter to cancel): ")
        err.flush()
        choice = input().strip()
    except (EOFError, KeyboardInterrupt):
        print(file=err)
        return None
    if choice.isdigit() and 1 <= int(choice) <= len(pipes):
        return pipes[int(choice) - 1]
    return None


# ---------------------------------------------------------------------------
# Listing / management
# ---------------------------------------------------------------------------

def _print_table(entries, tags=True, start=1):
    for i, p in enumerate(entries, start):
        uses = p.get("used_count", 0)
        tag = f"[{p['group']}] " if tags and p.get("group") else ""
        print(f"  {i:>3}. [{uses:>3}×] {tag}{one_line(p['pipe'])}")


def _check_group(pipes, group):
    """Normalise a -g value for filtering; None means all."""
    if group is None:
        return None
    g = norm_group(group) or UNGROUPED
    if g not in all_groups(pipes):
        known = ", ".join(all_groups(pipes)) or "none yet"
        print(f"savecmd: no group '{g}' (groups: {known})", file=sys.stderr)
        return False
    return g


def list_pipes(group=None):
    pipes = load_pipes()
    if not pipes:
        print("Nothing saved yet.  Try:  ls -la | savecmd")
        return 0
    g = _check_group(pipes, group)
    if g is False:
        return 1
    if g:
        _print_table(in_group(pipes, g), tags=False)
        return 0
    n = 1
    for name in all_groups(pipes):
        members = in_group(pipes, name)
        print(f"\n{name} ({len(members)})")
        _print_table(members, tags=False, start=n)
        n += len(members)
    print()
    return 0


def list_groups():
    pipes = load_pipes()
    groups = all_groups(pipes)
    if not groups:
        print("No groups yet.  Save into one with:  savecmd -g NAME \"cmd\"")
        return 0
    for name in groups:
        print(f"  {name:<20} {len(in_group(pipes, name)):>4}")
    return 0


def rename_group(old, new):
    """Rename a group. Renaming onto an existing group merges the two;
    'ungrouped' works on either side."""
    pipes = load_pipes()
    src = _check_group(pipes, old)
    if src is False:
        return 1
    dst = norm_group(new)
    members = in_group(pipes, src)
    if src == (dst or UNGROUPED):
        print(f"savecmd: '{src}' is already called that")
        return 0
    merged = dst is not None and dst in all_groups(pipes)
    for p in members:
        set_group(p, dst)
    save_pipes(pipes)
    verb = "merged into" if merged else "renamed to"
    print(f"savecmd: {src} ({len(members)}) {verb} {dst or UNGROUPED}")
    return 0


def recent_pipes(n, group=None):
    pipes = load_pipes()
    g = _check_group(pipes, group)
    if g is False:
        return 1
    pipes = in_group(pipes, g)[: max(1, n)]
    if not pipes:
        print("Nothing saved yet.")
        return 0
    _print_table(pipes, tags=not g)
    return 0


def search_pipes(query, group=None):
    pipes = load_pipes()
    g = _check_group(pipes, group)
    if g is False:
        return 1
    q = query.lower()
    matches = [p for p in in_group(pipes, g) if q in p["pipe"].lower()]
    if not matches:
        print(f"No saved commands matching '{query}'.")
        return 1
    _print_table(matches, tags=not g)
    return 0


def delete_pipe():
    pipes = load_pipes()
    if not pipes:
        print("Nothing saved.")
        return 0
    _print_table(pipes)
    try:
        choice = input("\nNumber to delete (Enter to cancel): ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return 0
    if not choice:
        return 0
    if not (choice.isdigit() and 1 <= int(choice) <= len(pipes)):
        print("Invalid selection.", file=sys.stderr)
        return 1
    removed = pipes.pop(int(choice) - 1)
    save_pipes(pipes)
    print(f"Deleted: {one_line(removed['pipe'])}")
    return 0


def export_pipes(dest=None, group=None):
    """Write the store (or one group) as JSON to FILE, or stdout if no FILE."""
    pipes = load_pipes()
    g = _check_group(pipes, group)
    if g is False:
        return 1
    data = in_group(pipes, g) if g else pipes
    text = json.dumps(data, indent=2, ensure_ascii=False)
    if dest and dest != "-":
        try:
            Path(dest).write_text(text + "\n", encoding="utf-8")
        except OSError as e:
            print(f"savecmd: cannot write {dest}: {e}", file=sys.stderr)
            return 1
        print(f"savecmd: exported {len(data)} commands to {dest}", file=sys.stderr)
    else:
        print(text)
    return 0


def import_pipes(src, group=None):
    """Merge commands from FILE. A JSON export keeps each command's group and
    use count; any other file is read as one command per line. -g forces all
    imported commands into that group. Existing commands are never duplicated."""
    try:
        raw = Path(src).read_text(encoding="utf-8")
    except OSError as e:
        print(f"savecmd: cannot read {src}: {e}", file=sys.stderr)
        return 1

    forced = norm_group(group) if group is not None else None
    forcing = group is not None
    incoming = []  # (pipe, saved_at, used_count, group, has_group_intent)

    parsed = None
    if raw.lstrip().startswith("["):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = None

    now = datetime.now().isoformat(timespec="seconds")
    skipped = 0

    def _used(v):
        return v if isinstance(v, int) and 0 <= v < 10 ** 9 else 0

    if isinstance(parsed, list):
        for item in parsed:
            if not (isinstance(item, dict) and isinstance(item.get("pipe"), str)):
                continue
            pipe = clean_command(item["pipe"]).strip()
            if not pipe:
                continue
            if len(pipe) > MAX_CMD_LEN:
                skipped += 1
                continue
            if forcing:
                grp, intent = forced, True
            else:
                grp, intent = norm_group(item.get("group")), ("group" in item)
            saved_at = item.get("saved_at")
            incoming.append((pipe, saved_at if isinstance(saved_at, str) else now,
                             _used(item.get("used_count")), grp, intent))
    else:
        for line in raw.splitlines():
            line = clean_command(line).strip()
            if not line or line.startswith("#"):
                continue
            if len(line) > MAX_CMD_LEN:
                skipped += 1
                continue
            incoming.append((line, now, 0, forced, forcing))

    if not incoming:
        print("savecmd: nothing to import", file=sys.stderr)
        return 1

    pipes = load_pipes()
    by = {p["pipe"]: p for p in pipes}
    added = updated = 0
    for pipe, saved_at, used, grp, intent in incoming:
        if pipe in by:
            if intent:                       # only touch group when asked to
                set_group(by[pipe], grp)
            updated += 1
        else:
            entry = {"pipe": pipe, "saved_at": saved_at, "used_count": used}
            set_group(entry, grp)
            pipes.append(entry)
            by[pipe] = entry
            added += 1
    save_pipes(pipes[:MAX_ENTRIES])
    tail = f", {skipped} skipped (too long)" if skipped else ""
    print(f"savecmd: imported {added} new, {updated} already present{tail}",
          file=sys.stderr)
    return 0


def clear_pipes():
    try:
        confirm = input("Delete ALL saved commands? (y/N): ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return 0
    if confirm == "y":
        save_pipes([])
        print("Cleared.")
    return 0


# ---------------------------------------------------------------------------
# Shell integration
# ---------------------------------------------------------------------------

ZSH_INIT = r'''
# --- savecmd: Ctrl-G = pick a saved command, Alt-S = save the current line,
#     `cmd | savecmd` = save cmd (the hook below tells savecmd the full line)
_savecmd_preexec() { export SAVECMD_LINE="$1"; }
autoload -Uz add-zsh-hook
add-zsh-hook preexec _savecmd_preexec

_savecmd_pick_widget() {
  local sel
  sel="$(__SAVECMD__ --pick)"
  [[ -n $sel ]] && LBUFFER+="$sel"
  zle reset-prompt
}
zle -N _savecmd_pick_widget
bindkey '^G' _savecmd_pick_widget

_savecmd_save_widget() {
  [[ -z $BUFFER ]] && return
  __SAVECMD__ --quiet -- "$BUFFER" && zle -M "savecmd: saved"
}
zle -N _savecmd_save_widget
bindkey '^[s' _savecmd_save_widget
'''

BASH_INIT = r'''
# --- savecmd: Ctrl-G = pick a saved command, Alt-S = save the current line
_savecmd_pick_widget() {
  local sel
  sel="$(__SAVECMD__ --pick)" || return
  READLINE_LINE="${READLINE_LINE:0:READLINE_POINT}${sel}${READLINE_LINE:READLINE_POINT}"
  READLINE_POINT=$((READLINE_POINT + ${#sel}))
}
bind -x '"\C-g": _savecmd_pick_widget'

_savecmd_save_widget() {
  [[ -n $READLINE_LINE ]] && __SAVECMD__ --quiet -- "$READLINE_LINE" \
    && echo "savecmd: saved" >&2
}
bind -x '"\es": _savecmd_save_widget'
'''


def print_init(shell):
    exe = shutil.which("savecmd")
    if exe:
        invoke = "command savecmd"
    else:
        invoke = f"{shlex.quote(sys.executable)} {shlex.quote(os.path.realpath(__file__))}"
    print((ZSH_INIT if shell == "zsh" else BASH_INIT).replace("__SAVECMD__", invoke).strip())
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser():
    p = argparse.ArgumentParser(
        prog="savecmd",
        description="Save shell commands and recall them with a hotkey picker.",
        epilog='Setup: add  eval "$(savecmd --init zsh)"  to ~/.zshrc',
    )
    p.add_argument("--version", action="version",
                   version=f"%(prog)s {__version__}")
    p.add_argument("pipeline", nargs="?", metavar="COMMAND",
                   help="command to save (quote it). Omit to open the picker.")
    p.add_argument("-g", "--group", metavar="NAME",
                   help="group to save into, or to show (with --list, --search, "
                        "--recent, --pick)")
    m = p.add_mutually_exclusive_group()
    m.add_argument("--pick", action="store_true", help="open the picker")
    m.add_argument("--list", action="store_true", help="list saved commands by group")
    m.add_argument("--groups", action="store_true", help="list groups")
    m.add_argument("--rename-group", nargs=2, metavar=("OLD", "NEW"),
                   help="rename a group (merges if NEW already exists)")
    m.add_argument("--recent", type=int, nargs="?", const=10, metavar="N",
                   help="show the N most recent (default 10)")
    m.add_argument("--search", metavar="QUERY", help="search saved commands")
    m.add_argument("--delete", action="store_true", help="delete a saved command")
    m.add_argument("--clear", action="store_true", help="delete all saved commands")
    m.add_argument("--export", nargs="?", const="-", metavar="FILE",
                   help="export to FILE (or stdout) as JSON; -g limits to a group")
    m.add_argument("--import", dest="import_file", metavar="FILE",
                   help="merge in a JSON export or a file of one command per line")
    m.add_argument("--init", choices=("zsh", "bash"),
                   help="print shell integration (hotkeys + pipe hook)")
    p.add_argument("-q", "--quiet", action="store_true",
                   help="don't print a confirmation when saving")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    g = args.group

    if args.init:
        return print_init(args.init)
    if args.list:
        return list_pipes(g)
    if args.groups:
        return list_groups()
    if args.rename_group:
        return rename_group(*args.rename_group)
    if args.recent is not None:
        return recent_pipes(args.recent, g)
    if args.search is not None:
        return search_pipes(args.search, g)
    if args.delete:
        return delete_pipe()
    if args.clear:
        return clear_pipes()
    if args.export is not None:
        return export_pipes(args.export, g)
    if args.import_file:
        return import_pipes(args.import_file, g)
    if args.pick:
        return pick_pipe(g)
    if args.pipeline is not None:
        return add_pipe(args.pipeline, quiet=args.quiet, group=g)
    if not sys.stdin.isatty():
        return save_from_stdin(g)
    return pick_pipe(g)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
