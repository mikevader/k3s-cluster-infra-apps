# AGENTS.md

Argo CD GitOps manifests for the production k3s cluster. Shared homelab conventions and the other repos: `~/Developer/projects/k3s-home/AGENTS.md`.

## GitOps Layout

- **Infra apps**: ArgoCD Application pattern. Each app is a Helm chart (`Chart.yaml`, `values.yaml`, `templates/`) or plain manifests in `apps/NN-<group>/<app>/`; the number orders the layers (`00-init`, `10-core`, `20-platform`, `30-observability`, `40-media`, `50-home`, `80-agents`, `90-test`).
- Infra-apps addons chart (`addons/`) provides shared Helm templates via `addons/templates/`.

### App-of-apps groups (`k3s-cluster-infra-apps/`)

- Each group is `apps-root-config/applications/<group>.yaml` (parent Application and AppProject `<group>-apps`) over the defaults of the published `app-of-apps` chart (charts repo, all values under `config:`); the chart renders each app's Application, Namespace and guardrails (LimitRange, ResourceQuota, NetworkPolicies, Vault SecretStore, AppProject limits).
  Before adding, moving or resizing an app, choosing its group, adding, renaming or removing a group, or when an app is blocked by quota, network policy or the AppProject, read `docs/cluster-core/app-groups.md`.
- After a merge, the *Sync app folders* workflow adds entries for new app folders to their group file and pushes to master (`hack/sync-apps.py`); entries of removed folders are only reported, remove them by hand. Pull before editing a group file. Moves between groups are done by hand: see `docs/cluster-core/argocd.md`.
- Raise a guardrail per application in the group file (overlaid on the group value), with a comment explaining why. Test-group and agents-group apps can't ship their own ResourceQuota, LimitRange, NetworkPolicy or SecretStore (blacklisted in the AppProject).

### Vault secrets (`k3s-cluster-infra-apps/`)

- Workloads read only, under `secret/framsburg/`: production apps via ClusterSecretStore `vault-backend` at `framsburg/<app>`, test-group apps (namespace label `client: cluster-test`) via their namespace's SecretStore `vault` at `framsburg/test/<namespace>` or `framsburg/test/shared/`, agents-group apps (label `client: cluster-agents`) the same way at `framsburg/agents/<namespace>` or `framsburg/agents/shared/`.
  Before adding a secret, an ExternalSecret, or a Vault policy or role, read `docs/platform/external-secrets.md`.
- Move, rename or copy secrets with `hack/vault-kv-mv.sh` (`--help`).
- Vault commands need the user's login: give them the command to run instead of running it.

## Key Conventions

- Dashboard: every user-facing Ingress/IngressRoute/HTTPRoute gets `gethomepage.dev/*` annotations (`enabled`, `name`, `group`, `icon`, `description`) so it appears on `home.framsburg.ch`.
  Groups: Home tab: Watch, Household, RPG; Admin tab: Media Automation, Downloads, Cluster, Observability, Identity & Secrets, Lab. Apps under `apps/90-test/` start their description with `🧪 Test · `. See `docs/apps/homepage.md`.
