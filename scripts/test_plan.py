#!/usr/bin/env python3
"""Tests unitaires pour scripts/plan.py."""
import unittest
from unittest.mock import patch
import urllib.error

import plan


class PlanTest(unittest.TestCase):
    def base_state(self, **overrides):
        s = {
            "last_upstream_tag": "v0.7.8",
            "patch_version": "0.1.0",
            "build_index": 0,
            "last_version_code": 78000,
        }
        s.update(overrides)
        return s

    def test_new_upstream_bumps_minor_and_resets_index(self):
        res = plan.compute_plan(
            self.base_state(),
            app_name="Droid-ify",
            apk_prefix="droidify",
            target_tag="v0.7.9",
            bump_type="auto",
            force_build=False,
            existing_release=None,
        )
        self.assertTrue(res["should_build"])
        self.assertFalse(res["reconcile_state"])
        self.assertEqual(res["patch_version"], "0.2.0")
        self.assertEqual(res["build_index"], 0)
        self.assertEqual(res["release_tag"], "v0.7.9-patch-v0.2.0")
        self.assertEqual(res["apk_name"], "droidify-v0.7.9-patch-v0.2.0.apk")

    def test_same_upstream_without_force_skips_even_if_index_99(self):
        res = plan.compute_plan(
            self.base_state(build_index=99),
            app_name="Droid-ify",
            apk_prefix="droidify",
            target_tag="v0.7.8",
            bump_type="auto",
            force_build=False,
            existing_release=None,
        )
        self.assertFalse(res["should_build"])
        self.assertFalse(res["reconcile_state"])

    def test_same_upstream_with_force_and_index_99_fails(self):
        with self.assertRaises(ValueError):
            plan.compute_plan(
                self.base_state(build_index=99),
                app_name="Droid-ify",
                apk_prefix="droidify",
                target_tag="v0.7.8",
                bump_type="auto",
                force_build=True,
                existing_release=None,
            )

    def test_same_upstream_force_minor_bumps_minor_and_increments_index(self):
        res = plan.compute_plan(
            self.base_state(last_upstream_tag="2.0.3", last_version_code=200005300),
            app_name="F-Droid",
            apk_prefix="fdroid",
            target_tag="2.0.3",
            bump_type="minor",
            force_build=True,
            existing_release=None,
        )
        self.assertTrue(res["should_build"])
        self.assertEqual(res["patch_version"], "0.2.0")
        self.assertEqual(res["build_index"], 1)
        self.assertEqual(res["release_tag"], "2.0.3-patch-v0.2.0")

    def test_rejects_downgrade(self):
        with self.assertRaises(ValueError):
            plan.compute_plan(
                self.base_state(),
                app_name="Droid-ify",
                apk_prefix="droidify",
                target_tag="v0.7.7",
                bump_type="auto",
                force_build=True,
                existing_release=None,
            )

    def test_rejects_prerelease_tag(self):
        with self.assertRaises(ValueError):
            plan.compute_plan(
                self.base_state(),
                app_name="Droid-ify",
                apk_prefix="droidify",
                target_tag="v0.7.9-rc1",
                bump_type="auto",
                force_build=True,
                existing_release=None,
            )

    def test_existing_complete_release_triggers_reconcile(self):
        existing = {
            "draft": False,
            "assets": [
                {"name": "droidify-v0.7.9-patch-v0.2.0.apk"},
                {"name": "SHA256SUMS.txt"},
            ],
        }
        res = plan.compute_plan(
            self.base_state(),
            app_name="Droid-ify",
            apk_prefix="droidify",
            target_tag="v0.7.9",
            bump_type="auto",
            force_build=False,
            existing_release=existing,
        )
        self.assertFalse(res["should_build"])
        self.assertTrue(res["reconcile_state"])

    def test_existing_incomplete_release_raises_error(self):
        existing = {
            "draft": False,
            "assets": [{"name": "SHA256SUMS.txt"}],
        }
        with self.assertRaises(RuntimeError):
            plan.compute_plan(
                self.base_state(),
                app_name="Droid-ify",
                apk_prefix="droidify",
                target_tag="v0.7.9",
                bump_type="auto",
                force_build=False,
                existing_release=existing,
            )

    def test_api_auth_error_is_not_treated_as_missing_release(self):
        err = urllib.error.HTTPError("https://api.github.com/x", 401, "Unauthorized", {}, None)
        with patch("urllib.request.urlopen", side_effect=err):
            with self.assertRaises(RuntimeError):
                plan.fetch_published_release("valoche-68/droidify-timer-patcher", "v0.7.9-patch-v0.2.0", "bad")

    def test_api_404_returns_none(self):
        err = urllib.error.HTTPError("https://api.github.com/x", 404, "Not Found", {}, None)
        with patch("urllib.request.urlopen", side_effect=err):
            self.assertIsNone(
                plan.fetch_published_release("valoche-68/droidify-timer-patcher", "v0.7.9-patch-v0.2.0", "tok")
            )

    def test_latest_published_ahead_reconciles_on_cron(self):
        # Release 2.0.3-patch-v0.2.0 (200005301) publiée mais push state.json échoué (resté à v0.1.0).
        latest = {
            "draft": False,
            "tag_name": "2.0.3-patch-v0.2.0",
            "body": "- versionName : `2.0.3-patch-v0.2.0` — versionCode : `200005301`",
            "assets": [
                {"name": "fdroid-2.0.3-patch-v0.2.0.apk"},
                {"name": "SHA256SUMS.txt"},
            ],
        }
        res = plan.compute_plan(
            self.base_state(last_upstream_tag="2.0.3", patch_version="0.1.0", build_index=0, last_version_code=200005300),
            app_name="F-Droid",
            apk_prefix="fdroid",
            target_tag="2.0.3",
            bump_type="auto",
            force_build=False,
            latest_published_release=latest,
        )
        self.assertFalse(res["should_build"])
        self.assertTrue(res["reconcile_state"])
        self.assertEqual(res["patch_version"], "0.2.0")
        self.assertEqual(res["build_index"], 1)
        self.assertEqual(res["last_version_code"], 200005301)

    def test_latest_published_ahead_prevents_version_code_collision_on_force_patch(self):
        # Release v0.7.9-patch-v0.2.0 (79000) publiée mais push state.json échoué (resté à v0.7.8/v0.1.0).
        # Relance forcée avec bump_type=patch -> doit produire v0.2.1 (index 1, 79001), jamais v0.1.1 (79000) !
        latest = {
            "draft": False,
            "tag_name": "v0.7.9-patch-v0.2.0",
            "body": "- versionName : `0.7.9-patch-v0.2.0` — versionCode : `79000`",
            "assets": [
                {"name": "droidify-v0.7.9-patch-v0.2.0.apk"},
                {"name": "SHA256SUMS.txt"},
            ],
        }
        res = plan.compute_plan(
            self.base_state(last_upstream_tag="v0.7.8", patch_version="0.1.0", build_index=0, last_version_code=78000),
            app_name="Droid-ify",
            apk_prefix="droidify",
            target_tag="v0.7.9",
            bump_type="patch",
            force_build=True,
            latest_published_release=latest,
        )
        self.assertTrue(res["should_build"])
        self.assertFalse(res["reconcile_state"])
        self.assertEqual(res["patch_version"], "0.2.1")
        self.assertEqual(res["build_index"], 1)
        self.assertEqual(res["last_version_code"], 79000)

    def test_latest_published_ahead_same_upstream_force_auto_advances_index(self):
        # F-Droid 2.0.3-patch-v0.2.0 (200005301) publiée mais state.json resté à v0.1.0 (index 0).
        # Relance forcée auto -> doit produire v0.2.1 (index 2 -> 200005302), jamais v0.1.1 (200005301).
        latest = {
            "draft": False,
            "tag_name": "2.0.3-patch-v0.2.0",
            "body": "- versionName : `2.0.3-patch-v0.2.0` — versionCode : `200005301`",
            "assets": [
                {"name": "fdroid-2.0.3-patch-v0.2.0.apk"},
                {"name": "SHA256SUMS.txt"},
            ],
        }
        res = plan.compute_plan(
            self.base_state(last_upstream_tag="2.0.3", patch_version="0.1.0", build_index=0, last_version_code=200005300),
            app_name="F-Droid",
            apk_prefix="fdroid",
            target_tag="2.0.3",
            bump_type="auto",
            force_build=True,
            latest_published_release=latest,
        )
        self.assertTrue(res["should_build"])
        self.assertEqual(res["patch_version"], "0.2.1")
        self.assertEqual(res["build_index"], 2)
        self.assertEqual(res["last_version_code"], 200005301)


if __name__ == "__main__":
    unittest.main()
