# Descheduler

The scheduler places a pod once, by its **requests**, and never moves it again. When a
node gets busy later (CI runners, a heavy job), its pods stay put. The
[descheduler](https://github.com/kubernetes-sigs/descheduler) (`apps/20-platform/descheduler`)
evicts pods from such nodes so that the scheduler places them again, on a quieter node.

## What it does

One plugin, `LowNodeUtilization`, every 10 minutes, on **real usage** from metrics-server
(not requests), in % of the node's allocatable:

| Node state | Condition | Effect |
|---|---|---|
| underutilized | CPU < 35% **and** memory < 50% | receives pods |
| in between | | left alone |
| overutilized | CPU > 70% **or** memory > 80% | gives up pods, at most 1 per node and run |

Nothing happens unless at least one node is over and one is under.

## What it never evicts

- Pods at or above priority 100000 (`homelab-critical`, `longhorn-critical`, system pods),
  see `apps/00-init/cluster-resources/priority-classes.yaml`.
- Pods with a PVC: Longhorn RWO volumes would detach and reattach.
- Pods younger than 1 hour, so a moved pod doesn't bounce back.
- Pods that don't fit on another node by their requests.
- DaemonSet pods, static pods, pods without an owner.
- The namespaces `github-runners` and `renovate`: an eviction kills the running job.

Pods with an `emptyDir` may be evicted: their scratch data is lost.

An eviction respects PodDisruptionBudgets. A single-replica app is down until its
replacement starts on the other node.

## Dry run

It starts with `dry-run: true` in `values.yaml`: it logs what it would evict and evicts
nothing.

```sh
kubectl -n descheduler logs deploy/descheduler | grep -iE 'evict|utiliz'
```

Turn dry-run off (remove `dry-run` from `cmdOptions`) once the logs only list pods you are
happy to see moved.

## Tuning

- **Too many moves:** raise `targetThresholds` or `minPodAge`.
- **A pod must stay where it is:** give it a priority class at or above `homelab-critical`,
  or add its namespace to `evictableNamespaces.exclude`.
- Placement after an eviction is the scheduler's: it goes by requests. Pods without
  requests can land on the busy node again, so give movable workloads requests.

## Metrics

The ServiceMonitor scrapes `descheduler_pods_evicted_total` (labels `result`, `strategy`,
`namespace`, `node`).
