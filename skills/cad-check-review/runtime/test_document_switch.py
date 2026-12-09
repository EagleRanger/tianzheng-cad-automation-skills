"""Reproduce consumer fallback and the save-before-Open settlement gap; no CAD."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import cad_session_client as c
from cad_runtime import bound_edits
from test_cad_release_fixture import fixture_release


class DocumentSwitchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        fixture_release(self.folder, 'NativeDocumentSwitchV1', 'HLCADDOCUMENTSWITCHV1', 'switch')
        runtime = patch.object(bound_edits, 'RUNTIME', self.folder)
        runtime.start()
        self.addCleanup(runtime.stop)
        self.drawing = self.folder/'reference.dwg'
        self.drawing.write_bytes(b'fixture only')
        self.dll = self.folder/'adapter.dll'
        self.dll.write_bytes(b'fixture adapter')
        self.base = self.folder/'base.json'
        config = {k: str(self.drawing) for k in ('garden', 'planting', 'terrain')}
        config.update({k+'_sha256': c.digest(self.drawing) for k in ('garden', 'planting', 'terrain')})
        self.put(self.base, config)
        self.host = {'pid': 123, 'created': 456, 'image': 'acad.exe'}
        self.binding = dict(session_dir=str(self.folder), base_job=str(self.base), base_job_sha256=c.digest(self.base),
                            loaded_dll=str(self.dll), loaded_dll_sha256=c.digest(self.dll), host=self.host)
        self.put(self.folder/'session_status.json', dict(status='READY_SAME_DOCUMENT', last_saved=str(self.drawing),
                 live_document=str(self.drawing), last_sha256=c.digest(self.drawing), pid=123))

    def put(self, path, obj):
        Path(path).write_bytes(c.encode(obj))

    def probe(self, pid):
        return self.host

    def submit(self, required=None):
        params = {'next_path': str(self.drawing)}
        if required is not None:
            params['required_layers'] = required
        def publish(binding, envelope, job_path, point, release=None):
            request = self.folder/'request_native_switch.json'
            self.put(request, envelope)
            self.put(self.folder/'sw.dispatch.json', dict(request=str(request), request_sha256=c.digest(request),
                entry=release['entry'], dll=release['dll'], dll_sha256=release['sha256'], host=self.host))
            return dict(transport='bound_native_extension')
        # verify the real release selection; intercept only the actual dispatcher
        with patch.object(bound_edits, 'publish', side_effect=publish):
            return c.submit(self.binding, 'switch', params, 'sw', probe=self.probe)

    def saved(self):
        job = c.read(self.folder/'sw.job.json')
        saved = Path(job['save_path'])
        saved.write_bytes(b'protected fixture')
        self.put(job['receipt'], dict(status='CURRENT_SAVED_BEFORE_SWITCH', saved=str(saved), sha256=c.digest(saved),
                 next=job['next_path'], pid=123))
        stamp = Path(job['receipt']).stat().st_mtime_ns + 10000000
        os.utime(self.folder/'session_status.json', ns=(stamp, stamp))
        return job

    def opened(self, **overrides):
        job = c.read(self.folder/'sw.job.json')
        result = dict(status='OPENED_NATIVE_WITHOUT_SECOND_RESOLVE', target=job['next_path'], sha256=job['next_sha256'],
                      source_protected=job['save_path'], dwg_target_written=False, pid=123,
                      required_layer_count=len(job['required_layers']), layer_count=332, dependent_layer_count=276)
        result.update(overrides)
        self.put(job['receipt']+'.opened.json', result)

    def test_default_switch_uses_verified_native_open_instead_of_idle_pump(self):
        self.assertEqual(self.submit()['transport'], 'bound_native_extension')
        self.assertFalse((self.folder/'request.json').exists())
        job = c.read(self.folder/'sw.job.json')
        self.assertEqual(job['required_layers'], ['0'])
        self.assertEqual(job['switch_contract'], 'NATIVE_OPEN_WITHOUT_SECOND_RESOLVE_V1')
        self.assertEqual(c.read(self.folder/'sw.dispatch.json')['entry'], 'HLCADDOCUMENTSWITCHV1')

    def test_even_newer_ready_cannot_complete_save_without_open_readback(self):
        self.submit(['园建|DIM_COOR'])
        self.saved()
        snap = c.snapshot(self.binding, self.probe)
        self.assertFalse(snap['can_submit'])
        self.assertEqual(snap['requests'][0]['state'], 'SWITCH_NOT_SETTLED')
        self.opened()
        self.assertTrue(c.snapshot(self.binding, self.probe)['can_submit'])

    def test_wrong_opened_target_is_rejected(self):
        self.submit(); self.saved(); self.opened(target=str(self.folder/'wrong.dwg'))
        self.assertFalse(c.snapshot(self.binding, self.probe)['can_submit'])

    def test_wrong_opened_sha_is_rejected(self):
        self.submit(); self.saved(); self.opened(sha256='0'*64)
        self.assertFalse(c.snapshot(self.binding, self.probe)['can_submit'])

    def test_changed_release_binary_cannot_settle_switch(self):
        self.submit(); self.saved(); self.opened()
        manifest = c.read(self.folder/'sw.dispatch.json')
        Path(manifest['dll']).write_bytes(b'changed DLL')
        self.assertFalse(c.snapshot(self.binding, self.probe)['can_submit'])

    def test_wrong_host_is_rejected(self):
        self.submit(); self.saved(); self.opened(pid=999)
        self.assertFalse(c.snapshot(self.binding, self.probe)['can_submit'])

    def test_incomplete_layer_count_is_rejected(self):
        self.submit(['园建|DIM_COOR']); self.saved(); self.opened(required_layer_count=0)
        self.assertFalse(c.snapshot(self.binding, self.probe)['can_submit'])

    def test_open_failure_cannot_be_hidden_by_saved_receipt(self):
        self.submit(); job=self.saved(); self.opened()
        self.put(job['receipt']+'.open-failure.json', {'status': 'NATIVE_SWITCH_FAILED'})
        self.assertFalse(c.snapshot(self.binding, self.probe)['can_submit'])

    def test_required_layers_must_be_exact_and_unique(self):
        for invalid in ([], ['*COOR*'], ['园建|DIM_COOR', '园建|dim_coor'], ['bad\nname']):
            with self.subTest(invalid=invalid), self.assertRaises(c.ClientError):
                c.validate('switch', {'next_path': str(self.drawing), 'required_layers': invalid})


if __name__ == '__main__':
    unittest.main()
