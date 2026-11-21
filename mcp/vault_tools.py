"""Vault tools for the homelab MCP server: Arijit's Obsidian vault as plain .md files.

Guardrails live here, not in convention: every path is resolved and must stay inside
the vault, `90 Private/` is refused by every tool, nothing is ever deleted (removal =
vault_move into `_to_delete/`), and every write leaves a `_backup/` copy plus a
`claude:` git commit. No index or database: query/backlinks scan the files per call.
"""
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

import yaml

VAULT = Path(os.environ.get("HOMELAB_VAULT", "/srv/vault/Arijits Notes"))
GIT_DIR = Path(os.environ.get("HOMELAB_VAULT_GIT", "/srv/vault/history.git"))  # outside the synced folder
TMP_DIR = VAULT.parent / ".tmp"          # same filesystem, so os.replace is atomic and Syncthing never sees it
PRIVATE = "90 private"                   # compared casefolded against the first path component
WRITABLE = {".md", ".base", ".canvas"}
MAX_HITS = 100
_LINK = re.compile(r"\[\[([^\]|#^]+)")
_COND = re.compile(r"^\s*([\w./-]+)\s*(!=|>=|<=|=|>|<|\bcontains\b|\bexists\b)\s*(.*?)\s*$", re.I)


class VaultError(ValueError):
    pass


def _rel(p: Path) -> str:
    return p.relative_to(VAULT.resolve()).as_posix()


def _vpath(path: str, write: bool = False) -> Path:
    """Vault-relative path -> absolute path, or VaultError. The only way tools touch disk."""
    raw = Path((path or "").strip() or ".")
    if raw.is_absolute() or ".." in raw.parts:
        raise VaultError(f"refused: '{path}' must be a relative path inside the vault")
    root = VAULT.resolve()
    p = (root / raw).resolve()           # resolves symlinks, so an escape via link is caught below
    if p != root and root not in p.parents:
        raise VaultError(f"refused: '{path}' is outside the vault")
    parts = p.relative_to(root).parts
    if parts and parts[0].casefold().strip() == PRIVATE:
        raise VaultError("refused: '90 Private' is not available to Claude")
    if write:
        if not parts:
            raise VaultError("refused: the vault root itself is not writable")
        if any(part.startswith(".") for part in parts):
            raise VaultError(f"refused: '{path}' is read-only (dot-folders such as .obsidian)")
    return p


def _visible(p: Path) -> bool:
    """False for 90 Private, Syncthing/Obsidian internals and anything that resolves outside the vault."""
    try:
        parts = Path(_rel(p.resolve())).parts
    except ValueError:
        return False
    return bool(parts) and parts[0].casefold().strip() != PRIVATE and \
        not any(part.startswith(".") and part != ".obsidian" for part in parts)


def _notes(base: Path, suffixes=(".md",)):
    for dirpath, dirs, files in os.walk(base):
        d = Path(dirpath)
        dirs[:] = sorted(n for n in dirs if not n.startswith(".") and _visible(d / n))
        for n in sorted(files):
            f = d / n
            if f.suffix.lower() in suffixes and _visible(f):
                yield f


def _mtime(p: Path) -> int:
    return p.stat().st_mtime_ns // 1_000_000   # ms: exact in JSON, fine-grained enough to spot a phone edit


def _git(*args: str, check: bool = True) -> str:
    env = {**os.environ, "GIT_DIR": str(GIT_DIR), "GIT_WORK_TREE": str(VAULT)}
    r = subprocess.run(["git", *args], capture_output=True, text=True, timeout=30, env=env, cwd=VAULT)
    if check and r.returncode:
        raise VaultError(f"git {args[0]} failed: {r.stderr.strip()[:300]}")
    return r.stdout


def _commit(message: str, *paths: Path) -> str | None:
    """Commit just these paths. History is best-effort: a git hiccup must not fail a write that is already on disk."""
    try:
        _git("add", "-A", "--", *[_rel(p) for p in paths])
        _git("-c", "user.name=claude", "-c", "user.email=claude@homelab-mcp",
             "commit", "-q", "-m", f"claude: {message}", "--", *[_rel(p) for p in paths])
        return _git("rev-parse", "--short", "HEAD").strip()
    except Exception:
        return None


def _backup(p: Path) -> Path:
    bdir = VAULT.resolve() / "_backup"
    bdir.mkdir(exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H%M%S")
    dest = bdir / f"{p.stem} {stamp}{p.suffix}"
    n = 1
    while dest.exists():
        n += 1
        dest = bdir / f"{p.stem} {stamp} {n}{p.suffix}"
    dest.write_bytes(p.read_bytes())
    return dest


def _put(p: Path, content: str, what: str) -> dict:
    """Shared write path: backup the old version, replace atomically, commit."""
    if p.suffix.lower() not in WRITABLE:
        raise VaultError(f"refused: only {', '.join(sorted(WRITABLE))} files are writable")
    if p.is_dir():
        raise VaultError(f"refused: '{_rel(p)}' is a folder")
    touched, backup = [p], None
    if p.exists():
        backup = _backup(p)
        touched.append(backup)
    p.parent.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=TMP_DIR)
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
        f.write(content)
    os.chmod(tmp, 0o644)
    os.replace(tmp, p)
    return {"path": _rel(p), "mtime": _mtime(p), "backup": _rel(backup) if backup else None,
            "commit": _commit(f"{what} {_rel(p)}", *touched)}


def _frontmatter(text: str) -> dict:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    try:
        fm = yaml.safe_load(text[3:end])
    except yaml.YAMLError:
        return {}
    return fm if isinstance(fm, dict) else {}


def _scalar(s: str):
    s = s.strip().strip("\"'")
    if s.lower() in ("true", "false"):
        return s.lower() == "true"
    try:
        return float(s) if "." in s else int(s)
    except ValueError:
        return s


def _same(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool) or not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
        return str(a).casefold() == str(b).casefold()
    return a == b


def _match(fm: dict, key: str, op: str, want) -> bool:
    if key not in fm:
        return False
    have = fm[key]
    if op == "exists":
        return True
    if op == "contains":
        if isinstance(have, (list, tuple)):
            # Obsidian nested tags: `tags contains music` also matches music/song
            return any(_same(x, want) or str(x).casefold().lstrip("#").startswith(str(want).casefold().lstrip("#") + "/")
                       for x in have)
        return str(want).casefold() in str(have).casefold()
    if op == "=":
        return _same(have, want)
    if op == "!=":
        return not _same(have, want)
    try:
        a, b = float(have), float(want)
    except (TypeError, ValueError):
        a, b = str(have), str(want)
    return {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]


def register(mcp) -> None:
    @mcp.tool()
    def vault_list(path: str = "", recursive: bool = False) -> list[dict]:
        """List folders and notes in Arijit's Obsidian vault (path relative to the vault root; "" = root).
        Returns path, type, size and mtime (ms). `90 Private` is never listed."""
        base = _vpath(path)
        if not base.is_dir():
            raise VaultError(f"not a folder: {path}")
        out = []
        for d, dirs, files in os.walk(base):
            d = Path(d)
            dirs[:] = sorted(n for n in dirs if _visible(d / n))
            for n in dirs:
                out.append({"path": _rel(d / n) + "/", "type": "folder"})
            for n in sorted(files):
                f = d / n
                if _visible(f) and f.is_file():
                    out.append({"path": _rel(f), "type": "file", "size": f.stat().st_size, "mtime": _mtime(f)})
            if not recursive:
                break
        return out

    @mcp.tool()
    def vault_read(path: str) -> dict:
        """Full text of one vault note. Pass the returned mtime to vault_write as expected_mtime."""
        p = _vpath(path)
        if not p.is_file():
            raise VaultError(f"no such note: {path}")
        return {"path": _rel(p), "mtime": _mtime(p), "content": p.read_text(encoding="utf-8", errors="replace")}

    @mcp.tool()
    def vault_search(query: str, path: str = "", regex: bool = False) -> list[dict]:
        """Full-text search of vault notes (case-insensitive; regex=True for a regular expression).
        Returns path, line number and snippet, at most 100 hits."""
        if not query:
            raise VaultError("empty query")
        try:
            pat = re.compile(query if regex else re.escape(query), re.I)
        except re.error as e:
            raise VaultError(f"bad regex: {e}")
        base, hits = _vpath(path), []
        for f in ([base] if base.is_file() else _notes(base, (".md", ".base", ".canvas"))):
            for i, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if pat.search(line):
                    hits.append({"path": _rel(f), "line": i, "snippet": line.strip()[:300]})
                    if len(hits) >= MAX_HITS:
                        return hits
        return hits

    @mcp.tool()
    def vault_backlinks(path: str) -> list[dict]:
        """Notes that link to this note via [[wikilinks]] (by note name or by path)."""
        p = _vpath(path)
        rel = _rel(p)
        targets = {p.stem.casefold(), rel.casefold(), rel.rsplit(".", 1)[0].casefold()}
        out = []
        for f in _notes(VAULT.resolve(), (".md", ".canvas")):
            if f == p:
                continue
            for i, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if any(m.strip().casefold() in targets for m in _LINK.findall(line)):
                    out.append({"path": _rel(f), "line": i, "snippet": line.strip()[:300]})
        return out

    @mcp.tool()
    def vault_query(where: str, path: str = "") -> list[dict]:
        """Filter notes by frontmatter. Conditions joined with ` and `; operators = != > < >= <= contains exists.
        Examples: `capo = 3`, `tags contains music/song and capo >= 2`, `artist exists`."""
        conds = []
        for part in re.split(r"\s+and\s+", where.strip(), flags=re.I):
            m = _COND.match(part)
            if not m:
                raise VaultError(f"cannot parse condition: '{part}'")
            conds.append((m.group(1), m.group(2).lower(), _scalar(m.group(3))))
        out = []
        for f in _notes(_vpath(path)):
            fm = _frontmatter(f.read_text(encoding="utf-8", errors="replace"))
            if fm and all(_match(fm, k, op, v) for k, op, v in conds):
                out.append({"path": _rel(f), "frontmatter": {k: fm[k] for k, _, _ in conds if k in fm}})
        return out

    @mcp.tool()
    def vault_write(path: str, content: str, expected_mtime: int | None = None) -> dict:
        """Create or replace a note (.md/.base/.canvas only). The previous version is copied to _backup/
        and the change is committed to git. With expected_mtime (from vault_read) the write fails if the
        note changed since it was read, so an edit made on the phone is never overwritten."""
        p = _vpath(path, write=True)
        if expected_mtime is not None:
            if not p.exists():
                raise VaultError("conflict: note no longer exists; read the folder again")
            if _mtime(p) != expected_mtime:
                raise VaultError(f"conflict: note changed since it was read (mtime now {_mtime(p)}); read it again")
        return _put(p, content, "write")

    @mcp.tool()
    def vault_patch(path: str, old: str, new: str) -> dict:
        """Exact string replacement inside a note. `old` must occur exactly once. Backed up and committed like vault_write."""
        p = _vpath(path, write=True)
        if not p.is_file():
            raise VaultError(f"no such note: {path}")
        text = p.read_text(encoding="utf-8")
        n = text.count(old) if old else 0
        if n != 1:
            raise VaultError(f"`old` must occur exactly once, found {n} times")
        return _put(p, text.replace(old, new, 1), "patch")

    @mcp.tool()
    def vault_move(from_path: str, to_path: str) -> dict:
        """Move or rename a note or folder. There is no delete: to remove something, move it into `_to_delete/`
        and Arijit deletes it by hand. Refuses a destination that already exists."""
        src, dst = _vpath(from_path, write=True), _vpath(to_path, write=True)
        if not src.exists():
            raise VaultError(f"no such note or folder: {from_path}")
        if dst.exists() or dst.is_symlink():
            raise VaultError(f"refused: destination already exists: {to_path}")
        if src in dst.parents:
            raise VaultError("refused: cannot move a folder into itself")
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.rename(src, dst)
        return {"from": from_path, "to": _rel(dst), "commit": _commit(f"move {from_path} -> {_rel(dst)}", src, dst)}

    @mcp.tool()
    def vault_history(path: str, limit: int = 20) -> list[dict]:
        """Git history of one note: commit, date, message (newest first)."""
        p = _vpath(path)
        log = _git("log", f"-n{max(1, min(limit, 100))}", "--follow", "--format=%h%x09%cI%x09%s", "--", _rel(p))
        return [dict(zip(("commit", "date", "message"), l.split("\t", 2))) for l in log.splitlines()]

    @mcp.tool()
    def vault_restore(path: str, commit: str) -> dict:
        """Bring back a note as it was at `commit` (from vault_history). The current version is backed up first."""
        p = _vpath(path, write=True)
        if not re.fullmatch(r"[0-9a-f]{7,40}", commit):
            raise VaultError("commit must be a hash from vault_history")
        old = _git("show", f"{commit}:{_rel(p)}")
        return _put(p, old, f"restore {commit}")
