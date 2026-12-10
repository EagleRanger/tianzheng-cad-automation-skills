"""Exercise the installed profile path without launching a CAD host."""
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from cad_runtime import machine
from cad_runtime.common import ClientError

def run():
    checked = []
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        installed = []
        images = {}
        servers = {}
        for year in (2018, 2021, 2024, 2025):
            major, minor = machine.RELEASES[year]
            exe = root/str(year)/"acad.exe"
            exe.parent.mkdir()
            exe.touch()
            images[exe] = [major, minor, 49, 0]
            prog = f"AutoCAD.Application.{major}.{minor}" if minor else f"AutoCAD.Application.{major}"
            servers[prog] = exe
            installed.append({"year":year,"acad_exe":str(exe),"skus":["ACAD-1001:804"]})
        def version(path):
            return images.get(Path(path))
        with patch.object(machine, "installed_hosts", return_value=installed), patch.object(
                machine, "binary_version", side_effect=version), patch.object(
                machine, "registered_server", side_effect=servers.get):
            for host in installed:
                year = host["year"]
                major, minor = machine.RELEASES[year]
                system = root/f"sys{major}x64"
                system.mkdir(exist_ok=True)
                for arx in machine.ARX:
                    (system/arx).touch()
                for name in machine.REFS:
                    (Path(host["acad_exe"]).parent/name).touch()
                env = machine.discover(root, backend=str(year), tianzheng_sys=system)
                for key in machine.PATH_KEYS:
                    if key in ("acad_exe","tianzheng_sys"): continue
                    dep = root/key
                    if key == "trusted_dll_dir": dep.mkdir(exist_ok=True)
                    else: dep.touch()
                    env[key] = str(dep)
                file = root/"machine.json"
                file.write_text(json.dumps(env), encoding="utf8")
                profile = machine.load_profile(file)
                report = machine.doctor(profile)
                assert report["acad_product_version"][:2] == [major, minor]
                assert (report["status"] == "DEPENDENCIES_FOUND") == (year < 2025), report
                if year >= 2025: assert any("modern .NET" in msg for msg in report["issues"])
                assert machine.discover(root, acad_exe=host["acad_exe"])["backend"] == env["backend"]
                if year == 2018:
                    assert env["com_progid"] == "AutoCAD.Application.22"
                    for wrong in ({"com_progid":"AutoCAD.Application.24"},
                                  {"manual_dialog_registry":env["manual_dialog_registry"].replace("R22.0","R24.0")},
                                  {"acad_exe":installed[1]["acad_exe"]},
                                  {"tianzheng_sys":str(root/"sys24x64")}):
                        assert machine.doctor(dict(profile, **wrong))["status"] == "DEPENDENCIES_INCOMPLETE"
                checked.append(year)
            try:
                machine.discover(root)
            except ClientError as exc:
                assert "ENV_SELECT_HOST" in str(exc)
            else:
                raise AssertionError("Multiple hosts were selected silently")
            with patch.object(machine, "installed_hosts", return_value=installed[:1]):
                assert machine.discover(root)["acad_exe"] == installed[0]["acad_exe"]
    return {"status":"passed","fixture_years":checked,"auto_single":True,
            "explicit_multi":True,"mismatched_profile_rejected":True,"cad_started":False}

if __name__ == "__main__":
    print(json.dumps(run()))
