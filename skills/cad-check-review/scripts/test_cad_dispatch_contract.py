"""Offline contract tests. No CAD, chat, network, or state files are touched."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import cad_dispatch_contract as contract


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.roles = {role: "caller-" + role for role in (
            "executor", "reviewer", "project", "origin", "research", "shared_owner")}
        self.checks = [{"check_id": "C1", "expected_state": "road connected", "scope_version": "v2"}]
        self.defect = {"check_id": "C1", "expected_state": "road connected", "actual_deviation": "endpoint gap"}

    def test_direct_role_routes(self):
        cases = {"business_request": "executor", "execution_result": "reviewer",
                 "review_complete": "project", "research_terminal": "origin",
                 "needs_user_choice": "project", "scope_change": "project",
                 "shared_interface_failure": "shared_owner"}
        for event, role in cases.items():
            with self.subTest(event=event):
                result = contract.route_event(event, self.roles)
                self.assertEqual(result["target_thread_id"], self.roles[role])
                self.assertEqual(result["disposition"], "dispatch")

    def test_missing_reviewer_uses_existing_origin(self):
        del self.roles["reviewer"]
        self.assertEqual(contract.route_event("execution_result", self.roles)["target_thread_id"], self.roles["origin"])

    def test_no_fallback_to_project_for_missing_executor(self):
        del self.roles["executor"]
        result = contract.route_event("business_request", self.roles)
        self.assertEqual(result["disposition"], "unroutable")
        self.assertIsNone(result["target_thread_id"])

    def test_valid_original_defect_direct_to_executor(self):
        result = contract.route_event("review_defect", self.roles, findings=[self.defect], original_checks=self.checks, scope_version="v2")
        self.assertEqual(result["target_thread_id"], self.roles["executor"])
        self.assertEqual(result["findings"], [self.defect])

    def test_suggestion_only_has_no_target_or_pending_choice(self):
        suggestion = dict(self.defect, suggestion_only=True)
        result = contract.route_event("review_defect", self.roles, findings=[suggestion])
        self.assertEqual(result["disposition"], "record_only")
        self.assertIsNone(result["target_thread_id"])
        self.assertEqual(result["suggestions"], [suggestion])
        self.assertNotIn("pending_answer", result)

    def test_defects_without_original_basis_or_deviation_rejected(self):
        bad_cases = [({}, []), (self.defect, []),
                     (dict(self.defect, expected_state="new requirement"), self.checks),
                     ({"check_id": "C1", "expected_state": "road connected"}, self.checks),
                     (dict(self.defect, actual_deviation="road connected"), self.checks),
                     (dict(self.defect, scope_version="v1"), self.checks)]
        for finding, checks in bad_cases:
            with self.subTest(finding=finding):
                result = contract.route_event("review_defect", self.roles, findings=[finding], original_checks=checks, scope_version="v2")
                self.assertEqual(result["disposition"], "rejected")
                self.assertIsNone(result["target_thread_id"])

    def test_invalid_item_does_not_block_independent_valid_defect(self):
        result = contract.route_event("review_defect", self.roles,
                                      findings=[self.defect, {"check_id": "unknown"}, {"suggestion_only": True}],
                                      original_checks={"C1": {"expected_state": "road connected"}})
        self.assertEqual(result["disposition"], "dispatch")
        self.assertEqual(len(result["findings"]), 1)
        self.assertEqual(len(result["rejected_findings"]), 1)
        self.assertEqual(len(result["suggestions"]), 1)

    def test_progress_and_technical_success_never_send(self):
        for event in ("ordinary_progress", "technical_success"):
            self.assertIsNone(contract.route_event(event, self.roles)["target_thread_id"])

    def test_unknown_failure_never_upgraded_to_shared_owner(self):
        result = contract.route_event("ordinary_failure", self.roles)
        self.assertEqual(result["disposition"], "rejected")
        self.assertIsNone(result["target_thread_id"])


class TimingTests(unittest.TestCase):
    def setUp(self):
        with patch.object(contract.time, "monotonic_ns", return_value=1_000_000_000):
            self.timeline = contract.new_timeline("req1", "origin1", "executor1", "v2", sequence=4,
                                                  issued_utc="2026-11-17T18:00:00+08:00")

    def observe(self, receipt, observed="2026-11-17T10:00:01Z"):
        with patch.object(contract.time, "monotonic_ns", return_value=2_234_567_890):
            return contract.observe_timeline(self.timeline, receipt, observed_utc=observed)

    def test_utc_normalization(self):
        self.assertEqual(self.timeline["issued_utc"], "2026-11-17T10:00:00.000000Z")
        observed = self.observe({"native_started_at": "2026-11-17T19:00:00+09:00"})
        self.assertEqual(observed["native_started_utc"], self.timeline["issued_utc"])

    def test_old_identity_free_receipt_remains_usable_and_unverified(self):
        observed = self.observe({"native_finished_utc": "2026-11-17T10:00:00.5Z"})
        self.assertTrue(observed["identity_unverified_by_receipt"])
        self.assertEqual(observed["identity_verification"], "identity_unverified_by_receipt")
        self.assertIsNotNone(observed["native_finished_utc"])

    def test_matching_receipt_verified(self):
        observed = self.observe({"request_id": "req1", "input_version": "v2", "owner": "executor1"})
        self.assertEqual(observed["identity_verification"], "verified")

    def test_stale_request_input_or_owner_is_not_merged(self):
        for field, wrong in (("request_id", "req0"), ("input_version", "v1"), ("owner", "other")):
            with self.subTest(field=field):
                original = json.loads(json.dumps(self.timeline))
                with self.assertRaisesRegex(ValueError, "mismatch"):
                    self.observe({field: wrong, "native_finished_utc": "2026-11-17T10:00:00Z"})
                self.assertEqual(self.timeline, original)

    def test_identity_alias_conflict_is_not_hidden(self):
        with self.assertRaisesRegex(ValueError, "mismatch"):
            self.observe({"request_id": "req1", "native_request_id": "req0"})

    def test_missing_native_fields_stay_null_and_generic_fields_are_ignored(self):
        observed = self.observe({"mtime": "2026-11-17T10:00:00Z", "finished_utc": "2026-11-17T10:00:00Z",
                                 "process_created_utc": "2026-11-17T10:00:00Z", "com_return": True,
                                 "native_elapsed_ms": 30, "elapsed_ms": 40})
        for field in ("native_accepted_utc", "native_started_utc", "native_finished_utc", "native_saved_utc", "native_elapsed_monotonic_ms"):
            self.assertIsNone(observed[field])

    def test_legacy_native_state_flags_do_not_become_timestamps(self):
        observed = self.observe({"native_saved": True, "native_started": True, "native_finished": False})
        for field in ("native_saved_utc", "native_started_utc", "native_finished_utc"):
            self.assertIsNone(observed[field])

    def test_wall_clock_does_not_determine_elapsed(self):
        observed = self.observe({"native_elapsed_monotonic_ms": 25}, observed="2020-01-01T00:00:00Z")
        self.assertAlmostEqual(observed["caller_elapsed_monotonic_ms"], 1234.56789)
        self.assertEqual(observed["native_elapsed_monotonic_ms"], 25)
        self.assertEqual(observed["issued_utc"], self.timeline["issued_utc"])

    def test_observation_retains_issued_and_existing_native_evidence(self):
        first = self.observe({"native_saved_utc": "2026-11-17T10:00:00.4Z"})
        second = contract.observe_timeline(first, {}, observed_utc="2026-11-17T10:00:02Z")
        self.assertEqual(first["issued_utc"], second["issued_utc"])
        self.assertEqual(first["caller_issued_monotonic_ns"], second["caller_issued_monotonic_ns"])
        self.assertEqual(first["native_saved_utc"], second["native_saved_utc"])

    def test_legacy_timeline_without_monotonic_origin_does_not_invent_elapsed(self):
        del self.timeline["caller_issued_monotonic_ns"]
        self.assertIsNone(self.observe({})["caller_elapsed_monotonic_ms"])

    def test_unknown_origin_remains_null_without_weakening_request_identity(self):
        timeline = contract.new_timeline('R', None, 'owner', 'v1')
        self.assertIsNone(timeline['origin_thread_id'])
        with self.assertRaises(ValueError):
            contract.new_timeline(None, None, 'owner', 'v1')

    def test_cross_process_monotonic_origin_is_not_recomputed(self):
        self.timeline['caller_clock_pid'] = -123
        self.assertIsNone(self.observe({})['caller_elapsed_monotonic_ms'])
        self.timeline['caller_elapsed_monotonic_ms'] = 15.5
        self.assertEqual(self.observe({})['caller_elapsed_monotonic_ms'], 15.5)

    def test_naive_timestamps_rejected_without_guessing_timezone(self):
        with self.assertRaisesRegex(ValueError, "naive"):
            self.observe({"native_finished_utc": "2026-11-17T10:00:00"})


class DeliveryAndCliTests(unittest.TestCase):
    def test_repeat_identity_stable_and_distinct_inputs_separate(self):
        first = contract.stable_delivery_id("req", "v1", "reviewer", "a" * 64)
        self.assertEqual(first, contract.stable_delivery_id("req", "v1", "reviewer", "A" * 64))
        for args in (("req2", "v1", "reviewer", "a" * 64), ("req", "v2", "reviewer", "a" * 64),
                     ("req", "v1", "project", "a" * 64), ("req", "v1", "reviewer", "b" * 64)):
            self.assertNotEqual(first, contract.stable_delivery_id(*args))

    def cli(self, payload):
        return subprocess.run([sys.executable, str(Path(contract.__file__))], input=json.dumps(payload),
                              encoding="utf-8", capture_output=True, check=False)

    def test_cli_operations_and_local_error(self):
        cases = [
            {"operation": "route", "event": "business_request", "participants": {"executor": "E"}},
            {"operation": "new_timeline", "request_id": "R", "origin_thread_id": "O", "owner": "E", "input_version": "v1"},
            {"operation": "delivery_id", "request_id": "R", "input_version": "v1", "target": "E", "evidence_sha256": "0" * 64},
        ]
        for payload in cases:
            with self.subTest(operation=payload["operation"]):
                result = self.cli(payload)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIsNotNone(json.loads(result.stdout))
        created = json.loads(self.cli(cases[1]).stdout)
        observed = self.cli({"operation": "observe_timeline", "timeline": created, "native_receipt": {}})
        self.assertEqual(observed.returncode, 0)
        self.assertIsNone(json.loads(observed.stdout)["native_finished_utc"])
        bad = self.cli({"operation": "observe_timeline", "timeline": created, "native_receipt": {"request_id": "old"}})
        self.assertEqual(bad.returncode, 2)
        self.assertEqual(json.loads(bad.stdout)["disposition"], "rejected")


class ClockIncarnationTests(unittest.TestCase):
    def test_reused_python_pid_cannot_reuse_monotonic_epoch(self):
        import cad_dispatch_contract as contract
        timeline=contract.new_timeline('clock-test',None,'host','input')
        timeline['caller_clock_instance']='previous-process-with-same-pid'
        result=contract.observe_timeline(timeline,{})
        self.assertIsNone(result['caller_elapsed_monotonic_ms'])


if __name__ == "__main__":
    unittest.main(verbosity=2)
