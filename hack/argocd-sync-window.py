#!/usr/bin/env python3
"""Pause or resume Argo CD auto-sync per AppProject with an always-open sync window.

Every project carries one "managed" sync window that is always open:

    schedule: "* * * * *"   duration: 24h   applications/namespaces/clusters: ["*"]

- running: the window is `kind: allow` (or the project has no sync windows at all)
- paused:  the window is `kind: deny`, so automated sync and self-heal stop for every
           application of the project. With manualSync (default) you can still sync by hand.

Other sync windows of a project are never changed, only reported (state "custom").
The windows are not part of the GitOps manifests (the app-of-apps chart renders none), so
Argo CD does not revert them; the AppProjects are patched with kubectl.

The parent app-of-apps Applications and `bootstrap` live in the `default` project: pause it
too if the app groups themselves (AppProjects, Namespaces, Applications) must not change.

Usage:
  hack/argocd-sync-window.py                        # status of all projects
  hack/argocd-sync-window.py status test-apps
  hack/argocd-sync-window.py pause --all            # pause every project
  hack/argocd-sync-window.py pause media-apps home-apps
  hack/argocd-sync-window.py pause --all --no-manual-sync   # block manual syncs too
  hack/argocd-sync-window.py resume --all
  hack/argocd-sync-window.py pause --all --dry-run  # show the change, patch nothing

Requires kubectl with access to the Argo CD namespace (default argocd-system).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys

MANAGED_WINDOW = {
    "schedule": "* * * * *",
    "duration": "24h",
    "applications": ["*"],
    "namespaces": ["*"],
    "clusters": ["*"],
    "timeZone": "UTC",
}
# fields that identify the managed window (timeZone/manualSync/kind may differ)
IDENTITY = ("schedule", "duration", "applications", "namespaces", "clusters")


class Kubectl:
    def __init__(self, namespace: str, context: str | None) -> None:
        self.base = ["kubectl", "-n", namespace] + (["--context", context] if context else [])

    def json(self, *args: str) -> dict:
        out = self.run(*args, "-o", "json")
        return json.loads(out)

    def run(self, *args: str) -> str:
        result = subprocess.run(self.base + list(args), capture_output=True, text=True)
        if result.returncode != 0:
            raise SystemExit(f"error: kubectl {' '.join(args)}: {result.stderr.strip()}")
        return result.stdout


def is_managed(window: dict) -> bool:
    return all(window.get(k) == MANAGED_WINDOW[k] for k in IDENTITY)


def state(windows: list[dict]) -> str:
    managed = [w for w in windows if is_managed(w)]
    others = [w for w in windows if not is_managed(w)]
    if not managed:
        base = "running (no window)" if not others else "custom"
    else:
        kinds = {w.get("kind") for w in managed}
        base = "paused" if "deny" in kinds else "running"
    if managed and others:
        base += " + custom"
    return base


def describe(window: dict) -> str:
    text = f"{window.get('kind')} '{window.get('schedule')}' for {window.get('duration')}"
    if not window.get("manualSync"):
        text += ", no manual sync"
    if not is_managed(window):
        text += f", apps={','.join(window.get('applications') or [])}"
    return text


def select(projects: dict[str, dict], names: list[str], use_all: bool) -> list[str]:
    if use_all:
        return sorted(projects)
    if not names:
        raise SystemExit("error: name one or more projects, or use --all")
    unknown = sorted(set(names) - set(projects))
    if unknown:
        raise SystemExit(f"error: unknown project(s): {', '.join(unknown)}")
    return names


def show_status(projects: dict[str, dict], apps_per_project: dict[str, int], names: list[str]) -> None:
    rows = []
    for name in names:
        windows = projects[name].get("spec", {}).get("syncWindows") or []
        rows.append(
            (
                name,
                state(windows),
                str(apps_per_project.get(name, 0)),
                "; ".join(describe(w) for w in windows) or "-",
            )
        )
    header = ("PROJECT", "STATE", "APPS", "WINDOWS")
    widths = [max(len(r[i]) for r in rows + [header]) for i in range(3)]
    for row in [header] + rows:
        print("  ".join(row[i].ljust(widths[i]) for i in range(3)) + "  " + row[3])


def desired_windows(windows: list[dict], kind: str, manual_sync: bool) -> list[dict]:
    """Return the project's windows with the managed window set to `kind`."""
    result, found = [], False
    for window in windows:
        if is_managed(window):
            window = {**window, "kind": kind, "manualSync": manual_sync}
            found = True
        result.append(window)
    if not found and (kind == "deny" or any(w.get("kind") == "deny" for w in windows)):
        # pausing a project without the window (resume only needs it if a deny window exists)
        result.append({**MANAGED_WINDOW, "kind": kind, "manualSync": manual_sync})
    return result


def change(kubectl: Kubectl, projects: dict[str, dict], names: list[str], kind: str,
           manual_sync: bool, dry_run: bool) -> None:
    for name in names:
        spec = projects[name].get("spec", {})
        current = spec.get("syncWindows") or []
        desired = desired_windows(current, kind, manual_sync)
        if desired == current:
            print(f"{name}: unchanged ({state(current)})")
            continue
        # `test` makes the patch fail if someone changed the windows in the meantime
        patch = (
            [{"op": "test", "path": "/spec/syncWindows", "value": spec["syncWindows"]},
             {"op": "replace", "path": "/spec/syncWindows", "value": desired}]
            if "syncWindows" in spec
            else [{"op": "add", "path": "/spec/syncWindows", "value": desired}]
        )
        if dry_run:
            print(f"{name}: would set {state(desired)}: {json.dumps(desired)}")
            continue
        kubectl.run("patch", "appproject", name, "--type=json", "-p", json.dumps(patch))
        print(f"{name}: {state(current)} -> {state(desired)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("-n", "--namespace", default="argocd-system", help="Argo CD namespace")
    parser.add_argument("--context", help="kubectl context (default: current)")
    sub = parser.add_subparsers(dest="command")

    status = sub.add_parser("status", help="show the sync window state of projects")
    status.add_argument("projects", nargs="*", help="projects (default: all)")

    for command, help_text in (("pause", "stop auto-sync"), ("resume", "allow auto-sync again")):
        p = sub.add_parser(command, help=help_text)
        p.add_argument("projects", nargs="*", help="projects to change")
        p.add_argument("--all", action="store_true", help="change every project")
        p.add_argument("--dry-run", action="store_true", help="show the change, patch nothing")
        if command == "pause":
            p.add_argument("--no-manual-sync", action="store_true",
                           help="also block manual syncs while paused")

    args = parser.parse_args()
    kubectl = Kubectl(args.namespace, args.context)
    projects = {p["metadata"]["name"]: p for p in kubectl.json("get", "appprojects")["items"]}
    command = args.command or "status"

    if command == "status":
        names = select(projects, getattr(args, "projects", []), not getattr(args, "projects", []))
        apps = kubectl.json("get", "applications")["items"]
        apps_per_project: dict[str, int] = {}
        for app in apps:
            project = app.get("spec", {}).get("project", "default")
            apps_per_project[project] = apps_per_project.get(project, 0) + 1
        show_status(projects, apps_per_project, names)
        return 0

    names = select(projects, args.projects, args.all)
    if command == "pause":
        change(kubectl, projects, names, "deny", not args.no_manual_sync, args.dry_run)
    else:
        change(kubectl, projects, names, "allow", True, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
