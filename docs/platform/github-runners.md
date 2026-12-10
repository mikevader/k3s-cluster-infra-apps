# GitHub Actions runners

Self-hosted, ephemeral runners for GitHub Actions, run by
[Actions Runner Controller][arc] (ARC) in the test-group app
[`github-runners`](https://github.com/mikevader/k3s-cluster-infra-apps/tree/master/apps/90-test/github-runners).
A personal GitHub account has no account-wide runners, so there is one runner scale set
per repository. Runners start when a job is queued and are deleted after it.

## Use them in a workflow

```yaml
runs-on: homelab-ubuntu-26.04
```

The image `ghcr.io/mikevader/actions-runner` ([container-images][images] repo) approximates
GitHub's `ubuntu-26.04`. It has common tools; `setup-*` actions add the rest.

!!! warning "What doesn't work"
    - **Docker:** `docker build`, container actions, `container:` and `services:` need a
      GitHub-hosted runner. Docker would need privileged pods.
    - **The LAN:** jobs reach the internet, but not the LAN (except the Kubernetes API
      port, for which the runner pods have no token).

## Setup

1. Create a [GitHub App](https://github.com/settings/apps/new) (webhook off) with the
   repository permissions *Administration: read and write*, *Actions: read* and
   *Metadata: read*. Install it only on the repositories listed in the app's `values.yaml`.
2. Store its credentials in [Vault](external-secrets.md#secret-layout-in-vault). The
   installation ID is the number at the end of the URL of the installation's *Configure*
   page:

    ```sh
    vault kv put -mount=secret framsburg/test/github-runners/github-app \
      github_app_id=<app id> \
      github_app_installation_id=<installation id> \
      github_app_private_key=@<app>.private-key.pem
    ```

3. For public repositories, require approval for all outside collaborators (*Settings →
   Actions → General*): a pull request from a fork can choose its own `runs-on`.

## Add a repository

1. Add the repository to the GitHub App installation.
2. Add a dependency with the repository as `alias` to the app's `Chart.yaml`, and its values
   under the same name to `values.yaml`.
3. Check that the runners still fit the app's quota in
   `apps-root-config/applications/test.yaml`, see
   [App-of-apps groups](../cluster-core/app-groups.md#per-application-overrides).

[arc]: https://github.com/actions/actions-runner-controller
[images]: https://github.com/mikevader/container-images/tree/master/apps/actions-runner
