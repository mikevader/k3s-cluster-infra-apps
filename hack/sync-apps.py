#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["ruamel.yaml>=0.18"]
# ///
"""Sync the app folders under apps/ into the app-of-apps group files.

The groups come from `config.bootstrap` in apps-root-config/bootstrap/values.yaml. Each group
file apps-root-config/applications/<group>.yaml names its folder in `config.subFolder`
(e.g. apps/40-media). Every folder in it is an application:

- a folder without an entry under `config.applications` is added as `<app>: {}`, after the
  last entry;
- an entry without a folder is removed, but only with --prune (see PRUNE_BY_DEFAULT);
  without it the entry is only reported.

What stays as it is:

- entries with their own `path:` (e.g. `bootstrap`), and folders such an entry points to;
- the properties of existing entries, and every comment. Commented-out entries are plain
  comments: a folder `foo` is added even if `# foo: {}` is in the file. The comments of a
  removed entry stay where the entry was;
- an anchor defined in a removed entry moves to the next entry that uses it.

Folders that are skipped: names starting with a dot, empty folders (git doesn't track them),
and the names in IGNORED (group and project names; reported as a warning).

The run fails (exit 2) and changes nothing when:

- a folder name isn't a valid Kubernetes name (DNS-1123 label);
- an application name would be in two groups: Application names are global in Argo CD, so
  two parents would fight over it. An app moving between groups is moved by hand, see
  docs/cluster-core/argocd.md ("Move an app to another group");
- a group file or folder is missing, or an edit can't be done safely.

The files are edited as text, so everything not added or removed stays byte for byte the
same. Each result is parsed again and compared with the expected values before it is
written.

Usage:
  hack/sync-apps.py                  # show what would change, change nothing
  hack/sync-apps.py --write          # apply the changes
  hack/sync-apps.py --check          # exit 1 if something would change (CI)
  hack/sync-apps.py --write --prune  # also remove entries without a folder

CI: pull requests run the dry run (fails only on errors), and after a merge the workflow
.github/workflows/sync-apps.yaml runs --write and pushes the result to master.

Needs ruamel.yaml: `uv run hack/sync-apps.py`, `pipx run hack/sync-apps.py`, or
`pip install ruamel.yaml`.
"""

from __future__ import annotations

import argparse
import bisect
import copy
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

try:
    from ruamel.yaml import YAML
    from ruamel.yaml.events import (
        AliasEvent,
        DocumentEndEvent,
        DocumentStartEvent,
        MappingEndEvent,
        MappingStartEvent,
        ScalarEvent,
        SequenceEndEvent,
        SequenceStartEvent,
        StreamEndEvent,
        StreamStartEvent,
    )
except ImportError:  # pragma: no cover
    sys.exit(
        "ruamel.yaml is missing: run `uv run hack/sync-apps.py`, `pipx run hack/sync-apps.py`"
        " or `pip install ruamel.yaml`"
    )

REPO = Path(__file__).resolve().parent.parent
BOOTSTRAP_FILE = "apps-root-config/bootstrap/values.yaml"
GROUPS_DIR = "apps-root-config/applications"
APPS_DIR = "apps"

# Folder names that are never applications (group and AppProject names)
IGNORED = {"default", "test", "init", "core", "platform", "observability", "media", "home", "agents"}

# Remove entries without a folder unless --no-prune is given. False while removal is being
# tried out: entries are only reported unless --prune is given.
PRUNE_BY_DEFAULT = False

# Chart default for `onRemoval` (charts/stable/app-of-apps/values.yaml), shown for removals
DEFAULT_ON_REMOVAL = "confirm"

MOVE_DOC = "docs/cluster-core/argocd.md#move-an-app-to-another-group"

# DNS-1123 label: the app name is also the namespace name
NAME_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")

# What can follow the last token of a line before a trailing comment
TRAILING_COMMENT_RE = re.compile(r"^[\s:?\-]*(?:[&!]\S+\s+)*(#.*?)\s*$")


class SyncError(Exception):
    pass


# --------------------------------------------------------------------------------------------
# YAML positions
# --------------------------------------------------------------------------------------------


@dataclass(eq=False)
class Node:
    kind: str  # map, seq, scalar, alias
    start: int  # character index of the node (its anchor, if any)
    end: int  # character index after the node's last character
    anchor: str | None = None
    alias: str | None = None
    value: str | None = None
    flow: bool = False  # flow collection
    in_flow: bool = False  # inside a flow collection
    block_scalar: bool = False
    pairs: list[tuple[Node, Node]] = field(default_factory=list)
    items: list[Node] = field(default_factory=list)

    def get(self, key: str) -> Node | None:
        for k, v in self.pairs:
            if k.kind == "scalar" and k.value == key:
                return v
        return None


def _anchor_name(event) -> str | None:
    anchor = getattr(event, "anchor", None)
    if anchor is None:
        return None
    return getattr(anchor, "value", anchor)


class Document:
    """One YAML document with the character positions of its nodes and comments."""

    def __init__(self, text: str):
        self.text = text
        self.lines = text.splitlines(keepends=True)
        self.line_starts = [0]
        for line in self.lines:
            self.line_starts.append(self.line_starts[-1] + len(line))
        self.nodes: list[Node] = []
        events = YAML().parse(text)
        self.root = self._document(iter(events))
        self.block_scalar_lines: set[int] = set()
        self.last_token_end: dict[int, int] = {}
        for n in self.nodes:
            if n.block_scalar:
                self.block_scalar_lines.update(range(self.line_of(n.start) + 1, self.line_of(n.end - 1) + 1))
            if n.kind in ("scalar", "alias") or n.flow:
                line = self.line_of(n.end - 1) if n.end > n.start else self.line_of(n.start)
                self.last_token_end[line] = max(self.last_token_end.get(line, 0), n.end)

    def _document(self, events) -> Node | None:
        root = None
        documents = 0
        for event in events:
            if isinstance(event, (StreamStartEvent, StreamEndEvent, DocumentEndEvent)):
                continue
            if isinstance(event, DocumentStartEvent):
                documents += 1
                if documents > 1:
                    raise SyncError("only one YAML document per file is supported")
                continue
            root = self._node(event, events, False)
        return root

    def _node(self, event, events, in_flow: bool) -> Node:
        start, end = event.start_mark.index, event.end_mark.index
        if isinstance(event, AliasEvent):
            node = Node("alias", start, end, alias=_anchor_name(event), in_flow=in_flow)
            self.nodes.append(node)
            return node
        if isinstance(event, ScalarEvent):
            node = Node(
                "scalar",
                start,
                end,
                anchor=_anchor_name(event),
                value=event.value,
                in_flow=in_flow,
                block_scalar=event.style in ("|", ">"),
            )
            self.nodes.append(node)
            return node
        if isinstance(event, (MappingStartEvent, SequenceStartEvent)):
            is_map = isinstance(event, MappingStartEvent)
            flow = bool(event.flow_style)
            node = Node("map" if is_map else "seq", start, end, anchor=_anchor_name(event), flow=flow, in_flow=in_flow)
            self.nodes.append(node)
            end_type = MappingEndEvent if is_map else SequenceEndEvent
            last = None
            for child in events:
                if isinstance(child, end_type):
                    node.end = child.end_mark.index if flow else (last.end if last else child.start_mark.index)
                    break
                if is_map:
                    key = self._node(child, events, in_flow or flow)
                    value = self._node(next(events), events, in_flow or flow)
                    node.pairs.append((key, value))
                    last = value
                else:
                    item = self._node(child, events, in_flow or flow)
                    node.items.append(item)
                    last = item
            return node
        raise SyncError(f"unexpected YAML event {event!r}")

    def line_of(self, index: int) -> int:
        return bisect.bisect_right(self.line_starts, index) - 1

    def line_col(self, index: int) -> int:
        return index - self.line_starts[self.line_of(index)]

    def is_comment_line(self, line: int) -> bool:
        return line not in self.block_scalar_lines and self.lines[line].lstrip().startswith("#")

    def is_blank_line(self, line: int) -> bool:
        return line not in self.block_scalar_lines and not self.lines[line].strip()

    def trailing_comment(self, line: int) -> str | None:
        """The comment after the last token of a content line, if any."""
        if self.is_comment_line(line) or line in self.block_scalar_lines:
            return None
        end = self.last_token_end.get(line)
        rest = self.lines[line][end - self.line_starts[line] :] if end is not None else self.lines[line]
        match = TRAILING_COMMENT_RE.match(rest)
        return match.group(1) if match else None

    def comments(self) -> list[str]:
        result = []
        for i, line in enumerate(self.lines):
            if self.is_comment_line(i):
                result.append(line.strip())
            else:
                comment = self.trailing_comment(i)
                if comment:
                    result.append(comment)
        return result


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


# --------------------------------------------------------------------------------------------
# Editing config.applications
# --------------------------------------------------------------------------------------------


def _plain(value):
    """ruamel round-trip data as plain dicts/lists, for comparisons."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def load(text: str):
    return _plain(YAML(typ="safe").load(text))


def edit_applications(text: str, remove: list[str], add: list[str]) -> str:
    """Remove and add entries under config.applications, leaving everything else as it is."""
    if not remove and not add:
        return text
    doc = Document(text)
    config = doc.root.get("config") if doc.root and doc.root.kind == "map" else None
    if config is None or config.kind != "map" or config.flow:
        raise SyncError("no block mapping `config:`")
    apps_key = next((k for k, _ in config.pairs if k.kind == "scalar" and k.value == "applications"), None)
    if apps_key is None:
        raise SyncError("no `config.applications:`")
    apps = config.get("applications")
    empty = (apps.kind == "scalar" and apps.value in ("", "~", "null")) or (apps.kind == "map" and apps.flow and not apps.pairs)
    if not empty and (apps.kind != "map" or apps.flow):
        raise SyncError("`config.applications` must be a block mapping")

    lines = list(doc.lines)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    deleted: dict[int, str | None] = {}  # line -> replacement (kept comment) or None
    inserted_after: dict[int, list[str]] = {}
    replaced: dict[int, str] = {}

    entries = {k.value: (k, v) for k, v in (apps.pairs if not empty else [])}
    spans = []
    for name in remove:
        key, value = entries[name]
        spans.append((key.start, value.end))
        indent = " " * doc.line_col(key.start)
        for line in range(doc.line_of(key.start), doc.line_of(value.end - 1) + 1):
            if doc.is_comment_line(line) or doc.is_blank_line(line):
                continue
            comment = doc.trailing_comment(line)
            deleted[line] = f"{indent}{comment}\n" if comment else None

    def in_removed(node: Node) -> bool:
        return any(s <= node.start < e for s, e in spans)

    # An anchor defined in a removed entry moves to the first alias that still refers to it.
    current: dict[str, Node | None] = {}
    for node in sorted(doc.nodes, key=lambda n: n.start):
        if node.anchor:
            current[node.anchor] = node
        if node.kind != "alias" or in_removed(node):
            continue
        definition = current.get(node.alias)
        if definition is None or not in_removed(definition):
            continue
        replaced_line, extra = _move_anchor(doc, definition, node)
        line = doc.line_of(node.start)
        if line in replaced:
            raise SyncError(f"anchor &{node.alias}: two anchors to move to one line, move them by hand")
        replaced[line] = replaced_line
        if extra:
            inserted_after.setdefault(line, []).extend(extra)
        current[node.alias] = None  # defined at the alias now

    remaining = [k.value for k, _ in (apps.pairs if not empty else []) if k.value not in remove]
    key_line = doc.line_of(apps_key.start)
    if add:
        if empty:
            indent = " " * (doc.line_col(apps_key.start) + 2)
            after = key_line
            if apps.kind == "map":  # `applications: {}`
                replaced[key_line] = _drop_span(doc, key_line, apps.start, apps.end)
        else:
            indent = " " * doc.line_col(apps.pairs[0][0].start)
            after = doc.line_of(apps.pairs[-1][1].end - 1)
        inserted_after.setdefault(after, []).extend(f"{indent}{name}: {{}}\n" for name in add)
    elif not remaining and not empty:
        # every entry removed: leave `applications: {}`
        line = lines[key_line]
        colon = line.index(":", apps_key.end - doc.line_starts[key_line])
        replaced[key_line] = line[: colon + 1] + " {}" + line[colon + 1 :]

    out = []
    for i, line in enumerate(lines):
        if i in deleted:
            if deleted[i] is not None:
                out.append(deleted[i])
        else:
            out.append(replaced.get(i, line))
        out.extend(inserted_after.get(i, []))
    result = "".join(out)
    if not text.endswith("\n"):
        result = result[:-1] if result.endswith("\n") else result
    _verify(text, result, remove, add)
    return result


def _drop_span(doc: Document, line: int, start: int, end: int) -> str:
    text = doc.lines[line]
    offset = doc.line_starts[line]
    return text[: start - offset].rstrip(" ") + text[end - offset :]


def _move_anchor(doc: Document, definition: Node, alias: Node) -> tuple[str, list[str]]:
    name = alias.alias
    snippet = doc.text[definition.start : definition.end]
    if not snippet.startswith(f"&{name}"):
        raise SyncError(f"anchor &{name} doesn't start its node, move it by hand")
    snippet_lines = snippet.split("\n")
    if len(snippet_lines) > 1 and alias.in_flow:
        raise SyncError(f"anchor &{name}: its next alias is in a flow collection, move it by hand")
    alias_line = doc.line_of(alias.start)
    line = doc.lines[alias_line]
    offset = doc.line_starts[alias_line]
    rest = line[alias.end - offset :]
    if len(snippet_lines) > 1 and rest.strip() and not rest.strip().startswith("#"):
        raise SyncError(f"anchor &{name}: its next alias isn't last on its line, move it by hand")
    new_line = line[: alias.start - offset] + snippet_lines[0] + rest
    delta = indent_of(line) - indent_of(doc.lines[doc.line_of(definition.start)])
    extra = []
    for i, text in enumerate(snippet_lines[1:], start=doc.line_of(definition.start) + 1):
        if not text.strip() or doc.is_comment_line(i):
            continue  # comments stay where they were
        if delta < 0 and indent_of(text) < -delta:
            raise SyncError(f"anchor &{name}: can't re-indent it, move it by hand")
        extra.append((" " * delta + text if delta >= 0 else text[-delta:]) + "\n")
    return new_line, extra


def _verify(before: str, after: str, remove: list[str], add: list[str]) -> None:
    expected = copy.deepcopy(load(before))
    apps = expected["config"].get("applications") or {}
    for name in remove:
        del apps[name]
    for name in add:
        apps[name] = {}
    expected["config"]["applications"] = apps
    try:
        actual = load(after)
        actual["config"]["applications"] = actual["config"].get("applications") or {}
    except Exception as e:  # noqa: BLE001
        raise SyncError(f"edit produced invalid YAML ({e}), change the file by hand") from e
    if actual != expected or list(actual["config"]["applications"]) != list(apps):
        raise SyncError("edit changed more than the applications, change the file by hand")
    if Counter(Document(before).comments()) != Counter(Document(after).comments()):
        raise SyncError("edit lost or added a comment, change the file by hand")


# --------------------------------------------------------------------------------------------
# Plan
# --------------------------------------------------------------------------------------------


@dataclass
class Group:
    name: str
    file: Path
    text: str
    config: dict
    sub_folder: str
    entries: dict[str, dict]
    folders: set[str] = field(default_factory=set)
    add: list[str] = field(default_factory=list)
    remove: list[str] = field(default_factory=list)

    def on_removal(self, app: str) -> str:
        return self.entries[app].get("onRemoval") or self.config.get("onRemoval") or DEFAULT_ON_REMOVAL


@dataclass
class Plan:
    groups: list[Group]
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _rel(repo: Path, path: Path) -> str:
    return path.relative_to(repo).as_posix()


def make_plan(repo: Path) -> Plan:
    plan = Plan(groups=[])
    bootstrap = repo / BOOTSTRAP_FILE
    if not bootstrap.is_file():
        plan.errors.append(f"{BOOTSTRAP_FILE}: missing")
        return plan
    names = [g.get("name") for g in ((load(bootstrap.read_text()) or {}).get("config") or {}).get("bootstrap") or []]
    if not names or not all(names):
        plan.errors.append(f"{BOOTSTRAP_FILE}: `config.bootstrap` must list groups with a `name`")
        return plan

    for name in names:
        file = repo / GROUPS_DIR / f"{name}.yaml"
        rel = _rel(repo, file)
        if not file.is_file():
            plan.errors.append(f"{rel}: missing (group `{name}` in {BOOTSTRAP_FILE})")
            continue
        text = file.read_text()
        try:
            config = (load(text) or {}).get("config") or {}
        except Exception as e:  # noqa: BLE001
            plan.errors.append(f"{rel}: {e}")
            continue
        sub_folder = str(config.get("subFolder") or "").strip("/")
        entries = config.get("applications") or {}
        if not sub_folder:
            plan.errors.append(f"{rel}: no `config.subFolder`")
            continue
        if not isinstance(entries, dict):
            plan.errors.append(f"{rel}: `config.applications` must be a mapping")
            continue
        entries = {k: (v if isinstance(v, dict) else {}) for k, v in entries.items()}
        group = Group(name, file, text, config, sub_folder, entries)
        plan.groups.append(group)

        folder = repo / sub_folder
        if not folder.is_dir():
            plan.errors.append(f"{rel}: subFolder {sub_folder} doesn't exist")
            continue
        for child in sorted(folder.iterdir()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            path = _rel(repo, child)
            if child.name in IGNORED:
                plan.warnings.append(f"{path}: skipped, `{child.name}` is a reserved name")
                continue
            if not any(p.is_file() for p in child.rglob("*")):
                continue  # empty: git doesn't track it
            if len(child.name) > 63 or not NAME_RE.match(child.name):
                plan.errors.append(
                    f"{path}: `{child.name}` isn't a valid Kubernetes name"
                    " (lowercase letters, digits and '-', at most 63 characters)"
                )
                continue
            group.folders.add(child.name)

    # Folders an entry points to with `path:` are known, wherever the entry is
    path_targets = set()
    for group in plan.groups:
        for app, value in group.entries.items():
            path = value.get("path")
            if path:
                path = str(path).strip("/")
                path_targets.add(path)
                if not (repo / path).exists():
                    plan.warnings.append(f"{_rel(repo, group.file)}: `{app}` path {path} doesn't exist")

    sub_folders = {g.sub_folder for g in plan.groups}
    apps_dir = repo / APPS_DIR
    if apps_dir.is_dir():
        for child in sorted(apps_dir.iterdir()):
            if child.is_dir() and not child.name.startswith(".") and _rel(repo, child) not in sub_folders:
                plan.warnings.append(f"{_rel(repo, child)}: no group has it as `subFolder`")

    for group in plan.groups:
        group.add = [f for f in sorted(group.folders) if f not in group.entries and f"{group.sub_folder}/{f}" not in path_targets]
        group.remove = [a for a, v in group.entries.items() if not v.get("path") and a not in group.folders]

    # Application names are global in Argo CD: one name, one group
    owners: dict[str, list[Group]] = {}
    for group in plan.groups:
        for app in group.entries:
            owners.setdefault(app, []).append(group)
    for app, groups in owners.items():
        if len(groups) > 1:
            files = " and ".join(_rel(repo, g.file) for g in groups)
            plan.errors.append(f"application `{app}` is in {files}; it can only be in one group")
    adders: dict[str, list[Group]] = {}
    for group in plan.groups:
        for app in group.add:
            adders.setdefault(app, []).append(group)
    for app, groups in adders.items():
        if len(groups) > 1:
            folders = " and ".join(f"{g.sub_folder}/{app}" for g in groups)
            plan.errors.append(f"folders {folders}: an application name can only be in one group")
            continue
        target = groups[0]
        for owner in owners.get(app, []):
            if owner is target:
                continue
            if app in owner.remove:
                plan.errors.append(
                    f"`{app}` moved from {owner.sub_folder} to {target.sub_folder}: move its entry"
                    f" from {_rel(repo, owner.file)} to {_rel(repo, target.file)} by hand, see {MOVE_DOC}"
                )
            else:
                plan.errors.append(
                    f"{target.sub_folder}/{app}: application `{app}` is already in"
                    f" {_rel(repo, owner.file)} ({owner.sub_folder}/{app}); application names must be"
                    f" unique across groups, rename one of the folders"
                )
    return plan


# --------------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------------


def _say(kind: str, message: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::{kind}::{message}")
    else:
        print(f"{kind}: {message}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sync the app folders under apps/ into the app-of-apps group files.",
        epilog="Without --write or --check nothing is changed.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="apply the changes")
    mode.add_argument("--check", action="store_true", help="exit 1 if something would change")
    parser.add_argument(
        "--prune",
        action=argparse.BooleanOptionalAction,
        default=PRUNE_BY_DEFAULT,
        help=f"remove entries without a folder (default: {'on' if PRUNE_BY_DEFAULT else 'off, only report them'})",
    )
    parser.add_argument("--repo", type=Path, default=REPO, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    repo = args.repo.resolve()

    plan = make_plan(repo)
    for warning in plan.warnings:
        _say("warning", warning)
    if plan.errors:
        for error in plan.errors:
            _say("error", error)
        return 2

    changed: list[tuple[Group, str]] = []
    errors = 0
    for group in plan.groups:
        rel = _rel(repo, group.file)
        for app in group.add:
            print(f"{rel}: + {app}")
        for app in group.remove:
            suffix = "" if args.prune else " (kept, use --prune to remove)"
            print(f"{rel}: - {app} (onRemoval: {group.on_removal(app)}){suffix}")
        remove = group.remove if args.prune else []
        try:
            text = edit_applications(group.text, remove, group.add)
        except SyncError as e:
            _say("error", f"{rel}: {e}")
            errors += 1
            continue
        if text != group.text:
            changed.append((group, text))
    if errors:
        return 2

    if not changed:
        if not any(g.remove for g in plan.groups):
            print("in sync")
        return 0
    if args.check:
        print("out of sync: run hack/sync-apps.py --write")
        return 1
    if args.write:
        for group, text in changed:
            group.file.write_text(text)
        print(f"updated {len(changed)} file(s)")
    else:
        print("dry run: use --write to apply")
    return 0


if __name__ == "__main__":
    sys.exit(main())
