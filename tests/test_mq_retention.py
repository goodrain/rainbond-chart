"""Render the MQ-preserving two-phase upgrade declaration without cluster access."""
import copy
import hashlib
import json
import pathlib
import subprocess
import tempfile
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
# Semantic default render at pre-retention main b8fb2d83 (same fixed release/namespace).
DEFAULT_RENDER_SHA256 = "66cc80cffaa3fabdc9a4cf609e85dbb1231ae5ad46a9b49f2611bec38ccb8f81"
ROLES = {"rbd_api": "rbd-api", "rbd_worker": "rbd-worker", "rbd_chaos": "rbd-chaos", "rbd_app_ui": "rbd-app-ui"}


def pin(name, value="a"):
    return "registry.example.test/candidate/" + name + "@sha256:" + value * 64


def retained_values():
    return {
        "operator": {"image": pin("rainbond-operator")},
        "Cluster": {"installVersion": "candidate"},
        "Component": {key: {"image": pin(name)} for key, name in ROLES.items()},
        "mqRetention": {
            "enabled": True,
            "componentUID": "component-live-uid",
            "deploymentUID": "deployment-live-uid",
            "serviceUID": "service-live-uid",
            "containerName": "rbd-mq",
            "image": "legacy.example.test/team/rbd-mq:v6.12.0-release",
            "componentMetadata": {
                "labels": {"name": "rbd-mq", "custom-label": "keep", "app.kubernetes.io/managed-by": "Helm"},
                "annotations": {"custom.example.test/retained": "original", "meta.helm.sh/release-name": "rainbond", "meta.helm.sh/release-namespace": "rbd-system"},
                "ownerReferences": [{"apiVersion": "example.test/v1", "kind": "Installation", "name": "original", "uid": "owner-live-uid", "controller": True, "blockOwnerDeletion": True}],
                "finalizers": ["example.test/protect"],
            },
            "componentSpec": {
                "image": "legacy.example.test/team/rbd-mq:v6.12.0-release",
                "imagePullPolicy": "Never", "replicas": 3, "priorityComponent": True,
                "args": ["--custom=original"],
                "env": [{"name": "CUSTOM", "value": "keep & <state>"}],
                "resources": {"requests": {"cpu": "125m", "memory": "300Mi"}},
                "volumes": [{"name": "custom", "emptyDir": {}}],
                "volumeMounts": [{"name": "custom", "mountPath": "/custom"}],
                "affinity": {"nodeAffinity": {}},
                "tolerations": [{"key": "dedicated", "operator": "Exists"}],
            },
        },
    }


def render(values=None, show_only=None, release="rainbond", namespace="rbd-system", is_upgrade=False):
    with tempfile.TemporaryDirectory(prefix="mq-retention-") as directory:
        config = pathlib.Path(directory) / "values.yaml"
        config.write_text(yaml.safe_dump(values or {}))
        command = ["helm", "template", release, str(ROOT), "--namespace", namespace, "--kubeconfig", "/dev/null", "-f", str(config)]
        if is_upgrade:
            command.append("--is-upgrade")
        if show_only:
            command.extend(["--show-only", show_only])
        return subprocess.run(command, text=True, capture_output=True)


def documents(result):
    if result.returncode:
        raise AssertionError(result.stderr)
    return [doc for doc in yaml.safe_load_all(result.stdout) if doc]


def resources(result):
    return [item for doc in documents(result) for item in doc.get("items", [doc])]


def component(result, name):
    return next(obj for obj in resources(result) if obj["kind"] == "RbdComponent" and obj["metadata"]["name"] == name)


def operator(result):
    return next(obj for obj in resources(result) if obj["kind"] == "Deployment" and obj["metadata"]["name"] == "rainbond-operator")


def env_map(deployment):
    return {entry["name"]: entry for entry in deployment["spec"]["template"]["spec"]["containers"][0]["env"]}


def go_json(value):
    # encoding/json (Helm toJson) sorts keys, compacts, and escapes HTML-sensitive characters.
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            .replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


class MQRetentionTest(unittest.TestCase):
    def assert_rejected(self, values):
        result = render(values)
        self.assertNotEqual(result.returncode, 0, "invalid retention declaration was rendered")
        self.assertIn("mqRetention", result.stderr)

    def test_default_new_install_semantically_unchanged(self):
        result = render()
        canonical = json.dumps(documents(result), sort_keys=True, separators=(",", ":"))
        self.assertEqual(hashlib.sha256(canonical.encode()).hexdigest(), DEFAULT_RENDER_SHA256)
        self.assertEqual(documents(render({"mqRetention": {"enabled": False}})), documents(result))

    def test_native_helm_upgrade_without_retention_fails_for_all_template_targets(self):
        values = {"Cluster": {"installVersion": "v6.13.0-release"}, "mqRetention": {"enabled": False}}
        for show_only in [None, "templates/deployment.yaml", "templates/rbdcomponent_helm.yaml", "templates/rainbondcluster_helm.yaml"]:
            with self.subTest(show_only=show_only):
                result = render(values, show_only=show_only, is_upgrade=True)
                self.assertNotEqual(result.returncode, 0, "native Helm upgrade could replace MQ without retention")
                self.assertIn("mqRetention", result.stderr)
                self.assertIn("two-phase", result.stderr)
        self.assertNotEqual(render(is_upgrade=True).returncode, 0)

    def test_native_helm_upgrade_with_controlled_retention_preserves_mq_and_four_pins(self):
        values = retained_values()
        result = render(values, is_upgrade=True)
        self.assertEqual(component(result, "rbd-mq")["spec"], values["mqRetention"]["componentSpec"])
        self.assertEqual(component(result, "rbd-mq")["metadata"], dict(values["mqRetention"]["componentMetadata"], name="rbd-mq", namespace="rbd-system"))
        self.assertIn("MQ_RETENTION_CONFIG", env_map(operator(result)))
        self.assertEqual(operator(result)["spec"]["strategy"], {"type": "Recreate", "rollingUpdate": None})
        for key, name in ROLES.items():
            self.assertEqual(component(result, name)["spec"]["image"], values["Component"][key]["image"])

    def test_native_upgrade_still_requires_existing_binding_ownership_and_pins(self):
        for field in ["componentUID", "ownership", "pin"]:
            values = retained_values()
            if field == "componentUID":
                values["mqRetention"]["componentUID"] = ""
            elif field == "ownership":
                values["mqRetention"]["componentMetadata"]["annotations"]["meta.helm.sh/release-name"] = "other-release"
            else:
                values["Component"]["rbd_api"]["image"] = "registry.example.test/candidate/rbd-api:mutable"
            with self.subTest(field=field):
                result = render(values, is_upgrade=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("mqRetention", result.stderr)

    def test_optional_image_overrides_are_full_references_without_rewriting(self):
        values = {"operator": {"image": pin("operator")}, "Component": {key: {"image": pin(name)} for key, name in ROLES.items()}}
        result = render(values)
        self.assertEqual(operator(result)["spec"]["template"]["spec"]["containers"][0]["image"], values["operator"]["image"])
        for key, name in ROLES.items():
            self.assertEqual(component(result, name)["spec"]["image"], values["Component"][key]["image"])
        self.assertTrue(component(result, "rbd-mq")["spec"]["image"].endswith(":v6.12.0-release"))
        self.assertNotIn("MQ_RETENTION_CONFIG", env_map(operator(result)))
        self.assertNotIn("strategy", operator(result)["spec"])

    def test_nonempty_image_overrides_require_valid_full_references(self):
        for bad in ["image:tag", "registry/repo:tag", "registry.example.test/repo:tag:wrong", "registry.example.test//repo@sha256:" + "a" * 64, "registry.example.test/repo@@sha256:" + "a" * 64, "registry.example.test/repo@sha256:abcd", "registry.example.test/repo contains-space"]:
            for key in ["operator", *ROLES]:
                with self.subTest(key=key, bad=bad):
                    values = {"operator": {"image": bad}} if key == "operator" else {"Component": {key: {"image": bad}}}
                    self.assert_rejected(values)
        for image in ["registry.example.test:5443/custom/repo:original", "localhost:5000/custom/repo@sha256:" + "a" * 64]:
            values = {"operator": {"image": image}}
            self.assertEqual(operator(render(values))["spec"]["template"]["spec"]["containers"][0]["image"], image)

    def test_retention_rejects_missing_or_conflicting_captured_helm_ownership(self):
        for field in ["labels", "annotations"]:
            with self.subTest(missing=field):
                values = retained_values()
                del values["mqRetention"]["componentMetadata"][field]
                self.assert_rejected(values)
        for field, key, wrong in [
            ("labels", "app.kubernetes.io/managed-by", "custom-controller"),
            ("annotations", "meta.helm.sh/release-name", "other-release"),
            ("annotations", "meta.helm.sh/release-namespace", "other-namespace"),
        ]:
            for value in [None, "", wrong]:
                with self.subTest(field=field, key=key, value=value):
                    values = retained_values()
                    if value is None:
                        del values["mqRetention"]["componentMetadata"][field][key]
                    else:
                        values["mqRetention"]["componentMetadata"][field][key] = value
                    result = render(values)
                    self.assertNotEqual(result.returncode, 0, "Helm would overwrite captured ownership metadata")
                    self.assertIn("mqRetention", result.stderr)
                    self.assertIn("ownership", result.stderr)

    def test_matching_captured_helm_ownership_uses_actual_release_and_namespace(self):
        values = retained_values()
        metadata = values["mqRetention"]["componentMetadata"]
        metadata["annotations"]["meta.helm.sh/release-name"] = "installation-b"
        metadata["annotations"]["meta.helm.sh/release-namespace"] = "region-b"
        result = render(values, release="installation-b", namespace="region-b", is_upgrade=True)
        self.assertEqual(component(result, "rbd-mq")["metadata"], dict(metadata, name="rbd-mq", namespace="region-b"))
        self.assertEqual(component(result, "rbd-mq")["spec"], values["mqRetention"]["componentSpec"])
        mismatch = render(values)
        self.assertNotEqual(mismatch.returncode, 0)
        self.assertIn("ownership", mismatch.stderr)

    def test_retention_renders_exact_captured_component(self):
        values = retained_values()
        mq = component(render(values), "rbd-mq")
        self.assertEqual(mq["spec"], values["mqRetention"]["componentSpec"])
        self.assertEqual(mq["metadata"], dict(values["mqRetention"]["componentMetadata"], name="rbd-mq", namespace="rbd-system"))
        self.assertNotIn("mqRetention", mq["spec"])

    def test_operator_configuration_binds_uids_and_raw_spec_hash_only(self):
        values = retained_values()
        deployment = operator(render(values))
        env = env_map(deployment)
        raw = env["MQ_RETENTION_CONFIG"]["value"]
        expected = {"schema_version": 1, "namespace": "rbd-system", "component_uid": "component-live-uid", "deployment_uid": "deployment-live-uid", "service_uid": "service-live-uid", "container_name": "rbd-mq", "image": values["mqRetention"]["image"], "spec_sha256": hashlib.sha256(go_json(values["mqRetention"]["componentSpec"]).encode()).hexdigest()}
        self.assertEqual(json.loads(raw), expected)
        self.assertEqual(raw, json.dumps(json.loads(raw), sort_keys=True, separators=(",", ":")))
        self.assertNotIn("--custom", raw)
        self.assertNotIn("CUSTOM", raw)
        self.assertEqual(deployment["spec"]["strategy"], {"type": "Recreate", "rollingUpdate": None})

    def test_original_digest_image_is_not_normalized_or_appended(self):
        values = retained_values()
        values["mqRetention"]["image"] = "legacy.example.test:5443/custom/rbd-mq:v6.12@sha256:" + "b" * 64
        values["mqRetention"]["componentSpec"]["image"] = values["mqRetention"]["image"]
        result = render(values)
        self.assertEqual(component(result, "rbd-mq")["spec"]["image"], values["mqRetention"]["image"])
        self.assertEqual(json.loads(env_map(operator(result))["MQ_RETENTION_CONFIG"]["value"])["image"], values["mqRetention"]["image"])

    def test_retention_requires_operator_and_all_four_immutable_pins(self):
        for key in ["operator", *ROLES]:
            for bad in ["", "registry.example.test/candidate/image:latest", "image@sha256:" + "a" * 64, "registry.example.test/candidate/image@sha256:abcd", "registry.example.test/candidate/image@sha256:" + "G" * 64]:
                with self.subTest(key=key, bad=bad):
                    values = retained_values()
                    (values["operator"] if key == "operator" else values["Component"][key])["image"] = bad
                    self.assert_rejected(values)
        values = retained_values()
        values["Component"]["rbd_app_ui"]["enable"] = False
        self.assert_rejected(values)

    def test_retention_rejects_missing_wrong_type_or_empty_bindings_and_capture(self):
        for key in ["componentUID", "deploymentUID", "serviceUID", "containerName", "image", "componentMetadata", "componentSpec"]:
            for bad in [None, "", [], 5, False, {}]:
                with self.subTest(key=key, bad=bad):
                    values = retained_values()
                    values["mqRetention"][key] = bad
                    self.assert_rejected(values)
        for key in ["componentUID", "deploymentUID", "serviceUID", "containerName", "image"]:
            values = retained_values()
            values["mqRetention"][key] = "contains whitespace"
            self.assert_rejected(values)
        for bad in ["../wrong", "INVALID", "x" * 64]:
            values = retained_values()
            values["mqRetention"]["containerName"] = bad
            self.assert_rejected(values)
        for bad in ["true", "false", 1, [], {}]:
            values = retained_values()
            values["mqRetention"]["enabled"] = bad
            self.assert_rejected(values)

    def test_captured_metadata_cannot_retarget_or_supply_server_managed_fields(self):
        for key in ["name", "namespace", "uid", "resourceVersion", "generation", "managedFields", "creationTimestamp", "deletionTimestamp", "status", "spec", "unknown"]:
            with self.subTest(key=key):
                values = retained_values()
                values["mqRetention"]["componentMetadata"][key] = "forbidden"
                self.assert_rejected(values)
        for key in ["labels", "annotations"]:
            for bad in [["not-a-map"], {"invalid": 7}, "not-a-map"]:
                values = retained_values()
                values["mqRetention"]["componentMetadata"][key] = bad
                self.assert_rejected(values)
        for key in ["ownerReferences", "finalizers"]:
            values = retained_values()
            values["mqRetention"]["componentMetadata"][key] = {"not": "a-list"}
            self.assert_rejected(values)
        for bad in [["not-an-owner"], [{"uid": "missing-identity-fields"}]]:
            values = retained_values()
            values["mqRetention"]["componentMetadata"]["ownerReferences"] = bad
            self.assert_rejected(values)
        values = retained_values()
        values["mqRetention"]["componentMetadata"]["finalizers"] = [False]
        self.assert_rejected(values)

    def test_raw_spec_preserves_absent_empty_zero_and_unknown_values(self):
        for image in [None, "", "distinct-cr-alias:v6.12"]:
            values = retained_values()
            spec = {"priorityComponent": False, "replicas": 0, "futureField": {"empty": {}, "nil": None}}
            if image is not None:
                spec["image"] = image
            values["mqRetention"]["componentSpec"] = spec
            result = render(values)
            self.assertEqual(component(result, "rbd-mq")["spec"], spec)
            binding = json.loads(env_map(operator(result))["MQ_RETENTION_CONFIG"]["value"])
            self.assertEqual(binding["spec_sha256"], hashlib.sha256(go_json(spec).encode()).hexdigest())
            self.assertEqual(binding["image"], values["mqRetention"]["image"])

    def test_phase_one_old_cluster_version_keeps_all_candidate_pins(self):
        values = retained_values()
        values["Cluster"]["installVersion"] = "v6.12.0-release"
        first = render(values, is_upgrade=True)
        values["Cluster"]["installVersion"] = "candidate"
        second = render(values, is_upgrade=True)
        for key, name in ROLES.items():
            self.assertEqual(component(first, name)["spec"]["image"], values["Component"][key]["image"])
            self.assertEqual(component(first, name), component(second, name))
        self.assertEqual(operator(first), operator(second))
        self.assertEqual(component(first, "rbd-mq"), component(second, "rbd-mq"))

    def test_retention_rejects_numeric_captures_that_helm_cannot_preserve_losslessly(self):
        for value in [9007199254740992, 9007199254740993, -9007199254740992, -9007199254740993]:
            for capture in [{"futureInt": value}, {"futureNested": [{"value": value}]}]:
                values = retained_values()
                values["mqRetention"]["componentSpec"].update(capture)
                self.assert_rejected(values)
        for value in [9007199254740991, -9007199254740991]:
            values = retained_values()
            values["mqRetention"]["componentSpec"]["futureInt"] = value
            self.assertEqual(component(render(values), "rbd-mq")["spec"], values["mqRetention"]["componentSpec"])

    def test_retention_accepts_literal_ipv6_registry_images(self):
        values = retained_values()
        for key in ROLES:
            values["Component"][key]["image"] = "[2001:db8::1]:5000/team/" + key + "@sha256:" + "a" * 64
        values["operator"]["image"] = "[2001:db8::1]:5000/team/operator@sha256:" + "a" * 64
        values["mqRetention"]["image"] = "[2001:db8::2]:5443/old/rbd-mq:v6.12"
        result = render(values)
        binding = json.loads(env_map(operator(result))["MQ_RETENTION_CONFIG"]["value"])
        self.assertEqual(binding["image"], values["mqRetention"]["image"])
        for key, name in ROLES.items():
            self.assertEqual(component(result, name)["spec"]["image"], values["Component"][key]["image"])

    def test_spec_hash_is_independent_of_map_insertion_order(self):
        first = retained_values()
        second = copy.deepcopy(first)
        second["mqRetention"]["componentSpec"] = dict(reversed(list(second["mqRetention"]["componentSpec"].items())))
        self.assertEqual(env_map(operator(render(first)))["MQ_RETENTION_CONFIG"], env_map(operator(render(second)))["MQ_RETENTION_CONFIG"])

    def test_reserved_operator_environment_cannot_shadow_retention(self):
        for enabled in [False, True]:
            for entry in [{"name": "MQ_RETENTION_CONFIG", "value": "{}"}, {"name": "MQ_RETENTION_CONFIG", "valueFrom": {"fieldRef": {"fieldPath": "metadata.name"}}}]:
                values = retained_values() if enabled else {}
                values.setdefault("operator", {})["env"] = [entry]
                self.assert_rejected(values)

    def test_show_only_phase_one_contains_no_component_or_registry_changes(self):
        result = render(retained_values(), "templates/deployment.yaml", is_upgrade=True)
        self.assertEqual([obj["kind"] for obj in resources(result)], ["Deployment"])
        self.assertEqual(operator(result)["spec"]["strategy"]["type"], "Recreate")
        self.assertIn("MQ_RETENTION_CONFIG", env_map(operator(result)))

    def test_retention_coexists_with_offline_storage_and_registry_coordination(self):
        values = retained_values()
        values["offlineUpgrade"] = {"enabled": True, "existingClaim": "offline-existing", "runnerImage": pin("rbd-api"), "registry": "mirror.example.test/team"}
        values["Cluster"]["registryCoordination"] = {"enabled": True, "controlSecretName": "existing-control", "permitSecretName": "existing-permit"}
        values["Component"]["rbd_app_ui"]["env"] = [{"name": "EXISTING_SETTING", "value": "keep"}]
        result = render(values)
        env = env_map(operator(result))
        self.assertEqual(env["OFFLINE_UPGRADE_PVC"]["value"], "offline-existing")
        self.assertIn("MQ_RETENTION_CONFIG", env)
        self.assertEqual(component(result, "rbd-mq")["spec"], values["mqRetention"]["componentSpec"])
        self.assertTrue(any(e["name"] == "CLEANUP_REGISTRY_PERMIT_KEY_FILE" for e in component(result, "rbd-api")["spec"]["env"]))
        ui_env = {e["name"]: e for e in component(result, "rbd-app-ui")["spec"]["env"]}
        self.assertEqual(ui_env["EXISTING_SETTING"]["value"], "keep")
        self.assertIn("CLEANUP_SYSTEM_COORDINATION_FILE", ui_env)
        for key, name in ROLES.items():
            self.assertEqual(component(result, name)["spec"]["image"], values["Component"][key]["image"])


if __name__ == "__main__":
    unittest.main()
