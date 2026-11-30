# Argo CD


## ApplicationSet

### Ignore Diffs

``` yaml title="diff in applicationset"
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: cluster-init
  namespace: argocd-system
spec:
  generators:
    ...
  template:
    spec:
      project: default
      ignoreDifferences:
        - group: ""
          kind: ConfigMap
          jsonPointers:
            - /data/oidc.config
        - group: ""
          kind: Secret
          jsonPointers:
            - /data/oidc.authentik.clientSecret
      ...
```

## Part Two: OIDC integration

This part should follow after [Vault] and [Authentik] are up and running.

### OIDC Login

First you have to create a provider and application in authentik to get a client id and secret.
Afterwards the oidc credentials can be saved in the Vault and mapped over a `SecretProviderClass`. (Do not forget to
mount the vault volumes for the secret to work [./secrets-csi.md#volumes-in-a-chart])

```yaml
---
apiVersion: secrets-store.csi.x-k8s.io/v1
kind: SecretProviderClass
metadata:
  name: vault-argocd
spec:
  provider: vault
  parameters:
    vaultAddress: "http://vault.vault:8200"
    roleName: "argocd-app"
    objects: |
      - objectName: "oidc-id"
        secretPath: "kv-v2/data/framsburg/argocd/oidc"
        secretKey: "client-id"
      - objectName: "oidc-secret"
        secretPath: "kv-v2/data/framsburg/argocd/oidc"
        secretKey: "client-secret"
  secretObjects:
    - data:
        - key: oidc.authentik.clientId
          objectName: oidc-id
        - key: oidc.authentik.clientSecret
          objectName: oidc-secret
      secretName: oidc
      type: Opaque
      labels:
        app.kubernetes.io/part-of: argocd # (1)!
```

1. Without this label the secret reference in the argocd ConfigMap will not work and complain about that the secret key can not be found.




```yaml
argo-cd:
  server:
    ...
    config:
      url: https://argocd.framsburg.ch
      oidc.config: | 
          name: Authentik
          issuer: "https://authentik.framsburg.ch/application/o/argocd/"
          clientID: "c579d3195f85aeccaf1ecce35ef5501e023c2a6a"
          clientSecret: "$oidc:oidc.authentik.clientSecret"
          requestedScopes: ["openid", "profile", "email"]
          logoutURL: "https://authentik.framsburg.ch/if/session-end/argocd/"
    rbacConfig:
      policy.default: role:readonly
      policy.csv: |
          g, 'authentik Admins', role:admin
    volumeMounts:
      - name: 'secrets-store-inline'
        mountPath: '/mnt/secrets-store'
        readOnly: true
    volumes:
      - name: secrets-store-inline
        csi:
          driver: 'secrets-store.csi.k8s.io'
          readOnly: true
          volumeAttributes:
            secretProviderClass: 'vault-argocd'
```

## Rename Applicationset

**Important**: Remove Applicationset without cascade delete with the following
two options.

### Variant A: Delete over CLI

```bash
$ kubectl delete ApplicationSet (NAME) --cascade=false
```

### Variant B: Delete over GitOps

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: cluster-apps
  namespace: argocd-system
spec:
  goTemplate: true
  syncPolicy:
    preserveResourcesOnDeletion: true
```

--> Warning should occur of applicationsets are part of two applications (it's
actually wrong, but apparently applicationsets are identified only by name)

Remove old application set -

Go through the following steps

1. Add app for new applicationset
2. Add preserve resources in old and new applicationset
3. Remove old applicationset
4. Add app to new applicationset one by one


## Switch from Applicationset to App of Apps

To switch from applicationsets to an App of Apps setup we want to delete the
superstructure of applicationsets and applications without removing the
underlying resources like Pods or VolumeClaims. We do this in multiple steps

### Disable cascading

Configure all application sets to preserve their resources. Otherwise the remove
of the application set will trigger a deletion cascade to applications and pods,
etc.

You can do this by defining the following option on the applicationset spec (not
the template!!):

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: cluster-apps
  namespace: argocd-system
spec:
  syncPolicy:
    preserveResourcesOnDeletion: true
```

### Remove applicationset

Next step is to delete the applicationset. Make sure to remove them from the
initial bootstrap setup otherwise they will be recreated again. This means
remove the applicationset from `cluster-init/root`.

After the sync the applicationset should be removed as well as the applications.
If this is not the case you can manually remove them with the following command:

```bash
$ kubectl delete ApplicationSet <NAME> -n argocd-system --cascade=false
```

### Add new app of apps

This can be done anytime even before you start, if your new app of apps does not
share the name with an existing application.

This is quite straight forward. Add new app of apps to the bootstrap start under
`config.bootstrap` in `apps-root-config/bootstrap/values.yaml`, and
create its group file `apps-root-config/applications/<name>.yaml`.

Both folders are thin wrapper charts around the published
[app-of-apps-bootstrap](https://github.com/mikevader/charts/tree/master/charts/stable/app-of-apps-bootstrap)
and [app-of-apps](https://github.com/mikevader/charts/tree/master/charts/stable/app-of-apps)
charts. Both dependencies use the alias `config`, so all values sit under the `config:` key.
The chart READMEs document every value; Renovate bumps the chart versions in `Chart.yaml`.

### Sync app folders into the group files

Every folder in a group's `subFolder` (e.g. `apps/40-media/plex`) is an application and
needs an entry under `config.applications` in the group file. `hack/sync-apps.py` keeps the
two in line, and it runs on its own:

- **Pull request** (Lint workflow, job *App folder sync*): runs the tests and a dry run. The
  log lists what will change after the merge. The job fails only on errors (an app moved
  between groups, a name in two groups, an invalid folder name).
- **After the merge** (workflow *Sync app folders*, on pushes to `master` that touch
  `apps/**`): runs `--write` and pushes the changed group files to `master` as
  `github-actions[bot]` with `[skip ci]`. The run summary shows what changed; Argo CD picks
  up the commit like any other. Pull before you edit a group file. Start it by hand with
  *Run workflow* if needed.

Removal is still being tried out: the bot only reports entries whose folder is gone (in its
log). Remove them by hand, or with `--prune`; to let the bot remove them, set
`PRUNE_BY_DEFAULT = True` in the script.

Locally, with `ruamel.yaml` (`uv run`, `pipx run` or `pip install ruamel.yaml`):

```sh
uv run hack/sync-apps.py                  # show what would change
uv run hack/sync-apps.py --write          # add the new folders as `<app>: {}`
uv run hack/sync-apps.py --write --prune  # also remove entries whose folder is gone
uv run hack/sync-apps.py --check          # exit 1 if a file is out of sync
python -m pytest hack/tests               # tests (needs pytest)
```

Adding the entry yourself in the same pull request is fine (e.g. with guardrail overrides);
the bot then has nothing to do.

- New entries go after the last entry. Existing entries, their properties and every comment
  stay as they are; the file is edited as text and nothing else changes.
- Removing an entry deletes the Application, with the app's `onRemoval` (shown in the
  output). For now removal needs `--prune`; without it the entry is only reported.
  The comments of a removed entry stay in the file. An anchor defined in it moves to the
  next entry that uses it.
- Entries with their own `path:` (e.g. `bootstrap`) are always kept, and the folders they
  point to aren't added again.
- Commented-out entries are plain comments: a folder `foo` is added even when `# foo: {}`
  is in the file. To park an app, move its folder to a name starting with a dot.
- Skipped: folders starting with a dot, empty folders, and the group names (`default`,
  `test`, `init`, `core`, …; with a warning).
- It fails and changes nothing when a folder name isn't a valid Kubernetes name, or when an
  application name would be in two groups, which includes a move (see below).

The group file also sets the guardrails for the group's namespaces (quota, network
policies, secret store). See [App-of-apps groups and guardrails](app-groups.md).

### Move an app to another group

Application names are global in Argo CD, so the old and the new parent must not both have
the app. `hack/sync-apps.py` doesn't move apps; do it by hand in one commit:

1. Check the app's `onRemoval` in the old group file (`delete` in the test group). If it is
   `delete`, set `onRemoval: confirm` on the entry first, merge, and let the old parent sync.
   With `confirm` (or `preserve`) the old parent doesn't delete the app's resources when the
   entry goes away.
2. In one commit: `git mv apps/<old>/<app> apps/<new>/<app>`, move the entry with its
   properties from the old group file to the new one, and fit the properties to the new
   group's guardrails ([App-of-apps groups](app-groups.md)). Drop the `onRemoval` from
   step 1 unless the new group needs it.
3. After the merge the new parent adopts the Application and its Namespace, and the old
   parent's pending prune goes away. Check both parents are synced and healthy.

The application name (folder name) must stay the same, otherwise it is a new app.


## GitHub Webhook

This documentation describes how to setup a git webhook which notifies Argo CD
on any source changes immedietly. Otherwise Argo CD will pull changes on a three
minutes intervall. This follows the [Argo CD documentation](https://argo-cd.readthedocs.io/en/stable/operator-manual/webhook/)

### Create Secret in Vault

First create an arbitrary secret in the vault for GitHub to use and Argo CD to
verify. This is important: As the callback URL must be publicly accessible
(because GitHub is public) it opens an attack vector for a DDoS attack. As it
not be changed frequently, go for something long ... 50 chars?

Add it under `framsburg/argocd/github` and under key `webhook-secret`.

Create the following external secret which provides this vault secret under the
correct secret name. Remeber the k8s secret must be named `webhook.github.secret`
