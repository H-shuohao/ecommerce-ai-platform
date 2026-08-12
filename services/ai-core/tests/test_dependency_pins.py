import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class DependencyPinTests(unittest.TestCase):
    def test_mcp_and_volcano_sdk_are_consistently_pinned(self) -> None:
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        lock = (ROOT / "uv.lock").read_text(encoding="utf-8")

        for content in (requirements, pyproject):
            self.assertIn("mcp[cli]==1.12.4", content)
            self.assertIn("sse-starlette==3.0.3", content)
            self.assertIn("volcengine-python-sdk[ark]==5.0.6", content)
        self.assertIn('{ name = "mcp", extras = ["cli"], specifier = "==1.12.4" }', lock)
        self.assertIn(
            '{ name = "volcengine-python-sdk", extras = ["ark"], specifier = "==5.0.6" }',
            lock,
        )
        self.assertIn('{ name = "sse-starlette", specifier = "==3.0.3" }', lock)

    def test_docker_dependency_layer_uses_buildkit_cache(self) -> None:
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("# syntax=docker/dockerfile:1.7", dockerfile)
        self.assertIn("--mount=type=cache,target=/root/.cache/pip", dockerfile)
        self.assertLess(
            dockerfile.index("COPY requirements.txt"),
            dockerfile.index("COPY . ."),
        )


if __name__ == "__main__":
    unittest.main()
