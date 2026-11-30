"""Tests for hack/sync-apps.py: `python -m pytest hack/tests` (needs ruamel.yaml and pytest)."""

from __future__ import annotations

import importlib.util
import sys
import textwrap
from pathlib import Path

import pytest

HACK = Path(__file__).resolve().parent.parent
REPO = HACK.parent
_spec = importlib.util.spec_from_file_location("sync_apps", HACK / "sync-apps.py")
sync = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = sync  # dataclasses looks the module up while the class is built
_spec.loader.exec_module(sync)


def dedent(text: str) -> str:
    return textwrap.dedent(text).lstrip("\n")


GROUP_HEADER = """\
---
config:
  repository: https://github.com/mikevader/k3s-cluster-infra-apps.git
  subFolder: {folder}
  # group comment
  clusterResourceWhitelist:
    - group: '*'
      kind: "*"

"""


class Repo:
    def __init__(self, root: Path):
        self.root = root
        self.groups: list[str] = []

    def group(self, name: str, folder: str, applications: str, extra: str = "") -> Path:
        self.groups.append(name)
        (self.root / folder).mkdir(parents=True, exist_ok=True)
        file = self.root / sync.GROUPS_DIR / f"{name}.yaml"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(GROUP_HEADER.format(folder=folder) + extra + "  applications:" + applications)
        self._bootstrap()
        return file

    def app(self, path: str, file: str = "Chart.yaml") -> None:
        (self.root / path).mkdir(parents=True, exist_ok=True)
        (self.root / path / file).write_text("---\n")

    def _bootstrap(self) -> None:
        file = self.root / sync.BOOTSTRAP_FILE
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("---\nconfig:\n  bootstrap:\n" + "".join(f"    - name: {g}\n" for g in self.groups))

    def run(self, *args: str) -> int:
        return sync.main(["--repo", str(self.root), *args])


@pytest.fixture(autouse=True)
def no_github_annotations(monkeypatch):
    """Warnings and errors go to stderr, also when the tests run on GitHub Actions."""
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path)


# ---------------------------------------------------------------------------------------------
# The real repo
# ---------------------------------------------------------------------------------------------


def test_real_repo_plan_has_no_errors():
    plan = sync.make_plan(REPO)
    assert plan.errors == []


@pytest.mark.parametrize("file", sorted((REPO / sync.GROUPS_DIR).glob("*.yaml")), ids=lambda p: p.name)
def test_real_group_files_survive_removing_each_entry(file: Path):
    if file.name == "Chart.yaml":
        pytest.skip("not a group file")
    text = file.read_text()
    for name in list(sync.load(text)["config"]["applications"]):
        sync.edit_applications(text, [name], ["zz-new"])  # verifies itself, raises on a bad edit


# ---------------------------------------------------------------------------------------------
# Adding
# ---------------------------------------------------------------------------------------------


def test_in_sync_changes_nothing(repo: Repo, capsys):
    file = repo.group("media", "apps/40-media", "\n    plex: {}\n    # parked: {}\n")
    repo.app("apps/40-media/plex")
    before = file.read_text()
    assert repo.run("--write", "--prune") == 0
    assert file.read_text() == before
    assert "in sync" in capsys.readouterr().out


def test_adds_new_folder_after_last_entry(repo: Repo):
    file = repo.group(
        "media",
        "apps/40-media",
        dedent("""
            |
                plex:
                  # keep me
                  podSecurity: &privileged
                    enforce: privileged
                jellyfin:
                  podSecurity: *privileged
                # parked: {}
            """)[1:],
    )
    for app in ("plex", "jellyfin", "sonarr", "arr"):
        repo.app(f"apps/40-media/{app}")
    before = file.read_text()
    assert repo.run("--check") == 1
    assert file.read_text() == before
    assert repo.run() == 0  # dry run
    assert file.read_text() == before
    assert repo.run("--write") == 0
    assert file.read_text() == before.replace(
        "      podSecurity: *privileged\n", "      podSecurity: *privileged\n    arr: {}\n    sonarr: {}\n"
    )
    assert repo.run("--check") == 0


def test_commented_entry_is_just_a_comment(repo: Repo):
    file = repo.group("media", "apps/40-media", "\n    plex: {}\n    # sonarr: {}\n")
    repo.app("apps/40-media/plex")
    repo.app("apps/40-media/sonarr")
    assert repo.run("--write") == 0
    assert file.read_text().endswith("  applications:\n    plex: {}\n    sonarr: {}\n    # sonarr: {}\n")


@pytest.mark.parametrize("empty", [" {}\n", "\n", " {}  # none yet\n"])
def test_adds_to_empty_applications(repo: Repo, empty: str):
    file = repo.group("media", "apps/40-media", empty)
    repo.app("apps/40-media/plex")
    assert repo.run("--write") == 0
    comment = "  # none yet" if "#" in empty else ""
    assert file.read_text().endswith(f"  applications:{comment}\n    plex: {{}}\n")


def test_skips_dot_empty_and_reserved_folders(repo: Repo, capsys):
    file = repo.group("test", "apps/90-test", " {}\n")
    repo.app("apps/90-test/.parked")
    (repo.root / "apps/90-test/empty/sub").mkdir(parents=True)
    repo.app("apps/90-test/default")
    repo.app("apps/90-test/media")
    before = file.read_text()
    assert repo.run("--write") == 0
    assert file.read_text() == before
    err = capsys.readouterr().err
    assert "apps/90-test/default: skipped" in err
    assert "apps/90-test/media: skipped" in err
    assert ".parked" not in err and "empty" not in err


@pytest.mark.parametrize("name", ["Plex", "my_app", "-plex", "a" * 64])
def test_invalid_folder_name_fails(repo: Repo, name: str, capsys):
    file = repo.group("media", "apps/40-media", " {}\n")
    repo.app(f"apps/40-media/{name}")
    repo.app("apps/40-media/plex")
    before = file.read_text()
    assert repo.run("--write") == 2
    assert file.read_text() == before
    assert "isn't a valid Kubernetes name" in capsys.readouterr().err


def test_any_folder_content_counts(repo: Repo):
    file = repo.group("media", "apps/40-media", " {}\n")
    repo.app("apps/40-media/raw/nested", "deployment.yaml")
    assert repo.run("--write") == 0
    assert "    raw: {}\n" in file.read_text()


# ---------------------------------------------------------------------------------------------
# Removing
# ---------------------------------------------------------------------------------------------


def test_removal_needs_prune(repo: Repo, capsys):
    file = repo.group("test", "apps/90-test", "\n    gone: {}\n    here: {}\n", extra="  onRemoval: delete\n")
    repo.app("apps/90-test/here")
    before = file.read_text()
    assert repo.run("--check") == 0
    assert repo.run("--write") == 0
    assert file.read_text() == before
    out = capsys.readouterr().out
    assert "- gone (onRemoval: delete) (kept, use --prune to remove)" in out
    assert repo.run("--check", "--prune") == 1
    assert repo.run("--write", "--prune") == 0
    assert file.read_text() == before.replace("    gone: {}\n", "")


def test_removal_keeps_comments(repo: Repo):
    file = repo.group(
        "test",
        "apps/90-test",
        dedent("""
            |
                first: {}
                gone:  # why it was there
                  # quota for gone
                  resourceQuota:
                    hard:
                      pods: "3"  # three
                  script: |
                    # not a comment, part of the scalar
                    echo hi
                # parked: {}
                last: {}
            """)[1:],
    )
    repo.app("apps/90-test/first")
    repo.app("apps/90-test/last")
    assert repo.run("--write", "--prune") == 0
    assert file.read_text().endswith(
        dedent("""
            |
                first: {}
                # why it was there
                  # quota for gone
                # three
                # parked: {}
                last: {}
            """)[1:]
    )


def test_removing_every_entry_leaves_empty_mapping(repo: Repo):
    file = repo.group("test", "apps/90-test", "\n    gone: {}\n    # parked: {}\n")
    assert repo.run("--write", "--prune") == 0
    assert file.read_text().endswith("  applications: {}\n    # parked: {}\n")


def test_entry_with_path_is_kept(repo: Repo, capsys):
    file = repo.group(
        "init",
        "apps/00-init",
        "\n    bootstrap:\n      path: apps-root-config/bootstrap\n    stale:\n      path: apps/elsewhere\n",
    )
    (repo.root / "apps-root-config/bootstrap").mkdir(parents=True, exist_ok=True)
    before = file.read_text()
    assert repo.run("--write", "--prune") == 0
    assert file.read_text() == before
    assert "`stale` path apps/elsewhere doesn't exist" in capsys.readouterr().err


def test_folder_targeted_by_path_is_not_added(repo: Repo):
    file = repo.group("test", "apps/90-test", "\n    helm-test:\n      path: apps/90-test/test-helm\n")
    repo.app("apps/90-test/test-helm")
    before = file.read_text()
    assert repo.run("--write", "--prune") == 0
    assert file.read_text() == before


# ---------------------------------------------------------------------------------------------
# Anchors
# ---------------------------------------------------------------------------------------------


def test_anchor_moves_to_next_alias(repo: Repo):
    file = repo.group(
        "core",
        "apps/10-core",
        dedent("""
            |
                gone:
                  # gone comment
                  podSecurity: &privileged
                    enforce: privileged
                    # inside the anchor
                    warn: privileged
                kept:
                  podSecurity: *privileged  # aliased
                other:
                  podSecurity: *privileged
            """)[1:],
    )
    repo.app("apps/10-core/kept")
    repo.app("apps/10-core/other")
    assert repo.run("--write", "--prune") == 0
    assert file.read_text().endswith(
        dedent("""
            |
                  # gone comment
                    # inside the anchor
                kept:
                  podSecurity: &privileged  # aliased
                    enforce: privileged
                    warn: privileged
                other:
                  podSecurity: *privileged
            """)[1:]
    )


def test_sequence_item_anchor_moves_with_reindent(repo: Repo):
    file = repo.group(
        "test",
        "apps/90-test",
        dedent("""
            |
                gone:
                  egress:
                    - &rule
                      to: a
                      port: 1
                kept:
                  networkPolicy:
                    extraEgress:
                      - *rule
                      - to: b
            """)[1:],
    )
    repo.app("apps/90-test/kept")
    assert repo.run("--write", "--prune") == 0
    assert file.read_text().endswith(
        dedent("""
            |
                kept:
                  networkPolicy:
                    extraEgress:
                      - &rule
                        to: a
                        port: 1
                      - to: b
            """)[1:]
    )


def test_unused_anchor_in_removed_entry_just_goes(repo: Repo):
    file = repo.group("test", "apps/90-test", "\n    gone:\n      x: &unused 1\n    kept: {}\n")
    repo.app("apps/90-test/kept")
    assert repo.run("--write", "--prune") == 0
    assert file.read_text().endswith("  applications:\n    kept: {}\n")


def test_anchor_into_flow_collection_fails(repo: Repo, capsys):
    file = repo.group("test", "apps/90-test", "\n    gone:\n      x: &a\n        k: v\n    kept:\n      y: [*a]\n")
    repo.app("apps/90-test/kept")
    before = file.read_text()
    assert repo.run("--write", "--prune") == 2
    assert file.read_text() == before
    assert "move it by hand" in capsys.readouterr().err


# ---------------------------------------------------------------------------------------------
# Several groups
# ---------------------------------------------------------------------------------------------


def test_move_between_groups_fails(repo: Repo, capsys):
    test = repo.group("test", "apps/90-test", "\n    foo: {}\n")
    home = repo.group("home", "apps/50-home", " {}\n")
    repo.app("apps/50-home/foo")
    before = (test.read_text(), home.read_text())
    assert repo.run("--write", "--prune") == 2
    assert (test.read_text(), home.read_text()) == before
    err = capsys.readouterr().err
    assert "`foo` moved from apps/90-test to apps/50-home" in err
    assert sync.MOVE_DOC in err


def test_same_name_in_two_groups_fails(repo: Repo, capsys):
    repo.group("test", "apps/90-test", "\n    foo: {}\n")
    repo.group("home", "apps/50-home", " {}\n")
    repo.app("apps/90-test/foo")
    repo.app("apps/50-home/foo")
    assert repo.run("--check") == 2
    assert "application names must be unique across groups" in capsys.readouterr().err


def test_new_folder_in_two_groups_fails(repo: Repo, capsys):
    repo.group("test", "apps/90-test", " {}\n")
    repo.group("home", "apps/50-home", " {}\n")
    repo.app("apps/90-test/foo")
    repo.app("apps/50-home/foo")
    assert repo.run("--check") == 2
    assert "an application name can only be in one group" in capsys.readouterr().err


def test_entry_in_two_group_files_fails(repo: Repo, capsys):
    repo.group("test", "apps/90-test", "\n    foo: {}\n")
    repo.group("home", "apps/50-home", "\n    foo: {}\n")
    repo.app("apps/90-test/foo")
    assert repo.run("--check") == 2
    assert "it can only be in one group" in capsys.readouterr().err


def test_folder_without_group_warns(repo: Repo, capsys):
    repo.group("test", "apps/90-test", " {}\n")
    repo.app("apps/60-new/foo")
    assert repo.run("--check") == 0
    assert "apps/60-new: no group has it as `subFolder`" in capsys.readouterr().err


def test_missing_group_file_fails(repo: Repo, capsys):
    repo.group("test", "apps/90-test", " {}\n")
    repo.groups.append("ghost")
    repo._bootstrap()
    assert repo.run("--check") == 2
    assert "ghost.yaml: missing" in capsys.readouterr().err


def test_github_annotations(repo: Repo, capsys, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    repo.group("test", "apps/90-test", " {}\n")
    repo.app("apps/90-test/Bad")
    assert repo.run("--check") == 2
    assert capsys.readouterr().out.startswith("::error::apps/90-test/Bad")
