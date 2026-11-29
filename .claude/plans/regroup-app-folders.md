# Plan: regroup and rename the app-of-apps folders

Status: **Phase 4 in review (PR #3286); then follow-ups (see log)** · Created 2026-11-28 · Last updated 2026-11-29

This file is the single source of truth for this piece of work. A new session should be able to
continue from here without the original conversation. **Update the Progress checkboxes and the
Log at the end of every work session.**

---

## 1. Goal

Replace the current `cluster-*` group folders with numbered, layer-ordered groups under
`apps/`, and move apps to the group that matches their dependency layer and shared policy.

Why:

- The prefix `cluster-` reads like "a Kubernetes cluster".
- The folders should sort in layer order so people can see it (this has no technical effect).
- Five of the eight group files (critical, platform, utility, media, rpg) are the same
  copy-paste. Only `init` (`onRemoval: preserve`, manual sync for argo-cd) and `test` (quotas,
  network policy, scoped Vault, `onRemoval: delete`) use the group for real policy. Grouping
  should follow dependency layer and policy, not how "critical" something feels.
- Observability is spread over critical, platform and utility. `rpg` has one app.
  `cluster-apps-apps` is empty.

## 2. Target layout (decided)

| Folder | Argo group name | Parent Application / AppProject | Apps |
|---|---|---|---|
| `apps/00-init/` | `init` | `init-apps` | argo-cd, etcd, cluster-resources (+ `bootstrap` entry pointing at `apps-root-config/bootstrap`) |
| `apps/10-core/` | `core` | `core-apps` | cert-manager, democratic-csi, error-pages, longhorn-system, metallb-system, nginx, nvidia, snapshot-controller, traefik |
| `apps/20-platform/` | `platform` | `platform-apps` | authentik, cnpg-system, external-secrets, headlamp, reloader, renovate, vault, vault-operator |
| `apps/30-observability/` | `observability` | `observability-apps` | monitoring-stack, loki, promtail, sloth, uptime-kuma, minio, opnsense |
| `apps/40-media/` | `media` | `media-apps` | plex, jellyfin, arr, filebrowser, ffmpeg, sabnzbd, tautulli, torrent (all in namespace `plex`) |
| `apps/50-home/` | `home` | `home-apps` | actual, mealie, homepage, dmw |
| `apps/90-test/` | `test` | `test-apps` | foundryvtt, hermes, httpbin, openclaw, paperless |

Where each app comes from today:

| App | From | To |
|---|---|---|
| argo-cd, etcd, cluster-resources | cluster-init-apps | 00-init |
| cert-manager, democratic-csi, error-pages, longhorn-system, metallb-system, nginx, nvidia, snapshot-controller, traefik | cluster-critical-apps | 10-core |
| monitoring-stack, loki, promtail, minio, opnsense | cluster-critical-apps | 30-observability |
| authentik, cnpg-system, external-secrets, headlamp, reloader, renovate, vault, vault-operator | cluster-platform-apps | 20-platform |
| sloth | cluster-platform-apps | 30-observability |
| actual, mealie, homepage | cluster-utility-apps | 50-home |
| uptime-kuma | cluster-utility-apps | 30-observability |
| dmw | cluster-rpg-apps | 50-home |
| media apps | cluster-media-apps | 40-media |
| test apps | cluster-test | 90-test |

### Decisions

- **D1 — The number is only in the folder name.** Argo names (group file, parent Application,
  AppProject) have no number: `apps-root-config/applications/<group>.yaml` and parent
  `<group>-apps`. This way renumbering a folder doesn't rename Argo objects. Needs a new
  `folder` field per entry in `apps-root-config/bootstrap/values.yaml` (or just `subFolder` in
  the group file, which already exists; see Phase 2).
- **D2 — `00-init`, not `00-bootstrap`.** An Application called `bootstrap` already exists (the
  chart in `apps-root-config/bootstrap`). Calling the group `bootstrap` too would give
  `bootstrap` plus `bootstrap-apps`, which is confusing.
- **D3 — Keep the namespace label `client: cluster-test`.** It is a label, not a path. It is
  matched by the Vault role `test-namespace`
  (`cluster-platform-apps/vault/templates/cr-raft.yaml`, `bound_service_account_namespace_selector`)
  and excluded in `cluster-platform-apps/external-secrets/templates/secret-store.yaml`.
  Renaming it is a separate, security-relevant change and is out of scope.
- **D4 — Steps of 10** leave room for new layers (e.g. `15-network`). `90-` keeps test at the
  end.
- **D5 — The folder and homepage groupings are independent.** Homepage tabs and groups come
  from `gethomepage.dev/*` annotations. dmw stays in homepage group "RPG" even though its
  folder is `50-home`.
- **D6 — Vault/ESO dependency of core apps is accepted.** Core apps (democratic-csi, longhorn,
  traefik, monitoring, loki, promtail) read secrets via ESO from Vault (platform). There is no
  startup deadlock: Vault's PVC uses Longhorn (the default class), Longhorn only needs
  `minio2-secret` for backups, bank-vaults keeps the unseal keys in a k8s Secret, and ESO
  reaches Vault in-cluster. The real risk is disaster recovery of Vault itself: the Longhorn
  backup credentials live in Vault. This is handled in Phase 6, not by the folder layout.

### Open questions (ask the user before the phase that needs them)

- Q1 (Phase 1): Can `cluster-init-apps/flux/` and `cluster-init-apps/root/` be deleted? Neither
  is listed in any group file. `root` looks like an old app-of-apps that
  `apps-root-config/bootstrap` replaced, and its values only have commented-out entries.
- Q2 (Phase 3): Should `homepage` go into `50-home` (proposed) or `30-observability`?
- Q3 (Phase 5, optional): Should `home` and `media` get stricter defaults (no `*`
  clusterResourceWhitelist, `podSecurity: restricted`)?

## 3. How the app-of-apps works (needed context)

**Since PR #3280 (2026-11-28) the templates are no longer in this repo.** They live in
published charts in the sibling `charts` repo (`../charts`, published to
`https://mikevader.github.io/charts`):

- `charts/stable/app-of-apps-bootstrap`: dependency of `apps-root-config/bootstrap/Chart.yaml`
- `charts/stable/app-of-apps`: dependency of `apps-root-config/applications/Chart.yaml`; it
  holds the chart defaults (`values.yaml`: podSecurity, onRemoval, guardrail defaults) and the
  templates `00-appprojects`, `01-namespace-resources`, `02-application`

Both dependencies are pinned (`version: 1.0.0`) and aliased `config`, so **every setting in
`bootstrap/values.yaml` and in each group file sits under a top-level `config:` key**. The
`charts/` subfolders are gitignored. Run `helm dependency build` in both folders before
`helm template`.

- `apps-root-config/bootstrap` (Application `bootstrap`, in group init, project `default`)
  renders one parent Application per entry in `config.bootstrap`: name `{{ .name }}-apps`,
  path `config.path` (default `apps-root-config/applications`), valueFiles `{{ .name }}.yaml`,
  automated prune + selfHeal, **no finalizer, no sync-wave** (checked in app-of-apps-bootstrap
  1.0.0).
- `apps-root-config/applications` is rendered once per group. Its Helm release name is the
  parent Application name (e.g. `cluster-media-apps-apps`), so the **AppProject name is the
  parent name** (app-of-apps `templates/00-appprojects.yaml`, `{{ .Release.Name }}`).
- For every entry in `applications:`, it creates an Application named after the key (wave 10,
  project = release name, path `<subFolder>/<key>` unless `path:` is set). It also creates a
  Namespace (unless `disableNamespaceCreation`) with PSA labels, onRemoval sync-options and
  optional LimitRange/ResourceQuota/NetworkPolicy/Vault SecretStore.
- `onRemoval` (app-of-apps chart `values.yaml`): `confirm` by default, `preserve` for init, `delete` for test.
  With `confirm`, removing an app from a group makes the old parent wait for approval. Moving
  an app to another group is safe: the new parent adopts the Application and Namespace.
- Child Application names = keys, so they **don't change** when moving groups. Only
  `spec.project` and `spec.source.path` change.
- `hack/argocd-sync-window.py` (untracked, local) pauses or resumes auto-sync per AppProject
  with an always-open deny/allow window. The `default` project holds `bootstrap` and all
  parents.
- `hack/sync-apps.py` (untracked, local) adds new app folders to group files. It already
  expects the `config:` wrapper, so it matches the current layout. It reads the group list
  from `bootstrap/values.yaml` and each group's `subFolder`, so it should keep working after
  the rename (check it once in Phase 4).

## 4. Things a new session must know

- **Unrelated staged changes exist** in the main working tree (`git status` on 2026-11-28):
  `cluster-critical-apps/democratic-csi/nfs.yaml`, `longhorn-system/fio-cmp*.yaml`,
  `longhorn-system/kustomization copy.yaml`, `longhorn-system/values copy.yaml`,
  `docs/Performance.numbers`, `docs/multicluster-setup.excalidraw`, `docs/network.drawio`.
  These are the user's own work. **Do not commit them with this work and do not delete them.**
  Work in a separate worktree or branch off `master`, and ask the user what to do with them
  before `git mv` touches `cluster-critical-apps/longhorn-system` (the staged files would move
  along).
- Main branch is `master`. Never push or merge without the user asking.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. PR body ends with
  `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- `.claude/worktrees/*` contain old copies of the repo. Ignore them in greps
  (`--exclude-dir=.claude`).
- Homepage annotation rules are in `AGENTS.md` and `docs/apps/homepage.md`. Apps in the test
  group keep the `🧪 Test · ` description prefix.

## 5. Phases

Each phase is one PR, unless noted. Phases 1–2 change nothing at runtime. Phase 3 is the
cutover.

### Phase 0 — Read-only checks against the live cluster ✅ (2026-11-28)

- [x] Baseline of all Applications: see §8. 53 Applications; all Healthy, all Synced except
      the pre-existing drift listed below.
- [x] AppProjects: `cluster-{apps,critical,init,media,platform,rpg,utility}-apps-apps`,
      `cluster-test-apps`, `default`. The parent and AppProject for the test group are
      **`cluster-test-apps`** (bootstrap entry `cluster-test`), not `cluster-test-apps-apps`.
- [x] Nothing depends on AppProject or parent names. The live `argocd-rbac-cm` only has
      `g, fb-admins, role:admin`, `policy.default: role:readonly`, `scopes: [groups]`. No
      project scopes. `argocd-notifications-cm` has no project references, no PrometheusRule
      uses a `project` label, and there are no `argocd_app_info` references in the repo. The
      only hits are usage examples in `hack/argocd-sync-window.py`, so update those in
      Phase 3.
- [x] `hack/argocd-sync-window.py status` works: all 9 projects are `running` (managed window
      `allow`). App counts: critical 14, platform 9, media 8, test 5, utility 4, init 3, rpg 1,
      apps 0, default 9.
- [x] Argo CD **v3.6.3**, resource tracking = **annotation** (default). Every adopted resource
      carries `argocd.argoproj.io/tracking-id: <parent>:<group>/<kind>:<ns>/<name>`. The new
      parent overwrites it on adoption. Child Applications are applied client-side (they have
      `kubectl.kubernetes.io/last-applied-configuration`).

Findings that matter for later phases:

- **F1 — Delete hooks on longhorn-system and nvidia (important).** Live finalizers:
  `longhorn-system` has `pre-delete-finalizer.argocd.argoproj.io[/cleanup]`, and `nvidia` has
  `post-delete-finalizer.argocd.argoproj.io[/cleanup]`. If either **Application** is deleted,
  Argo runs the chart's delete hooks (for Longhorn: the uninstall job). The cutover must
  **never delete a child Application**; they are only adopted. During the cutover there
  should be no Prune/Delete confirmation prompts for child Applications or Namespaces. **If
  one appears, stop and don't approve it.**
- **F2 — Pre-existing drift (not caused by this work, don't mistake it for cutover fallout):**
  - Parent `cluster-critical-apps-apps` is OutOfSync on Application `longhorn-system`. The
    spec matches the last-applied state. The diff is most likely the delete-hook finalizers
    that Argo adds (F1) or the defaulted `syncPolicy.automated.enabled: true`. The parent
    sync itself shows "successfully synced".
  - `monitoring-stack` is OutOfSync on 4 cert-manager objects of the kube-prometheus admission
    webhook: Certificates `monitoring-stack-kube-prom-admission` and `-root-cert`, Issuers
    `-root-issuer` and `-self-signed-issuer`.
  - `nvidia` sync status is Unknown (ComparisonError): the server-side diff dry-run of
    DaemonSet `nvidia-node-feature-discovery-worker` fails because
    `livenessProbe.grpc: Forbidden`.
  Optionally fix these before Phase 3, so a clean "all Synced" baseline is easy to compare.
  At minimum, expect exactly these three after the cutover.
- **F4 — Old parents are not tracked by `bootstrap` (found after the Phase 1 merge,
  important).** `cluster-{critical,init,media,platform,rpg,utility}-apps-apps` have **no
  `argocd.argoproj.io/tracking-id`**. They were probably created by hand or under label
  tracking long ago. `bootstrap` lists them in `status.resources` but doesn't own them, so it
  **never prunes them** when they're removed from git. Only `cluster-test-apps` carries
  `tracking-id: bootstrap:…`, so bootstrap would prune that one. Child Applications and
  Namespaces are tracked normally (by their parent). Consequences for the cutover:
  - The old parents have to be **deleted by hand**, and that delete must **not cascade**.
    Use `kubectl -n argocd-system delete application <old-parent>`. The parents have no
    finalizer, so the delete only removes the Application object. **Don't** use the Argo UI
    delete or `argocd app delete` without `--cascade=false`: both default to a cascading
    (foreground) delete, which would delete every child Application of the group, and with
    it longhorn-system's pre-delete uninstall hook (F1).
  - If the old parents aren't deleted, they still won't harm anything after the merge: their
    values file is gone, so every sync fails with a ComparisonError and nothing gets applied
    or pruned. But they would show as broken, and they'd fight the new parents if their file
    came back (rollback).
  - The new parents are created by `bootstrap` and carry a tracking-id, so this problem goes
    away after the cutover.
- **F3** — The child Application `bootstrap` (project `default`) is owned by
  `cluster-init-apps-apps`. After the cutover, `init-apps` owns it, and `init-apps` itself is
  created by `bootstrap`. This is the same self-referencing loop as today, so no change.

### Phase 1 — Cleanup (no moves)

Branch `chore/app-groups-phase1-cleanup` (from `master`, 2026-11-28).

- [x] Q1 answered yes: deleted `cluster-init-apps/flux/` and `cluster-init-apps/root/`
      (`git rm`). Flux itself still runs (`flux-system` namespace, used by `gitops-private`).
      It was not installed from this folder, since no Argo app pointed at it. There is no
      Application `root` in the cluster.
- [x] Removed the empty group: `apps-root-config/applications/cluster-apps-apps.yaml` and its
      entry in `apps-root-config/bootstrap/values.yaml`. `helm template` of bootstrap now
      renders 7 parents.
- [x] `cluster-critical-apps/descheduler/` (empty, untracked): removed locally.
- [x] Renamed `cluster-critical-apps/minio/dashboard-minio-server-metrics-cm copy.yaml` →
      `dashboard-minio-server-metrics-cm.yaml` (`git mv`). It's a plain directory app, so the
      file name has no effect at runtime.
- [x] Committed, pushed, PR #3284.
- [x] Merged 2026-11-28 (`66b38d9e`). After merge:
      - `bootstrap` synced the merge commit (23:10:24Z) but **did not prune**
        `cluster-apps-apps-apps`. The parent's own sync then failed with a ComparisonError
        (its values file was gone). The user deleted the AppProject and then the Application
        by hand in the Argo UI (23:10:55Z / 23:11:09Z). Both are now NotFound.
      - Other apps are unchanged: still only the F2 drift (critical parent, monitoring-stack,
        nvidia).
      - Root cause → **F4** (see Phase 0 findings): the old parents aren't tracked by
        `bootstrap`. This changed the Phase 3 cutover procedure.
- Leftover for Phase 4: `docs/getting-started/quickstart.md:167` still lists
  `cluster-apps-apps/`. The whole tree there gets rewritten in Phase 4.

### Phase 2 — Template prep (optional; render must not change)

Goal: the cutover PR only moves files and changes values. This phase is **optional**. The
cutover works without it, because `subFolder` per group file is already enough to separate
the folder name from the group name (D1). Don't add a `folder` field.

- [ ] Parent sync-waves. This is now a change in the **charts repo**, not here:
      1. `../charts/charts/stable/app-of-apps-bootstrap/templates/`: add an optional
         per-entry `syncWave` (annotation `argocd.argoproj.io/sync-wave`). Without a value,
         nothing is rendered. Bump the chart version (minor), regenerate the README
         (`./hack/gen-helm-docs.sh stable app-of-apps-bootstrap`), add or extend the Minitest
         in `test/stable/app-of-apps-bootstrap/`. Separate PR in the charts repo; wait for it
         to be published.
      2. Here: bump `apps-root-config/bootstrap/Chart.yaml` to the new version and set
         `syncWave` per entry (init 0, core 10, platform 20, observability 30, media 40,
         home 50, test 90).
      Note: waves only order the apply step inside the `bootstrap` sync. They don't wait for
      children to be healthy. Nice to have, so skip it if the charts round trip isn't worth it.
- [ ] Verify with a render diff (should be empty apart from the wave annotation):
      ```sh
      (cd apps-root-config/applications && helm dependency build)
      (cd apps-root-config/bootstrap && helm dependency build)
      for g in apps-root-config/applications/cluster-*.yaml; do
        n=$(basename $g .yaml)
        helm template "$n-apps" apps-root-config/applications -f "$g" > "$SCRATCH/before-$n.yaml"   # on master
      done
      helm template bootstrap apps-root-config/bootstrap > "$SCRATCH/before-bootstrap.yaml"
      # repeat on the branch, then diff
      ```
      `$SCRATCH` = the session's scratchpad directory (not `/tmp`).

### Phase 3 — Cutover (one PR, one merge, done during a maintenance window)

Make the changes on a branch:

- [x] Q2: went with the default, `homepage` → `50-home` (the user said to start Phase 3
      without changing it).
- [x] The staged files from §4 are gone from the working tree (checked 2026-11-28), so there
      is nothing to ask.
Branch `refactor/app-groups-layout` (from `master` at `66b38d9e`, 2026-11-29).

- [x] `git mv` every app folder to its target (table in §2). The parked dot-folders in
      `cluster-test/` (`.homarr`, `.mealie`, `.bouncer`, … are not deployed) moved to
      `apps/90-test/`. The old `cluster-*/.gitkeep` files were deleted and the old folders
      are gone.
- [x] Create the new group files `apps-root-config/applications/{init,core,platform,observability,media,home,test}.yaml`
      from the old ones (`git mv` the closest old file so history is kept). Everything stays
      under the top-level `config:` key (`config.subFolder`, `config.applications`, …); YAML
      anchors work inside it.
      - `cluster-init-apps.yaml` → `init.yaml`, `subFolder: apps/00-init`. Keep
        `onRemoval: preserve` and the `bootstrap` entry (`path: apps-root-config/bootstrap`,
        project `default`).
      - `cluster-critical-apps.yaml` → `core.yaml`, `subFolder: apps/10-core`. Remove
        monitoring-stack, loki, promtail, minio, opnsense. Keep the `&privileged` anchor for
        democratic-csi, longhorn, metallb, nvidia.
      - new `observability.yaml` (copy of `core.yaml` header), `subFolder: apps/30-observability`.
        Move these entries over **with their settings**: `monitoring-stack` (helmServerSideApply,
        privileged PSA), `loki` (helmServerSideApply, serverSideDiff), `promtail` (privileged
        PSA), `minio: {}`, `opnsense: {}`, `sloth: {}`, `uptime-kuma: {}`. Define the
        `&privileged` anchor again in this file (YAML anchors don't work across files).
      - `cluster-platform-apps.yaml` → `platform.yaml`, `subFolder: apps/20-platform`, without
        sloth.
      - `cluster-media-apps.yaml` → `media.yaml`, `subFolder: apps/40-media`.
      - `cluster-utility-apps.yaml` → `home.yaml`, `subFolder: apps/50-home`, without
        uptime-kuma, plus `dmw: {}`.
      - `cluster-test.yaml` → `test.yaml`, `subFolder: apps/90-test`. Keep the
        `client: cluster-test` label (D3) and all guardrails. Update the commented `path:`
        examples to `apps/90-test/...`.
      - Delete `cluster-rpg-apps.yaml`.
- [x] `apps-root-config/bootstrap/values.yaml`: replace `config.bootstrap` with
      `init, core, platform, observability, media, home, test` (+ syncWave if Phase 2 added it).
- [x] CI: Lint failed at first. yamllint hit syntax errors on 4 Helm templates (Go template
      syntax) that only got linted because the move touches every file. With the user's OK,
      `apps/*/*/templates/` was added to the yamllint `ignore` list in
      `.github/linter/yamllint/.yamllint.yaml` (commit "ci(lint): skip Helm templates in
      yamllint"). Lint is green now.
- [x] Committed, pushed, PR #3285. **Don't merge** until the cutover procedure below starts (step 3).
- [ ] Don't bump the app-of-apps chart versions in the same PR. If Renovate has an open PR for
      `app-of-apps` / `app-of-apps-bootstrap`, merge or hold it **before** the cutover, so
      only one thing changes at a time.
- [x] Update every path reference (find with
      `grep -rIn --exclude-dir=.git --exclude-dir=.claude --exclude-dir=.disabled -E "cluster-(init|critical|platform|utility|media|rpg|apps)-apps|cluster-test/" .`).
      Known places on 2026-11-28:
      - `.github/renovate.json5:13`: `'/cluster-platform-apps/renovate/.+\\.yaml$/'` →
        `'/apps/20-platform/renovate/.+\\.yaml$/'`
      - comments in the test group file header, `vault/templates/cr-raft.yaml` (comments only; the label stays),
        `external-secrets/templates/secret-store.yaml` (comments only),
        `traefik/values.yaml:153`, `paperless/README.md:51`
      - `hack/argocd-sync-window.py` usage examples (parent names), `hack/sync-apps.py`
      Done with a script that maps each `cluster-*/<app>` to `apps/NN-<group>/<app>` across
      the repo, docs included, so no doc link breaks at merge. The homepage convention in
      `AGENTS.md`, `docs/apps/homepage.md` and `docs/cluster-core/app-groups.md` now says
      `apps/90-test/`. **Left for Phase 4** (narrative, not paths): the trees and layer text
      in `docs/getting-started/{architecture,quickstart}.md`, "deployed in
      `cluster-utility-apps`" in the homepage ADR, the group-name wording in
      `docs/cluster-core/app-groups.md` (section "cluster-test" etc.).
- [x] Verify the render before merging (2026-11-29, script at
      `<scratchpad>/compare.py`; it renders master and the branch with `helm template` and
      compares the JSON). Result: 45 child Applications before and after, same names; **no
      other resource changed** (Namespaces incl. PSA labels and onRemoval annotations, quotas,
      policies, SecretStores) apart from `project`/`path`; every AppProject spec is the same
      as its predecessor's; every `path` exists; `bootstrap` renders the 7 new parents;
      `hack/sync-apps.py --check` exits 0. What to check:
      - `helm template` each new group: each app appears exactly once across all groups, with
        `path: apps/NN-<group>/<app>`. Compare against the Phase 0 baseline (same app names,
        same destination namespaces, same Namespace labels/annotations apart from the
        tracking).
      - Every `path:` points at an existing folder: script it with `yq` or `grep` and `test -d`.
      - `helm template bootstrap apps-root-config/bootstrap` lists the 7 new parents.

Cutover procedure (needs the user, it touches the live cluster; get confirmation for each step):

Rules for the whole procedure:

- **Never approve a Prune/Delete confirmation for a child Application or Namespace** (F1:
  longhorn-system and nvidia have delete hooks).
- **Delete old parents only with `kubectl delete application`** (F4). Never use the UI or a
  cascading `argocd app delete`.
- `OLD` = `cluster-critical-apps-apps cluster-init-apps-apps cluster-media-apps-apps cluster-platform-apps-apps cluster-rpg-apps-apps cluster-utility-apps-apps cluster-test-apps`
- `NEW` = `init-apps core-apps platform-apps observability-apps media-apps home-apps test-apps`

1. Pre-flight:
   - Everything Synced/Healthy except the F2 drift.
   - No old parent has finalizers:
     `for a in $OLD; do kubectl -n argocd-system get application $a -o jsonpath="{.metadata.name} {.metadata.finalizers}{'\n'}"; done`
     must print only names. **If a finalizer is listed, stop**: remove it
     (`kubectl patch … --type=json -p '[{"op":"remove","path":"/metadata/finalizers"}]'`)
     before step 4.
2. Pause auto-sync for everything: `hack/argocd-sync-window.py pause --all`. This includes
   `default`, which holds `bootstrap` and all parents (old and new). Manual sync stays
   allowed.
3. Merge the PR.
4. Delete the old parents **without cascading**:
   `kubectl -n argocd-system delete application $OLD`. Check that all child Applications
   still exist: 45 Applications left (52 today − 7 parents), including `bootstrap`. The children keep
   running under their old AppProjects for now.
5. Sync `bootstrap` manually (UI "Sync" or `argocd app sync bootstrap`). No prune is needed,
   since the old parents are already gone. Expected: 7 new parents (`$NEW`), in project
   `default` and therefore still paused.
6. Sync each new parent manually, in layer order: init → core → platform → observability →
   media → home → test. Each one creates its new AppProject, which has no sync window, so
   its children auto-sync again. It also adopts the Namespaces (tracking-id is overwritten)
   and updates the child Applications (`project`, `path`). The content is the same, so
   children should end up Synced with no resource changes. Before syncing each parent, check
   its diff: the only changes should be to Applications (project/path/tracking) and
   Namespaces (tracking). There must be **no deletions**.
7. `init` contains `argo-cd` with `disableAutoSync`: after its path changes, sync it by hand
   and check that the diff is empty first.
8. Check: every Application is Synced/Healthy (apart from F2), with the new project and path.
   Compare against the baseline (§8):
   `kubectl -n argocd-system get applications -o custom-columns=NAME:.metadata.name,PROJECT:.spec.project,PATH:.spec.source.path,SYNC:.status.sync.status,HEALTH:.status.health.status`
9. Delete the orphaned old AppProjects (`cluster-*-apps-apps`, `cluster-test-apps`). They
   still carry the deny window. First check that no Application references them:
   `kubectl -n argocd-system get applications -o json | jq -r '.items[].spec.project' | sort | uniq -c`.
   An AppProject delete doesn't cascade to Applications, but it would break any app still
   pointing at it. Then `kubectl -n argocd-system delete appproject <old>`.
10. Resume: `hack/argocd-sync-window.py resume --all`. Check `status` shows all projects as
    running.

Rollback (before step 9): revert the merge commit, pause, delete the **new** parents with
`kubectl delete application` (they are tracked by bootstrap, but they have no finalizer either,
so check first), sync `bootstrap` (it recreates the old parents), then sync the old parents.
After step 9, the old AppProjects are recreated by the old parents.

### Phase 4 — Docs and conventions

Branch `docs/app-groups-phase4` (2026-11-29). The path references were already updated in
Phase 3; this phase covers the narrative.

- [x] `AGENTS.md` (writing-for-agents skill loaded): infra apps live in `apps/NN-<group>/<app>/`
      with the layer list; dev apps are a separate line (still `cluster-*`). The group file is
      `<group>.yaml` (parent/AppProject `<group>-apps`) over the published app-of-apps chart
      defaults (`config:`). The app-groups pointer now also fires on "choosing its group" and
      "adding, renaming or removing a group". "cluster-test apps" → "test-group apps"
      (label `client: cluster-test` named where it matters).
- [x] `docs/cluster-core/app-groups.md`: new **Groups** table (folder, group file,
      parent/AppProject, what goes there) + rule "pick by what the app is". Chart defaults
      and `_helpers.tpl` now point at the app-of-apps chart, not this repo. The override
      example is wrapped in `config:`. "cluster-test" → "Test group". New section **Adding,
      renaming or removing a group**: parents have no finalizer; delete only with
      `kubectl delete application` (UI/CLI cascade by default); the AppProject stays behind;
      pause/resume with the sync-window script; this plan is referenced as the runbook.
- [x] `docs/getting-started/architecture.md`: tree, deployment layers (+ note that layers
      don't wait for each other) and mermaid subgraphs (core/platform/observability).
      `quickstart.md`: tree.
- [x] `docs/platform/external-secrets.md`, `apps/90-test/paperless/README.md`: "test group"
      for the group, `client=cluster-test` kept for the label. No links pointed at the
      renamed anchors.
- [x] `docs/adr/homepage-dashboard.md`: a note at the top only (history untouched).
- [x] New `docs/adr/app-group-layout.md` (D1–D6 + F4 consequence), linked in `mkdocs.yaml`
      under Decisions.
- [x] `hack/sync-apps.py --check` → exit 0 (checked in Phase 3).
- Left as is on purpose: the comment "whole cluster-test group" in
  `apps/20-platform/vault/templates/cr-raft.yaml` sits **inside** the Vault policy HCL, so
  changing it would change the Vault CR and re-run the bank-vaults configurer. It's not
  worth a runtime change.
- [ ] Optional, charts repo: example comments in `charts/stable/app-of-apps/values.yaml`
      (`cluster-*`). Do it on the next chart change.
- [ ] `../k3s-cluster-dev-apps` still uses `cluster-*`. Out of scope unless the user asks.
- [x] Hack scripts (user's choice): `hack/argocd-sync-window.py` is committed with this
      phase, since app-groups.md references it. `hack/sync-apps.py` stays local and
      untracked.

### Phase 5 — Optional hardening of groups

- [x] Ask Q3 (2026-11-29): tighten both AppProjects; `restricted` only for homepage + actual.
- [x] `media`: `allowAllNamespaces: false` (destination `plex` only), `clusterResourceWhitelist: []`.
- [x] `home`: `allowAllNamespaces: false`, whitelist only ClusterRole/ClusterRoleBinding `homepage`.
- [x] `enforce: restricted` for homepage (already passes) and actual (`podSecurityContext.seccompProfile:
      RuntimeDefault`, its only gap). Checked with `kubectl create --dry-run=server` of the rendered
      Deployment under another name (the namespace warns at `restricted`).
- [ ] Later, per app: plex group (9 of 10 pods fail `restricted`; filebrowser runs as root), mealie,
      dmw. Find gaps with `kubectl label --dry-run=server --overwrite ns <ns>
      pod-security.kubernetes.io/enforce=restricted`.

### Phase 6 — Vault disaster-recovery gaps (independent of the folder layout)

- [ ] Ask the user whether break-glass copies already exist outside the cluster for: minio2
      credentials (Longhorn backup target), Vault unseal keys + root token (bank-vaults k8s
      Secret), TrueNAS API credentials (democratic-csi driver config).
- [ ] Optional: scheduled Vault raft snapshots to minio2 or the NAS (none are configured in
      `vault/templates/cr-raft.yaml` today).
- [ ] Runbook `docs/runbooks/vault-cold-restore.md`: restore Vault on an empty cluster.
- [ ] Comment in the Vault chart: Vault, ESO and authentik must never depend on storage or
      secrets that come from Vault (e.g. never put them on the democratic-csi NFS class).

## 6. Progress

| Phase | State | PR | Notes |
|---|---|---|---|
| 0 Live checks | done 2026-11-28 | – | no blockers; F1 delete hooks, F2 pre-existing drift |
| 1 Cleanup | done 2026-11-29 | #3284 | parent + AppProject removed by hand (F4) |
| 2 Template prep (optional) | skipped (user, 2026-11-29) | | needs a charts-repo release (app-of-apps-bootstrap) |
| 3 Cutover | done 2026-11-29 | #3285 | all 7 groups migrated, old parents/projects removed; F5, F6 found |
| 4 Docs | done 2026-11-29 | #3286 | |
| 5 Hardening (optional) | in review | #3293 | AppProjects media/home; restricted for homepage + actual |
| 6 Vault DR (optional) | todo | | |

## 7. Log

Add a dated entry for each session: what was done, what was verified, what's next, and
anything surprising.

- **2026-11-28** — Analysis and plan written (no code changes). Current groups, dependencies
  and references were looked at; the findings are in §2–§5. Next: Phase 0.
- **2026-11-28** — Revised after PR #3280: the templates now live in the published charts
  `app-of-apps` / `app-of-apps-bootstrap` 1.0.0 (charts repo), aliased `config`. The behaviour
  the plan relies on is unchanged (AppProject = release name, parents without finalizer,
  `subFolder`, `<name>-apps`). Changes to the plan: values sit under `config:`; Phase 2
  sync-waves need a charts-repo release (now optional); render checks need
  `helm dependency build`; hold Renovate bumps of those charts during the cutover;
  `hack/sync-apps.py` matches the layout now.
- **2026-11-28** — Phase 0 done (read-only, kubectl context `admin`). Baseline in §8. No
  blockers. Found F1 (delete hooks on longhorn-system/nvidia: never delete those child
  Applications) and F2 (pre-existing drift: critical parent ↔ longhorn-system, monitoring-stack
  admission certs, nvidia ComparisonError). Next: Phase 1 (ask Q1 about `flux/` and `root/`
  first). Optionally fix F2 first.

- **2026-11-28** — Phase 1 changes made on `chore/app-groups-phase1-cleanup` (not committed
  yet): deleted `flux/` and `root/` (Q1 = yes), removed the empty `cluster-apps-apps` group,
  renamed the minio " copy" dashboard, removed the empty `descheduler/`. Next: commit/PR, then
  the after-merge checks in Phase 1 (orphaned AppProject).
- **2026-11-29** — Phase 1 merged (#3284). `bootstrap` did not prune the empty parent; the
  user deleted it and its AppProject by hand. Root cause: F4 (6 of 7 old parents have no
  tracking-id). The cutover procedure was rewritten: delete old parents with `kubectl`
  (non-cascading), then sync bootstrap and the new parents. Phase 2 skipped. Phase 3 branch
  `refactor/app-groups-layout` is ready (moves, group files, references, render verified
  equal), not committed yet. Next: commit/PR, then run the cutover procedure with the user.
- **2026-11-29** — PR #3285 opened. Lint was red because of 4 Helm templates that yamllint
  can't parse; Helm templates are now ignored by yamllint (user's choice), and Lint is green.
  Next: run the cutover procedure (Phase 3) with the user. Don't merge before step 3.
- **2026-11-29** — Cutover started. Step 1 pre-flight OK (no finalizers on the 7 old
  parents, only F2 drift, 52 Applications, no sync running). Step 2: `pause --all` done, so
  all 8 projects are paused (deny window). Next: step 3, the user merges #3285.
  **If the session ends here:** the cluster is paused. Either continue with step 3, or run
  `hack/argocd-sync-window.py resume --all` to undo.
- **2026-11-29** — Step 3: user merged #3285 (`888659d4`). As expected, the 7 old parents
  show ComparisonError (inert), and `bootstrap` is OutOfSync (7 new parents to create,
  `cluster-test-apps` requiresPruning because it is the only tracked old parent).
  **Pilot with the test group only** (user's request):
  - The argocd CLI session had expired (`invalid_grant`). Syncs are triggered with `kubectl`
    by patching `.operation` (counts as a manual sync, so the deny window allows it):
    `kubectl -n argocd-system patch application <app> --type merge -p '{"operation":{"initiatedBy":{"username":"cutover-claude"},"sync":{"revision":"<sha>","prune":false}}}'`.
    For a selective bootstrap sync, add
    `"resources":[{"group":"argoproj.io","kind":"Application","namespace":"argocd-system","name":"<group>-apps"}]`.
  - Step 4: `kubectl delete application cluster-test-apps` (0 finalizers). All 5 children and
    namespaces remained. Their sync went Unknown (old path gone), health stayed Healthy.
  - Step 5: selective bootstrap sync of `test-apps` → created, tracked by bootstrap, no
    finalizer.
  - Step 6: `test-apps` diff = 52 resources OutOfSync only because of the tracking-id
    (SharedResourceWarning), prune=false for all. Synced (prune=false) → Synced=52.
    Children: project `test-apps`, path `apps/90-test/<app>`, Synced/Healthy **without a
    new child sync** (content identical); paperless pods untouched.
  - Still to do for test: delete the old AppProject `cluster-test-apps` (step 9, with the
    others).
  Next: the same for the remaining groups (delete 6 old parents, selective/full bootstrap
  sync, then sync init → core → platform → observability → media → home, then argo-cd by
  hand). The cluster is still paused (deny windows on the old projects + default). The new
  `test-apps` project has no window.
- **2026-11-29** — **home and media migrated.** Old parents `cluster-utility-apps-apps`,
  `cluster-rpg-apps-apps` and `cluster-media-apps-apps` deleted with kubectl (0 finalizers).
  Selective bootstrap syncs created `home-apps` and `media-apps` (tracked, no finalizer).
  Diffs: home = AppProject + 4 Applications + 4 Namespaces, media = AppProject + 8
  Applications + Namespace `plex`, nothing to prune. After the sync both are Synced/Healthy
  with no conditions. All 12 children are on the new project/path and Synced/Healthy without
  a new child sync. **`uptime-kuma` has no parent** until observability is migrated (its
  old parent was cluster-utility-apps; expect sync Unknown, health OK).
  Helper scripts (scratchpad, recreate if lost): `argo-sync.sh <app> [<child-app>]` = patch
  `.operation` (prune=false) + wait; `argo-diff.sh <app>` = summary of status.resources,
  requiresPruning and conditions.
  Remaining: observability, platform, core, init (+ argo-cd by hand), then steps 8–10. Old
  AppProjects still to delete: all 7 `cluster-*` ones.
- **2026-11-29** — **observability migrated.** No parent deleted: the children came from
  `cluster-critical-apps-apps` (monitoring-stack, loki, promtail, minio, opnsense),
  `cluster-platform-apps-apps` (sloth) and none (uptime-kuma). The two old parents are inert
  (ComparisonError + paused), so they didn't push back. They get deleted with core/platform.
  Selective bootstrap sync → `observability-apps` (tracked, no finalizer). Diff = AppProject +
  7 Applications + 7 Namespaces, nothing to prune. After the sync: Synced/Healthy. Children
  are on `apps/30-observability/*`; PSA labels are kept (monitoring-stack/promtail
  privileged, loki baseline).
  **F5 — monitoring-stack self-heal loop + one grafana restart (expected, not harmful):** the
  new project has no deny window, so `monitoring-stack` auto-synced right away because of
  the F2 drift (4 cert-manager Certificates/Issuers of the kube-prometheus admission
  webhook). The new path meant a fresh render, so the grafana Secret (random admin password:
  the subchart can't `lookup` the existing one inside Argo) and therefore the StatefulSet
  changed → **grafana restarted once** (single rollout, 3/3 Ready again). Grafana keeps its
  stored admin password once the DB exists, so the env change doesn't affect logins (OIDC via
  authentik anyway). After that, about 20 automated syncs to the same commit in about a
  minute (self-heal on the 4 cert-manager objects, which cert-manager mutates after every
  apply), then backoff. This is F2 behaviour that was already there; the pause had hidden
  it. Follow-up (separate PR, after the cutover): `ignoreDifferences` for those 4 objects
  on `monitoring-stack` in `observability.yaml`, or fix them in the chart values, and set
  `grafana.admin.existingSecret` so renders are stable.
  Remaining: platform, core, init (+ argo-cd by hand), then steps 8–10.
- **2026-11-29** — **platform migrated.** Before the move, every platform chart was rendered
  twice with `helm template` and compared (to find random values like grafana's in F5): all
  deterministic (renovate is plain manifests). `cluster-platform-apps-apps` deleted with kubectl
  (0 finalizers; 8 children stayed). Selective bootstrap sync → `platform-apps` (tracked, no
  finalizer). Diff = AppProject + 8 Applications + 8 Namespaces, nothing to prune. After the
  sync: Synced/Healthy; all 8 children are on `apps/20-platform/*` and Synced/Healthy without
  a new child sync. Vault ns stays `privileged`, Vault pods untouched.
  Remaining: core (deletes `cluster-critical-apps-apps`), init (+ argo-cd by hand), steps 8–10.
- **2026-11-29** — **core migrated.** Core and init charts were rendered twice before the move:
  all deterministic. `cluster-critical-apps-apps` deleted with kubectl (0 finalizers; it held
  the 9 core apps). Just before that, `longhorn-system`/`nvidia` showed only
  `resources-finalizer` (the pre-/post-delete finalizers had been stripped by the old parent's
  apply). After the move, Argo re-added them on longhorn-system, so F1 still applies.
  Selective bootstrap sync → `core-apps` (tracked, no finalizer). Diff = AppProject + 9
  Applications + 9 Namespaces, nothing to prune. After the sync: all 9 children are on
  `apps/10-core/*`, Healthy, Synced without a new child sync, except the F2 drift:
  `core-apps` OutOfSync on Application `longhorn-system` (finalizers, as before) and `nvidia`
  Unknown (NFD server-side-diff ComparisonError, last op from 22:57 before the cutover). PSA
  `privileged` kept on longhorn-system, metallb-system, nvidia and democratic-csi. Longhorn
  pods: 40 Running / 2 Completed.
  Remaining: init (+ argo-cd by hand), then steps 8–10.
- **2026-11-29** — **init migrated.** `cluster-init-apps-apps` deleted with kubectl (0
  finalizers; children argo-cd, bootstrap, cluster-resources, etcd stayed, also without
  finalizers). Selective bootstrap sync → `init-apps` (tracked, no finalizer). Diff =
  AppProject + 4 Applications (init creates no namespaces), nothing to prune. After the sync:
  Synced/Healthy. argo-cd, cluster-resources and etcd are on `init-apps` / `apps/00-init/*` and
  Synced without a new sync. `bootstrap` is now owned by `init-apps` and Synced (7 resources =
  the new parents, nothing to prune).
  **F6 — argo-cd's live syncPolicy is not from git:** the group file has
  `disableAutoSync: true` (chart renders no syncPolicy), but the live Application has
  `automated.selfHeal`, retry and `CreateNamespace=true`, set by hand. Client-side apply
  keeps it (last-applied has no syncPolicy). It isn't an issue for the cutover, because the
  render is identical. Follow-up: decide whether argo-cd should auto-sync and put that in git.
  **Step 8 check: OK.** 52 Applications (same as baseline). By project: core 9, platform 8,
  observability 7, media 8, home 4, test 5, init 3, default 8 (bootstrap + 7 parents). Not
  Synced/Healthy: only F2 (core-apps↔longhorn finalizers, monitoring-stack certs, nvidia
  Unknown). 0 apps on old projects/paths, 0 untracked Applications (F4 resolved), 0
  namespaces tracked by old parents. 7 old `cluster-*` AppProjects left (unused).
  Next: step 9 (delete the old AppProjects), step 10 (`resume --all`).
- **2026-11-29** — **Cutover done (Phase 3 complete).** Step 9: checked again that 0 apps use
  old projects, then deleted the 7 `cluster-*` AppProjects with kubectl. Remaining projects:
  `core-apps default home-apps init-apps media-apps observability-apps platform-apps test-apps`.
  Step 10: `resume --all` → `default` running (allow window); the new projects have no
  window. After the resume: 52 Applications, all parents + bootstrap Synced/Healthy, only F2
  drift left (core-apps↔longhorn finalizers, monitoring-stack certs, nvidia Unknown).
  Follow-ups (separate PRs):
  - Phase 4 docs: architecture/quickstart trees, app-groups.md wording, ADR note, AGENTS.md
    overview of `apps/NN-<group>/`.
  - F2/F5: `monitoring-stack` cert-manager drift (self-heal loop) → `ignoreDifferences`;
    `grafana.admin.existingSecret` for stable renders; nvidia NFD `livenessProbe.grpc`
    ComparisonError; `core-apps` ↔ longhorn-system finalizer drift (e.g. ignoreDifferences on
    `/metadata/finalizers` for child Applications in the app-of-apps chart).
  - F6: argo-cd syncPolicy set by hand vs `disableAutoSync: true` in git.
  - `hack/argocd-sync-window.py` and `hack/sync-apps.py` are still untracked; decide
    whether to commit them.
- **2026-11-29** — Phase 4 docs on branch `docs/app-groups-phase4` (details in the Phase 4
  section): AGENTS.md, app-groups.md (groups table + group rename/removal rules),
  architecture/quickstart trees, test-group wording, homepage ADR note, new ADR
  `app-group-layout.md`, `hack/argocd-sync-window.py` committed. Includes this plan update.
- **2026-11-29** — Phase 4 merged (#3286). Follow-up F2/F5 monitoring-stack on branch
  `fix/monitoring-stack-drift`. Findings: the 4 cert-manager objects' live spec equals git, and
  a server-side dry-run apply (`kubectl apply --server-side --dry-run=server
  --field-manager=argocd-controller`) predicts no change, but the controller's client-side
  diff keeps them OutOfSync, so self-heal re-applies them about every minute. PR #3289 tried
  `serverSideDiff: true`; it did not help (reverted in the next PR). Real cause: those 4
  objects (and only those) still had the label `argocd.argoproj.io/instance: monitoring-stack`
  from 2022 label tracking, owned by the old field manager `argocd-application-controller`
  (Update), so server-side applies by `argocd-controller` never removed it; `argocd-cm` still
  sets `application.instanceLabelKey` to that label. Fix (live, 2026-11-29): `kubectl label …
  argocd.argoproj.io/instance-` on the 4 objects → Synced/Healthy. Other objects with that
  label: `kubectl get <kind> -A -l argocd.argoproj.io/instance`. Grafana:
  `admin.existingSecret: grafana-admin-secret` (ExternalSecret from Vault
  `framsburg/grafana/admin`) replaces the random chart Secret; the render is now
  deterministic. The sidecars' dashboard/datasource reloads got `401` because the random
  password never matched the DB admin password, so the Vault value must be the real one
  (reset with `grafana cli admin reset-admin-password` if unknown). Gotcha: `argocd --core app
  diff` prints nothing and exits 0 when it can't reach Argo's internals (i/o timeout; visible
  with `--loglevel debug`), so it is not evidence of "no diff".
- **2026-11-29** — F6 argo-cd auto-sync. Live syncPolicy (selfHeal, no prune, retry 10×,
  `CreateNamespace=true`, `ServerSideApply=false`) was written in 2023 by
  `argocd-applicationset-controller` (no ApplicationSet exists any more); `init-apps` never
  removed it because its client-side apply only manages fields in last-applied. Decision:
  auto-sync + self-heal, no prune. Needed a chart fix first: `default true` turned
  `automatedPrune: false` into `true` (charts #882, app-of-apps 1.0.1). Infra PR: chart 1.0.1,
  `init.yaml` argo-cd `disableAutoSync: true` → `automatedPrune: false`; the only render change
  across all 7 groups is argo-cd's new syncPolicy. Merged (#3292): live policy is now
  `ApplyOutOfSyncOnly`, prune false, selfHeal true. The 2023 `retry` (10×, 1m→16m) stays live
  on purpose (user, 2026-11-29); it is not in git (the chart has no retry option).
- **2026-11-29** — Phase 5 (details in its section): media/home AppProjects tightened,
  homepage + actual enforce `restricted`. Render diff: only the two AppProjects and the
  `enforce` label of namespaces actual and homepage.

## 8. Baseline (Phase 0, 2026-11-28)

Captured with
`kubectl -n argocd-system get applications -o custom-columns=NAME:.metadata.name,PROJECT:.spec.project,PATH:.spec.source.path,SYNC:.status.sync.status,HEALTH:.status.health.status`.
All Healthy.

| Application | Project | Path | Sync |
|---|---|---|---|
| bootstrap | default | apps-root-config/bootstrap | Synced |
| cluster-apps-apps-apps | default | apps-root-config/applications | Synced |
| cluster-critical-apps-apps | default | apps-root-config/applications | **OutOfSync** (F2) |
| cluster-init-apps-apps | default | apps-root-config/applications | Synced |
| cluster-media-apps-apps | default | apps-root-config/applications | Synced |
| cluster-platform-apps-apps | default | apps-root-config/applications | Synced |
| cluster-rpg-apps-apps | default | apps-root-config/applications | Synced |
| cluster-test-apps | default | apps-root-config/applications | Synced |
| cluster-utility-apps-apps | default | apps-root-config/applications | Synced |
| argo-cd | cluster-init-apps-apps | cluster-init-apps/argo-cd | Synced |
| cluster-resources | cluster-init-apps-apps | cluster-init-apps/cluster-resources | Synced |
| etcd | cluster-init-apps-apps | cluster-init-apps/etcd | Synced |
| cert-manager | cluster-critical-apps-apps | cluster-critical-apps/cert-manager | Synced |
| democratic-csi | cluster-critical-apps-apps | cluster-critical-apps/democratic-csi | Synced |
| error-pages | cluster-critical-apps-apps | cluster-critical-apps/error-pages | Synced |
| loki | cluster-critical-apps-apps | cluster-critical-apps/loki | Synced |
| longhorn-system | cluster-critical-apps-apps | cluster-critical-apps/longhorn-system | Synced |
| metallb-system | cluster-critical-apps-apps | cluster-critical-apps/metallb-system | Synced |
| minio | cluster-critical-apps-apps | cluster-critical-apps/minio | Synced |
| monitoring-stack | cluster-critical-apps-apps | cluster-critical-apps/monitoring-stack | **OutOfSync** (F2) |
| nginx | cluster-critical-apps-apps | cluster-critical-apps/nginx | Synced |
| nvidia | cluster-critical-apps-apps | cluster-critical-apps/nvidia | **Unknown** (F2) |
| opnsense | cluster-critical-apps-apps | cluster-critical-apps/opnsense | Synced |
| promtail | cluster-critical-apps-apps | cluster-critical-apps/promtail | Synced |
| snapshot-controller | cluster-critical-apps-apps | cluster-critical-apps/snapshot-controller | Synced |
| traefik | cluster-critical-apps-apps | cluster-critical-apps/traefik | Synced |
| authentik | cluster-platform-apps-apps | cluster-platform-apps/authentik | Synced |
| cnpg-system | cluster-platform-apps-apps | cluster-platform-apps/cnpg-system | Synced |
| external-secrets | cluster-platform-apps-apps | cluster-platform-apps/external-secrets | Synced |
| headlamp | cluster-platform-apps-apps | cluster-platform-apps/headlamp | Synced |
| reloader | cluster-platform-apps-apps | cluster-platform-apps/reloader | Synced |
| renovate | cluster-platform-apps-apps | cluster-platform-apps/renovate | Synced |
| sloth | cluster-platform-apps-apps | cluster-platform-apps/sloth | Synced |
| vault | cluster-platform-apps-apps | cluster-platform-apps/vault | Synced |
| vault-operator | cluster-platform-apps-apps | cluster-platform-apps/vault-operator | Synced |
| arr, ffmpeg, filebrowser, jellyfin, plex, sabnzbd, tautulli, torrent | cluster-media-apps-apps | cluster-media-apps/<app> | Synced |
| actual, homepage, mealie, uptime-kuma | cluster-utility-apps-apps | cluster-utility-apps/<app> | Synced |
| dmw | cluster-rpg-apps-apps | cluster-rpg-apps/dmw | Synced |
| foundryvtt, hermes, httpbin, openclaw, paperless | cluster-test-apps | cluster-test/<app> | Synced |

Child Applications carry `resources-finalizer.argocd.argoproj.io`, except argo-cd,
cluster-resources and etcd (init, `preserve`). Parents and `bootstrap` have no finalizers.
