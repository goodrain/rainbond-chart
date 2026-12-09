"""Render existing identity projections; never provision credential material."""
import pathlib
import subprocess
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]


def render(*values):
    command = ["helm", "template", "rainbond", str(ROOT), "--namespace", "rbd-system"]
    for value in values:
        command.extend(["--set" if value.endswith(("=true", "=false")) else "--set-string", value])
    return subprocess.run(command, text=True, capture_output=True)


def resources(result):
    if result.returncode:
        raise AssertionError(result.stderr)
    result_resources = []
    for document in yaml.safe_load_all(result.stdout):
        if document:
            result_resources.extend(document.get("items", [document]))
    return result_resources


class RegistryCoordinationTest(unittest.TestCase):
    def test_standard_install_does_not_require_coordination_identity(self):
        for obj in resources(render()):
            if obj["kind"] == "RbdComponent":
                env = obj["spec"].get("env", [])
                self.assertFalse(any(e["name"].startswith("CLEANUP_") for e in env))
                self.assertFalse(any("cleanup-" in v["name"] for v in obj["spec"].get("volumes", [])))

    def test_explicitly_disabled_coordination_keeps_standard_render(self):
        self.assertEqual(resources(render("Cluster.registryCoordination.enabled=false")), resources(render()))

    def test_existing_identities_are_declared_read_only_and_independent(self):
        docs = resources(render("Cluster.registryCoordination.enabled=true",
                                "Cluster.registryCoordination.controlSecretName=existing-control",
                                "Cluster.registryCoordination.permitSecretName=existing-permit"))
        self.assertFalse(any(d["kind"] == "Secret" and d["metadata"]["name"] in
                             ("existing-control", "existing-permit") for d in docs))
        components = {d["metadata"]["name"]: d["spec"] for d in docs if d["kind"] == "RbdComponent"}
        for name, env_name, secret, key, path in (
            ("rbd-app-ui", "CLEANUP_SYSTEM_COORDINATION_FILE", "existing-control", "console.json",
             "/var/run/cleanup-system-coordination/console.json"),
            ("rbd-api", "CLEANUP_REGISTRY_PERMIT_KEY_FILE", "existing-permit", "key",
             "/var/run/cleanup-registry-permit/key"),
        ):
            spec = components[name]
            env = {e["name"]: e for e in spec["env"]}
            self.assertEqual(env[env_name]["value"], path)
            volume = next(v for v in spec["volumes"] if v.get("secret", {}).get("secretName") == secret)
            self.assertEqual(volume["secret"]["items"], [{"key": key, "path": key}])
            self.assertFalse(volume["secret"].get("optional", False))
            mount = next(m for m in spec["volumeMounts"] if m["name"] == volume["name"])
            self.assertTrue(mount["readOnly"])
            self.assertEqual(path, mount["mountPath"] + "/" + key)
        ui_env = {e["name"]: e for e in components["rbd-app-ui"]["env"]}
        for name, field in (("POD_NAME", "metadata.name"), ("POD_UID", "metadata.uid")):
            self.assertEqual(ui_env[name]["valueFrom"]["fieldRef"]["fieldPath"], field)
        baseline = {d["metadata"]["name"]: d["spec"] for d in resources(render()) if d["kind"] == "RbdComponent"}
        self.assertEqual(components["rbd-hub"], baseline["rbd-hub"])

    def test_missing_or_shared_identity_reference_is_rejected(self):
        for values in (
            ["Cluster.registryCoordination.controlSecretName="],
            ["Cluster.registryCoordination.permitSecretName="],
            ["Component.rbd_app_ui.enable=false"],
            ["Component.rbd_app_ui.env[0].name=CLEANUP_SYSTEM_COORDINATION_FILE",
             "Component.rbd_app_ui.env[0].value=/duplicate"],
            ["Component.rbd_app_ui.env[0].name=POD_NAME", "Component.rbd_app_ui.env[0].value=wrong"],
            ["Cluster.registryCoordination.controlSecretName=shared",
             "Cluster.registryCoordination.permitSecretName=shared"],
        ):
            with self.subTest(values=values):
                result = render("Cluster.registryCoordination.enabled=true", *values)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("registryCoordination", result.stderr)


if __name__ == "__main__":
    unittest.main()
