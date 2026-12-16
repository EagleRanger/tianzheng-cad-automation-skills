"""Offline workflow regressions. No CAD process, real session, or hardware bindings."""
import json
import subprocess
import threading
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from cad_runtime import bound_edits, migration, session, submission
from cad_runtime.common import ClientError
from cad_runtime.request_io import RegisteredDispatchError
from cad_runtime.storage import atomic_new, digest, read
import test_cad_session_client as fixtures


class ClientRecovery(TestCase):
    setUp = fixtures.SessionTests.setUp
    probe = fixtures.SessionTests.probe
    put = fixtures.SessionTests.put

    def publish_failure(self, stage):
        def fail(*args, **kwargs):
            if stage=="timeout":
                raise subprocess.TimeoutExpired("mock",20)
            path=self.folder/"case.dispatch.json"
            descriptor=read(path)
            atomic_new(descriptor["dispatch_receipt"],{
                "status":"BOUND_DISPATCH_FAILED","stage":stage,"error":"COM_HOST_MISMATCH",
                "request":descriptor["request"],"send_attempted":False,"line":37})
            return subprocess.CompletedProcess([],2,b"",b"")
        release={"dll":str(self.dll),"sha256":digest(self.dll)}
        with patch.object(bound_edits,"verified_release",return_value=release), patch.object(
                bound_edits.subprocess,"run",side_effect=fail) as transport:
            with self.assertRaises(RegisteredDispatchError) as caught:
                submission.submit(self.binding,"inspect",self.params,"case",probe=self.probe)
            result=caught.exception.result()
            self.assertFalse(result["can_resubmit"])
            self.assertEqual(result["id"],"case")
            repeated=submission.submit(self.binding,"inspect",self.params,"case",probe=self.probe)
            self.assertEqual(repeated["state"],"ALREADY_SUBMITTED")
            self.assertEqual(transport.call_count,1)
        return result

    def test_dispatch_cause_reaches_both_submit_and_status(self):
        out=self.publish_failure("host_window")
        self.assertEqual((out["stage"],out["error"],out["line"]),("host_window","COM_HOST_MISMATCH",37))
        snap=session.observe_status(self.binding,"case",probe=self.probe)
        self.assertFalse(snap["can_submit"])
        self.assertEqual(snap["requests"][0]["dispatch_failure"]["stage"],"host_window")

    def test_timeout_keeps_original_request(self):
        out=self.publish_failure("timeout")
        self.assertIsNone(out["send_attempted"])
        self.assertEqual(out["error"],"TimeoutExpired")

    def test_status_retry_does_not_repeat_submission(self):
        with patch.object(session,"request_records",side_effect=[
                ClientError("QUEUE_CHANGED_DURING_READ"),[]]) as probe:
            result=session.observe_status(self.binding,probe=self.probe)
            self.assertTrue(result["can_submit"])
            self.assertEqual(probe.call_count,2)
            self.assertFalse((self.folder/"request.json").exists())

    def test_wait_reuses_file_and_only_reconciles_at_end(self):
        fixtures.SessionTests.submit(self)
        fixtures.SessionTests.accepted(self)
        with patch.object(session,"snapshot",wraps=session.snapshot) as observed:
            timer=threading.Timer(.08,fixtures.SessionTests.receipt,args=(self,))
            timer.start()
            try:
                status=session.observe_status(self.binding,"op1",2,probe=self.probe)
            finally:
                timer.join()
            self.assertEqual(observed.call_count,2)
            self.assertEqual(status["requests"][0]["state"],"RECEIPTED")
            self.assertFalse(status["wait_expired"])

    def test_non_object_request_is_held(self):
        self.put(self.folder/"request.json",[])
        status=session.snapshot(self.binding,self.probe)
        self.assertFalse(status["can_submit"])
        self.assertEqual(status["requests"][0]["state"],"UNREADABLE_REQUEST")

    def test_copy_relative_dependencies_including_subdirectory(self):
        source=self.folder/"input"
        source.mkdir()
        job={"status":"READY"}
        for role in ("garden","planting","terrain"):
            file=source/(role+".dwg")
            file.write_bytes(role.encode())
            job[role]=file.name
            job[role+"_sha256"]=digest(file)
        xref=source/"参照"/"地形.dwg"
        xref.parent.mkdir()
        xref.write_bytes(b"reference")
        job["relative_dependencies"]={"参照/地形.dwg":digest(xref)}
        control=source/"original.json"
        self.put(control,job)
        dest=self.folder/"copy"
        migration.make_sample(control,dest)
        marker=read(dest/migration.MARKER)
        migration._check_dependencies(dest,marker)
        (dest/"参照/地形.dwg").write_bytes(b"changed")
        with self.assertRaises(ClientError):
            migration._check_dependencies(dest,marker)
        job["relative_dependencies"]={"../outside.dwg":digest(xref)}
        self.put(control,job)
        with self.assertRaises(ClientError):
            migration.make_sample(control,self.folder/"unsafe")
        self.assertFalse((self.folder/"unsafe").exists())
