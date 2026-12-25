"""Check the Action contract, including Docker metadata's limited contexts."""

from pathlib import Path
import re
import tomllib
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]


class TestActionMetadata(unittest.TestCase):
    def setUp(self):
        self.action = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))

    def test_docker_environment_uses_only_declared_inputs(self):
        # actions/runner's container-runs-env schema exposes only inputs.
        # Generic YAML parsing does not reject unsupported expression contexts.
        self.assertEqual(self.action["runs"]["using"], "docker")
        inputs = self.action["inputs"]
        for key, value in self.action["runs"]["env"].items():
            with self.subTest(key=key):
                for expression in re.findall(r"\$\{\{(.*?)\}\}", str(value)):
                    match = re.fullmatch(r"\s*inputs\.([a-z0-9_-]+)\s*", expression)
                    self.assertIsNotNone(match, f"Unsupported Docker Action env expression: {expression}")
                    self.assertIn(match.group(1), inputs)
                self.assertNotEqual(key, "RUN_NO")
                self.assertNotEqual(key, "RUN_ID")
                self.assertFalse(key.startswith("GITHUB_"), "Runner metadata must be inherited")

    def test_topic_id_is_optional_and_passed_to_container(self):
        topic = self.action["inputs"]["topic_id"]
        self.assertFalse(topic["required"])
        self.assertEqual(topic["default"], "")
        self.assertEqual(self.action["runs"]["env"]["TOPIC_ID"], "${{ inputs.topic_id }}")

    def test_image_tag_matches_python_release(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        version = project["project"]["version"]
        self.assertEqual(
            self.action["runs"]["image"],
            f"docker://ghcr.io/tools-cx-app/telegram-upload-bot:v{version}",
        )


if __name__ == "__main__":
    unittest.main()
