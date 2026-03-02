import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import validate_repo as vr  # noqa: E402


class ValidateRepoSchemaTests(unittest.TestCase):
    def test_example_matches_schema(self):
        schema = vr.load_json(ROOT / "contracts" / "decision-envelope.schema.json")
        example = vr.load_json(ROOT / "examples" / "decision-envelope.example.json")
        vr.validate_against_schema(schema, example)

    def test_rejects_additional_property(self):
        schema = vr.load_json(ROOT / "contracts" / "decision-envelope.schema.json")
        example = vr.load_json(ROOT / "examples" / "decision-envelope.example.json")
        example["unexpected"] = "x"
        with self.assertRaises(vr.SchemaValidationError):
            vr.validate_against_schema(schema, example)


class ValidateRepoConflictMarkerTests(unittest.TestCase):
    def test_conflict_marker_detection_helper(self):
        marker_text = "<" * 7 + " HEAD\nfoo\n" + "=" * 7 + "\nbar\n" + ">" * 7 + " main\n"
        self.assertTrue(vr._contains_merge_conflict_markers(marker_text))
        self.assertFalse(vr._contains_merge_conflict_markers("normal content"))

    def test_validate_no_merge_conflict_markers_fails_when_marker_present(self):
        with tempfile.TemporaryDirectory() as td:
            old_root = vr.ROOT
            try:
                vr.ROOT = Path(td)
                (Path(td) / "README.md").write_text("ok\n", encoding="utf-8")
                bad = "<" * 7 + " HEAD\nconflict\n" + "=" * 7 + "\nother\n" + ">" * 7 + " branch\n"
                (Path(td) / "bad.yml").write_text(bad, encoding="utf-8")
                with self.assertRaises(SystemExit):
                    vr.validate_no_merge_conflict_markers()
            finally:
                vr.ROOT = old_root

    def test_validate_no_merge_conflict_markers_skips_ignored_dirs(self):
        with tempfile.TemporaryDirectory() as td:
            old_root = vr.ROOT
            try:
                vr.ROOT = Path(td)
                cache_dir = Path(td) / ".pytest_cache"
                cache_dir.mkdir(parents=True, exist_ok=True)
                bad = "<" * 7 + " HEAD\nconflict\n" + "=" * 7 + "\nother\n" + ">" * 7 + " branch\n"
                (cache_dir / "bad.md").write_text(bad, encoding="utf-8")
                vr.validate_no_merge_conflict_markers()
            finally:
                vr.ROOT = old_root

    def test_validate_no_merge_conflict_markers_ignores_non_utf8_file(self):
        with tempfile.TemporaryDirectory() as td:
            old_root = vr.ROOT
            try:
                vr.ROOT = Path(td)
                (Path(td) / "binary.md").write_bytes(bytes([0xFF, 0xFE, 0xFD]))
                vr.validate_no_merge_conflict_markers()
            finally:
                vr.ROOT = old_root


class ValidateRepoPerfBaselineTests(unittest.TestCase):
    def test_validate_perf_baselines_passes_for_valid_files(self):
        with tempfile.TemporaryDirectory() as td:
            old_root = vr.ROOT
            try:
                vr.ROOT = Path(td)
                base = vr.ROOT / ".ci" / "perf-baselines"
                base.mkdir(parents=True, exist_ok=True)
                sample = {
                    "requests": 10,
                    "status_counts": {"200": 10},
                    "duration_s": 1.0,
                    "latency_ms": {"p95": 10.0},
                }
                (base / "smoke.json").write_text(json.dumps(sample), encoding="utf-8")
                (base / "burst.json").write_text(json.dumps(sample), encoding="utf-8")
                vr.validate_perf_baselines()
            finally:
                vr.ROOT = old_root

    def test_validate_perf_baselines_fails_when_missing(self):
        with tempfile.TemporaryDirectory() as td:
            old_root = vr.ROOT
            try:
                vr.ROOT = Path(td)
                with self.assertRaises(SystemExit):
                    vr.validate_perf_baselines()
            finally:
                vr.ROOT = old_root

    def test_validate_perf_baseline_profile_metadata_passes(self):
        with tempfile.TemporaryDirectory() as td:
            old_root = vr.ROOT
            try:
                vr.ROOT = Path(td)
                base = vr.ROOT / ".ci" / "perf-baselines"
                base.mkdir(parents=True, exist_ok=True)
                smoke = {
                    "requests": 120,
                    "concurrency": 8,
                    "timeout_s": 10,
                    "retries": 1,
                    "retry_backoff_ms": 50,
                    "status_counts": {"200": 120},
                    "latency_ms": {"p95": 10.0},
                }
                burst = {
                    "requests": 240,
                    "concurrency": 16,
                    "timeout_s": 10,
                    "retries": 1,
                    "retry_backoff_ms": 50,
                    "status_counts": {"200": 240},
                    "latency_ms": {"p95": 10.0},
                }
                (base / "smoke.json").write_text(json.dumps(smoke), encoding="utf-8")
                (base / "burst.json").write_text(json.dumps(burst), encoding="utf-8")
                vr.validate_perf_baseline_profile_metadata()
            finally:
                vr.ROOT = old_root

    def test_validate_perf_baseline_profile_metadata_fails_on_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            old_root = vr.ROOT
            try:
                vr.ROOT = Path(td)
                base = vr.ROOT / ".ci" / "perf-baselines"
                base.mkdir(parents=True, exist_ok=True)
                smoke = {
                    "requests": 121,
                    "concurrency": 8,
                    "timeout_s": 10,
                    "retries": 1,
                    "retry_backoff_ms": 50,
                    "status_counts": {"200": 121},
                    "latency_ms": {"p95": 10.0},
                }
                burst = {
                    "requests": 240,
                    "concurrency": 16,
                    "timeout_s": 10,
                    "retries": 1,
                    "retry_backoff_ms": 50,
                    "status_counts": {"200": 240},
                    "latency_ms": {"p95": 10.0},
                }
                (base / "smoke.json").write_text(json.dumps(smoke), encoding="utf-8")
                (base / "burst.json").write_text(json.dumps(burst), encoding="utf-8")
                with self.assertRaises(SystemExit):
                    vr.validate_perf_baseline_profile_metadata()
            finally:
                vr.ROOT = old_root


class ValidateRepoPerfWorkflowTests(unittest.TestCase):
    def test_validate_perf_workflow_profile_metadata_passes(self):
        with tempfile.TemporaryDirectory() as td:
            old_root = vr.ROOT
            old_workflow = vr.PERF_WORKFLOW_PATH
            try:
                vr.ROOT = Path(td)
                wf = Path(td) / ".github" / "workflows"
                wf.mkdir(parents=True, exist_ok=True)
                vr.PERF_WORKFLOW_PATH = wf / "perf-budget.yml"
                vr.PERF_WORKFLOW_PATH.write_text(
                    "\n".join(
                        [
                            "- name: smoke",
                            "requests: 120",
                            "concurrency: 8",
                            "timeout_s: 10",
                            "baseline: .ci/perf-baselines/smoke.json",
                            "max_p95_regression_pct: 30",
                            "max_rps_drop_pct: 25",
                            "- name: burst",
                            "requests: 240",
                            "concurrency: 16",
                            "timeout_s: 10",
                            "baseline: .ci/perf-baselines/burst.json",
                            "max_p95_regression_pct: 35",
                            "max_rps_drop_pct: 30",
                        ]
                    ),
                    encoding="utf-8",
                )
                vr.validate_perf_workflow_profile_metadata()
            finally:
                vr.ROOT = old_root
                vr.PERF_WORKFLOW_PATH = old_workflow


    def test_validate_perf_workflow_profile_metadata_fails_when_file_missing(self):
        with tempfile.TemporaryDirectory() as td:
            old_root = vr.ROOT
            old_workflow = vr.PERF_WORKFLOW_PATH
            try:
                vr.ROOT = Path(td)
                vr.PERF_WORKFLOW_PATH = Path(td) / ".github" / "workflows" / "perf-budget.yml"
                with self.assertRaises(SystemExit):
                    vr.validate_perf_workflow_profile_metadata()
            finally:
                vr.ROOT = old_root
                vr.PERF_WORKFLOW_PATH = old_workflow

    def test_validate_perf_workflow_profile_metadata_fails_on_missing_snippet(self):
        with tempfile.TemporaryDirectory() as td:
            old_root = vr.ROOT
            old_workflow = vr.PERF_WORKFLOW_PATH
            try:
                vr.ROOT = Path(td)
                wf = Path(td) / ".github" / "workflows"
                wf.mkdir(parents=True, exist_ok=True)
                vr.PERF_WORKFLOW_PATH = wf / "perf-budget.yml"
                vr.PERF_WORKFLOW_PATH.write_text("- name: smoke\nrequests: 120\n", encoding="utf-8")
                with self.assertRaises(SystemExit):
                    vr.validate_perf_workflow_profile_metadata()
            finally:
                vr.ROOT = old_root
                vr.PERF_WORKFLOW_PATH = old_workflow

    def test_validate_perf_workflow_profile_metadata_fails_on_duplicate_profile(self):
        with tempfile.TemporaryDirectory() as td:
            old_root = vr.ROOT
            old_workflow = vr.PERF_WORKFLOW_PATH
            try:
                vr.ROOT = Path(td)
                wf = Path(td) / ".github" / "workflows"
                wf.mkdir(parents=True, exist_ok=True)
                vr.PERF_WORKFLOW_PATH = wf / "perf-budget.yml"
                vr.PERF_WORKFLOW_PATH.write_text(
                    "\n".join(
                        [
                            "- name: smoke",
                            "requests: 120",
                            "concurrency: 8",
                            "timeout_s: 10",
                            "baseline: .ci/perf-baselines/smoke.json",
                            "max_p95_regression_pct: 30",
                            "max_rps_drop_pct: 25",
                            "- name: smoke",
                            "requests: 120",
                            "concurrency: 8",
                            "timeout_s: 10",
                            "baseline: .ci/perf-baselines/smoke.json",
                            "max_p95_regression_pct: 30",
                            "max_rps_drop_pct: 25",
                            "- name: burst",
                            "requests: 240",
                            "concurrency: 16",
                            "timeout_s: 10",
                            "baseline: .ci/perf-baselines/burst.json",
                            "max_p95_regression_pct: 35",
                            "max_rps_drop_pct: 30",
                        ]
                    ),
                    encoding="utf-8",
                )
                with self.assertRaises(SystemExit):
                    vr.validate_perf_workflow_profile_metadata()
            finally:
                vr.ROOT = old_root
                vr.PERF_WORKFLOW_PATH = old_workflow


if __name__ == "__main__":
    unittest.main()
