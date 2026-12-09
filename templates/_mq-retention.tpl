{{/* Validate only the bounded MQ-retaining upgrade contract. No live lookups. */}}
{{- define "rainbond.validateMQRetention" -}}
{{- $retention := .Values.mqRetention -}}
{{- if not (kindIs "map" $retention) -}}
{{- fail "mqRetention must be a map" -}}
{{- end -}}
{{- if not (kindIs "bool" $retention.enabled) -}}
{{- fail "mqRetention.enabled must be a boolean" -}}
{{- end -}}
{{- if and .Release.IsUpgrade (not $retention.enabled) -}}
{{- fail "Helm upgrades require mqRetention.enabled and the documented two-phase retention procedure" -}}
{{- end -}}
{{- range .Values.operator.env -}}
{{- if eq .name "MQ_RETENTION_CONFIG" -}}
{{- fail "mqRetention owns MQ_RETENTION_CONFIG; remove the duplicate operator.env entry" -}}
{{- end -}}
{{- end -}}
{{- $images := dict "operator.image" .Values.operator.image "Component.rbd_api.image" .Values.Component.rbd_api.image "Component.rbd_worker.image" .Values.Component.rbd_worker.image "Component.rbd_chaos.image" .Values.Component.rbd_chaos.image "Component.rbd_app_ui.image" .Values.Component.rbd_app_ui.image -}}
{{- $fullReference := "^([A-Za-z0-9][A-Za-z0-9.-]*(:[0-9]+)?|\\[[0-9A-Fa-f:]+\\](:[0-9]+)?)/[a-z0-9]+(([._]|__|[-]+)[a-z0-9]+)*(/[a-z0-9]+(([._]|__|[-]+)[a-z0-9]+)*)*(:[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?(@sha256:[a-f0-9]{64})?$" -}}
{{- range $name, $image := $images -}}
{{- if not (kindIs "string" $image) -}}
{{- fail (printf "mqRetention/image override %s must be a complete image reference or an empty string" $name) -}}
{{- end -}}
{{- if $image -}}
{{- if not (regexMatch $fullReference $image) -}}
{{- fail (printf "mqRetention/image override %s must be a valid complete image reference" $name) -}}
{{- end -}}
{{- $registry := first (splitList "/" $image) -}}
{{- if not (or (contains "." $registry) (contains ":" $registry) (eq $registry "localhost")) -}}
{{- fail (printf "mqRetention/image override %s must include the registry hostname" $name) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- if $retention.enabled -}}
{{- range $name := list "componentUID" "deploymentUID" "serviceUID" "containerName" "image" -}}
{{- $value := index $retention $name -}}
{{- if not (kindIs "string" $value) -}}
{{- fail (printf "mqRetention.%s must be a nonempty string" $name) -}}
{{- end -}}
{{- if or (empty $value) (regexMatch "[[:space:]]" $value) -}}
{{- fail (printf "mqRetention.%s must be nonempty and contain no whitespace" $name) -}}
{{- end -}}
{{- end -}}
{{- if or (gt (len $retention.containerName) 63) (not (regexMatch "^[a-z0-9]([-a-z0-9]*[a-z0-9])?$" $retention.containerName)) -}}
{{- fail "mqRetention.containerName must be a valid container name" -}}
{{- end -}}
{{- $shortReference := "^[a-z0-9]+(([._]|__|[-]+)[a-z0-9]+)*(:[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?(@sha256:[a-f0-9]{64})?$" -}}
{{- if not (or (regexMatch $fullReference $retention.image) (regexMatch $shortReference $retention.image)) -}}
{{- fail "mqRetention.image must be the original workload image reference" -}}
{{- end -}}
{{- range $name := list "componentMetadata" "componentSpec" -}}
{{- $value := index $retention $name -}}
{{- if not (kindIs "map" $value) -}}
{{- fail (printf "mqRetention.%s must be a nonempty captured map" $name) -}}
{{- end -}}
{{- if empty $value -}}
{{- fail (printf "mqRetention.%s must be a nonempty captured map" $name) -}}
{{- end -}}
{{- end -}}
{{- include "rainbond.validateMQSpecNumbers" $retention.componentSpec -}}
{{- range $name, $value := $retention.componentMetadata -}}
{{- if not (has $name (list "labels" "annotations" "ownerReferences" "finalizers")) -}}
{{- fail "mqRetention.componentMetadata only accepts labels, annotations, ownerReferences and finalizers" -}}
{{- end -}}
{{- if has $name (list "labels" "annotations") -}}
{{- if not (kindIs "map" $value) -}}
{{- fail (printf "mqRetention.componentMetadata.%s must be a string map" $name) -}}
{{- end -}}
{{- range $key, $entry := $value -}}
{{- if not (kindIs "string" $entry) -}}
{{- fail (printf "mqRetention.componentMetadata.%s must be a string map" $name) -}}
{{- end -}}
{{- end -}}
{{- else -}}
{{- if not (kindIs "slice" $value) -}}
{{- fail (printf "mqRetention.componentMetadata.%s must be a list" $name) -}}
{{- end -}}
{{- if eq $name "ownerReferences" -}}
{{- range $owner := $value -}}
{{- if not (kindIs "map" $owner) -}}
{{- fail "mqRetention.componentMetadata.ownerReferences must contain complete owner references" -}}
{{- end -}}
{{- range $key := list "apiVersion" "kind" "name" "uid" -}}
{{- if not (kindIs "string" (index $owner $key)) -}}
{{- fail "mqRetention.componentMetadata.ownerReferences must contain complete owner references" -}}
{{- end -}}
{{- if empty (index $owner $key) -}}
{{- fail "mqRetention.componentMetadata.ownerReferences must contain complete owner references" -}}
{{- end -}}
{{- end -}}
{{- range $key, $entry := $owner -}}
{{- if not (has $key (list "apiVersion" "kind" "name" "uid" "controller" "blockOwnerDeletion")) -}}
{{- fail "mqRetention.componentMetadata.ownerReferences contains an unknown field" -}}
{{- end -}}
{{- if and (has $key (list "controller" "blockOwnerDeletion")) (not (kindIs "bool" $entry)) -}}
{{- fail "mqRetention.componentMetadata.ownerReferences controller flags must be boolean" -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- else -}}
{{- range $entry := $value -}}
{{- if not (kindIs "string" $entry) -}}
{{- fail "mqRetention.componentMetadata.finalizers must contain nonempty strings" -}}
{{- end -}}
{{- if or (empty $entry) (regexMatch "[[:space:]]" $entry) -}}
{{- fail "mqRetention.componentMetadata.finalizers must contain nonempty strings" -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{/* Helm upgrade sets these fields itself. Require an already matching live
capture so preserving MQ never adopts or corrects another ownership scope. */}}
{{- $labels := $retention.componentMetadata.labels | default dict -}}
{{- $annotations := $retention.componentMetadata.annotations | default dict -}}
{{- if or (ne (get $labels "app.kubernetes.io/managed-by") "Helm") (ne (get $annotations "meta.helm.sh/release-name") .Release.Name) (ne (get $annotations "meta.helm.sh/release-namespace") .Release.Namespace) -}}
{{- fail "mqRetention requires captured Helm ownership metadata already matching this release and namespace; adoption or ownership correction is not allowed" -}}
{{- end -}}
{{- if not .Values.Component.rbd_app_ui.enable -}}
{{- fail "mqRetention requires all four upgrade components, including Console" -}}
{{- end -}}
{{- range $name, $image := $images -}}
{{- if not (kindIs "string" $image) -}}
{{- fail (printf "mqRetention requires %s to be a fully qualified immutable @sha256 image" $name) -}}
{{- end -}}
{{- if not (regexMatch "@sha256:[a-f0-9]{64}$" $image) -}}
{{- fail (printf "mqRetention requires %s to be a fully qualified immutable @sha256 image" $name) -}}
{{- end -}}
{{- $registry := first (splitList "/" $image) -}}
{{- if not (or (contains "." $registry) (contains ":" $registry) (eq $registry "localhost")) -}}
{{- fail (printf "mqRetention requires %s to include the registry hostname" $name) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/* JSON contains binding identities and the raw spec hash, never the captured spec. */}}
{{- define "rainbond.mqRetentionConfig" -}}
{{- $r := .Values.mqRetention -}}
{{- dict "schema_version" 1 "namespace" .Release.Namespace "component_uid" $r.componentUID "deployment_uid" $r.deploymentUID "service_uid" $r.serviceUID "container_name" $r.containerName "image" $r.image "spec_sha256" (sha256sum (toJson $r.componentSpec)) | toJson -}}
{{- end -}}

{{/* Helm values use floating point numbers. Refuse values that may already have
lost integer precision instead of emitting a changed captured MQ spec. */}}
{{- define "rainbond.validateMQSpecNumbers" -}}
{{- $kind := kindOf . -}}
{{- if or (eq $kind "map") (eq $kind "slice") -}}
{{- range $entry := . -}}
{{- include "rainbond.validateMQSpecNumbers" $entry -}}
{{- end -}}
{{- else if has $kind (list "float64" "float32" "int" "int64" "int32" "int16" "int8" "uint" "uint64" "uint32" "uint16" "uint8") -}}
{{- $number := float64 . -}}
{{- if or (ge $number 9007199254740992.0) (le $number -9007199254740992.0) -}}
{{- fail "mqRetention.componentSpec contains a number outside Helm's lossless range; do not rewrite the original capture to bypass this check" -}}
{{- end -}}
{{- end -}}
{{- end -}}
