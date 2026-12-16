"""Project-facing session API. Snapshot, waits and recovery policy run in the shared kernel."""
from . import execution_kernel
from .host import process_identity
from .receipts import request_records, settled
from .storage import read, digest, same
from .execution_kernel import brief_status


def snapshot(binding, probe=process_identity, *, routing_handles=None):
    return execution_kernel.snapshot(binding, probe, request_records, routing_handles=routing_handles)


def observe_status(binding, request_id=None, seconds=0, *, probe=process_identity):
    return execution_kernel.observe_status(snapshot, binding, request_id, seconds, probe=probe)
