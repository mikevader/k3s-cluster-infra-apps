# GitHub Actions runners

Ephemeral runners from [Actions Runner Controller][arc], one scale set per repository.
A job uses them with:

```yaml
runs-on: homelab-ubuntu-26.04
```

The image `ghcr.io/mikevader/actions-runner` (container-images repo) approximates GitHub's
`ubuntu-26.04`. There is **no Docker**: `docker build`, container actions, `container:` and
`services:` need a GitHub-hosted runner. Jobs reach the internet, but not the LAN.

## Setup

1. Create a [GitHub App](https://github.com/settings/apps/new) (webhook off) with the
   repository permissions *Administration: read and write*, *Actions: read* and
   *Metadata: read*. Install it on the repositories in `values.yaml` only.
2. Store its credentials. The installation ID is the number at the end of the URL of the
   installation's *Configure* page:

   ```sh
   vault kv put -mount=secret framsburg/test/github-runners/github-app \
     github_app_id=<app id> \
     github_app_installation_id=<installation id> \
     github_app_private_key=@<app>.private-key.pem
   ```

3. For public repositories, require approval for all outside collaborators (*Settings →
   Actions → General*): a pull request from a fork can choose its own `runs-on`.

## Add a repository

Add the repository to the GitHub App installation, a dependency alias to `Chart.yaml` and
its values to `values.yaml`. Check that it still fits the quota in
`apps-root-config/applications/test.yaml`.

[arc]: https://github.com/actions/actions-runner-controller
