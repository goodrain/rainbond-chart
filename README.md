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

Ordinary upgrades update API, worker, chaos and Console while retaining the
existing MQ. A full installation includes all five component images. The feed
does not upgrade the Operator, CRDs, Helm release, or
`RainbondCluster.spec.installVersion`. Standard
installations do not need Registry coordination identities. The identity mounts
below use existing `RbdComponent.spec.env`, `volumes`, and `volumeMounts` fields;
they require no new Operator API or CRD fields.

For an ordinary Helm upgrade, use the staged MQ-retention procedure below.
Native Helm upgrades, including an existing release upgraded through
`helm upgrade --install` or the Helm SDK, now refuse to render unless
`mqRetention.enabled` is true and its controlled binding validates. This is an
upgrade behavior change: new installations keep their original default output,
including a new MQ. A generic change to `Cluster.installVersion` also changes MQ
and can restart its in-memory broker. Pin the other four component images
explicitly so reconciling an older `installVersion` cannot restore old images
after an API upgrade.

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
KUBECONFIG=/dev/null python3 -m unittest discover -s tests -p 'test_*.py' -v
helm lint . --kubeconfig /dev/null
```

## Ordinary upgrades retaining the existing MQ

Existing Helm releases require this two-phase maintenance procedure with a
compatible Operator that implements `MQ_RETENTION_CONFIG` schema 1. It prevents that Operator from
creating, patching, replacing or adopting the existing `rbd-mq` Deployment and
Service. Kubernetes failures or an independent administrator can still restart
a Pod; retention does not make the in-memory queue durable. Broker replacement
requires its own external maintenance procedure. Do not use queue metrics or a
destructive dequeue request as evidence that a legacy broker is empty.

Keep backups and follow the existing maintenance conditions for the first
migration from a legacy API: pause new builds and independently establish that
legacy queued and running work is drained. Old requests without a frozen runtime
snapshot cannot acquire one retroactively. Supported-protocol A-to-B runtime
activation is a separate workflow. Offline storage, publisher trust, the runner,
image imports and SDK assets must already be prepared and checked; enabling
`mqRetention` does not provision those prerequisites.

The exact input keys are:

- `operator.image`: a complete Operator image reference. Empty retains the
  original repository/version default outside retention mode.
- `Component.rbd_api.image`, `Component.rbd_worker.image`,
  `Component.rbd_chaos.image`, `Component.rbd_app_ui.image`: optional complete
  references with the same default behavior; Console `enable` and `env` remain
  supported.
- `mqRetention.enabled`: defaults to `false` for new installations and must be
  `true` for a Helm upgrade. Enabling it requires all five overrides above to use fully qualified immutable `@sha256` image references,
  and requires Console to remain enabled. Use the verified multiarch index when
  appropriate. A tag alone is rejected for these target images.
- `mqRetention.componentUID`, `deploymentUID`, `serviceUID`: the UIDs of the
  original `rbd-mq` RbdComponent, Deployment and Service in the release namespace.
- `mqRetention.containerName`: the name of the existing broker container,
  defaulting to `rbd-mq`.
- `mqRetention.image`: the exact original image string from that Deployment
  container. An original tag or full digest is accepted and never normalized,
  prefixed or suffixed.
- `mqRetention.componentMetadata`: the captured nonempty map containing only
  existing `labels`, `annotations`, `ownerReferences` and `finalizers`. Its
  `app.kubernetes.io/managed-by` label must already equal `Helm`, and its
  `meta.helm.sh/release-name` and `meta.helm.sh/release-namespace` annotations must
  already match the actual Helm release name and namespace. Missing or mismatched
  ownership blocks rendering; do not add or correct captured values to bypass
  this check. This mode does not adopt resources or transfer release ownership.
  Do not include `uid`, `resourceVersion`, timestamps, `name` or `namespace`.
- `mqRetention.componentSpec`: the complete, unmodified, nonempty original
  RbdComponent `spec` map. Preserve absent fields, explicit zero/false/null,
  aliases and all nested values. Its `image` can differ from the workload image;
  the separate workload binding above remains exact. Server pruning or
  defaulting that changes the captured spec must be resolved before proceeding.
  Helm represents numeric values as floating point, so the Chart rejects numeric
  values with absolute value at least `2^53`, including nested maps/lists. Do not
  round, stringify or delete an original numeric value to bypass that check; an
  approved lossless input contract is required for such an installation.

Capture these objects directly from the verified live namespace into protected
local files (`umask 077`); do not paste their contents into logs or chats. The
Chart emits the captured component spec and allowed metadata unchanged, with
only the fixed resource name `rbd-mq` and release namespace. It injects no MQ
annotation or new CRD field that an old controller might interpret. An unknown
UID, missing resource, changed raw spec or changed workload image must block the
compatible Operator without creating or updating MQ resources.

The Operator environment contains compact JSON with exactly `schema_version`,
`namespace`, `component_uid`, `deployment_uid`, `service_uid`, `container_name`,
`image` and `spec_sha256`. The final field is SHA256 of Helm's `toJson` encoding of
`componentSpec` (sorted keys, compact Go JSON including HTML escaping). It is
computed from the raw captured map, not a typed model that drops unknown or zero
fields. No captured spec or credential value is copied into this environment.
`operator.env` cannot supply another `MQ_RETENTION_CONFIG` entry.

### Phase 1: replace only the Operator

Prepare a reviewed protected values overlay containing those captures, the
retention-capable Operator digest, the four candidate digests and all existing
non-sensitive installation settings. Keep `Cluster.installVersion` at its
current value for this phase. If the four components already ran through an API
upgrade, use their current candidate index references; the old cluster version
must not roll them back. If they have not been upgraded, their rendered CRs are
future targets and must not be applied during phase 1.

Render **only** the Operator Deployment, inspect the artifact, run an actual
server dry-run, then apply only that artifact:

```sh
helm template rainbond "$CANDIDATE_CHART" --namespace "$VERIFIED_NAMESPACE" --is-upgrade \
  --values "$RETENTION_VALUES" --show-only templates/deployment.yaml \
  > "$OPERATOR_ONLY_MANIFEST"
kubectl --context "$VERIFIED_CONTEXT" apply --dry-run=server -f "$OPERATOR_ONLY_MANIFEST"
kubectl --context "$VERIFIED_CONTEXT" apply -f "$OPERATOR_ONLY_MANIFEST"
```

Use `--is-upgrade` in both phase renderers so the preflight runs the same
upgrade-mode validation as native Helm. Do not run a full Helm upgrade or apply
the full chart in phase 1. That would race the old controller against changed components. The rendered Operator uses
`Recreate` with `rollingUpdate: null`, so an old RollingUpdate strategy cannot
leave old and new controller processes overlapping.

Before phase 2, prove that all original Operator Pod UIDs are gone and the new
pinned Operator has started, is Ready, carries the exact binding, and actually
runs the approved binary/image ID for its node architecture. A Deployment image
string or successful template render alone is insufficient. Re-read the three
MQ UIDs, complete component spec/metadata, complete Deployment spec/template and
ownership, Service, ReplicaSet lineage and broker Pod UID/image ID: all original
fingerprints must still match. Custom sidecars, annotations, owner references
and replica counts must remain intact. Resolve every mismatch before continuing;
do not weaken a fingerprint or omit fields to pass this gate.

### Phase 2: apply the reviewed full upgrade

Use the same captures, retention binding and five pinned images, now setting the
approved target cluster version. The four component overrides remain fixed
regardless of the old or target `installVersion`:

```sh
helm template rainbond "$CANDIDATE_CHART" --namespace "$VERIFIED_NAMESPACE" --is-upgrade \
  --values "$RETENTION_VALUES" --set-string Cluster.installVersion="$TARGET_VERSION" \
  > "$FULL_UPGRADE_MANIFEST"
kubectl --context "$VERIFIED_CONTEXT" apply --dry-run=server -f "$FULL_UPGRADE_MANIFEST"
helm upgrade rainbond "$CANDIDATE_CHART" --namespace "$VERIFIED_NAMESPACE" \
  --kube-context "$VERIFIED_CONTEXT" --values "$RETENTION_VALUES" \
  --set-string Cluster.installVersion="$TARGET_VERSION" --dry-run=server --hide-secret \
  > "$HELM_UPGRADE_DRY_RUN"
helm upgrade rainbond "$CANDIDATE_CHART" --namespace "$VERIFIED_NAMESPACE" \
  --kube-context "$VERIFIED_CONTEXT" --values "$RETENTION_VALUES" \
  --set-string Cluster.installVersion="$TARGET_VERSION"
```

The native Helm dry-run must use the same existing release history, release
name, namespace and values as the real upgrade. Helm injects or overwrites its
managed-by label and release ownership annotations during upgrade; a bare
`helm template` followed by a kubectl server dry-run does not simulate that step.
The captured ownership binding above requires those values to match already,
without metadata repair or adoption. Inspect the protected native dry-run output
as well as the live fingerprints before applying the real upgrade.

Both dry-runs must show no change to the retained MQ and no missing offline
prerequisites. Require the original broker process/Pod UID, template/spec,
sidecars, ownership, replica count and image ID to remain unchanged after
reconciliation, while API, worker, chaos and Console actually run their approved
candidate images. Collect normal source-build, push, pull and HTTP business
results against that same retained broker. Only those live results establish
upgrade delivery; the template tests below do not claim it.

Keep the retention overlay and captures as the installation's protected source
of truth for later reconciliation. Do not roll back to an old Chart/Operator
that ignores the binding, delete the retained component, or clear retention to
repair a failed upgrade: stop and follow the documented external recovery and
backup procedure. No automatic broker recreation is allowed in retention mode.
