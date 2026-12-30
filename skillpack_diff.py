"""Trace what a SKILL.md package lost between source and installation."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import posixpath
import re
import stat
import sys
import zipfile
import zlib
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from markdown_it import MarkdownIt

from skillpack_report import render

ROOT = "SKILL.md"
MIB = 1024 * 1024
MAX_FILES = 12000
MAX_DOC = 2 * MIB
MAX_TOTAL = 128 * MIB
MAX_EDGES = 25000
MAX_DEPTH = 64
MARKDOWN = MarkdownIt("commonmark", {"maxNesting": 40})


def _plain(info):
    return not (
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _entries(folder):
    if not _plain(folder.lstat()):
        raise ValueError("choose the real skill directory instead of a link")
    pending = [(folder, "")]
    seen = 0
    while pending:
        root, prefix = pending.pop()
        with os.scandir(root) as children:
            for child in children:
                seen += 1
                if seen > MAX_FILES:
                    raise ValueError("too many directory entries")
                if child.name == ".git":
                    continue
                info = child.stat(follow_symlinks=False)
                if not _plain(info):
                    continue
                key = prefix + child.name
                if stat.S_ISDIR(info.st_mode):
                    pending.append((Path(child.path), key + "/"))
                elif stat.S_ISREG(info.st_mode):
                    yield key, Path(child.path)


def _archive(z, prefix):
    files = {}
    if len(z.infolist()) > MAX_FILES:
        raise ValueError("too many ZIP entries")
    for info in z.infolist():
        name = info.orig_filename
        if info.is_dir():
            continue
        parts = name.split("/")
        if (
            "\0" in name
            or "\\" in name
            or any(p in ("", ".", "..") for p in parts)
            or ":" in parts[0]
            or name in files
        ):
            raise ValueError("ambiguous ZIP entry name or duplicate path")
        kind = stat.S_IFMT(info.external_attr >> 16)
        if kind in (0, stat.S_IFREG) and ".git" not in parts:
            files[name] = info
    if prefix is not None:
        prefix = prefix.rstrip("/") + "/"
        selected = {
            name[len(prefix) :]: info
            for name, info in files.items()
            if name.startswith(prefix)
        }
        if not selected:
            raise ValueError("no files found under the given ZIP prefix")
        return selected
    # GitHub-style single wrapper. Multiple roots are never searched recursively.
    parents = {p.partition("/")[0] for p in files}
    if len(parents) == 1 and ROOT not in files:
        prefix = next(iter(parents)) + "/"
        if any(n.casefold() == (prefix + ROOT).casefold() for n in files):
            return {
                name[len(prefix) :]: info
                for name, info in files.items()
                if name.startswith(prefix)
            }
    return files


class Tree:
    """Read only exact names from an index. Never open a path from Markdown."""

    def __init__(self, source, prefix=None):
        self.z = None
        self.total = 0
        self.cache = {}
        if prefix is not None and (isinstance(source, dict) or Path(source).is_dir()):
            raise ValueError("use a prefix only with ZIP inputs")
        if isinstance(source, dict):
            self.files = source
        else:
            path = Path(source)
            if path.is_dir():
                self.files = dict(_entries(path))
            else:
                if not _plain(path.lstat()) or not path.is_file():
                    raise ValueError("expected a directory or regular ZIP file")
                if path.stat().st_size > MAX_TOTAL:
                    raise ValueError("archive exceeds 128 MiB")
                self.z = zipfile.ZipFile(path)
                try:
                    self.files = _archive(self.z, prefix)
                except Exception:
                    self.z.close()
                    raise
        self.folded = defaultdict(list)
        for name in sorted(self.files):
            self.folded[name.casefold()].append(name)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        if self.z:
            self.z.close()

    def read(self, name):
        if name in self.cache:
            return self.cache[name]
        item = self.files[name]
        doc = name.lower().endswith((".md", ".markdown"))
        limit = min(MAX_TOTAL - self.total, MAX_DOC if doc else MAX_TOTAL)
        if isinstance(item, bytes):
            data = item
        else:
            if self.z:
                if item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise ValueError(
                        "only stored and deflated ZIP entries are supported"
                    )
                size = item.file_size
            else:
                size = item.stat().st_size
            if size > limit:
                raise ValueError("reachable file size limit exceeded")
            with self.z.open(item) if self.z else item.open("rb") as f:
                data = f.read(limit + 1)
        if len(data) > limit:
            raise ValueError("reachable file size limit exceeded")
        self.total += len(data)
        digest = hashlib.sha256(data).digest()
        self.cache[name] = (digest, data.decode("utf-8-sig") if doc else None)
        return self.cache[name]


def _links(body):
    """Yield CommonMark destinations and bare path code spans, skipping examples."""
    body = re.sub(
        r"\A---[ \t]*\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)",
        "",
        body,
        count=1,
        flags=re.DOTALL,
    )
    for token in MARKDOWN.parse(body):
        if token.type != "inline":
            continue
        in_link = False
        for part in token.children or []:
            if part.type == "link_open":
                in_link = True
                yield part.attrGet("href"), False
            elif part.type == "link_close":
                in_link = False
            elif part.type == "image":
                yield part.attrGet("src"), False
            elif (
                part.type == "code_inline"
                and not in_link
                and re.fullmatch(r"[^\s\x60<>]+[.][A-Za-z0-9_-]+", part.content)
            ):
                yield part.content, True


def _path(parent, target):
    if not target or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:|^[/#?]", target):
        return None
    target = unquote(re.split("[?#]", target, maxsplit=1)[0])
    if not target or target.endswith("/") or "\0" in target:
        return None
    return posixpath.normpath(posixpath.join(posixpath.dirname(parent), target))


def _outside(name):
    return name in (".", "..") or name.startswith(("../", "/")) or "\\" in name


@dataclass
class Graph:
    parent: dict = field(default_factory=dict)
    broken: dict = field(default_factory=dict)

    def chain(self, name):
        trail = [name]
        while self.parent.get(name) is not None:
            name = self.parent[name]
            trail.append(name)
        return list(reversed(trail))


def trace(tree, hints=None):
    g = Graph()
    if ROOT not in tree.files:
        return g
    todo = deque([(ROOT, 0)])
    g.parent[ROOT] = None
    edges = 0
    while todo:
        name, depth = todo.popleft()
        _, body = tree.read(name)
        if not body:
            continue
        for target, code in _links(body):
            edges += 1
            if edges > MAX_EDGES:
                raise ValueError("too many references")
            key = _path(name, target)
            if not key:
                continue
            if code:
                # Avoid treating sample filenames and shell arguments as requirements.
                choices = [key, _path(ROOT, target)]
                key = next(
                    (
                        p
                        for p in choices
                        if p in tree.files or (hints is not None and p in hints)
                    ),
                    None,
                )
                if key is None:
                    continue
            if key in g.parent:
                continue
            if _outside(key) or key not in tree.files:
                g.broken.setdefault(key, name)
                continue
            if depth >= MAX_DEPTH:
                raise ValueError("reference depth exceeds 64")
            g.parent[key] = name
            todo.append((key, depth + 1))
    return g


def compare(source, package, *, source_prefix=None, package_prefix=None):
    """Compare two directories, ZIPs, or mappings of relative names to bytes."""
    with Tree(source, source_prefix) as src, Tree(package, package_prefix) as dst:
        if ROOT not in src.files:
            raise ValueError("source must contain SKILL.md at its root")
        before = trace(src)
        after = trace(dst, before.parent)
        rows = []
        for name in sorted(before.parent):
            row = {"path": name, "chain": before.chain(name)}
            if name not in dst.files:
                candidates = dst.folded.get(name.casefold(), [])
                if candidates:
                    row["status"] = "case"
                    row["candidates"] = candidates
                else:
                    row["status"] = "missing"
            else:
                changed = src.read(name)[0] != dst.read(name)[0]
                if name not in after.parent:
                    row["status"] = "unlinked"
                    row["changed"] = changed
                elif changed:
                    row["status"] = "changed"
                else:
                    row["status"] = "same"
            rows.append(row)
        for name, parent in sorted(after.broken.items()):
            if name not in before.parent and name not in before.broken:
                rows.append(
                    {
                        "status": "broken",
                        "path": name,
                        "chain": after.chain(parent) + [name],
                    }
                )
        baseline = [
            {"path": k, "chain": before.chain(v) + [k]}
            for k, v in sorted(before.broken.items())
        ]
        counts = Counter(r["status"] for r in rows)
        return {
            "source_files": len(before.parent),
            "checked_bytes": src.total,
            "counts": {
                k: counts[k]
                for k in ("same", "missing", "case", "unlinked", "changed", "broken")
            },
            "differences": len(rows) - counts["same"],
            "files": rows,
            "source_warnings": baseline,
        }


def demo():
    source = {
        ROOT: b"# Publish notes\n\n[Plan](references/plan.md) / [Style](references/style.md)",
        "references/plan.md": b"Read [proofs](proofs.md). Use [template](../assets/notes.txt).",
        "references/style.md": b"Use [colors](../assets/colors.json). Check [past notes](archive.md).",
        "references/proofs.md": b"Use [review checklist](../assets/review.csv).",
        "assets/review.csv": b"name,status\n",
        "assets/notes.txt": b"# Title\n",
        "assets/colors.json": b"{}",
    }
    installed = dict(source)
    del installed["references/proofs.md"]
    installed["assets/Notes.txt"] = installed.pop("assets/notes.txt")
    installed["assets/colors.json"] = b'{"primary":"blue"}'
    return source, installed


def printable(name):
    return json.dumps(name, ensure_ascii=True)[1:-1]


def describe(report):
    lines = [
        f"{report['source_files']} reachable files | {report['differences']} differences"
    ]
    for item in report["files"]:
        if item["status"] == "same":
            continue
        where = " -> ".join(map(printable, item["chain"]))
        if item.get("candidates"):
            where += " (found " + ", ".join(map(printable, item["candidates"])) + ")"
        if item.get("changed"):
            where += " (also changed)"
        lines.append(f"{item['status'].upper():9} {where}")
    for issue in report["source_warnings"]:
        lines.append("SOURCE    " + " -> ".join(map(printable, issue["chain"])))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", help="source skill directory or ZIP")
    parser.add_argument("package", nargs="?", help="installed skill directory or ZIP")
    parser.add_argument("--source-prefix", help="exact folder inside the source ZIP")
    parser.add_argument("--package-prefix", help="exact folder inside the package ZIP")
    parser.add_argument(
        "--demo", action="store_true", help="compare a built-in synthetic example"
    )
    parser.add_argument(
        "--json", action="store_true", help="emit a machine-readable report"
    )
    parser.add_argument(
        "--html", type=Path, metavar="FILE", help="also create a standalone HTML report"
    )
    parser.add_argument(
        "--check", action="store_true", help="exit 1 on packaging differences"
    )
    args = parser.parse_args(argv)
    if args.demo and (
        args.source or args.package or args.source_prefix or args.package_prefix
    ):
        parser.error("use --demo without input paths")
    if not args.demo and not (args.source and args.package):
        parser.error("provide SOURCE and PACKAGE or use --demo")
    try:
        report = (
            compare(*demo())
            if args.demo
            else compare(
                args.source,
                args.package,
                source_prefix=args.source_prefix,
                package_prefix=args.package_prefix,
            )
        )
        if args.html:
            page = render(report)
            with args.html.open("x", encoding="utf-8", newline="\n") as f:
                f.write(page)
    except (
        OSError,
        ValueError,
        RuntimeError,
        zipfile.BadZipFile,
        EOFError,
        zlib.error,
    ) as exc:
        print("skillpack-diff: " + printable(str(exc)), file=sys.stderr)
        return 2
    print(json.dumps(report) if args.json else describe(report))
    return int(args.check and report["differences"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
