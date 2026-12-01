"""Phase 3 tests: checkpoints/resume, LLM presets & pause preservation, fallback chains, webhooks, TikTok/IG hashtags, API retry/cross-post, and CSV/YAML CLI batch."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import cli
from app import asgi
from app.config import config
from app.models import const
from app.models.schema import VideoParams
from app.services import checkpoints, llm, notifications, task as tm, task_artifacts
from app.services.state import MemoryState


class TestCheckpointsAndResume(unittest.TestCase):
    def test_save_and_resolve_resume_artifacts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            task_dir = Path(tmpdir) / "task-cp-1"
            task_dir.mkdir()
            audio_path = task_dir / "audio.mp3"
            audio_path.write_bytes(b"mp3")
            sub_path = task_dir / "subtitle.srt"
            sub_path.write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n", encoding="utf-8")
            mat_path = task_dir / "clip.mp4"
            mat_path.write_bytes(b"mp4")

            with patch.object(checkpoints.utils, "task_dir", return_value=str(task_dir)):
                checkpoints.save_stage_checkpoint("task-cp-1", "script", {"script": "Hello world"})
                checkpoints.save_stage_checkpoint("task-cp-1", "terms", {"terms": ["city", "night"]})
                checkpoints.save_stage_checkpoint(
                    "task-cp-1",
                    "audio",
                    {"audio_file": str(audio_path), "audio_duration": 12.5},
                )
                checkpoints.save_stage_checkpoint(
                    "task-cp-1", "subtitle", {"subtitle_path": str(sub_path)}
                )
                checkpoints.save_stage_checkpoint(
                    "task-cp-1", "materials", {"materials": [str(mat_path)]}
                )

                # Restarting from video reuses all 5 prior stages.
                resumed = checkpoints.resolve_resume_artifacts("task-cp-1", start_from="video")
                self.assertEqual(resumed["script"], "Hello world")
                self.assertEqual(resumed["terms"], ["city", "night"])
                self.assertEqual(resumed["audio_duration"], 12.5)
                self.assertEqual(resumed["subtitle_path"], str(sub_path))
                self.assertEqual(resumed["materials"], [str(mat_path)])

                # Restarting from audio reuses only script & terms.
                resumed_audio = checkpoints.resolve_resume_artifacts("task-cp-1", start_from="audio")
                self.assertEqual(set(resumed_audio.keys()), {"script", "terms"})


class TestLlmPresetsPauseTagsAndFallback(unittest.TestCase):
    def test_build_script_prompt_includes_preset_and_word_budget(self):
        prompt = llm.build_script_prompt(
            video_subject="AI Agents",
            language="fr-FR",
            script_preset="viral_hook",
            target_duration_seconds=30,
        )
        self.assertIn("scroll-stopping hook", prompt)
        self.assertIn("~30 seconds", prompt)
        self.assertIn("75 words", prompt)

    def test_generate_script_preserves_pause_tags_while_stripping_stage_directions(self):
        raw = "[Scene 1] Bonjour à tous ! [pause: 1.5s] Voici la suite (en souriant)."
        with patch.object(llm, "_generate_response", return_value=raw):
            script = llm.generate_script(video_subject="Test")
        self.assertIn("[pause: 1.5s]", script)
        self.assertNotIn("[Scene 1]", script)
        self.assertNotIn("(en souriant)", script)

    def test_llm_fallback_chain_recovers_on_primary_failure(self):
        calls = []

        def fake_generate(prompt, app_config=None):
            provider = (app_config or config.app).get("llm_provider", "openai")
            calls.append(provider)
            if provider == "openai":
                return "Error: 429 rate limit"
            return "Fallback narration ready."

        cfg = {"llm_provider": "openai", "llm_fallback_providers": ["deepseek", "groq"]}
        with patch.object(llm, "_generate_response", side_effect=fake_generate):
            result = llm.generate_response_with_fallback("Write a hook", app_config=cfg)
        self.assertEqual(result, "Fallback narration ready.")
        self.assertEqual(calls, ["openai", "deepseek"])

    def test_generate_scene_visual_prompts_parses_json_array(self):
        mocked = '["Wide drone shot of neon Tokyo at dusk", "Close-up of barista pouring latte art"]'
        with patch.object(llm, "generate_response_with_fallback", return_value=mocked):
            prompts = llm.generate_scene_visual_prompts("Tokyo", "Coffee in Tokyo", amount=2)
        self.assertEqual(len(prompts), 2)
        self.assertIn("neon Tokyo", prompts[0])


class TestWebhooksAndCrossPostHashtags(unittest.TestCase):
    def test_webhook_signs_hmac_and_blocks_ssrf(self):
        mock_resp = MagicMock(status_code=200)
        with patch("app.services.notifications.requests.post", return_value=mock_resp) as post:
            ok = notifications.dispatch_task_webhook(
                event="task.completed",
                task_id="t-1",
                payload={"videos": ["a.mp4"]},
                webhook_url="https://hooks.example.com/mpt",
                webhook_secret="my-secret",
            )
        self.assertTrue(ok)
        headers = post.call_args.kwargs["headers"]
        self.assertTrue(headers["X-MPT-Signature"].startswith("sha256="))
        self.assertEqual(headers["X-MPT-Event"], "task.completed")

        # SSRF metadata URL must be rejected without making HTTP calls.
        with patch("app.services.notifications.requests.post") as post_blocked:
            blocked = notifications.dispatch_task_webhook(
                event="task.completed",
                task_id="t-1",
                payload={},
                webhook_url="http://169.254.169.254/latest/meta-data/",
            )
        self.assertFalse(blocked)
        post_blocked.assert_not_called()

    def test_discord_and_slack_webhook_formatting(self):
        discord_body = notifications.format_notification_payload(
            "https://discord.com/api/webhooks/1/abc", "task.completed", "t1", {"videos": ["v.mp4"]}
        )
        self.assertIn("content", discord_body)
        slack_body = notifications.format_notification_payload(
            "https://hooks.slack.com/services/T/B/X", "task.failed", "t1", {"error": "boom"}
        )
        self.assertIn("text", slack_body)

    def test_cross_post_appends_hashtags_for_tiktok_and_instagram(self):
        state = MemoryState()
        state.update_task("task-tt", state=const.TASK_STATE_COMPLETE, progress=100)
        with (
            patch.object(tm.sm, "state", state),
            patch.object(
                tm.llm,
                "generate_social_metadata",
                return_value={
                    "title": "AI Tips",
                    "caption": "Three fast AI tips.",
                    "hashtags": ["ai", "productivity"],
                },
            ),
            patch.object(
                tm.upload_post,
                "cross_post_video",
                return_value={"success": True},
            ) as cross_post,
            patch.object(tm.notifications, "dispatch_task_webhook"),
        ):
            tm._run_cross_post(
                task_id="task-tt",
                video_paths=("/tmp/final-1.mp4",),
                video_subject="AI",
                video_script="Script",
                video_language="en",
                platforms=("tiktok", "instagram"),
                youtube_privacy_status="public",
            )
        sent_title = cross_post.call_args.kwargs["title"]
        self.assertIn("Three fast AI tips.", sent_title)
        self.assertIn("#ai #productivity", sent_title)


class TestApiRetryAndCrossPostEndpoints(unittest.TestCase):
    def setUp(self):
        self.original_app_config = dict(config.app)
        config.app["api_key"] = ""
        asgi.reset_rate_limiter()
        self.client = TestClient(asgi.app)

    def tearDown(self):
        config.app.clear()
        config.app.update(self.original_app_config)
        asgi.reset_rate_limiter()

    def test_retry_endpoint_queues_resumed_task_from_failed_stage(self):
        mem = MemoryState()
        mem.update_task(
            "task-r1",
            state=const.TASK_STATE_FAILED,
            progress=40,
            failed_stage="materials",
            error="rate limited",
        )
        saved_script = {
            "script": "Hello",
            "search_terms": ["coffee"],
            "params": {"video_subject": "Coffee", "video_script": "Hello"},
        }
        from app.controllers.v1 import video as video_controller

        with (
            patch.object(video_controller.sm, "state", mem),
            patch.object(task_artifacts, "read_script_data", return_value=saved_script),
            patch.object(video_controller.task_manager, "add_task") as add_task,
        ):
            resp = self.client.post("/api/v1/tasks/task-r1/retry")

        self.assertEqual(resp.status_code, 200)
        add_task.assert_called_once()
        self.assertEqual(add_task.call_args.kwargs["start_from"], "materials")
        self.assertTrue(add_task.call_args.kwargs["resume_from_checkpoint"])


class TestCliCsvYamlAndBatchResume(unittest.TestCase):
    def test_load_csv_and_yaml_batch_manifests(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = Path(tmpdir) / "jobs.csv"
            csv_path.write_text(
                "video_subject,video_aspect,subtitle_display_mode,audio_ducking_enabled,video_terms\n"
                "IA 2026,9:16,karaoke,true,ai;robot;future\n"
                "Cuisine,4:5,sentence,false,cooking;chef\n",
                encoding="utf-8",
            )
            _, csv_entries = cli._load_batch_manifest(str(csv_path))
            self.assertEqual(len(csv_entries), 2)
            self.assertEqual(csv_entries[0]["audio_ducking_enabled"], True)
            self.assertEqual(csv_entries[0]["video_terms"], ["ai", "robot", "future"])
            self.assertEqual(csv_entries[1]["video_aspect"], "4:5")

            yaml_path = Path(tmpdir) / "jobs.yaml"
            yaml_path.write_text(
                "tasks:\n"
                "  - video_subject: Space\n"
                "    subtitle_display_mode: karaoke\n"
                "    audio_loudnorm_enabled: true\n",
                encoding="utf-8",
            )
            _, yaml_entries = cli._load_batch_manifest(str(yaml_path))
            self.assertEqual(len(yaml_entries), 1)
            self.assertEqual(yaml_entries[0]["video_subject"], "Space")

    def test_batch_workers_resume_and_output_export(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            vid_file = Path(tmpdir) / "rendered.mp4"
            vid_file.write_bytes(b"mp4bytes")
            resume_file = Path(tmpdir) / "state.jsonl"
            out_dir = Path(tmpdir) / "exports"

            args = cli.parse_args(
                [
                    "--batch-file",
                    "dummy.json",
                    "--workers",
                    "2",
                    "--resume-batch",
                    str(resume_file),
                    "--output-dir",
                    str(out_dir),
                ]
            )
            tasks = [
                VideoParams(video_subject="Topic 1"),
                VideoParams(video_subject="Topic 2"),
            ]

            calls = []

            def fake_start(task_id, params, **_kwargs):
                calls.append(params.video_subject)
                return {"state": const.TASK_STATE_COMPLETE, "videos": [str(vid_file)]}

            buf = io.StringIO()
            with patch.object(tm, "start", side_effect=fake_start), redirect_stdout(buf):
                rc = cli._run_batch_tasks(args, tasks)
            self.assertEqual(rc, 0)
            self.assertEqual(len(calls), 2)
            self.assertEqual(len(list(out_dir.glob("*.mp4"))), 2)

            # Second run with same --resume-batch skips both completed tasks.
            calls.clear()
            buf2 = io.StringIO()
            with patch.object(tm, "start", side_effect=fake_start), redirect_stdout(buf2):
                rc2 = cli._run_batch_tasks(args, tasks)
            self.assertEqual(rc2, 0)
            self.assertEqual(calls, [])
            summary = json.loads(buf2.getvalue())
            self.assertEqual(summary["succeeded"], 2)


if __name__ == "__main__":
    unittest.main()
