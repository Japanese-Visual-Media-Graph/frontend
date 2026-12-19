"""Exercise the portable launcher without starting Docker or replacing data."""

import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest


class LoadAndStartTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        repository = Path(__file__).resolve().parent.parent
        for name in ("load_and_start.sh", "compose.yaml", ".env.example"):
            shutil.copyfile(repository / name, self.root / name)
        (self.root / "images").mkdir()
        (self.root / "images/jvmg-stack-preloaded.tar").touch()
        (self.root / "bin").mkdir()
        docker = self.root / "bin/docker"
        docker.write_text(
            '#!/bin/sh\n'
            'printf "%s\\n" "$*" >> "$DOCKER_TEST_LOG"\n'
            'case "$*" in\n'
            '  *"config --environment"*) printf "JVMG_PORT=8123\\nWEB_BASE=http://localhost:8123/\\n" ;;\n'
            '  "run "*) printf "generated-test-key\\n" ;;\n'
            'esac\n',
            encoding="utf-8",
        )
        docker.chmod(0o755)
        self.environment = {
            **os.environ,
            "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
            "DOCKER_TEST_LOG": str(self.root / "docker.log"),
        }

    def run_script(self, *arguments):
        return subprocess.run(
            ["sh", str(self.root / "load_and_start.sh"), *arguments],
            cwd=self.root.parent,
            env=self.environment,
            capture_output=True,
            text=True,
        )

    def test_explicit_archive_creates_config_and_key_and_prints_usage(self):
        result = self.run_script(str(self.root / "images/jvmg-stack-preloaded.tar"))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "secret_key.txt").read_text(), "generated-test-key\n")
        self.assertEqual((self.root / ".env").read_bytes(), (self.root / ".env.example").read_bytes())
        calls = (self.root / "docker.log").read_text()
        self.assertIn(f"load -i {self.root}/images/jvmg-stack-preloaded.tar", calls)
        self.assertIn("--no-build --pull never --wait", calls)
        self.assertIn("http://localhost:8123/", result.stdout)
        self.assertIn("3030", result.stdout)
        self.assertIn("REPLACES the selected named graph", result.stdout)

    def test_invalid_arguments_are_rejected_before_calling_docker(self):
        for arguments in ((), ("",), ("one.tar", "two.tar")):
            with self.subTest(arguments=arguments):
                result = self.run_script(*arguments)

                self.assertEqual(result.returncode, 2)
                self.assertIn("Usage:", result.stderr)
                self.assertFalse((self.root / "docker.log").exists())
                self.assertFalse((self.root / ".env").exists())

    def test_relative_archive_preserves_existing_configuration_and_key(self):
        (self.root / ".env").write_text("existing-config\n")
        (self.root / "secret_key.txt").write_text("existing-key\n")
        archive = f"{self.root.name}/images/jvmg-stack-preloaded.tar"

        result = self.run_script(archive)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / ".env").read_text(), "existing-config\n")
        self.assertEqual((self.root / "secret_key.txt").read_text(), "existing-key\n")
        self.assertNotIn("run --rm", (self.root / "docker.log").read_text())

    def test_missing_archive_does_not_start_services_or_create_configuration(self):
        result = self.run_script("missing.tar")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Archive not found", result.stderr)
        self.assertFalse((self.root / ".env").exists())
        self.assertNotIn("up -d", (self.root / "docker.log").read_text())
