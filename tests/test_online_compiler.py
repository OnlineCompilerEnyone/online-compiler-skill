"""Offline integration checks. Do not dispatch real jobs or use real credentials."""
import base64
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.request
import zipfile
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/online-compiler/scripts"))
import github_actions as actions
import online_compiler as cli
from source_archive import pack, published


class CompilerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        # No network connections, even if a test accidentally falls through.
        network = patch("urllib.request.urlopen", side_effect=AssertionError("network not allowed"))
        self.addCleanup(network.stop)
        network.start()
        self.log = io.StringIO()
        for capture in (redirect_stdout, redirect_stderr):
            context = capture(self.log)
            context.__enter__()
            self.addCleanup(context.__exit__, None, None, None)

    def put(self, path, text="fake"):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def test_preview_is_local_and_does_not_log_payload(self):
        self.put("main/main.c", "void app_main(void) {}")
        with patch.object(cli, "GitHub") as client:
            self.assertEqual(cli.main(["idf", str(self.root), "--target", "esp32s3"]), 0)
            client.assert_not_called()
        self.assertNotIn("app_main", self.log.getvalue())
        self.assertNotIn(base64.b64encode(b"void app_main(void) {}").decode(), self.log.getvalue())
        self.assertEqual(list(self.root.iterdir()), [self.root / "main"])

    def test_url_modes(self):
        url = "https://example.org/blink.tar.gz"
        for kind in ("arduino", "idf"):
            args = cli.arguments([kind, url])
            jobs, data = cli.prepare(args, "abc", cli.source_url(url))
            inputs = jobs[0][2]
            self.assertEqual(set(inputs), {"project_url", "artifact_password", "request_id"})
            self.assertEqual(inputs["project_url"], url)
            self.assertIsNone(data)
        for address in ("https://u:p@example.org/x", "https://example.org/x?X-Amz-Signature=p",
                        "https://example.org/x?token=p", "file:///tmp/input"):
            with self.assertRaises(ValueError):
                cli.source_url(address)

    def test_size_limit(self):
        self.put("main/main.c", "x" * 50000)
        with self.assertRaisesRegex(ValueError, "project_url"):
            cli.main(["idf", str(self.root)])

    def test_server_does_not_take_idf_or_publish_without_permission(self):
        self.put("CMakeLists.txt", "include($ENV{IDF_PATH}/tools/cmake/project.cmake)")
        with self.assertRaisesRegex(ValueError, "ESP-IDF"):
            cli.main(["server", str(self.root)])
        self.put("CMakeLists.txt", "project(good)")
        with patch.object(cli, "GitHub") as client, self.assertRaisesRegex(ValueError, "publish-source"):
            cli.main(["server", str(self.root), "--submit"])
        client.assert_not_called()

    def test_pack_skips_common_secrets_and_rejects_links(self):
        for name in ("Cargo.toml", "src/main.rs", "github_action_token.env", "target/release/test",
                     ".env", "other/.env.local", ".git/config", "test.pem", "dist/old.zip"):
            self.put(name)
        with zipfile.ZipFile(io.BytesIO(pack(self.root))) as z:
            self.assertEqual(set(z.namelist()), {"Cargo.toml", "src/main.rs"})
        try:
            (self.root / "link").symlink_to(self.root / ".env")
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaises(ValueError):
            pack(self.root)

    @unittest.skipUnless(shutil.which("git"), "ignore rules require Git")
    def test_ignored_paths_in_unversioned_project(self):
        self.put(".gitignore", "private/\n*.local\n")
        self.put("src/.gitignore", "config.txt\n")
        for name in ("Cargo.toml", "src/main.rs", "private/data", "src/config.txt", "config.local"):
            self.put(name)
        with zipfile.ZipFile(io.BytesIO(pack(self.root))) as z:
            self.assertEqual(set(z.namelist()), {"Cargo.toml", ".gitignore", "src/.gitignore", "src/main.rs"})
        self.assertFalse((self.root / ".git").exists())

    def test_pack_without_git_warns_and_filters_secrets(self):
        self.put("Cargo.toml")
        self.put(".env")
        with patch("shutil.which", return_value=None):
            with zipfile.ZipFile(io.BytesIO(pack(self.root))) as z:
                self.assertEqual(z.namelist(), ["Cargo.toml"])
        self.assertIn(".gitignore", self.log.getvalue())

    def test_cleanup_only_owns_created_branch(self):
        for head in ("ours", "changed", "conflict"):
            with self.subTest(head=head):
                api = Mock(repo="owner/repo")
                api.call.side_effect = [
                    {"object": {"sha": "parent"}}, {"tree": {"sha": "tree"}}, {"sha": "blob"},
                    {"sha": "tree2"}, {"sha": "ours"},
                    RuntimeError("conflict") if head == "conflict" else {},
                    {"object": {"sha": head}}, {},
                ]
                with self.assertRaises(RuntimeError):
                    with published(api, "id", b"source") as link:
                        self.assertEqual(link, "https://raw.githubusercontent.com/owner/repo/ours/.ci/id.zip")
                        raise RuntimeError("build failed")
                updates = [c.args for c in api.call.call_args_list if c.args[0] in ("DELETE", "PATCH")]
                self.assertEqual(updates, [("DELETE", "/git/refs/heads/ci-src-id")] if head == "ours" else [])

    def test_both_platforms_keep_independent_results(self):
        with patch.object(cli, "GitHub") as client:
            api = client.return_value
            api.repo = "owner/repo"
            api.call.side_effect = [
                {"workflow_run_id": 10},
                {"status": "completed", "conclusion": "failure"},
                {"workflow_run_id": 11},
                {"status": "completed", "conclusion": "success"},
                {"artifacts": [
                    {"id": 1, "name": "output-abc-windows-ubuntu-rust", "expired": False},
                    {"id": 2, "name": "output-abc-windows-windows-rust", "expired": False},
                ]},
            ]
            with patch("secrets.token_hex", return_value="abc"):
                result = cli.main(["server", "https://example.org/project.zip", "--os", "both",
                                   "--type", "rust", "--out", str(self.root), "--submit"])
            self.assertEqual(result, 1)
            self.assertIn("ubuntu", api.call.call_args_list[0].args[1])
            self.assertIn("windows", api.call.call_args_list[2].args[1])
            api.download.assert_called_once_with(2, self.root / "abc/windows")

    def test_dispatch_matches_exact_run_on_204(self):
        api = Mock()
        api.call.side_effect = [{}, {"workflow_runs": [
            {"id": 1, "display_title": "Arduino compile • 1234"},
            {"id": 2, "display_title": "Arduino compile • 123"},
        ]}]
        self.assertEqual(actions.dispatch(api, "pio-compile.yml", {"request_id": "123"}), 2)
        self.assertIn("pio-compile.yml/runs?", api.call.call_args.args[1])

    def test_token_is_not_forwarded_to_artifact_storage(self):
        with patch.dict(os.environ, {"GH_TOKEN": "fake"}), patch("urllib.request.urlopen") as opener:
            actions.GitHub("owner/repo")._open("GET", "/actions/artifacts/5/zip")
            req = opener.call_args.args[0]
            self.assertEqual(req.get_header("Authorization"), "Bearer fake")
            redirected = urllib.request.HTTPRedirectHandler().redirect_request(
                req, None, 302, "", {}, "https://example.org/archive")
            self.assertFalse(redirected.has_header("Authorization"))

    def test_unsafe_artifact(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("../outside", "data")
        with self.assertRaises(ValueError):
            actions.extract_zip(buf, self.root / "archive")
        self.assertFalse((self.root / "outside").exists())

    @unittest.skipUnless(shutil.which("zip"), "fixture needs Info-ZIP")
    def test_encrypted_firmware_round_trip(self):
        self.put("main/main.c", "void app_main(void) {}")
        def download(artifact, path):
            self.assertEqual(artifact, 9)
            path.mkdir()
            source = self.root / "firmware.bin"
            source.write_bytes(b"demo")
            subprocess.run(["zip", "-qjP", "testpw", str(path / "firmware-abc-password.zip"),
                            str(source)], check=True)
        with patch.object(cli, "GitHub") as client, patch("secrets.token_hex", side_effect=["abc", "testpw"]):
            api = client.return_value
            api.call.side_effect = [
                {"workflow_run_id": 8}, {"status": "completed", "conclusion": "success"},
                {"artifacts": [{"id": 9, "name": "firmware-abc", "expired": False}]},
            ]
            api.download.side_effect = download
            result = cli.main(["idf", str(self.root), "--submit", "--out", str(self.root)])
        self.assertEqual(result, 0)
        self.assertEqual((self.root / "abc/firmware/firmware.bin").read_bytes(), b"demo")
        self.assertEqual((self.root / "abc/artifact-password.txt").read_text().strip(), "testpw")
        self.assertNotIn("testpw", self.log.getvalue())
