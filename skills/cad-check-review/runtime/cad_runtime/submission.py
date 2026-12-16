"""Compatibility adapter for the registered host. All submission decisions run in execution_kernel."""
import sys
from pathlib import Path
from . import execution_kernel
from .execution_kernel import params_digest, request_payload, check_planting
from .host import process_identity
from .planning import build_job
from .protocol import BRIDGE_KINDS, validate
from .session import snapshot
from .storage import atomic_new, digest
from .dispatch_contract import initialize_timing, observe_request_timing

has_routing = False
verify_on_prepare = False
publish_guard = None


def check_scope(binding, kind):
    if kind not in ("hatch","groundcover_create","groundcover_update"):
        return
    project = Path(__file__).resolve().parents[3]
    checklist = binding.get("checklist_path")
    if checklist or Path(binding["session_dir"]).resolve().is_relative_to(project) and (project/"执行清单.md").is_file():
        from .project_flow import guard
        guard(Path(checklist) if checklist else project/"执行清单.md",kind)


def begin_timing(binding, envelope, job, use_bridge):
    return initialize_timing(binding, envelope, job)


def select_release(binding, kind, params):
    from .bound_edits import verified_release, needed_display_entry
    if kind=="viewport_layers" or needed_display_entry(kind,params):
        return verified_release(binding,kind,params)
    return verified_release(binding,kind)


def select_trial(binding, kind, params, job, point, trial_build):
    from .migration import trial_release
    return trial_release(binding, kind, params, job, point, trial_build)


def submit(binding, kind, params, request_id, dry_run=False, probe=process_identity, *, trial_build=None):
    return execution_kernel.submit(sys.modules[__name__], binding, kind, params, request_id, dry_run,
                                   probe, trial_build=trial_build)
