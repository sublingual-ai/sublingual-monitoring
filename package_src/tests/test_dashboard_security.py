import argparse
import base64
import json
import os
import sys
import tempfile
import unittest
from ipaddress import IPv4Address
from pathlib import Path
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1] / "sublingual_dashboard" / "server"
sys.path.insert(0, str(SERVER))

import config
from app import create_app
from network import LOOPBACK, PASSWORD_ENV, add_network_options, dashboard_password


class NetworkOptionsTests(unittest.TestCase):
    def setUp(self):
        self.parser = argparse.ArgumentParser()
        add_network_options(self.parser)
        self.remote = self.parser.parse_args([
            "--host", "0.0.0.0", "--tls-cert", "certificate.pem", "--tls-key", "key.pem",
        ])

    def test_default_is_loopback_without_credentials(self):
        args = self.parser.parse_args([])
        self.assertEqual(args.host, LOOPBACK)
        with patch.dict(os.environ, clear=True):
            self.assertIsNone(dashboard_password(args, debug=False))

    def test_non_loopback_mode_requires_tls_password_and_no_debugger(self):
        no_tls = self.parser.parse_args(["--host", "0.0.0.0"])
        with patch.dict(os.environ, clear=True):
            with self.assertRaisesRegex(ValueError, PASSWORD_ENV):
                dashboard_password(self.remote, debug=False)
        with patch.dict(os.environ, {PASSWORD_ENV: "test-only-password"}):
            with self.assertRaisesRegex(ValueError, "--tls-cert"):
                dashboard_password(no_tls, debug=False)
            with self.assertRaisesRegex(ValueError, "debug mode"):
                dashboard_password(self.remote, debug=True)
            self.assertEqual(dashboard_password(self.remote, debug=False), "test-only-password")


class DashboardAccessTests(unittest.TestCase):
    def setUp(self):
        self.local = create_app().test_client()
        self.remote = create_app(IPv4Address("0.0.0.0"), "test-only-password").test_client()
        self.remote_url = "https://dashboard.example"
        self.authorization = {
            "Authorization": "Basic " + base64.b64encode(b"subl:test-only-password").decode(),
        }

    def test_remote_pages_assets_and_api_require_credentials_over_https(self):
        for path in ("/", "/favicon.ico", "/api/health"):
            with self.subTest(path=path):
                response = self.remote.get(path, base_url=self.remote_url)
                self.assertEqual(response.status_code, 401)
                self.assertTrue(response.headers["WWW-Authenticate"].startswith("Basic "))
        self.assertEqual(
            self.remote.get("/api/health", base_url=self.remote_url, headers={
                "Authorization": "Basic " + base64.b64encode(b"subl:incorrect").decode(),
            }).status_code,
            401,
        )
        self.assertEqual(self.remote.get("/api/health", headers=self.authorization).status_code, 403)
        response = self.remote.get("/api/health", base_url=self.remote_url, headers=self.authorization)
        self.assertEqual(response.get_json(), {"status": "healthy"})
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_local_cors_is_limited_to_development_api_origins(self):
        for origin in ("http://localhost:5361", "http://127.0.0.1:5361", "http://[::1]:5361"):
            with self.subTest(origin=origin):
                preflight = self.local.options("/api/delete_log", headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type",
                })
                self.assertEqual(preflight.headers["Access-Control-Allow-Origin"], origin)
                self.assertNotIn("Access-Control-Allow-Credentials", preflight.headers)
                page = self.local.get("/", headers={"Origin": origin}, buffered=True)
                self.assertNotIn("Access-Control-Allow-Origin", page.headers)
        for origin in ("https://unrelated.example", "null"):
            response = self.local.get("/api/health", headers={"Origin": origin})
            self.assertEqual(response.status_code, 403)
            self.assertNotIn("Access-Control-Allow-Origin", response.headers)
        self.assertEqual(self.local.get("/api/health", base_url="http://unrelated.example").status_code, 400)

    def test_remote_cors_disallows_other_origins_even_with_credentials(self):
        for origin in ("http://localhost:5361", "https://unrelated.example"):
            response = self.remote.post("/api/delete_log", json={}, base_url=self.remote_url, headers={
                **self.authorization, "Origin": origin,
            })
            self.assertEqual(response.status_code, 403)
            self.assertNotIn("Access-Control-Allow-Origin", response.headers)
        response = self.remote.get("/api/health", base_url=self.remote_url, headers={
            **self.authorization, "Origin": self.remote_url,
        })
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Access-Control-Allow-Origin", response.headers)


class LogDirectoryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.project = self.root / "project"
        self.logs = self.project / "logs"
        self.logs.mkdir(parents=True)
        self.inside = self.logs / "run.jsonl"
        self.outside = self.root / "outside.jsonl"
        for file in (self.inside, self.outside):
            file.write_text(json.dumps({"session_id": "test-run"}) + "\n", encoding="utf-8")
        project = patch.object(config, "project_dir", str(self.project))
        project.start()
        self.addCleanup(project.stop)
        self.client = create_app().test_client()

    def test_lists_reads_renames_and_deletes_regular_project_logs(self):
        (self.logs / "subdirectory").mkdir()
        self.assertEqual(self.client.get("/api/get_available_logs").get_json(), [str(self.inside)])
        for path in ("run.jsonl", str(self.inside)):
            self.assertEqual(
                self.client.get("/api/get_log", query_string={"filename": path}).get_json(),
                [{"session_id": "test-run"}],
            )
        updated = self.client.post("/api/rename_log", json={
            "old_path": str(self.inside), "new_name": "renamed",
        })
        self.assertEqual(updated.get_json()["new_path"], str(self.logs / "renamed.jsonl"))
        self.assertEqual(self.client.post("/api/delete_log", json={"file_path": "renamed.jsonl"}).status_code, 200)

    def test_outside_paths_and_invalid_rename_targets_are_rejected(self):
        for path in (str(self.outside), str(self.logs / ".." / ".." / self.outside.name)):
            with self.subTest(path=path):
                self.assertEqual(self.client.get("/api/get_log", query_string={"filename": path}).status_code, 400)
                self.assertEqual(self.client.post("/api/rename_log", json={
                    "old_path": path, "new_name": "other",
                }).status_code, 400)
                self.assertEqual(self.client.post("/api/delete_log", json={"file_path": path}).status_code, 400)
        self.assertEqual(self.client.post("/api/rename_log", json={
            "old_path": str(self.inside), "new_name": "subdir/other",
        }).status_code, 400)
        response = self.client.post("/api/delete_logs", json={
            "file_paths": [str(self.inside), str(self.outside)],
        })
        self.assertEqual(response.status_code, 207)
        self.assertEqual(response.get_json()["deleted"], [str(self.inside)])
        self.assertEqual(response.get_json()["failed"][0]["path"], str(self.outside))
        self.assertTrue(self.outside.is_file())

    def test_symlinked_log_is_excluded_and_rejected(self):
        link = self.logs / "link.jsonl"
        try:
            link.symlink_to(self.outside)
        except OSError as error:
            self.skipTest(f"Symbolic links unavailable: {error}")
        self.assertEqual(self.client.get("/api/get_available_logs").get_json(), [str(self.inside)])
        self.assertEqual(self.client.get("/api/get_log", query_string={"filename": str(link)}).status_code, 400)
        self.assertEqual(self.client.post("/api/delete_log", json={"file_path": str(link)}).status_code, 400)
        self.assertTrue(self.outside.is_file())

    def test_symlinked_log_directory_is_rejected(self):
        project = self.root / "linked-project"
        project.mkdir()
        try:
            (project / "logs").symlink_to(self.root, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"Symbolic links unavailable: {error}")
        with patch.object(config, "project_dir", str(project)):
            self.assertEqual(self.client.get("/api/get_available_logs").status_code, 400)
            self.assertEqual(
                self.client.get("/api/get_log", query_string={"filename": self.outside.name}).status_code,
                400,
            )
