# Plan: per-app authorization with Authentik

Status: **Planned, not started** · Created 2026-11-30 · Last updated 2026-11-30

This file is the single source of truth for this piece of work. A new session should be able to
continue from here without the original conversation. **Update the Progress checkboxes and the
Log at the end of every work session.**

---

## 1. Goal

Decide in one place (Authentik) which person can open which app, for both kinds of integration:

- **Forward-auth apps**: Traefik middleware `authentik-authentik@kubernetescrd`
  (`apps/20-platform/authentik/templates/authforward-middleware.yaml`) → embedded outpost.
- **OIDC apps**: the app talks to Authentik directly (Mealie, Actual, Grafana, ArgoCD, …).

Why:

- All middleware apps share one `forward_domain` provider (application
  `domain-forward-auth-application`), so every `fb-users` member reaches every one of them.
- `mealie` and `paperless` have no policy bindings, which Authentik treats as "allow everyone".
- Applications, providers and bindings exist only in Authentik's database, so nobody can review them
  and they can't be rebuilt from git.

## 2. Starting state (checked live on 2026-11-30, Authentik 2026.8.7)

Users and groups:

| User | Groups | Notes |
|---|---|---|
| `akadmin` | fb-users, fb-admins | superuser |
| `mikevader` | fb-users | daily account of the owner |
| `luzia` | fb-users | `name` field was empty; Mealie login failed with "Required claims not present" until it is set |

Groups: `fb-users`, `fb-admins` (is_superuser), plus the built-in `authentik Admins`,
`authentik Read-only` and `authentik Agent-Users`. The `parents` query listed `fb-users` and `fb-admins`
as parents of themselves, and `fb-admins` as a child of `fb-users` and `authentik Admins`. Verify this in the UI
during Phase 1 and clean it up (Decision D7: no nesting).

Applications and bindings (all engine mode `any`):

| Application | Provider | Bindings |
|---|---|---|
| actual | OAuth2 | fb-users |
| argocd | OAuth2 | fb-admins, fb-users |
| domain-forward-auth-application | Proxy `forward_domain` (`Traefik-ForwardAuth`) | fb-admins, fb-users |
| firefly | OAuth2 | fb-admins |
| grafana | OAuth2 | fb-admins |
| headlamp | OAuth2 | fb-admins, fb-users |
| k3s | OAuth2 | fb-users, fb-admins |
| mealie | OAuth2 | **none** |
| paperless | OAuth2 | **none** |
| vault | OAuth2 | fb-admins, fb-users |

Outpost `authentik Embedded Outpost` (proxy) holds only `Traefik-ForwardAuth`.

Hosts behind the middleware (search `authentik-authentik@kubernetescrd` in `apps/` again before starting):

| Host | Repo file |
|---|---|
| radarr, radarr4k, sonarr, sonarr4k, prowlarr, overseerr `.framsburg.ch` | `apps/40-media/arr/values.yaml` |
| filebrowser.framsburg.ch | `apps/40-media/filebrowser/values.yaml` |
| tautulli.framsburg.ch | `apps/40-media/tautulli/values.yaml` |
| longhorn.framsburg.ch | `apps/10-core/longhorn-system/values.yaml` |
| home.framsburg.ch | `apps/50-home/homepage/` |
| foundryvtt.framsburg.ch | `apps/90-test/foundryvtt/values.yaml` |
| httpbin.framsburg.ch | `apps/90-test/httpbin/resources/ingress.yaml` |

Not behind Authentik: jellyfin and dmw (the middleware line is commented out), plex and sabnzbd (they use their own login).

Where the group names are used in repo config:

- `apps/00-init/argo-cd/values.yaml`: `g, fb-admins, role:admin`, default `role:readonly`
- `apps/20-platform/headlamp/templates/groups.yaml`: `oidc:fb-admins` and `fb-admins` bindings
- `apps/30-observability/monitoring-stack/values.yaml`: Grafana `ROLE_ATTRIBUTE_PATH` (fb-admins → Admin, fb-users → Editor)
- `apps/50-home/mealie/values.yaml`: `OIDC_ADMIN_GROUP: fb-admins`
- k3s API server: `--oidc-groups-claim=groups`, prefix `oidc:` (Ansible, `monitoring/` repo)

## 3. Decisions (settled 2026-11-30)

| # | Decision |
|---|---|
| D1 | **Role groups** grant access to a set of apps. Per-app groups (`app-<slug>`) only as an exception for a single person. |
| D2 | **Keep `fb-users` and `fb-admins`** under those names, because they are used in several places (see §2). New groups have no prefix. |
| D3 | **Authentik is the only access check.** Apps use groups only to map in-app roles (admin, editor, …). App-side access filters such as Mealie `OIDC_USER_GROUP` are optional extra protection, not the default. |
| D4 | **Blueprints in git** (ConfigMap mounted by the authentik chart) manage groups, providers, applications, bindings and the outpost's provider list. **Users and their group memberships stay in the UI.** Fall back to a UI checklist only if blueprints cause real trouble. |
| D5 | Blueprints **adopt the existing objects** (matched by slug or name). **Client IDs and secrets never go into git**: they stay in Authentik's DB and in Vault at `secret/framsburg/<app>/oidc`. |
| D6 | **Deny by default**: the domain-level forward-auth provider is restricted to `fb-admins` and is only a safety net for hosts nobody configured. |
| D7 | **Explicit bindings, no group nesting.** Each application's blueprint entry lists every group it allows, `fb-admins` included. |
| D8 | **One `forward_single` proxy provider and Application per middleware host**, each with its own bindings. The Traefik Middleware CR and outpost address stay the same, because the outpost chooses the provider by Host header. |
| D9 | **Global admin ≠ power user.** `fb-admins` = Authentik superuser plus everything (only `akadmin`, break-glass). `power-users` = every app incl. cluster tools, Firefly and Vault, but not Authentik admin (`mikevader`). Until `power-users` exists, `mikevader` has standard rights. |
| D10 | Out of scope, listed as follow-ups: Homepage cards per user, apps with their own login (plex, jellyfin, dmw, sabnzbd), self-service enrollment or invitations. |

## 4. Roles → apps

Roles follow the Homepage groups (`docs/apps/homepage.md`).

| Group | Meaning | Apps |
|---|---|---|
| `fb-users` | Every person, baseline | homepage |
| `household` | Homepage "Household" | mealie, actual, paperless |
| `watch` | Homepage "Watch" | overseerr (jellyfin/plex: own login, D10) |
| `rpg` | Homepage "RPG" | foundryvtt (dmw: not behind Authentik yet) |
| `media-admin` | Homepage "Media Automation", "Downloads" | radarr, radarr4k, sonarr, sonarr4k, prowlarr, filebrowser, tautulli |
| `power-users` | Everything above plus Cluster, Observability, Lab, Firefly, Vault | all apps |
| `fb-admins` | Everything plus Authentik superuser | all apps |

Resulting bindings per application (every one also gets `power-users` and `fb-admins`):

| Application | Extra groups |
|---|---|
| homepage | fb-users |
| mealie, actual, paperless | household |
| overseerr | watch |
| foundryvtt | rpg |
| radarr, radarr4k, sonarr, sonarr4k, prowlarr, filebrowser, tautulli | media-admin |
| argocd, headlamp, k3s, grafana, longhorn, httpbin, firefly, vault | – (power-users, fb-admins only) |
| domain-forward-auth-application | – (**fb-admins only**, D6) |

Note for argocd, headlamp, k3s and vault: today `fb-users` may log in there (it's bound), but in-app RBAC gives only
read-only or nothing. Under this plan plain users can't log in at all. Check that nobody depends on that read-only access.

Initial user assignments (done in the UI, D4):

| User | Groups |
|---|---|
| `akadmin` | fb-admins (break-glass only; don't use it day to day) |
| `mikevader` | fb-users, household, watch, rpg → after Phase 3: + power-users |
| `luzia` | fb-users, household, watch, rpg |

Adding a person = create the user (**set `name` and `email`**, see §2) and add them to `fb-users` plus their roles.
Adding an app = add an Application with bindings to the blueprint (§5) and decide which role it belongs to.

## 5. How to build it

### 5.1 Blueprint mechanics

The authentik chart (2026.8.7) can mount blueprints from a ConfigMap:

```yaml
# apps/20-platform/authentik/values.yaml
authentik:
  blueprints:
    configMaps:
      - authentik-blueprints-framsburg
```

Only keys ending in `.yaml` are applied. Put the files in `apps/20-platform/authentik/blueprints/*.yaml` and
render them with a template (`templates/blueprints-configmap.yaml`, using `.Files.Glob`). The worker re-applies a blueprint when its contents change.
Check the result under Customization → Blueprints (status, last run, logs).

Suggested files:

| File | Contents |
|---|---|
| `10-groups.yaml` | `household`, `watch`, `rpg`, `media-admin`, `power-users` (fb-users, fb-admins adopted, attrs untouched) |
| `20-oidc-apps.yaml` | the 9 OAuth2 applications and providers (adopted) plus their bindings |
| `30-proxy-apps.yaml` | one `forward_single` provider + application + bindings per middleware host |
| `40-outpost.yaml` | embedded outpost provider list |

Sketch of the entries:

```yaml
# yaml-language-server: $schema=https://goauthentik.io/blueprints/schema.json
version: 1
metadata:
  name: framsburg-proxy-apps
entries:
  - model: authentik_providers_proxy.proxyprovider
    id: provider-sonarr
    identifiers: {name: Provider for sonarr}
    attrs:
      mode: forward_single
      external_host: https://sonarr.framsburg.ch
      authorization_flow: !Find [authentik_flows.flow, [slug, default-provider-authorization-implicit-consent]]
      invalidation_flow: !Find [authentik_flows.flow, [slug, default-provider-invalidation-flow]]
  - model: authentik_core.application
    id: app-sonarr
    identifiers: {slug: sonarr}
    attrs:
      name: Sonarr
      provider: !KeyOf provider-sonarr
      meta_launch_url: https://sonarr.framsburg.ch
      policy_engine_mode: any
  - model: authentik_policies.policybinding
    identifiers: {target: !KeyOf app-sonarr, group: !Find [authentik_core.group, [name, fb-admins]]}
    attrs: {order: 0}
  - model: authentik_policies.policybinding
    identifiers: {target: !KeyOf app-sonarr, group: !Find [authentik_core.group, [name, power-users]]}
    attrs: {order: 10}
  - model: authentik_policies.policybinding
    identifiers: {target: !KeyOf app-sonarr, group: !Find [authentik_core.group, [name, media-admin]]}
    attrs: {order: 20}
```

Things to keep in mind:

- **Adopting OAuth2 providers:** list only the attrs you want to manage (name, flows, redirect URIs, property mappings).
  Leave out `client_id` and `client_secret` (D5). Copy the current flow slugs and the custom mapping
  `OpenID 'email'` (needed for `email_verified`, see memory note) from the live objects first.
- **Binding order:** `(target, order)` must be unique. Use 0 for fb-admins, 10 for power-users, 20+ for roles.
- **Outpost provider list replaces everything:** `authentik_outposts.outpost` `providers` must list *every* proxy
  provider, including `Traefik-ForwardAuth`. If one is left out, its hosts stop working.
- **Removing things:** deleting a blueprint entry does not delete the object. Use `state: absent` for explicit removal.
- If you can, have the blueprints use `!Find` on group names only, not hard-coded PKs.
- Test one entry on a single app (e.g. httpbin) before converting all of them.

### 5.2 Forward-auth (middleware) apps

- No changes to Ingress annotations or the Middleware CR. Every host keeps
  `traefik.ingress.kubernetes.io/router.middlewares: authentik-authentik@kubernetescrd`.
- The outpost first matches a `forward_single` provider by exact `external_host`. If none matches, it falls back
  to the `forward_domain` provider (cookie domain `framsburg.ch`). **Verify this fallback order on httpbin
  before restricting the domain provider (Phase 2).**
- Apps that read `X-authentik-*` headers (e.g. user name for tautulli/filebrowser) keep working, because the headers
  come from the outpost, not the provider mode.
- New middleware app checklist: Ingress annotation + blueprint entry (provider, app, bindings) + add to outpost
  list. Without the blueprint entry, the app is admins-only (D6). That's on purpose.
- Users who aren't allowed see Authentik's "Permission denied" page.

### 5.3 OIDC apps (Mealie and similar)

General rules:

- Authentik bindings decide access (D3). Don't add allow-lists in the app unless you want extra protection.
- Send groups in the token: `groups` claim (scope `profile` already contains it in Authentik's default mapping;
  check per app if the app reads it from ID token or userinfo).
- Use the custom `OpenID 'email'` mapping (email_verified=True) for every OIDC provider.
- Map in-app roles from groups. Use `power-users` as the day-to-day admin group, because `fb-admins` is break-glass only (D9).
- Every user needs a non-empty `name` (Mealie needs the `name` claim). As an alternative, point the app's name claim at
  `preferred_username`.
- Client credentials: Vault `secret/framsburg/<app>/oidc` → ExternalSecret (see `docs/platform/external-secrets.md`).

Per app:

| App | Role mapping to change |
|---|---|
| Mealie (`apps/50-home/mealie/values.yaml`) | `OIDC_ADMIN_GROUP` takes **one** group → change from `fb-admins` to `power-users` (fb-admins is break-glass). Optional extra protection: `OIDC_USER_GROUP: household`, but then the app list is kept in two places. Keep `OIDC_SIGNUP_ENABLED: true` so new household members are created on first login. |
| Grafana (`monitoring-stack/values.yaml`) | `ROLE_ATTRIBUTE_PATH`: `fb-admins` or `power-users` → Admin, else Viewer (only those two groups can log in anyway). |
| ArgoCD (`argo-cd/values.yaml`) | `policy.csv`: add `g, power-users, role:admin`. |
| Headlamp / k3s API (`headlamp/templates/groups.yaml`, Ansible) | Add `oidc:power-users` (and `power-users`) next to `fb-admins` in the ClusterRoleBinding. |
| Vault | Map the `power-users` group to the policy fb-admins has today (OIDC role / identity group). Give the user the `vault` commands; don't run them yourself. |
| Actual, Paperless, Firefly | No role mapping needed; access via bindings only. |

## 6. Phases and progress

### Phase 0 – Prep
- [ ] Set `name` on every Authentik user (luzia is still empty unless fixed in the meantime)
- [ ] Check the odd group parent relations (§2) in the UI and remove the self- and cross-nesting
- [ ] Note current flow slugs, redirect URIs and property mappings of all 9 OAuth2 providers (for adoption)
- [ ] Back up the Authentik DB (CNPG/postgres) before the first blueprint

### Phase 1 – Blueprint plumbing and groups
- [ ] ConfigMap template + `authentik.blueprints.configMaps` in values
- [ ] `10-groups.yaml`: create `household`, `watch`, `rpg`, `media-admin`, `power-users`
- [ ] Assign users in the UI (§4 table, mikevader without power-users)
- [ ] Blueprint applies cleanly (Customization → Blueprints)

### Phase 2 – Middleware apps
- [ ] Pilot: httpbin as `forward_single` + bindings + outpost list; check the fallback order (§5.2)
- [ ] All other middleware hosts (§2 table)
- [ ] Restrict `domain-forward-auth-application` to `fb-admins` (D6)
- [ ] Test as luzia: home + overseerr + foundryvtt yes, sonarr/longhorn no

### Phase 3 – OIDC apps and power users
- [ ] Adopt the 9 OAuth2 applications in `20-oidc-apps.yaml` with the bindings from §4 (mealie, paperless first)
- [ ] In-app role mappings (§5.3 table)
- [ ] Add `mikevader` to `power-users`; check argocd, grafana, headlamp, kubectl, vault, mealie admin
- [ ] Remove `fb-users` bindings from argocd, headlamp, k3s, vault

### Phase 4 – Docs
- [ ] Rewrite `docs/cluster-core/authentik.md`: roles table, "add a user", "add an app" (middleware + OIDC)
- [ ] Mention the blueprint step in the new-app guidance (AGENTS.md / `docs/cluster-core/app-groups.md`)

## 7. Follow-ups (out of scope, D10)

- Homepage shows all cards to everyone (it reads Ingress annotations). Options: separate Homepage
  instances per audience, or accept it.
- Apps with their own login: plex, jellyfin (SSO plugin possible), dmw, sabnzbd.
- Self-service enrollment or invitation flow for new household members.

## 8. Log

- 2026-11-30: Plan written after a grilling session. All decisions D1–D10 settled. Nothing executed.
