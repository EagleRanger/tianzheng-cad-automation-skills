"""Temporary, synthetic byte fixtures for offline release-policy tests."""
from pathlib import Path
from cad_runtime.storage import atomic_new, digest


def fixture_release(root, name, entry, kind, *, status="ISOLATED_NATIVE_VERIFIED"):
    root = Path(root)
    dll = root / (name + ".dll")
    dll.write_bytes(b"synthetic fixture only: " + entry.encode("ascii"))
    release = {
        "status": status,
        "adapter_contract": "V736_NATIVE_EXTENSION_V1",
        "kinds": [kind],
        "dll": str(dll),
        "sha256": digest(dll),
        "entry": entry,
    }
    atomic_new(root / (name + ".release.json"), release)
    return release
