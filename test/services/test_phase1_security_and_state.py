"""Phase 1 tests: SSRF guard, API docs gating, rate limiting, SQLite state, cache GC, and Docker hardening."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import asgi
from app.config import config
from app.models import const
from app.services import cache_manager, llm
from app.services.state import SqliteState
from app.utils import url_security


class TestUrlSecuritySSRF(unittest.TestCase):
    def test_allows_public_https_url(self):
        self.assertEqual(
            url_security.validate_outbound_url(
                "https://api.pexels.com/videos/search", resolve_dns=False
            ),
            "https://api.pexels.com/videos/search",
        )

    def test_blocks_cloud_metadata_even_when_allow_private(self):
        for target in (
            "http://169.254.169.254/latest/meta-data/",
            "http://metadata.google.internal/computeMetadata/v1/",
            "http://100.100.100.200/latest/meta-data/",
        ):
            with self.assertRaises(url_security.SSRFError):
                url_security.validate_outbound_url(
                    target, allow_private=True, resolve_dns=False
                )

    def test_blocks_private_and_loopback_by_default_but_allows_when_opted_in(self):
        for target in (
            "http://127.0.0.1:11434/v1",
            "http://localhost:8880/v1",
            "http://10.0.0.5/internal",
            "http://192.168.1.10/api",
        ):
            with self.assertRaises(url_security.SSRFError):
                url_security.validate_outbound_url(
                    target, allow_private=False, resolve_dns=False
                )
            self.assertEqual(
                url_security.validate_outbound_url(
                    target, allow_private=True, resolve_dns=False
                ),
                target,
            )

    def test_blocks_non_http_schemes(self):
        for target in ("file:///etc/passwd", "gopher://127.0.0.1:6379", "ftp://example.com/a"):
            with self.assertRaises(url_security.SSRFError):
                url_security.validate_outbound_url(target, resolve_dns=False)


class TestClaudeCliAllowlist(unittest.TestCase):
    def test_rejects_arbitrary_binary(self):
        self.assertFalse(llm.is_allowed_claude_cli_path("/bin/sh"))
        self.assertFalse(llm.is_allowed_claude_cli_path("/usr/bin/python3"))
        self.assertTrue(llm.is_allowed_claude_cli_path("claude"))
        self.assertTrue(llm.is_allowed_claude_cli_path("/usr/local/bin/claude"))
        self.assertTrue(llm.is_allowed_claude_cli_path(r"C:\npm\claude.cmd"))


class TestDocsGatingHealthAndRateLimit(unittest.TestCase):
    def setUp(self):
        self.original_app_config = dict(config.app)
        asgi.reset_rate_limiter()
        self.client = TestClient(asgi.app)

    def tearDown(self):
        config.app.clear()
        config.app.update(self.original_app_config)
        asgi.reset_rate_limiter()

    def test_docs_and_openapi_require_api_key_when_configured(self):
        config.app["api_key"] = "secret-docs-key"
        for path in ("/docs", "/redoc", "/openapi.json"):
            self.assertEqual(self.client.get(path).status_code, 401)
            self.assertEqual(
                self.client.get(path, headers={"x-api-key": "secret-docs-key"}).status_code,
                200,
            )

    def test_healthz_endpoint_returns_structured_status(self):
        response = self.client.get("/healthz")
        self.assertIn(response.status_code, (200, 503))
        body = response.json()
        self.assertIn("checks", body)
        self.assertIn("ffmpeg", body["checks"])
        self.assertIn("storage", body["checks"])
        self.assertIn("state", body["checks"])

    def test_rate_limiter_enforces_rpm_and_returns_429(self):
        config.app["api_key"] = ""
        config.app["rate_limit_enabled"] = True
        config.app["rate_limit_rpm"] = 2

        self.assertEqual(self.client.get("/api/v1/tasks").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/tasks").status_code, 200)
        blocked = self.client.get("/api/v1/tasks")
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("Retry-After", blocked.headers)


class TestSqliteState(unittest.TestCase):
    def test_crud_pagination_patch_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "tasks.db")
            st = SqliteState(db_path=db_path)
            try:
                st.update_task("t1", state=const.TASK_STATE_PROCESSING, progress=30, videos=[])
                st.update_task("t2", state=const.TASK_STATE_COMPLETE, progress=100, videos=["a.mp4"])
                self.assertEqual(st.get_task("t1")["progress"], 30)
                self.assertTrue(st.patch_task("t2", cross_post_state=const.CROSS_POST_STATE_COMPLETE))
                self.assertEqual(st.get_task("t2")["videos"], ["a.mp4"])
                self.assertFalse(st.patch_task("missing", progress=10))

                page, total = st.get_all_tasks(page=1, page_size=1)
                self.assertEqual(total, 2)
                self.assertEqual(len(page), 1)

                recovered = st.recover_interrupted_tasks()
                self.assertEqual(recovered, 1)
                self.assertEqual(st.get_task("t1")["state"], const.TASK_STATE_FAILED)

                st.delete_task("t1")
                self.assertIsNone(st.get_task("t1"))
            finally:
                st.close()


class TestStorageLifecycleCleanup(unittest.TestCase):
    def test_clean_derived_local_artifacts_leaves_user_uploads_intact(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            keep = Path(tmpdir) / "user-clip.mp4"
            sanitized = Path(tmpdir) / "img.sanitized.png"
            zoom = Path(tmpdir) / "img.zoom-smooth-5s.mp4"
            for p in (keep, sanitized, zoom):
                p.write_bytes(b"data")

            with patch.object(cache_manager.utils, "storage_dir", return_value=tmpdir):
                res = cache_manager.clean_derived_local_artifacts()

            self.assertEqual(res.deleted_count, 2)
            self.assertTrue(keep.exists())
            self.assertFalse(sanitized.exists())
            self.assertFalse(zoom.exists())

    def test_clean_expired_tasks_respects_active_tasks(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            old_done = Path(tmpdir) / "old-done"
            old_active = Path(tmpdir) / "old-active"
            fresh = Path(tmpdir) / "fresh"
            for d in (old_done, old_active, fresh):
                d.mkdir()
                (d / "final-1.mp4").write_bytes(b"1234")

            old_ts = time.time() - 10 * 86400
            os.utime(old_done, (old_ts, old_ts))
            os.utime(old_active, (old_ts, old_ts))

            with patch.object(cache_manager.utils, "task_dir", return_value=tmpdir):
                res = cache_manager.clean_expired_tasks(
                    max_age_days=7, active_task_ids={"old-active"}
                )

            self.assertEqual(res.deleted_count, 1)
            self.assertFalse(old_done.exists())
            self.assertTrue(old_active.exists())
            self.assertTrue(fresh.exists())


class TestDockerHardening(unittest.TestCase):
    def test_dockerfiles_use_non_root_user_and_no_chmod_777_or_trusted_host(self):
        root = Path(__file__).parent.parent.parent
        for name in ("Dockerfile", "Dockerfile.gpu"):
            content = (root / name).read_text(encoding="utf-8")
            self.assertNotIn("chmod 777", content, f"{name} still uses chmod 777")
            self.assertNotIn("--trusted-host", content, f"{name} disables pip TLS")
            self.assertIn("USER mpt", content, f"{name} missing non-root USER")
            self.assertIn("HEALTHCHECK", content, f"{name} missing HEALTHCHECK")
            self.assertIn("requirements-security.txt", content, f"{name} missing security overrides")


if __name__ == "__main__":
    unittest.main()
