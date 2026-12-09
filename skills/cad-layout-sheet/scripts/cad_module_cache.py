"""Content-addressed .NET Framework CAD modules. Compiling never starts CAD."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time


def file_hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def _build_lock(path, timeout=90):
    # The OS releases the byte lock if the compiling process exits.
    with path.open("a+b") as stream:
        if not stream.seek(0, os.SEEK_END):
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            deadline = time.monotonic() + timeout
            while True:
                try:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in (13, 11, 36) or time.monotonic() >= deadline:
                        raise
                    time.sleep(.1)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def compile_library(name, sources, references, compiler, options=(), cache=None, *, versioned_name=True):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
        raise ValueError("Invalid assembly name")
    compiler = Path(compiler).resolve(strict=True)
    sources = [Path(p).resolve(strict=True) for p in sources]
    references = [Path(p).resolve(strict=True) for p in references]
    if not sources or any(p.suffix.lower() != ".cs" for p in sources):
        raise ValueError("Expected C# source files")
    # Byte snapshots bind the compiled sources to the key even during a concurrent edit.
    contents = [p.read_bytes() for p in sources]
    framework = compiler.parent
    tooling = [p for p in (compiler, compiler.with_suffix(".exe.config"), framework / "csc.rsp",
                           framework / "mscorlib.dll") if p.is_file()]
    key_data = [name, [(p.name, hashlib.sha256(data).hexdigest()) for p, data in zip(sources, contents)],
                [(str(p), file_hash(p)) for p in [*references, *tooling]], list(options)]
    key = hashlib.sha256(json.dumps(key_data, ensure_ascii=False).encode("utf-8")).hexdigest()
    if cache is None:
        cache = Path(os.environ["LOCALAPPDATA"]) / "CadAutomation" / "ManagedModules"
    directory = Path(cache).resolve() / key
    directory.mkdir(parents=True, exist_ok=True)
    filename = f"{name}_{key[:20]}.dll" if versioned_name else f"{name}.dll"
    dll, stamp = directory / filename, directory / "build.json"

    with _build_lock(directory / ".build.lock"):
        if dll.is_file() and stamp.is_file():
            try:
                record = json.loads(stamp.read_bytes())
            except (UnicodeError, ValueError):
                record = {}
            if isinstance(record,dict) and record.get("key") == key and record.get("sha256") == file_hash(dll):
                return dict(path=str(dll), key=key, sha256=record["sha256"], cache_hit=True)
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            work = Path(tmp)
            copies = []
            for i, (source, data) in enumerate(zip(sources, contents)):
                folder = work / str(i)
                folder.mkdir()
                copy = folder / source.name
                copy.write_bytes(data)
                copies.append(str(copy))
            candidate = work / filename
            cmd = [str(compiler), "/nologo", "/target:library", *options, "/out:" + str(candidate),
                   *["/reference:" + str(p) for p in references], *copies]
            proc = subprocess.run(cmd, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if proc.returncode or not candidate.is_file():
                raise RuntimeError(proc.stdout.decode("mbcs" if os.name=="nt" else "utf-8", "replace"))
            if any(file_hash(p) != first for p, first in key_data[2]):
                raise RuntimeError("Compiler or CAD references changed during compilation")
            digest = file_hash(candidate)
            manifest = work / "build.json"
            manifest.write_text(json.dumps(dict(key=key, sha256=digest, inputs=key_data), ensure_ascii=False),
                                encoding="utf-8")
            os.replace(candidate, dll)
            os.replace(manifest, stamp)
    return dict(path=str(dll), key=key, sha256=digest, cache_hit=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--sources", nargs="+", required=True)
    parser.add_argument("--references", nargs="+", required=True)
    parser.add_argument("--options", nargs="*", default=[])
    parser.add_argument("--cache")
    print(json.dumps(compile_library(**vars(parser.parse_args())), ensure_ascii=True))
