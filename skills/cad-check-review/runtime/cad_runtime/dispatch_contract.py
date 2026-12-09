"""Thin shared-contract loader and optional timing observations; no CAD calls."""
import json
import os
import uuid

from . import shared_dispatch_contract


def contract_module():
    return shared_dispatch_contract


def _error(exc):
    return {'timing_observation_state': 'ERROR', 'timing_error': str(exc)}


def initialize_timing(binding, envelope, job):
    """Called only at actual first publication, after all existing publish guards."""
    try:
        host = dict(binding['host'])
        owner = 'cad-host:' + json.dumps(host, sort_keys=True, separators=(',', ':'))
        origin = None
        basis = None
        native_origin = os.environ.get('CODEX_THREAD_ID', '').strip()
        try:
            if native_origin and str(uuid.UUID(native_origin)) == native_origin.lower():
                origin = native_origin
                basis = 'native_environment'
        except (ValueError, AttributeError):
            pass
        explicit_origin = binding.get('origin_thread_id')
        if origin is None and isinstance(explicit_origin, str) and explicit_origin.strip():
            origin = explicit_origin.strip()
            basis = 'binding_explicit'
        timeline = contract_module().new_timeline(
            envelope['client_request_id'], origin or None, owner, job['input_sha256'])
        timeline['origin_thread_identity_known'] = bool(origin)
        timeline['origin_thread_identity_basis'] = basis
        timeline['client_request_id'] = envelope['client_request_id']
        timeline['owner_host'] = host
        timeline['params_sha256'] = envelope.get('params_sha256')
        return {'timeline': timeline}
    except Exception as exc:
        # Optional observability must not turn an executable/saved operation into
        # a failed business request or introduce a new gate.
        return _error(exc)


def observe_request_timing(envelope, job, receipt=None):
    timeline = envelope.get('timeline')
    if not timeline:
        return {'timeline': {
            'client_request_id': envelope.get('client_request_id'),
            'request_id': envelope.get('client_request_id'),
            'input_version': job.get('input_sha256'), 'owner': None,
            'origin_thread_id': None, 'issued_utc': None,
            'native_accepted_utc': None, 'native_started_utc': None,
            'native_finished_utc': None, 'native_saved_utc': None,
            'native_elapsed_monotonic_ms': None, 'caller_elapsed_monotonic_ms': None,
            'caller_observed_utc': None,
            'identity_unverified_by_receipt': True,
            'identity_verification': 'identity_unverified_by_receipt'},
            'timing_observation_state': envelope.get('timing_observation_state', 'LEGACY_NO_ISSUED_TIMELINE'),
            **({'timing_error': envelope['timing_error']} if envelope.get('timing_error') else {})}
    try:
        # Bind timing to the envelope and job, independently from native outcome.
        if timeline.get('request_id') != envelope.get('client_request_id'):
            raise ValueError('timeline request identity does not match original envelope')
        if timeline.get('input_version') != job.get('input_sha256'):
            raise ValueError('timeline input version does not match original job')
        native = dict(receipt or {})
        for key in ('client_request_id', 'native_client_request_id'):
            if native.get(key) is not None:
                if native[key] != envelope.get('client_request_id'):
                    raise ValueError(key + ' mismatch; timing was not merged')
                native.setdefault('request_id', native[key])
        if native.get('input_sha256') is not None:
            if native['input_sha256'] != job.get('input_sha256'):
                raise ValueError('native input_sha256 mismatch; timing was not merged')
            native.setdefault('input_version', native['input_sha256'])
        host = timeline.get('owner_host', {})
        for key in ('pid', 'created'):
            if native.get(key) is not None and host.get(key) is not None and native[key] != host[key]:
                raise ValueError('native host ' + key + ' mismatch; timing was not merged')
        if all(native.get(key) is not None and native[key] == host.get(key) for key in ('pid', 'created')):
            native.setdefault('owner', timeline['owner'])
        return {'timeline': contract_module().observe_timeline(timeline, native),
                'timing_observation_state': 'OBSERVED'}
    except Exception as exc:
        # Keep original timeline untouched. An observation conflict neither
        # imports a late timestamp nor changes RECEIPTED/other business state.
        return {'timeline': timeline, **_error(exc)}
