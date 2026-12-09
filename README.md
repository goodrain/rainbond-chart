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

## Upgrade compatibility and existing Registry coordination identities

The Console upgrade feed changes five component images. It does not upgrade the
Operator, CRDs, Helm release, or `RainbondCluster.spec.installVersion`. Standard
installations do not need Registry coordination identities. The identity mounts
below use existing `RbdComponent.spec.env`, `volumes`, and `volumeMounts` fields;
they require no new Operator API or CRD fields.

For an ordinary Helm installation, retain the current non-sensitive values and
pin the target version when applying the approved candidate chart. This also
prevents a later Helm upgrade from restoring images from an older installVersion:

```sh
helm template rainbond "$CANDIDATE_CHART" --namespace rbd-system \
  --values "$CURRENT_VALUES" --set-string Cluster.installVersion="$TARGET_VERSION" \
  > "$RENDERED_MANIFEST"
kubectl --context "$VERIFIED_CONTEXT" apply --dry-run=server -f "$RENDERED_MANIFEST"
helm upgrade rainbond "$CANDIDATE_CHART" --namespace rbd-system \
  --values "$CURRENT_VALUES" --set-string Cluster.installVersion="$TARGET_VERSION"
```

Back up the current databases, persistent data and deployment configuration
before upgrading. Keep secrets out of values files and command output. A schema
change may require restoring those backups or applying a forward fix; replacing
images alone is not a database rollback.

For a custom installation that already has a durably declared Registry
coordinator, this chart can render only its existing API/Console identity
projections. It neither installs a coordinator nor changes hub routing, probes,
storage, Secret contents, or key identities:

```yaml
Cluster:
  registryCoordination:
    enabled: true
    controlSecretName: rainbond-registry-control
    permitSecretName: rainbond-registry-permit
```

The names must reference separate, existing platform-owned Secrets. The control
Secret's `console.json` entry must contain exactly `enterprise`, `region`, and
`key`, matching the original coordinator scope and control key. Console receives
only that JSON entry, read-only, at
`/var/run/cleanup-system-coordination/console.json`. API receives only the permit
Secret's `key` entry at `/var/run/cleanup-registry-permit/key`. The original
coordinator must retain its original control key and independent permit key.
No credentials are generated, repaired, overwritten, or rotated by this chart.

Render and validate those projections before changing API/Console images:

```sh
helm template rainbond "$CANDIDATE_CHART" --namespace rbd-system \
  --values "$CURRENT_VALUES" \
  --set Cluster.registryCoordination.enabled=true \
  --set-string Cluster.registryCoordination.controlSecretName="$CONTROL_SECRET_NAME" \
  --set-string Cluster.registryCoordination.permitSecretName="$PERMIT_SECRET_NAME" \
  > "$RENDERED_MANIFEST"
kubectl --context "$VERIFIED_CONTEXT" apply --dry-run=server -f "$RENDERED_MANIFEST"
```

This upstream chart and Operator do not declare the custom coordinator sidecar.
Do not replace a custom coordinator installation with the stock chart or
Operator: retain its compatible declarative lifecycle and incorporate the
API/Console projections into that source of truth first. A sidecar configured
only by editing a Deployment is unsupported; preflight must stop that upgrade.
Missing projections, scope/key mismatches, or inability to preserve the original
identity must be resolved by the administrator before upgrading API/Console.
Do not disable the coordinator, its probes or authentication to pass preflight.

After the compatible custom lifecycle reconciles and Console is recreated,
check the identity projections and existing storage binding remain unchanged.
Require coordinator `/readyz`, Ready Registry Service endpoints, the configured
Registry `/v2/` response (anonymous 401 is expected with authentication), and an
actual source build, push, new Pod pull and HTTP response. Rendering and unit
tests alone do not establish cluster upgrade or business delivery success.

Template regression checks require Helm 3 and Python with PyYAML:

```sh
python3 -m unittest discover -s tests -p 'test_registry_coordination.py' -v
helm lint .
```
