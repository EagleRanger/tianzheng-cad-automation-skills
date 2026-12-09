"""Focused real-consumer timing tests; temporary files and mocked transport only."""
import json
import os
import subprocess
import unittest
from unittest.mock import patch

import cad_session_client as client
from cad_runtime import bound_edits, dispatch_contract, submission
import test_cad_session_client as fixtures


class DispatchTimingTests(unittest.TestCase):
    setUp = fixtures.SessionTests.setUp
    put = fixtures.SessionTests.put
    probe = fixtures.SessionTests.probe
    submit = fixtures.SessionTests.submit
    accepted = fixtures.SessionTests.accepted
    receipt = fixtures.SessionTests.receipt

    def test_first_real_publish_binds_request_owner_and_input(self):
        self.binding['origin_thread_id'] = 'existing-origin'
        result = self.submit()
        request = client.read(self.folder/'request.json')
        timeline = request['timeline']
        self.assertEqual(timeline['request_id'], 'op1')
        self.assertEqual(timeline['client_request_id'], 'op1')
        self.assertEqual(timeline['owner_host'], self.host)
        self.assertEqual(timeline['input_version'], self.native['last_sha256'])
        self.assertEqual(timeline['origin_thread_id'], 'existing-origin')
        self.assertEqual(timeline['origin_thread_identity_basis'], 'binding_explicit')
        self.assertIsNotNone(timeline['issued_utc'])
        self.assertIsNone(timeline['native_finished_utc'])
        self.assertIsNotNone(result['timeline']['caller_elapsed_monotonic_ms'])

    def test_dryrun_and_duplicate_do_not_create_or_reset_issued(self):
        with patch.object(submission, 'initialize_timing', wraps=dispatch_contract.initialize_timing) as consumed:
            dry = self.submit(dry=True)
            self.assertNotIn('timeline', dry['request'])
            self.assertEqual(consumed.call_count, 0)
            self.submit()
            self.assertEqual(consumed.call_count, 1)
            before = (self.folder/'request.json').read_bytes()
            repeat = self.submit()
            self.assertEqual(consumed.call_count, 1)
        self.assertEqual(repeat['state'], 'ALREADY_SUBMITTED')
        self.assertEqual(before, (self.folder/'request.json').read_bytes())
        self.assertEqual(repeat['existing']['timeline']['issued_utc'], client.read(self.folder/'request.json')['timeline']['issued_utc'])
        self.assertEqual(repeat['timeline']['issued_utc'], repeat['existing']['timeline']['issued_utc'])

    def test_unknown_source_is_null(self):
        self.submit()
        timeline = client.read(self.folder/'request.json')['timeline']
        self.assertIsNone(timeline['origin_thread_id'])
        self.assertFalse(timeline['origin_thread_identity_known'])
        self.assertIsNone(timeline['origin_thread_identity_basis'])

    def test_native_environment_origin_precedes_explicit_binding(self):
        native_thread = '11111111-2222-4333-8444-555555555555'
        self.binding['origin_thread_id'] = 'different-explicit-origin'
        with patch.dict(os.environ, {'CODEX_THREAD_ID': native_thread}):
            self.submit()
        timeline = client.read(self.folder/'request.json')['timeline']
        self.assertEqual(timeline['origin_thread_id'], native_thread)
        self.assertEqual(timeline['origin_thread_identity_basis'], 'native_environment')
        self.assertEqual(timeline['owner_host'], self.host)

    def test_unknown_native_format_does_not_become_a_thread(self):
        with patch.dict(os.environ, {'CODEX_THREAD_ID': 'project-executor-from-title'}):
            self.submit()
        timeline = client.read(self.folder/'request.json')['timeline']
        self.assertIsNone(timeline['origin_thread_id'])
        self.assertIsNone(timeline['origin_thread_identity_basis'])

    def test_invalid_native_origin_falls_back_only_to_explicit_binding(self):
        self.binding['origin_thread_id'] = 'existing-explicit-origin'
        with patch.dict(os.environ, {'CODEX_THREAD_ID': 'unknown-format'}):
            self.submit()
        timeline = client.read(self.folder/'request.json')['timeline']
        self.assertEqual(timeline['origin_thread_id'], 'existing-explicit-origin')
        self.assertEqual(timeline['origin_thread_identity_basis'], 'binding_explicit')

    def test_bridge_publication_has_same_timing_and_one_transport(self):
        release = {'dll': 'fixture.dll', 'sha256': 'f'*64}
        with patch.object(bound_edits, 'verified_release', return_value=release), patch.object(
                bound_edits.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, b'', b'')) as send:
            result = client.submit(self.binding, 'inspect', self.params, 'bridge1', probe=self.probe)
        self.assertEqual(send.call_count, 1)
        request = client.read(result['request'])
        self.assertIsNotNone(request['timeline']['issued_utc'])
        self.assertEqual(result['caller_transport']['client_request_id'], 'bridge1')
        self.assertEqual(result['caller_transport']['owner_host'], self.host)
        self.assertEqual(result['caller_transport']['input_version'], self.native['last_sha256'])
        self.assertEqual(result['caller_transport']['clock_scope'], 'caller_transport_invocation')
        self.assertGreaterEqual(result['caller_transport']['elapsed_monotonic_ms'], 0)
        self.assertIsNone(result['timeline']['native_started_utc'])

    def test_legacy_receipt_without_native_times_keeps_receipted_state(self):
        self.submit(); self.accepted(); self.receipt()
        # A fixture of a pre-timing envelope. No real existing receipt is edited.
        request_path = self.folder/'request_native_archive.json'
        request = client.read(request_path); del request['timeline']; self.put(request_path, request)
        before = {p.name:p.read_bytes() for p in self.folder.glob('*.json')}
        record = client.request_records(self.folder)[0]
        self.assertEqual(record['state'], 'RECEIPTED')
        self.assertEqual(record['timing_observation_state'], 'LEGACY_NO_ISSUED_TIMELINE')
        self.assertIsNone(record['timeline']['issued_utc'])
        self.assertIsNone(record['timeline']['native_finished_utc'])
        self.assertEqual(before, {p.name:p.read_bytes() for p in self.folder.glob('*.json')})

    def test_actual_native_timestamps_are_observed_without_mutation(self):
        self.submit(); self.accepted(); self.receipt()
        receipt_path = self.folder/'op1.receipt.json'
        receipt = client.read(receipt_path)
        receipt.update(client_request_id='op1', input_sha256=self.native['last_sha256'], created=456,
                       native_started_utc='2026-11-17T10:00:00Z', native_saved_utc='2026-11-17T10:00:01Z',
                       native_elapsed_monotonic_ms=900)
        self.put(receipt_path, receipt)
        before = receipt_path.read_bytes()
        record = client.request_records(self.folder)[0]
        self.assertEqual(record['state'], 'RECEIPTED')
        self.assertEqual(record['timeline']['native_saved_utc'], '2026-11-17T10:00:01.000000Z')
        self.assertEqual(record['timeline']['native_elapsed_monotonic_ms'], 900)
        self.assertEqual(record['timeline']['identity_verification'], 'verified')
        self.assertEqual(before, receipt_path.read_bytes())

    def test_late_identity_or_version_or_host_time_does_not_pollute_new_request(self):
        self.submit(); self.accepted(); self.receipt()
        receipt_path = self.folder/'op1.receipt.json'
        original = client.read(receipt_path)
        for conflict in ({'client_request_id':'old'}, {'input_version':'old'}, {'input_sha256':'old'},
                         {'pid':999}, {'created':999}):
            with self.subTest(conflict=conflict):
                self.put(receipt_path, {**original, **conflict, 'native_finished_utc':'2026-11-17T10:00:00Z'})
                record = client.request_records(self.folder)[0]
                self.assertEqual(record['state'], 'RECEIPTED')
                self.assertEqual(record['timing_observation_state'], 'ERROR')
                self.assertIsNone(record['timeline']['native_finished_utc'])

    def test_broken_shared_timing_never_changes_completed_business_state(self):
        self.submit(); self.accepted(); self.receipt()
        shared = dispatch_contract.contract_module()
        with patch.object(shared, 'observe_timeline', side_effect=ValueError('observation-only fixture failure')):
            record = client.request_records(self.folder)[0]
        self.assertEqual(record['state'], 'RECEIPTED')
        self.assertEqual(record['timing_observation_state'], 'ERROR')
        self.assertIn('observation-only', record['timing_error'])

    def test_broken_timing_creation_does_not_add_submission_gate(self):
        shared = dispatch_contract.contract_module()
        with patch.object(shared, 'new_timeline', side_effect=ValueError('clock metadata unavailable')):
            result = self.submit()
        self.assertEqual(result['state'], 'SUBMITTED')
        self.assertEqual(result['timing_observation_state'], 'ERROR')
        self.assertTrue((self.folder/'request.json').is_file())

    def test_status_from_different_python_pid_keeps_caller_elapsed_unknown(self):
        self.submit(); self.accepted(); self.receipt()
        request_path = self.folder/'request_native_archive.json'
        request = client.read(request_path)
        request['timeline']['caller_clock_pid'] = -123
        self.put(request_path, request)
        self.assertIsNone(client.request_records(self.folder)[0]['timeline']['caller_elapsed_monotonic_ms'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
