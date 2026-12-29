#!/usr/bin/env python3
"""Where the tool is, where the project's state is — in one place.

Two roots, and they are different questions:

    TOOL_ROOT    roadmap-dfs itself: the scripts, SKILL.md, the templates, the docs.
                 Derived from this file, so it is wherever the tool was installed.
    work_root()  THE CURRENT DIRECTORY. The repo being worked on, and the CWD every
                 session runs at and every prompt path is relative to.
    state()      `<work root>/.dfs` — that project's roadmap, items, artefacts and
                 chain logs. Committed, except `runs/` and `artefact-state/` — or
                 gitignored whole, which is supported: see `ignored()`.

⚠️ **THE WORK ROOT IS `pwd`, WITH NO OVERRIDE AND NOTHING REMEMBERED.** The tool
serves whichever repo you run it in, so which project's roadmap you are working must
be a fact about the invocation and not a setting; a stored root is the
mode-versus-state confusion that gets written down every time it is reintroduced — it
answers "what was CONFIGURED", never "which repo is this". Run it from the work root,
or it reads and writes somebody else's roadmap.

⚠️ Everything that names a roadmap file goes through here; nothing else spells
`.dfs`, `items/` or `ROADMAP.md`. One place, for the same reason `state.py`
is the one place "blocked" is defined: a runner that spelled a prompt path one way
while the screen opened another would be the disagreement this repo keeps writing
down.

    eval "$(python3 <this file> --sh)"   # the same answers, for the shell
    python3 <this file> --require       # exit 0 if this directory has a roadmap
"""
import colorsys
import glob
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

TOOL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = TOOL_ROOT / "scripts"
SKILL = TOOL_ROOT / "SKILL.md"
TEMPLATES = TOOL_ROOT / "templates"
EPIC = TOOL_ROOT / "docs" / "epic-agent-roadmap.md"

STATE_DIR_NAME = ".dfs"

# Where the tool's flake is, for a store copy to name itself: `nix run` puts its
# commands on no PATH, and the store path is gone at the next garbage collection.
FLAKE = "github:rskew/roadmap-dfs"


def work_root() -> Path:
    return Path.cwd()


def state() -> Path:
    return work_root() / STATE_DIR_NAME


def roadmap() -> Path:
    return state() / "ROADMAP.md"


def main_root() -> Path:
    """The main checkout when this work root is one of its item worktrees
    (`.dfs/worktrees/<task>`), else this work root. Asked of git, by the common git
    directory the worktree shares with the main checkout."""
    here = work_root()
    r = _git("rev-parse", "--git-common-dir")
    if r.returncode != 0 or not r.stdout.strip():
        return here
    main = (here / r.stdout.strip()).resolve().parent
    try:
        inside = here.resolve().parent == (main / STATE_DIR_NAME / "worktrees").resolve()
    except OSError:
        return here
    return main if inside else here


def law() -> Path:
    """The ROADMAP.md a session is briefed with: the main checkout's own when this is an
    item worktree, so a rule the author settles after the branch was cut (committed or
    not) binds a running item, not this branch's copy of it, which only catches up at the
    merge's rebase. This work root's own when it is not a worktree or main has none."""
    main = main_root()
    if main != work_root():
        theirs = main / STATE_DIR_NAME / "ROADMAP.md"
        if theirs.is_file():
            return theirs
    return roadmap()


def items() -> Path:
    return state() / "items"


def artefacts() -> Path:
    return state() / "artefacts"


def artefact_state() -> Path:
    """What a reader left on an artefact page, one `<page>.json` each: kept by the web
    server so a page comes back as it was left. Local to this checkout, not committed."""
    return state() / "artefact-state"


def order() -> Path:
    return state() / "order.md"


# ── an item's branch and its worktree ────────────────────────────────────────
#
# An item is worked on the branch `dfs/<task>`, checked out in its own git worktree
# at `.dfs/worktrees/<task>` (gitignored), so the author's checkout stays on the
# default branch. The branch writes plain ids into the task's top-level file, as the
# default branch does, and merges back as written; `branch_tag()` is "" on it. The
# main checkout reads and writes that task's files inside the worktree meanwhile.

ITEM_BRANCH_PREFIX = "dfs/"


def worktrees() -> Path:
    return state() / "worktrees"


def item_branch(task: str) -> str:
    return ITEM_BRANCH_PREFIX + task


def is_item_branch(name) -> bool:
    return bool(name) and re.fullmatch(re.escape(ITEM_BRANCH_PREFIX) + r"[A-Za-z]+\d+", name) is not None


def is_worktree_dir(d: Path) -> bool:
    """Whether `d` is a git checkout that is still there: its `.git` is a directory, or a
    file whose `gitdir:` names a directory that exists. A directory left behind by a merge
    that could not remove it keeps a `.git` file pointing at the removed gitdir
    (`.git/worktrees/<task>`); it is not a worktree, and reading it for one showed the
    finished W130 as an empty tree."""
    g = d / ".git"
    if g.is_dir():
        return True
    try:
        line = g.read_text().strip()
    except (OSError, UnicodeDecodeError):
        return False
    if not line.startswith("gitdir:"):
        return False
    return (d / line[len("gitdir:"):].strip()).is_dir()


# The memo of a `tree.read_scope()` pass, per thread: None outside one. A pass that only reads
# many tasks asks where each one's worktree is many times over, and nothing moves one inside it.
reading = threading.local()


def worktree(task: str):
    """The checkout of `task`'s item branch under this work root's `.dfs/worktrees`,
    None when there is none (a directory whose `.git` points at a gitdir that is gone is
    not one: `is_worktree_dir`). A worktree's own `.dfs` has no `worktrees/` (it is
    ignored, so never checked out), so inside one this is always None."""
    memo = getattr(reading, "memo", None)
    if memo is not None and ("worktree", task) in memo:
        return memo[("worktree", task)]
    d = worktrees() / task
    found = d if is_worktree_dir(d) else None
    if memo is not None:
        memo[("worktree", task)] = found
    return found


def task_state(task: str) -> Path:
    """The `.dfs` that holds `task`'s files: its worktree's when it has one, else this
    checkout's."""
    wt = worktree(task)
    return wt / STATE_DIR_NAME if wt else state()


def task_items(task: str) -> Path:
    return task_state(task) / "items"


def worktree_states():
    """The `.dfs` of every item worktree under this work root. Kept for the rest of a
    `tree.read_scope()`, like `worktree`: nothing moves a worktree inside one."""
    memo = getattr(reading, "memo", None)
    if memo is not None and ("worktree_states",) in memo:
        return list(memo[("worktree_states",)])
    try:
        found = sorted(d / STATE_DIR_NAME for d in worktrees().iterdir() if is_worktree_dir(d))
    except OSError:
        found = []
    if memo is not None:
        memo[("worktree_states",)] = found
    return list(found)


def artefact_file(name: str) -> Path:
    """An artefact by bare name: this checkout's, else the first item worktree's that
    has it (a page a session made on an item branch is not in the main checkout until
    the merge). This checkout's path when neither has it."""
    here = artefacts() / name
    if here.is_file():
        return here
    for s in worktree_states():
        if (s / "artefacts" / name).is_file():
            return s / "artefacts" / name
    return here


def runs() -> Path:
    return state() / "runs"


def run_dirs():
    """Every `runs/` that may hold the log of a session started here: this work root's,
    and, inside an item's worktree (`<checkout>/.dfs/worktrees/<task>`), the main
    checkout's. ⚠ A worktree's own `.dfs` has no `runs/`, because `runs/` is ignored and
    so never checked out, while the chain writes every run log into the main checkout's:
    a session that looked only at `runs()` found none and measured nothing."""
    here = [runs()]
    root = work_root()
    if root.parent.name == "worktrees" and root.parent.parent.name == STATE_DIR_NAME:
        here.append(root.parent.parent / "runs")
    return here


def playwright_shell() -> Path:
    """One line naming the nix dev shell that supplies `playwright` for the artefact
    check, when the project has one (`.#e2e`). Optional: without it the check takes
    `playwright` from PATH, then from nixpkgs."""
    return state() / "playwright-shell"


# ── the branch, and the tag it writes under ──────────────────────────────────
#
# A task can be worked on several git branches at once, each pursuing its own
# alternative. What keeps their merge free of conflicts is that no two branches write
# the same file: every id a branch creates carries its TAG (`W13.4@fix-sync`, a task
# `W30@fix-sync`), and every node and log entry it writes goes in its own PART of the
# task (`items/W13/fix-sync.md`). The default branch has the empty tag, so its ids are
# plain (`W13.4`) and its part is the task's top-level file (`items/W13.md`).
#
# ⚠️ The tag is the branch the id was CREATED on, forever. It says nothing about which
# branch holds the node now, and a merge does not rename anything.

DEFAULT_BRANCHES = ("main", "master")
# Lowercase, starts with a letter, single hyphens between runs. No `.` and no `@`, so
# an id splits unambiguously: `W30@fx.2@fx` is node 2, made on fx, of task W30@fx.
TAG_RE = r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*"
TAG_MAX = 32


class NoBranch(Exception):
    """This checkout has no branch a write can be tagged with."""


def sanitise(branch: str) -> str:
    """A branch name as a tag: `rowan/Fix Sync!` -> `rowan-fix-sync`."""
    s = re.sub(r"[^a-z0-9]+", "-", branch.lower()).strip("-")
    if not s or not s[0].isalpha():
        s = ("b-" + s).strip("-")
    return s[:TAG_MAX].rstrip("-")


def _git(*args):
    return subprocess.run(["git", *args], cwd=work_root(), capture_output=True, text=True)


def title_file() -> Path:
    return state() / "title"


def read_title() -> str:
    """The project's name as `.dfs/title` has it: its first line, "" when there is none."""
    try:
        return (title_file().read_text().strip().splitlines() or [""])[0].strip()
    except OSError:
        return ""


def write_title(name: str) -> str:
    """Set the project's name: one line, no longer than a header can carry. Returns it."""
    name = " ".join(str(name).split())
    if not name:
        raise ValueError("a project needs a name")
    if len(name) > 80:
        raise ValueError("a project name is 80 characters or fewer")
    title_file().parent.mkdir(parents=True, exist_ok=True)
    title_file().write_text(name + "\n")
    return name


def theme_file() -> Path:
    return state() / "theme"


def read_theme() -> str:
    """The colour `.dfs/theme` holds as `#rrggbb`, "" when there is none or it is not one."""
    try:
        v = (theme_file().read_text().strip().splitlines() or [""])[0].strip().lower()
    except OSError:
        return ""
    return v if re.fullmatch(r"#[0-9a-f]{6}", v) else ""


def write_theme(value: str) -> str:
    """Choose the project's colour, `#rrggbb`; an empty value clears the choice so the
    colour follows the name again. Returns the colour now in force."""
    v = str(value or "").strip().lower()
    if not v:
        try:
            theme_file().unlink()
        except FileNotFoundError:
            pass
        return project_colour()
    if not re.fullmatch(r"#[0-9a-f]{6}", v):
        raise ValueError("a colour is #rrggbb")
    theme_file().parent.mkdir(parents=True, exist_ok=True)
    theme_file().write_text(v + "\n")
    return v


_REMOTE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def github_file() -> Path:
    return state() / "github"


def review_file() -> Path:
    return state() / "review"


REVIEW_KEYS = ("backend", "name", "remote", "token", "push")
PUSH_MODES = ("external",)


def read_review() -> dict:
    """The review setting `.dfs/review` holds, or {} when there is no file. One `key: value` per
    line (blank lines and `#` comments are skipped), the keys being:

        backend  `github` (the built-in, through `gh`) or a command that speaks JSON (see review.py)
        name     what the backend's marks on nodes are called; the command's first word when absent
        remote   the git remote to push to (`origin` when absent or not a remote's name)
        token    where the token lives: a file's path, or `$NAME` for an environment variable
        push     `external` when another process pushes the held branch to its pull request, so
                 `branch._push_held` leaves the push to it; anything else reads as "" (dfs pushes)

    Every key is present in the answer, "" when not written (`backend` is `github` then)."""
    try:
        lines = review_file().read_text().splitlines()
    except OSError:
        return {}
    out = dict.fromkeys(REVIEW_KEYS, "")
    for line in lines:
        key, sep, value = line.partition(":")
        if sep and not line.lstrip().startswith("#") and key.strip() in REVIEW_KEYS:
            out[key.strip()] = value.strip()
    out["backend"] = out["backend"] or "github"
    out["remote"] = out["remote"] if _REMOTE.fullmatch(out["remote"]) else "origin"
    out["push"] = out["push"] if out["push"] in PUSH_MODES else ""
    return out


def write_review(setting) -> dict:
    """Turn the review setting on with `setting` (a dict of `REVIEW_KEYS`; a key left out is not
    written), or remove it with None. Returns what `read_review` now says."""
    if setting is None:
        try:
            review_file().unlink()
        except FileNotFoundError:
            pass
        return {}
    unknown = [k for k in setting if k not in REVIEW_KEYS]
    if unknown:
        raise ValueError("a review setting has the keys %s, not %s" % (", ".join(REVIEW_KEYS), ", ".join(unknown)))
    remote = str(setting.get("remote") or "").strip()
    if remote and not _REMOTE.fullmatch(remote):
        raise ValueError("a remote is a git remote's name, such as origin")
    if setting.get("push") and setting["push"] not in PUSH_MODES:
        raise ValueError("push is %s, not %r" % (" or ".join(PUSH_MODES), setting["push"]))
    lines = ["%s: %s" % (k, " ".join(str(setting[k]).split())) for k in REVIEW_KEYS if setting.get(k)]
    review_file().parent.mkdir(parents=True, exist_ok=True)
    review_file().write_text("\n".join(lines) + "\n")
    return read_review()


def read_github() -> str:
    """GitHub mode's remote: the remote `.dfs/review` names when it is there (it wins), else the name
    `.dfs/github` holds, `origin` when the file is empty, "" when there is no file and the roadmap
    merges a finished task locally. In GitHub mode a finished task is held unmerged until the author
    opens its PR (README, "GitHub mode"); the review backend, GitHub's or another, is `review.py`'s."""
    memo = getattr(reading, "memo", None)
    if memo is not None and ("github",) in memo:
        return memo[("github",)]
    found = _read_github()
    if memo is not None:
        memo[("github",)] = found     # a pass over many tasks asks this three times per task
    return found


def _read_github() -> str:
    if review_file().exists():
        return read_review()["remote"]
    try:
        v = (github_file().read_text().strip().splitlines() or [""])[0].strip()
    except OSError:
        return ""
    return v if _REMOTE.fullmatch(v) else "origin"


def write_github(remote) -> str:
    """Turn GitHub mode on, pushing to `remote` (`origin` when it is ""), or off with None.
    Returns the remote now in force, "" when off."""
    if remote is None:
        try:
            github_file().unlink()
        except FileNotFoundError:
            pass
        return ""
    v = str(remote).strip() or "origin"
    if not _REMOTE.fullmatch(v):
        raise ValueError("a remote is a git remote's name, such as origin")
    github_file().parent.mkdir(parents=True, exist_ok=True)
    github_file().write_text(v + "\n")
    return v


def background_file() -> Path:
    return state() / "background"


MODES = ("light", "dark")


def read_background() -> dict:
    """The page backgrounds `.dfs/background` holds, one `light #rrggbb` or `dark #rrggbb`
    line per mode: {"light": ..., "dark": ...}, "" for a mode with none (the design's own
    paper) or a line that is not one. A bare `#rrggbb` line is both modes."""
    out = dict.fromkeys(MODES, "")
    try:
        lines = background_file().read_text().lower().splitlines()
    except OSError:
        return out
    for line in lines:
        w = line.split()
        if len(w) == 1 and re.fullmatch(r"#[0-9a-f]{6}", w[0]):
            out = dict.fromkeys(MODES, w[0])
        elif len(w) == 2 and w[0] in MODES and re.fullmatch(r"#[0-9a-f]{6}", w[1]):
            out[w[0]] = w[1]
    return out


def write_background(light=None, dark=None) -> dict:
    """Choose the page background for light mode and for dark mode, `#rrggbb` each; an
    empty value clears that mode back to the design's paper and None leaves it as it is.
    Separate from the project's colour, which only marks the top. Returns what is now in
    force, as read_background does."""
    new = dict(light=light, dark=dark)
    have = read_background()
    for m in MODES:
        v = new[m]
        if v is None:
            continue
        v = str(v).strip().lower()
        if v and not re.fullmatch(r"#[0-9a-f]{6}", v):
            raise ValueError("a background is #rrggbb")
        have[m] = v
    if not any(have.values()):
        try:
            background_file().unlink()
        except FileNotFoundError:
            pass
        return have
    background_file().parent.mkdir(parents=True, exist_ok=True)
    background_file().write_text("".join("%s %s\n" % (m, have[m]) for m in MODES if have[m]))
    return have


def _rgb(c: str):
    return [int(c[i:i + 2], 16) for i in (1, 3, 5)]


def _lum(c: str) -> float:
    ch = [x / 255 for x in _rgb(c)]
    ch = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in ch]
    return .2126 * ch[0] + .7152 * ch[1] + .0722 * ch[2]


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def _mix(a: str, b: str, t: float) -> str:
    """`a` with a share `t` of `b` mixed in, as `#rrggbb`."""
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(_rgb(a), _rgb(b)))


def background_palette(bg: str) -> dict:
    """The surface and text colours a page takes on the background `bg`, {} for none: the
    design's own light or dark text, whichever reads better (pure black or white when
    neither reaches 4.5:1), with muted text, rules and raised surfaces mixed from the two."""
    if not bg:
        return {}
    ink = max(("#1a1d21", "#e9e7e1"), key=lambda c: contrast(bg, c))
    if contrast(bg, ink) < 4.5:
        ink = max(("#000000", "#ffffff"), key=lambda c: contrast(bg, c))
    dark = _lum(ink) > .5
    muted = ink
    for pct in range(35, 0, -1):          # as far toward the page as 4.5:1 allows
        m = _mix(ink, bg, pct / 100)
        if contrast(bg, m) >= 4.5:
            muted = m
            break
    return dict(paper=bg, ink=ink, muted=muted, panel=_mix(bg, "#ffffff", .05 if dark else .5),
                sel=_mix(bg, ink, .1), line=_mix(bg, ink, .3), faint=_mix(bg, ink, .12))


def background_palettes() -> dict:
    """The palette for each mode, from `.dfs/background`: {"light": {...}, "dark": {...}}."""
    return {m: background_palette(v) for m, v in read_background().items()}


IMAGE_MAX = 8 * 1024 * 1024


def background_image_file(mode="") -> Path:
    """The picture file for `light` or `dark` mode, or the one for both when no mode is given."""
    if mode and mode not in MODES:
        raise ValueError("a mode is light or dark")
    return state() / ("background-image-" + mode if mode else "background-image")


def image_type(data: bytes) -> str:
    """The content type of a png, jpeg, webp or gif by its first bytes, "" for anything else."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return ""


def _picture(path: Path):
    """(bytes, content type) of the picture in `path`, None when it is absent or not one."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    kind = image_type(data) if len(data) <= IMAGE_MAX else ""
    return (data, kind) if kind else None


def _shown(mode: str):
    """(file, bytes, content type) of the picture a mode shows: its own, else the one for both.
    With no mode, only the one for both."""
    for path in ([background_image_file(mode)] if mode else []) + [background_image_file()]:
        found = _picture(path)
        if found:
            return (path,) + found
    return None


def read_background_image(mode=""):
    """The picture behind the page in a mode, `.dfs/background-image-light` or `-dark`, else
    `.dfs/background-image` (which serves both): (bytes, content type), None when there is
    none or the file is not a picture. The names have no extension, so a file put there by
    hand works whatever it was called."""
    found = _shown(mode)
    return found[1:] if found else None


def background_image_version(mode="") -> str:
    """Which picture a mode shows, for a page to tell a new one from the old: the file's
    modification time in nanoseconds, "" when there is no picture."""
    found = _shown(mode)
    return str(found[0].stat().st_mtime_ns) if found else ""


def background_image_versions() -> dict:
    """The version of the picture each mode shows: {"light": ..., "dark": ...}."""
    return {m: background_image_version(m) for m in MODES}


def write_atomically(path, data):
    """Replace `path` with `data` (text or bytes) whole: a reader, or a process killed
    mid-write, sees the old file or the new one, never an empty or half-written one.

    ⚠️ `Path.write_text` truncates first and writes after, so a kill between the two
    leaves 0 bytes: on 2026-10-23 a W118 chain killed as its review started left
    `.dfs/items/W118.md` empty, and the briefing read a finished tree as "no nodes yet".
    The temp file is in the same directory, since a rename across filesystems is a copy,
    and takes the old file's mode (a new one the umask's), since `mkstemp` makes it 0600."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = path.stat().st_mode & 0o7777
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    _sweep_temps(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data.encode() if isinstance(data, str) else data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


STALE_TEMP = 3600   # seconds: a write takes milliseconds, so a temp file this old was killed mid-write


def _sweep_temps(path):
    """Remove the temp files an earlier write of `path` left when it was killed between
    `mkstemp` and `os.replace`, where the `except` above never ran: they show as untracked
    dirt in `.dfs/items` and nothing else removes them."""
    for old in glob.glob(os.path.join(glob.escape(str(path.parent)),
                                      glob.escape("." + path.name + ".") + "?" * 8)):
        try:
            if time.time() - os.stat(old).st_mtime > STALE_TEMP:
                os.unlink(old)
        except OSError:
            pass


def _unlink(path: Path):
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def write_background_image(data, mode="") -> str:
    """Set the picture behind the page (png, jpeg, webp or gif, at most 8 MB) in `light` or
    `dark` mode, or in both when no mode is given; empty or None clears it. A picture for both
    that is already there is first handed to each mode that has none of its own, so changing
    one mode leaves the other as it was. Separate from the background colours. Returns the
    version the mode now shows."""
    path = background_image_file(mode)
    if data:
        if len(data) > IMAGE_MAX:
            raise ValueError("a background image is 8 MB or smaller")
        if not image_type(data):
            raise ValueError("a background image is a png, jpeg, webp or gif")
    shared = _picture(background_image_file())
    if mode and shared:
        for m in MODES:
            if not background_image_file(m).exists():
                write_atomically(background_image_file(m), shared[0])
        _unlink(background_image_file())
    if not mode:
        for m in MODES:
            _unlink(background_image_file(m))
    if not data:
        _unlink(path)
        return ""
    write_atomically(path, data)
    return background_image_version(mode)


def icon_file() -> Path:
    """The picture the installed app uses as its icon: `.dfs/icon`."""
    return state() / "icon"


def read_icon():
    """The installed app's custom icon as (bytes, content type), None when there is none or
    the file is not a picture."""
    return _picture(icon_file())


def icon_version() -> str:
    """Which icon the app has, for a page to tell a new one from the old: the file's
    modification time in nanoseconds, "" when it uses the built-in icon."""
    try:
        return str(icon_file().stat().st_mtime_ns)
    except OSError:         # none set, or removed while we looked
        return ""


def write_icon(data) -> str:
    """Set the installed app's icon (png, jpeg, webp or gif, at most 8 MB); empty or None goes
    back to the built-in icon. Returns the version now shown."""
    if not data:
        _unlink(icon_file())
        return ""
    if len(data) > IMAGE_MAX:
        raise ValueError("an icon is 8 MB or smaller")
    if not image_type(data):
        raise ValueError("an icon is a png, jpeg, webp or gif")
    write_atomically(icon_file(), data)
    return icon_version()


def colour_from_name(name: str) -> str:
    """A colour for a name: its hash picks the hue, and lightness and saturation are fixed
    so white text reads on it. The same name is always the same colour."""
    h = int(hashlib.sha256(name.encode()).hexdigest()[:8], 16) % 360
    r, g, b = colorsys.hls_to_rgb(h / 360, .28, .55)
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def project_colour() -> str:
    """The project's colour: the one chosen in `.dfs/theme`, else one made from its name
    (not written, so a project that never chose follows its name when renamed)."""
    return read_theme() or colour_from_name(project_title())


def git_project_name() -> str:
    """What git calls this project: the `origin` remote's name, else the repository's
    directory. Used once, to start `.dfs/title`; the file is the name from then on."""
    r = _git("config", "--get", "remote.origin.url")
    url = r.stdout.strip().rstrip("/") if r.returncode == 0 else ""
    named = Path(url.split(":")[-1]).name if url else ""
    if named.endswith(".git"):
        named = named[:-4]
    if named:
        return named
    top = _git("rev-parse", "--show-toplevel")
    return Path(top.stdout.strip() or work_root()).name or "Roadmap"


def project_title() -> str:
    """The project's name: `.dfs/title`, which is made from git the first time it is
    asked for (and by `init`) and is the name from then on, whatever the checkout is
    mounted as, whatever the remote is later called, and editable on the web page."""
    name = read_title()
    if name:
        return name
    name = git_project_name()
    try:
        write_title(name)
    except (OSError, ValueError):
        pass
    return name


def branch():
    """The checked-out branch; "" when this is not a git repo at all; None when HEAD
    is detached."""
    r = _git("symbolic-ref", "--quiet", "--short", "HEAD")
    if r.returncode == 0:
        return r.stdout.strip()
    if _git("rev-parse", "--git-dir").returncode != 0:
        return ""
    return None


def cuts_worktrees():
    """Whether this checkout can cut a worktree for a task that has none: it is on the
    default branch and has a commit to cut one from (what `branch.enter` needs)."""
    return (branch() in DEFAULT_BRANCHES
            and _git("rev-parse", "--verify", "--quiet", "HEAD").returncode == 0)


def gets_worktree(task):
    """Whether `task` is worked in a worktree of its own: it has one, or the checkout
    cuts one (`cuts_worktrees`). When not, the task is worked in place, in this checkout."""
    return bool(worktree(task)) or cuts_worktrees()


def in_worktree_of(task):
    """Whether this work root is `task`'s own worktree, `<checkout>/.dfs/worktrees/<task>`.
    Not the same as being on `dfs/<task>`: the author may have that branch checked out in
    the main checkout, where other tasks take their turns."""
    root = work_root()
    return (root.name == task and root.parent.name == "worktrees"
            and root.parent.parent.name == STATE_DIR_NAME)


_TAG_CACHE = {}


def branch_tag() -> str:
    """The tag this checkout writes under: "" on main or master, on an item branch
    `dfs/<task>` (which merges back as written), and outside git.

    Raises NoBranch on a detached HEAD, which has no name to tag with, and when another
    local branch sanitises to the same tag, which would let two branches write one part.

    Cached for a second: the screen asks once per task per redraw, and a branch switch
    under it is seen on the next one.
    """
    key = str(work_root())
    hit = _TAG_CACHE.get(key)
    if hit and time.monotonic() - hit[0] < 1.0:
        if isinstance(hit[1], NoBranch):
            raise hit[1]
        return hit[1]
    try:
        tag = _branch_tag()
    except NoBranch as e:
        _TAG_CACHE[key] = (time.monotonic(), e)
        raise
    _TAG_CACHE[key] = (time.monotonic(), tag)
    return tag


def rebasing_branch():
    """The branch a stopped rebase is replaying, "" when none is stopped here.

    A stopped rebase leaves HEAD detached, but git keeps the branch's name in `head-name`
    (`rebase-merge` or `rebase-apply` in the git dir), and the branch is still the one
    that is being worked."""
    for marker in ("rebase-merge", "rebase-apply"):
        r = _git("rev-parse", "--git-path", marker + "/head-name")
        if r.returncode != 0:
            continue
        p = Path(r.stdout.strip())
        try:
            ref = (p if p.is_absolute() else work_root() / p).read_text().strip()
        except OSError:
            continue
        if ref.startswith("refs/heads/"):
            return ref[len("refs/heads/"):]
    return ""


def _branch_tag() -> str:
    # ⚠ A branch in the middle of a rebase is still that branch: with HEAD detached the task
    # file of an item's worktree could not be found, so no session could be briefed to finish
    # or abort the rebase (W265).
    name = branch()
    if name is None:
        name = rebasing_branch() or None
    if name is None:
        raise NoBranch("HEAD is detached, so there is no branch to tag this write with. "
                       "Check out a branch (git switch -c <name>) and run it again.")
    if name in ("",) + DEFAULT_BRANCHES or is_item_branch(name):
        return ""
    tag = sanitise(name)
    heads = _git("for-each-ref", "--format=%(refname:short)", "refs/heads").stdout.split()
    twins = [b for b in heads if b != name and b not in DEFAULT_BRANCHES and sanitise(b) == tag]
    if twins:
        raise NoBranch("branches %s and %s both sanitise to the tag %r, so they would write "
                       "the same files. Rename one." % (name, ", ".join(twins), tag))
    return tag


def branch_tag_or_none():
    """The tag, or None where there is none: for READERS, which only use it to put this
    branch's own nodes first."""
    try:
        return branch_tag()
    except NoBranch:
        return None


def ignored() -> bool:
    """Whether git ignores the roadmap, so no task file is ever committed.

    Supported, not a fault: `.dfs` is planning, and the work on the tree is still in git
    history, one commit per node, found by its subject (`dfs_tree.node_commits`). What
    changes is what can be asked of git: HEAD holds no task file, so `dfs_check` has
    no history to judge an edit against, a node's commit carries only its code (or
    nothing, `--allow-empty`), and the working tree is the only copy of the tree.

    Asked of a task file that does not exist, so a file tracked from before the
    ignore rule was added cannot answer for the new ones, which are what a session
    writes. False outside git.
    """
    if state().is_symlink() or (state() / "items").is_symlink():
        # An item worktree of an ignored roadmap shares the main checkout's planning files
        # through links (`branch.share_ignored_state`), and git refuses to check a path
        # beyond a link: only an ignored roadmap is ever linked, so this is the answer.
        return True
    probe = "%s/items/W0.md" % STATE_DIR_NAME
    return _git("check-ignore", "-q", probe).returncode == 0


def roadmap_parts():
    """What the roadmap is made of, as git should hold it when `.dfs` is committed."""
    return (roadmap(), order(), items(), state() / "archive", artefacts(), title_file(),
            theme_file(), github_file(), review_file())


def hidden() -> list:
    """The roadmap files git will not add, each with the rule that hides it:
    `{"path", "source", "line", "pattern"}`, a directory git hides whole as one path
    ending in `/`. Empty when every roadmap file can be added, and outside git.

    An ignored roadmap is supported (`ignored()`), but only as a rule naming the roadmap
    directory itself with nothing in it tracked, so that is the one way to be hidden that
    is not reported. A broader rule (a blanket `.*`, a `*.html`) or files force-added past
    a `.dfs/` rule leave the roadmap half in git: the tasks nobody force-added stay
    untracked. An item's worktree is cut from git but links each top-level `.dfs` entry git
    ignores to the main checkout's (`branch.share_ignored_state`), so a `.*` rule's hidden
    files reach it and a `*.html` rule's pages, hidden inside a tracked directory, do not. Only the parts
    that make the roadmap are asked about (`roadmap_parts`): what else sits in `.dfs` is
    local (`runs/` and the rest of `.dfs/.gitignore`) or the project's own, which a
    `__pycache__` rule may hide as it does anywhere.
    An untracked file git would add is not hidden: it is a commit not yet made.
    """
    if state().is_symlink() or (state() / "items").is_symlink():
        return []   # an item worktree of an ignored roadmap: the main checkout answers
    listed = _git("ls-files", "-z", "--others", "--ignored", "--exclude-standard",
                  "--directory", "--", *(rel(p) for p in roadmap_parts()))
    paths = [p for p in listed.stdout.split("\0") if p]
    if listed.returncode != 0 or not paths:
        return []
    r = subprocess.run(["git", "check-ignore", "-v", "-z", "--no-index", "--stdin"],
                       cwd=work_root(), input="\0".join(paths) + "\0",
                       capture_output=True, text=True)
    f = r.stdout.split("\0")
    found = [dict(source=f[i], line=f[i + 1], pattern=f[i + 2], path=f[i + 3])
             for i in range(0, len(f) - 3, 4)]
    if (not _git("ls-files", "--", STATE_DIR_NAME).stdout.strip() and ignored()
            and (all(_names_state_dir(h["pattern"]) for h in found)
                 or any(_names_state_dir(p) for p in _ignore_patterns()))):
        return []
    return found


def ignore_files() -> list:
    """The ignore files that apply to the whole repo: the root `.gitignore`, `info/exclude`
    (asked of git, since `.git` is a file in a linked worktree) and the global excludes
    file: `core.excludesFile`, or where that is unset the default git reads instead,
    `$XDG_CONFIG_HOME/git/ignore` (`~/.config/git/ignore`)."""
    paths = [work_root() / ".gitignore"]
    exclude = _git("rev-parse", "--git-path", "info/exclude").stdout.strip()
    if exclude:
        paths.append(work_root() / exclude)
    configured = _git("config", "--get", "core.excludesFile").stdout.strip()
    if configured:
        paths.append(work_root() / os.path.expanduser(configured))
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join("~", ".config")
        paths.append(work_root() / os.path.expanduser(os.path.join(xdg, "git", "ignore")))
    return paths


def _ignore_patterns():
    """Every pattern in `ignore_files()`. `check-ignore` names only the rule that wins,
    so a broader `.*` after a `.dfs/` rule, or in a `.gitignore` over a `.dfs/` kept in
    `info/exclude`, would hide that the roadmap is kept as planning on purpose."""
    for path in ignore_files():
        try:
            yield from (ln.strip() for ln in path.read_text().splitlines())
        except OSError:
            pass


def _names_state_dir(pattern: str) -> bool:
    """Whether an ignore pattern names the roadmap directory itself: `.dfs`, `/.dfs`,
    `**/.dfs`, with a trailing `/`, `/*`, `/**` or `/**/*` (the last three hide what is
    in it and leave the directory itself unlisted)."""
    pattern = (pattern.rstrip("/").removesuffix("/**/*").removesuffix("/**")
               .removesuffix("/*").rstrip("/"))
    return pattern.removeprefix("/").removeprefix("**/") == STATE_DIR_NAME


def _some(paths) -> str:
    return ", ".join(paths[:6]) + (", …" if len(paths) > 6 else "")


def hidden_message(found) -> str:
    """What `hidden()` found, a line per rule, for the author: the rule by file, line and
    pattern, so the fix is one edit away, then the two ways out."""
    rules = {}
    for h in found:
        rules.setdefault((h["source"], h["line"], h["pattern"]), []).append(h["path"])
    lines = ["git will not add %d roadmap path%s, so %s stay%s out of every commit:"
             % (len(found), "" if len(found) == 1 else "s",
                "it" if len(found) == 1 else "they", "s" if len(found) == 1 else "")]
    for (source, line, pattern), paths in rules.items():
        lines.append("    %s:%s  %s   hides %s" % (source, line, pattern, _some(paths)))
    # An item's worktree links each top-level `.dfs` entry git ignores (`branch.share_ignored_state`),
    # so a path inside one is there as the main checkout has it; a rule that hides a file inside
    # a directory it leaves tracked puts it in no commit and no link.
    linked, lost = [], []
    for h in found:
        top = "/".join(h["path"].split("/")[:2])
        (linked if _git("check-ignore", "-q", "--no-index", top).returncode == 0
         else lost).append(h["path"])
    if linked:
        lines.append("An item's worktree links the main checkout's copy of %s." % _some(linked))
    if lost:
        lines.append("An item's worktree has no copy of %s: a rule hides it inside a directory "
                     "git tracks, so it is neither committed nor linked." % _some(lost))
    lines.append("Track the roadmap with a `!` rule after that line, or keep "
                 "%s/ as planning: a rule naming it, `%s/`, and nothing in it tracked."
                 % (STATE_DIR_NAME, STATE_DIR_NAME))
    return "\n".join(lines)


def has_roadmap() -> bool:
    """Whether this directory HAS a roadmap. The check every entry point owes the
    caller: with the work root being the CWD, running from the wrong place is the
    one easy mistake, and its symptom without this is an empty screen or an item
    file written into a repo whose roadmap nobody meant to touch."""
    return roadmap().is_file()


def missing_message() -> str:
    return ("no roadmap here: %s does not exist.\n"
            "The work root is the current directory, so run this from the repo whose\n"
            "roadmap you mean to work, or start one there, from its root:\n"
            "    %s" % (rel(roadmap()), command("init.py")))


def command(script: str, *args: str) -> str:
    """One of the tool's scripts as the reader should type it, from the work root:
    `dfs-foo` in the sandbox, `foo` when the tool is installed, through the flake when it is a store copy
    that `nix run` left on no PATH, and the script itself in a checkout."""
    if str(TOOL_ROOT).startswith("/nix/store/"):
        name = Path(script).stem.replace("_", "-")
        # `dfs-<name>` is what the sandbox puts on its PATH (bare `tree` or `init`
        # would be other programs' names); the bare name is ours only where it
        # resolves into this package, as an installed one does.
        mine = str(TOOL_ROOT.parent.parent) + "/"
        for cmd in ("dfs-" + name, name):
            found = shutil.which(cmd)
            if found and (cmd != name or os.path.realpath(found).startswith(mine)):
                return " ".join((cmd,) + args)
        run = "nix run %s#%s" % (os.environ.get("DFS_FLAKE") or FLAKE, name)
        return " ".join((run, "--") + args) if args else run
    path = rel(SCRIPTS / script)
    return " ".join((("python3 " + path) if script.endswith(".py") else path,) + args)


def rel(p) -> str:
    """A path as a PROMPT should spell it: relative to the CWD a session runs at.

    Absolute when it lies outside the work root, because then there is no relative
    spelling a session could follow — which is the normal case for the TOOL, once
    roadmap-dfs is installed somewhere other than inside the repo it serves.
    """
    p = Path(p).resolve()
    try:
        return str(p.relative_to(work_root()))
    except ValueError:
        return str(p)


def main() -> int:
    if "--task-items-rel" in sys.argv[1:]:
        # `--task-items-rel <task>`: the `items/` that holds <task>'s files, relative to the
        # work root: its item worktree's when it has one (the top-level copy is stale once
        # the task is worked on its branch), else this checkout's.
        i = sys.argv.index("--task-items-rel")
        if i + 1 >= len(sys.argv):
            print("usage: paths.py --task-items-rel <task>", file=sys.stderr)
            return 2
        print(rel(task_items(sys.argv[i + 1])))
        return 0
    if "--task-worktree-items-rel" in sys.argv[1:]:
        # `--task-worktree-items-rel <task>`: where <task>'s `items/` is once it has an item
        # worktree, whether or not it has one yet.
        i = sys.argv.index("--task-worktree-items-rel")
        if i + 1 >= len(sys.argv):
            print("usage: paths.py --task-worktree-items-rel <task>", file=sys.stderr)
            return 2
        print(rel(worktrees() / sys.argv[i + 1] / STATE_DIR_NAME / "items"))
        return 0
    if "--require" in sys.argv[1:]:
        if has_roadmap():
            return 0
        print(missing_message(), file=sys.stderr)
        return 3
    if "--sh" not in sys.argv[1:]:
        print(__doc__, file=sys.stderr)
        return 2
    values = [
        ("DFS_TOOL", TOOL_ROOT), ("DFS_SCRIPTS", SCRIPTS), ("DFS_SKILL", SKILL),
        ("DFS_TEMPLATES", TEMPLATES), ("DFS_EPIC", EPIC),
        ("DFS_WORK_ROOT", work_root()), ("DFS_DIR", state()),
        ("DFS_ROADMAP", roadmap()), ("DFS_ITEMS", items()),
        ("DFS_ARTEFACTS", artefacts()), ("DFS_ORDER", order()), ("DFS_RUNS", runs()),
        ("DFS_PLAYWRIGHT_SHELL_FILE", playwright_shell()),
    ]
    for name, value in values:
        print("export %s=%s" % (name, shlex.quote(str(value))))
    for name, value in (("DFS_SKILL_REL", SKILL), ("DFS_EPIC_REL", EPIC),
                        ("DFS_SCRIPTS_REL", SCRIPTS), ("DFS_ROADMAP_REL", roadmap()),
                        ("DFS_ITEMS_REL", items())):
        print("export %s=%s" % (name, shlex.quote(rel(value))))
    print("export DFS_HAS_ROADMAP=%d" % (1 if has_roadmap() else 0))
    print("export DFS_IGNORED=%d" % (1 if ignored() else 0))
    # Empty on the default branch and on a detached HEAD alike; a writer asks
    # `branch_tag()`, which tells the two apart.
    print("export DFS_TAG=%s" % shlex.quote(branch_tag_or_none() or ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
