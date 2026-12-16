"""Exercise the installed collaboration CLI on isolated proof fixtures. Never sends."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return str(path)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def replay(tool, method_dir, *, entry_prefix=(), published_entry=None, two_authors=False):
    with tempfile.TemporaryDirectory(prefix="cad-collaboration-test-") as directory:
        root = Path(directory)
        record = root / "项目清单.md"
        record.write_text("# 隔离样例\n\n<!-- CTX:common -->\n<!-- /CTX -->\n"
                          "<!-- HISTORY_BEGIN -->\n保留历史。\n", encoding="utf-8")
        source = root / "base.dxf"
        source.write_bytes(b"isolated CAD fixture")
        roles = {role: str(uuid4()) for role in ("management", "execution", "review")}
        config = dict(roles)
        if two_authors:
            roles["dimensions"] = str(uuid4())
            config["execution_workstreams"] = {"dimensions": roles["dimensions"]}
        bindings = write(root / "bindings.json", config)
        packets = root / "packets"
        packets.mkdir()
        env = {key: value for key, value in os.environ.items() if key != "CODEX_THREAD_ID"}
        project = ("--record", str(record), "--node", "N")
        base_cmd = [sys.executable, "-B", str(tool), *entry_prefix]
        if method_dir:
            base_cmd.extend(["--method-dir", str(method_dir)])

        def call(*args, reject=False):
            result = subprocess.run([*base_cmd, *args], capture_output=True, env=env, check=False)
            data = json.loads(result.stdout) if result.stdout else {}
            assert result.returncode == (2 if reject else 0), (args, data, result.stderr)
            return data

        ledger = root / "isolated-portable-handoff.sqlite"

        def register(packet, role="execution", previous=None, *, reject=False):
            options = ["--previous", previous] if previous else []
            return call("handoff", *project, "--entry", str(published_entry), "--ledger", str(ledger),
                        "--packet", packet, "--bindings", bindings, "--actor", roles[role],
                        *options, reject=reject)

        def native_ledger(action, role, payload, *, reject=False):
            result = subprocess.run(
                ["node", str(published_entry), action, str(ledger), role],
                input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                capture_output=True, env=env, check=False,
            )
            assert result.returncode == (1 if reject else 0), (action, result.stderr, result.stdout)
            return result.stderr.decode("utf-8") if reject else json.loads(result.stdout)

        def claim(portable):
            receipt = portable["handoff_receipt"]
            actor = receipt["target"]
            external_id = receipt["id"]
            evidence = "合成收件证据，仅测试组件，无真实投递"
            key = {"id": external_id, "evidence": evidence}
            assert "actual delivery" in native_ledger("take", actor, key, reject=True)
            assert "fingerprint mismatch" in native_ledger(
                "receive", actor, dict(key, digest="0" * 64), reject=True)
            consumer = native_ledger("receive", actor, dict(key, digest=receipt["digest"]))
            assert consumer["delivery"] == "received"
            taken = native_ledger("take", actor, key)
            assert taken["runId"] and taken["task"]
            assert "task" not in native_ledger("take", actor, key)
            assert native_ledger("started", actor, dict(key, runId=taken["runId"]))["firstAction"]
            return taken

        def settle(taken, outcome, receipt_ref):
            settled = native_ledger("done", taken["target"],
                                    {"id": taken["id"], "runId": taken["runId"],
                                     "outcome": outcome, "evidence": receipt_ref})
            assert native_ledger("status", taken["source"], {"id": taken["id"]})["outcome"] == outcome
            return settled

        def reading():
            return call("plan", *project)["context"]

        def step_row(sid):
            return next(v for v in reading()["remaining"] if v["id"] == sid)

        def complete(sid, evidence, role, fields=None, *, reject=False):
            row = step_row(sid)
            receipt = root / (sid + "-receipt.json")
            write(receipt, evidence)
            completion = {"step": sid, "for_step": row["for_step"], "path": receipt.name}
            if fields:
                completion["receipt_fields"] = fields
            descriptor = write(root / "completion.json", completion)
            return call("plan", *project, "--completion", descriptor, "--commit",
                        "--bindings", bindings, "--actor", roles[role], reject=reject)

        def prepare(role, event, *, reject=False):
            path = write(root / "event.json", event)
            return call("prepare", *project, "--actor", roles[role], "--bindings", bindings,
                        "--event", path, "--output", str(packets), reject=reject)

        def verdict(sid, result, findings=None):
            row = step_row(sid)
            return complete(sid, {"status": "SHEET_REVIEWED", "sha256": row["input_version"],
                                  "pages": [{"code": code} for code in row["sheets"]],
                                  "drawing_step": {"for_step": row["for_step"]},
                                  "verdict": result, "findings": findings or []}, "review")

        def save(sid, name, *, reject=False, role="execution", bad_hash=False):
            artifact = root / name
            artifact.write_bytes(("local fixture: " + name).encode())
            row = step_row(sid)
            report = {"status": "SAVED", "input": row["input_version"], "sha256": digest(artifact),
                      "output": str(artifact)}
            if bad_hash:
                report["sha256"] = "0" * 64
            fields = {"receipt_match": {"status": "SAVED"}, "input_field": "input",
                      "version_field": "sha256", "saved_path_field": "output"}
            return artifact, complete(sid, report, role, fields, reject=reject)

        def description(path):
            return {"path": path.name, "sha256": digest(path)}

        def definition(sid, owner, operation, needs=None, **fields):
            result = {"id": sid, "owner": owner, "operation": operation, "target_model": "N",
                      "module": "visual_review", "action": "按隔离样例核工序", "accept": "有实际回执",
                      "needs": needs or [], "sheets": ["S1"], **fields}
            if needs:
                result["input_from"] = needs[0]
            return result

        data = {
            "task_id": "portable-fixture", "goal": "验证原单机制", "scope": "仅隔离图位",
            "source_ref": "合成样例", "base_artifact": source.name, "base_version": digest(source),
            "design_stage": "初设", "drawing_type": "节点图", "nodes": ["N"],
            "assembly_version": 1,
            "steps": [
                definition("draw", "execution", "node", evidence_pending=True),
                definition("unit", "review", "review", ["draw"], review_stage="unit",
                           receipt_match={"status": "SHEET_REVIEWED"}, version_field="sha256", input_field="sha256"),
                definition("next", "execution", "dimensions", ["draw"], evidence_pending=True),
                definition("final", "review", "review", ["next", "unit"], review_stage="final_model",
                           receipt_match={"status": "INDEPENDENT_REVIEW_PASS"}, version_field="sha256",
                           input_field="sha256"),
            ],
        }
        if two_authors:
            side = definition("side", "execution", "dimensions", evidence_pending=True,
                              target_model="Side", sheets=["S2"], workstream="dimensions",
                              writer_thread_id=roles["dimensions"])
            side_review = definition("side-review", "review", "review", ["side"], target_model="Side",
                                     review_stage="unit", receipt_match={"status": "SHEET_REVIEWED"},
                                     version_field="sha256", input_field="sha256", sheets=["S2"])
            data["steps"].extend([side, side_review])
        proposal = root / "assembled.json"
        proposal.write_text(json.dumps({"plan": data}, ensure_ascii=False), encoding="utf-16")
        assert call("plan", *project, "--plan-file", str(proposal), "--commit")["committed"]
        assert reading()["next"]["id"] == "draw"
        first=call("next",*project)
        assert first["current"]["id"]=="draw" and first["decision"]=="bind_current_receipt"
        assert call("next",*project,"--role","review")["decision"]=="await_dependency"
        assert "保留历史。" in record.read_text(encoding="utf-8")

        task = {"event": "business_request", "step": "draw", "body": "请做隔离图位"}
        opened = prepare("management", task)
        assert opened["state"] == "prepared_unsent" and opened["native_send_args"]["threadId"] == roles["execution"]
        assert prepare("management", task)["state"] == "reconcile_original"
        assert prepare("review", task, reject=True)["error"] == "HANDOFF_ORIGIN_ROLE_MISMATCH"
        assert "不同" in prepare("management", dict(task, version="0" * 64), reject=True)["error"]

        native = opened["packet"]
        inspect = ("inspect", *project, "--packet", native, "--bindings", bindings, "--actor", roles["execution"])
        assert not call(*inspect)["delivery_confirmed"]
        proof = {"id": opened["id"], "version": digest(source), "source": roles["management"],
                 "target": roles["execution"], "native_item": "fixture-only", "excerpt": "仅模拟原生回读"}

        def observe(stage, role, previous=None, reject=False, **material):
            opts = ["--previous", previous] if previous else []
            evidence = write(root / "transport-readback.json",
                             dict(proof, stage=stage, actor=roles[role], **material))
            result = call("observe", *project, "--bindings", bindings, "--packet", native,
                          "--evidence", evidence, *opts, reject=reject)
            if not reject:
                assert result["independently_verified_by_cli"] is False
            return write(root / (stage + ".json"), result)

        sent = observe("sent", "management")
        observe("started", "execution", sent, reject=True)
        received = observe("received", "execution", sent)
        started = observe("started", "execution", received)

        if two_authors:
            side_task = prepare("management", dict(task, step="side"))
            assert side_task["target"] == roles["dimensions"]
            inspect_side = ("inspect", *project, "--packet", side_task["packet"], "--bindings", bindings)
            call(*inspect_side, "--actor", roles["execution"], reject=True)
            assert not call(*inspect_side, "--actor", roles["dimensions"])["delivery_confirmed"]
            save("side", "wrong-author.dwg", reject=True)
            side_version, _ = save("side", "side.dwg", role="dimensions")
            assert step_row("side-review")["input_version"] == digest(side_version)
        save("draw", "bad.dwg", reject=True, bad_hash=True)
        output, _ = save("draw", "saved.dwg")
        call(*inspect, reject=True)
        submitted = observe("submitted", "execution", started, step="draw", artifacts=[description(output)])
        plotting = root / "view.png"
        plotting.write_bytes(b"synthetic drawing evidence")
        submit = {"event": "execution_result", "step": "unit", "saved": description(output),
                  "views": [description(plotting)], "body": "核本图位",
                  "unit": {"open_in_scope": ["未联动"], "self_check": "隔离自检"}}
        assert prepare("execution", submit)["decision"]["action"] == "continue_execution"
        submit["unit"]["open_in_scope"] = []
        ready = prepare("execution", submit)
        assert ready["target"] == roles["review"]
        if two_authors:
            other = dict(submit, step="side-review", saved=description(side_version))
            prepare("execution", other, reject=True)
            assert prepare("dimensions", other)["target"] == roles["review"]
            prepare("dimensions", submit, reject=True)
        if published_entry:
            portable = register(ready["packet"])
            assert portable["state"] == "registered_unsent" and not portable["delivery_confirmed"]
            transport = portable["handoff_receipt"]
            assert transport["key"] == ready["id"] and transport["delivery"] == "registered"
            args = portable["native_send_args"]
            assert args["threadId"] == roles["review"]
            assert all(token in args["prompt"] for token in (transport["id"], transport["digest"], digest(output)))
            duplicate = register(ready["packet"])
            assert duplicate["state"] == "reconcile_original" and duplicate["native_send_args"] is None
            register(ready["packet"], role="management", reject=True)
            original_taken = claim(portable)
        defect = {"code": "S1", "check_id": "title", "issue": "题签未更新", "expected": "使用正确图号"}
        verdict("unit", "revise", [defect])
        if published_entry:
            settle(original_taken, "rework", "unit-receipt.json")
            register(ready["packet"], reject=True)
        open_repairs = call("status", *project)["open_repairs"]
        case = open_repairs[0]
        assert case["resume_step"] == "next"
        returned = prepare("review", {"event": "review_defect", "step": "unit", "body": "按源修题签",
                                      "saved": description(output), "changes": ["title"],
                                      "findings": [{"check_id": "title", "expected_state": "正确图号",
                                                    "actual_deviation": "旧值"}],
                                      "original_checks": {"title": "正确图号"}})
        assert returned["target"] == roles["execution"]
        if two_authors:
            call("inspect", *project, "--packet", returned["packet"], "--bindings", bindings,
                 "--actor", roles["dimensions"], reject=True)
            assert step_row("side-review")["input_version"] == digest(side_version)
            other = {"event": "review_defect", "step": "side-review", "body": "尺寸分稿只返原作者",
                     "saved": description(side_version),
                     "findings": [{"check_id": "title", "expected_state": "正确图号", "actual_deviation": "旧值"}],
                     "original_checks": {"title": "正确图号"}}
            assert prepare("review", other)["target"] == roles["dimensions"]
        checkpoint = call("checkpoint", *project, "--step", case["repair"], "--resume", "原图题签",
                          "--read", "title", "--safe", "--in-flight")
        assert not checkpoint["safe"] and checkpoint["inFlight"]
        observe("reviewed", "review", submitted, step="unit", artifacts=[description(output)])
        repaired, _ = save(case["repair"], "repaired.dwg")
        if published_entry:
            resubmitted = prepare("execution", dict(submit, step=case["recheck"], saved=description(repaired)))
            register(resubmitted["packet"], previous="0" * 40, reject=True)
            replace = register(resubmitted["packet"], previous=original_taken["id"])
            assert replace["handoff_receipt"]["previous"] == original_taken["id"]
            original = register(resubmitted["packet"], previous=original_taken["id"])
            assert original["state"] == "reconcile_original" and original["native_send_args"] is None
            replacement_taken = claim(replace)
        verdict(case["recheck"], "pass")
        if published_entry:
            settle(replacement_taken, "accepted", case["recheck"] + "-receipt.json")
        assert call("status", *project)["open_repairs"] == []
        assert reading()["next"]["id"] == "next" and reading()["next"]["input_version"] == digest(repaired)
        resumed=call("next",*project)
        assert resumed["current"]["id"]=="next" and resumed["current"]["input_version"]==digest(repaired)
        assert resumed["open_repairs"]==0
        local = prepare("review", {"event": "item_pass", "step": case["recheck"], "body": "局部通过"})
        assert local["state"] == "unsent"
        final, _ = save("next", "final.dwg")
        if two_authors:
            verdict("side-review", "pass")
        complete("final", {"status": "INDEPENDENT_REVIEW_PASS", "sha256": digest(final),
                           "pages": [{"code": "S1"}], "open_in_scope": [], "verdict": "pass"}, "review")
        report = prepare("review", {"event": "review_complete", "step": "final", "saved": description(final),
                                    "result_scope": "batch", "body": "隔离样例全批通过"})
        assert report["target"] == roles["management"] and reading()["status"] == "complete"
        assert "保留历史。" in record.read_text(encoding="utf-8")
        print("PASS 原清单持久化、合成阶段回执、拒绝错版和提前交审、独审退修、修后复审接回、局部通过及最终验收")
        if published_entry:
            print("PASS 发布版会话登记、同号去重、未收拒领、错指纹拒收、合成签收、开工、退修旧号、同方向新号及复审接回")
        if two_authors:
            print("PASS 同一独审按供稿步骤分别回两位原作者，跨分稿冒领和结算被拒，另一分稿保存点保留")
        print("未发送原生消息，未打开 CAD")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--tool", type=Path, default=Path(__file__).with_name("cad_collaboration.py"))
    cli.add_argument("--method-dir", type=Path)
    cli.add_argument("--main-cli", action="store_true", help="通过总入口 cad.py collaboration 运行")
    cli.add_argument("--published-entry", type=Path, help="可选，额外实跑安装后的 codex-chat-handoff")
    cli.add_argument("--two-authors", action="store_true", help="额外复测两个分稿和同一独审")
    args = cli.parse_args()
    replay(args.tool, args.method_dir, entry_prefix=("collaboration",) if args.main_cli else (),
           published_entry=args.published_entry, two_authors=args.two_authors)
