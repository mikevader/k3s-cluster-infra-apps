# App-of-apps groups and guardrails

Every Argo CD application belongs to a **group** (an app of apps). The chart
`apps-root-config/applications` (a wrapper around the published
[app-of-apps](https://github.com/mikevader/charts/tree/master/charts/stable/app-of-apps)
chart, values under `config:`) renders one group from its group file
`apps-root-config/applications/<group>.yaml`, layered on top of the chart defaults in the
app-of-apps chart's `values.yaml`. For each application the chart renders:

- the Argo CD `Application` (source path `<subFolder>/<app>`),
- its `Namespace`, with Pod Security Admission labels and the group's namespace labels,
- the optional **guardrails** below, inside that namespace,
- one `AppProject` per group, named after the group.

Parent apps live in the `default` project. The guardrails are owned by the parent, not by
the application, so an application can't remove or loosen them.

## Groups

Groups are layers. The folder number orders them for people; Argo CD doesn't use it
(group files, parent Applications and AppProjects carry no number).

| Folder | Group file | Parent / AppProject | What goes there |
|---|---|---|---|
| `apps/00-init/` | `init.yaml` | `init-apps` | Argo CD itself and cluster bootstrap (`onRemoval: preserve`) |
| `apps/10-core/` | `core.yaml` | `core-apps` | networking, ingress, certificates, storage, GPU |
| `apps/20-platform/` | `platform.yaml` | `platform-apps` | services other apps consume: Vault, ESO, authentik, CNPG, tooling |
| `apps/30-observability/` | `observability.yaml` | `observability-apps` | metrics, logs, alerts, uptime, monitoring of external systems |
| `apps/40-media/` | `media.yaml` | `media-apps` | Plex and the media automation (namespace `plex`) |
| `apps/50-home/` | `home.yaml` | `home-apps` | user-facing household apps and the dashboard |
| `apps/80-agents/` | `agents.yaml` | `agents-apps` | AI agents, with every guardrail on (see below) |
| `apps/90-test/` | `test.yaml` | `test-apps` | apps being tried out, with every guardrail on (see below) |

Pick the group by what the app *is*, not by how important it feels. A group only needs
its own file when its policy differs (guardrails, `onRemoval`); see
[ADR: app group layout](../adr/app-group-layout.md).

## Guardrails

Each guardrail is switched on per group and configured in the app-of-apps chart's
`values.yaml`, where every key is commented.

| Switch (group file) | Renders | Setting |
|---|---|---|
| `allowAllNamespaces: false` | `AppProject` destinations limited to the group's namespaces | — |
| `enableDefaultLimitRange` | LimitRange `core-resource-limits` | `limitRange` |
| `enableDefaultResourceQuota` | ResourceQuota `core-resource-quota` | `resourceQuota` |
| `enableDefaultNetworkPolicy` | NetworkPolicies `allow-from-k3s-ingress`, `allow-same-namespace`, `deny-by-default`, `allow-extra-ingress`, `restrict-egress` | `networkPolicy` |
| `enableVaultSecretStore` | ServiceAccount `vault-reader` + SecretStore `vault` | `vaultSecretStore` |
| `clusterResourceWhitelist` | cluster-scoped kinds the project may sync (by `name` if possible) | — |
| `namespaceResourceBlacklist` | namespaced kinds the project may not sync | — |

### Per-application overrides

`limitRange`, `resourceQuota`, `networkPolicy` and `vaultSecretStore` can be set per
application. The application's value is **overlaid** on the group's (helper
`apps.appSetting` in the chart's `templates/_helpers.tpl`):

- maps merge key by key, so you only list the keys you change;
- lists and scalars replace the group's value: an application `limitRange.limits` replaces
  the whole list;
- `false`, `0` and empty values from the application win, unlike Helm's `mergeOverwrite`.

```yaml
config:
  applications:
    openclaw:
      resourceQuota:
        hard:
          requests.storage: 50Gi    # the other quota keys stay as in the group
```

## Test group

The test group (`apps/90-test/`) is for apps that are tried out. It switches on every guardrail, so a test
app can't take resources, network access or secrets from the rest of the cluster:

- **Namespaces:** deploys only to its own applications' namespaces. Namespaces are labelled
  `client: cluster-test`, which Vault and External Secrets use to recognise test namespaces.
- **Resources:** a LimitRange sets defaults for containers without resources (the quota
  rejects pods without requests and limits). The quota limits CPU, memory, storage, PVCs and
  pods, and forbids `LoadBalancer` and `NodePort` services, so test apps can't take MetalLB
  IPs or node ports.
- **Network:** inbound only from the same namespace and the ingress controllers. Outbound
  only to the same namespace, cluster DNS and the internet; the pod and service CIDRs and the
  LAN are excluded.
- **Secrets:** only through the namespace's SecretStore `vault`, see
  [External Secrets](../platform/external-secrets.md#secret-layout-in-vault). The
  ClusterSecretStore `vault-backend` refuses test namespaces.
- **Cluster resources:** only what is whitelisted by name. Argo CD syncs as cluster-admin,
  so a whitelisted ClusterRoleBinding can still bind any ClusterRole; review those.
- **Blacklisted:** ResourceQuota, LimitRange, NetworkPolicy, SecretStore and ESO generators,
  so an app can't loosen its own guardrails or reach Vault around its SecretStore.
- **Removal:** `onRemoval: delete`; removing an app deletes it right away.

### Adding an app to the test group

1. Put the manifests in `apps/90-test/<app>/` and add `<app>: {}` under `config.applications`
   in `test.yaml` (after the merge a workflow adds missing entries as `<app>: {}`, see
   [Argo CD → Sync app folders](argocd.md#sync-app-folders-into-the-group-files)).
2. Render the app and check it fits the limits. Raise them per application, with a
   comment explaining why (see the existing apps).
3. Secrets go to `secret/framsburg/test/<app>/...` and use
   `secretStoreRef: { kind: SecretStore, name: vault }`.
4. Allow extra traffic per application with `networkPolicy.extraIngress` and
   `networkPolicy.extraEgress`, for example the CNPG operator or the MinIO backup target.
5. Cluster-scoped resources the app needs go into `clusterResourceWhitelist`, by name.

!!! warning "NetworkPolicies see the API server on the node IPs"
    k3s (kube-router) evaluates policies after DNAT. An egress rule to the Kubernetes
    API must allow the control-plane node IPs on port 6443, not only the service IP
    `10.43.0.1`. The group file provides this rule as the YAML anchor
    `*egressKubeApiRule`.

!!! note "Moving an app between groups"
    See [Argo CD → Move an app to another group](argocd.md#move-an-app-to-another-group). Moving an app
    into the test group also moves its secrets: copy them to `framsburg/test/<app>/` first
    (`hack/vault-kv-mv.sh --copy`).

## Agents group

The agents group (`apps/80-agents/`) is for AI agents. They are real workloads, not trials,
but act on untrusted input (mails, chats, web pages), so the group has the same guardrails and
limits as the [test group](#test-group). Adding an app works the same way, with these differences:

- **Label:** namespaces are labelled `client: cluster-agents`.
- **Secrets:** `secret/framsburg/agents/<app>/...`, and `secret/framsburg/agents/shared/` for
  the whole group (Vault role `agents-namespace`). Agents can't read test secrets and vice versa.
- **Cluster resources:** none are whitelisted yet.
- **Removal:** the chart default `onRemoval: confirm`, like the other production groups.

## Adding, renaming or removing a group

A group is an entry in `config.bootstrap` of `apps-root-config/bootstrap/values.yaml` plus
its group file. `bootstrap` renders the parent Application `<group>-apps`, and the parent
renders the AppProject `<group>-apps`.

- **Parent Applications have no finalizer.** Deleting one removes only the parent; its
  child Applications and namespaces keep running. That makes a rename a hand-over: delete
  the old parent, then let the new one adopt the children.
- **Delete a parent only with `kubectl -n argocd-system delete application <group>-apps`.**
  The Argo CD UI and `argocd app delete` default to a cascading delete, which removes every
  application of the group (and runs delete hooks, for example Longhorn's uninstall job).
  With the CLI, pass `--cascade=false`.
- **The AppProject stays behind** when its parent is deleted. Remove it by hand once no
  Application uses it:
  `kubectl -n argocd-system get applications -o json | jq -r '.items[].spec.project' | sort | uniq -c`.
- For a change that touches several groups, pause auto-sync first with
  `hack/argocd-sync-window.py pause --all` and resume afterwards. The 2026-11 regrouping
  (`cluster-*` → `apps/NN-*`) followed this procedure; the full runbook with its checks is in
  `.claude/plans/regroup-app-folders.md` (Phase 3).
