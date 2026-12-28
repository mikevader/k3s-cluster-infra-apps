# ADR: App group layout

**Date:** 2026-11-29
**Status:** Accepted

## Context

Argo CD apps were grouped in `cluster-init-apps`, `cluster-critical-apps`,
`cluster-platform-apps`, `cluster-utility-apps`, `cluster-media-apps`, `cluster-rpg-apps`,
`cluster-apps-apps` and `cluster-test`. Problems with that:

- `cluster-` reads like "a Kubernetes cluster", not like "a group of apps".
- The folders sorted alphabetically, not in the order they depend on each other.
- Five of the eight group files were identical apart from their app list. Only init
  (`onRemoval: preserve`, manual sync for Argo CD) and test (quotas, network policies,
  scoped Vault access, `onRemoval: delete`) used the group for real policy.
- The grouping followed how critical an app felt, not its layer. "critical" mixed
  networking, storage and observability, and observability was spread over three groups.
  `cluster-rpg-apps` had one app, `cluster-apps-apps` none.

## Decision

Groups are layers, in numbered folders under `apps/`:

| Folder | Group | Contents |
|---|---|---|
| `apps/00-init/` | `init` | Argo CD, cluster resources |
| `apps/10-core/` | `core` | networking, ingress, certificates, storage, GPU |
| `apps/20-platform/` | `platform` | Vault, External Secrets, authentik, CNPG, tooling |
| `apps/30-observability/` | `observability` | metrics, logs, alerts, uptime |
| `apps/40-media/` | `media` | Plex and media automation |
| `apps/50-home/` | `home` | household apps, dashboard |
| `apps/80-agents/` | `agents` | AI agents, all guardrails on (added 2026-12-28) |
| `apps/90-test/` | `test` | apps being tried out, all guardrails on |

- **The number is only in the folder name.** Group files (`<group>.yaml`), parent
  Applications and AppProjects (`<group>-apps`) carry none, so renumbering a folder renames
  no Argo CD object. The folder is set by `subFolder` in the group file.
- **`00-init`, not `00-bootstrap`**: an Application `bootstrap` already exists.
- **Steps of 10** leave room for new layers (for example `15-network`); test stays last.
- **The test namespace label stays `client: cluster-test`.** Vault's `test-namespace` role and
  the `vault-backend` ClusterSecretStore match on it; renaming it is a separate,
  security-relevant change.
- **Folders and homepage groups are independent.** The dashboard groups come from
  `gethomepage.dev/*` annotations (dmw lives in `50-home` but shows under "RPG").

## Consequences

- People see the layering in the file tree. Argo CD still syncs all groups in parallel;
  core apps that read secrets from Vault (platform) retry until it is up. That dependency is
  accepted: it causes no deadlock at startup. The real risk is a cold restore of Vault,
  whose backup credentials live in Vault, and that is a recovery-procedure topic, not a
  layout one.
- Every parent Application is now created and tracked by `bootstrap`. Before the switch, six
  of the seven parents had no tracking annotation, so `bootstrap` would never have pruned
  them. Renaming or removing a group means deleting the old parent without cascading (see
  [App-of-apps groups](../cluster-core/app-groups.md#adding-renaming-or-removing-a-group)).
- The dev cluster (`k3s-cluster-dev-apps`) still uses the old `cluster-*` folders.
