# Rainbond Helm Charts

You can deploy the Rainbond in Kubernetes using Helm Chart.

## Installation

See [Rainbond Installation Guide](https://www.rainbond.com/docs/installation/install-with-helm)


## Offline update package storage

With a matching Rainbond API and operator that support offline updates, enable
persistent storage for administrator-uploaded packages:

```yaml
offlineUpgrade:
  enabled: true
  storageGi: 50
  storageClass: ""
  existingClaim: ""
  runnerImage: ""
  registry: ""
```

By default the operator creates the `rbd-offline-packages` ReadWriteOnce claim
and mounts it at `/offline-upgrades` in the API. `storageClass` selects the
storage class for that claim. For API replicas on different nodes, set
`existingClaim` to a pre-provisioned ReadWriteMany claim; the operator refuses
to provision the default claim for multiple API replicas. A ReadWriteOncePod
claim cannot be shared with the independent update runner. API self-updates on
a ReadWriteOnce volume also require node-pinned storage and placement, which the
API preflight checks.

`runnerImage` can pin an already available API image by digest (use a complete
image index for heterogeneous nodes). `registry` can override the internal
registry prefix used to import package images. These settings do not install
baseline API support, configure publisher trust, or start an update. Size the
claim for both the uploaded archive and its extracted contents.
