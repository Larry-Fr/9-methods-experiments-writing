#!/usr/bin/env python3
"""Five small synthetic writing-09 integration tests, standard library only.

The identifiers, values, scientific contexts and injected value are deliberately
unrelated to the documentation examples and evaluation report. No paper or large
log is bundled: large-material behavior is tested through its structured read plan.
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
BUILD = SKILL / "scripts" / "build_result.py"
VALIDATE = SKILL / "scripts" / "validate.py"
OUTPUT_NAMES = {
    "result.json", "methods_experiments.md", "parameter_table.md",
    "reproducibility_checklist.md", "followup_questions.md", "extraction_evidence.md",
}


def anchor(file="run.log", line=1, quote="clip_norm=2.5e0", tier="log"):
    return {"file": file, "location": f"#L{line}", "quote": quote, "source_tier": tier}


def fact(rid, element, statement, status="confirmed", **kwargs):
    row = {
        "id": rid, "element": element, "statement": statement, "status": status,
        "scope_key": kwargs.pop("scope_key", "phase=calibration;subset=train"),
        "sources": kwargs.pop("sources", [anchor(line=10 + len(statement))]),
    }
    kwargs.setdefault("evidence_class", "executed")
    row.update(kwargs)
    return row


def base_source(case_id, mode="draft+evidence", domain="ml"):
    return {
        "case_id": case_id,
        "authoring_mode": mode,
        "domain": domain,
        "narrative": [
            {"key": "procedure", "title": "流程", "text": "按记录完成处理{{cite:S_FLOW}}。"},
            {"key": "conditions", "title": "条件", "text": "裁剪阈值为 {{param:P_CLIP}}，来源见{{cite:P_CLIP}}。"},
        ],
        "material_inventory": [{"file": "run.log", "type": "log", "readable": True, "size_bytes": 1800}],
        "evidence": [
            fact("S_FLOW", "steps", "读取输入，执行校准并保存输出"),
            fact("S_ENV", "setup", "运行环境已记录"),
            {
                "id": "P_CLIP", "element": "parameters", "name": "clip_norm", "statement": "裁剪阈值",
                "value": "2.5e0", "unit": "", "status": "confirmed",
                "scope_key": "phase=calibration;subset=train",
                "sources": [anchor(quote="clip_norm=2.5e0")], "evidence_class": "executed",
            },
            fact("S_SPLIT", "dataset", "数据版本与划分见记录"),
            fact("S_BASE", "comparison", "对照对象及预算见记录"),
            fact("S_REPEAT", "reproducibility", "复跑入口见记录"),
        ],
        "coverage_notes": {"parameters": "计数由脚本生成"},
    }


class IntegrationTests(unittest.TestCase):
    maxDiff = None

    def run_command(self, *args):
        return subprocess.run(
            [sys.executable, "-B", *map(str, args)], text=True, capture_output=True, check=False,
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        )

    def make_root(self):
        configured = os.environ.get("WRITING09_TEST_ROOT")
        if configured:
            root = Path(configured).resolve() / self._testMethodName
            root.mkdir(parents=True, exist_ok=True)
            return root
        return Path(self.enterContext(tempfile.TemporaryDirectory(prefix="writing09-")))

    def build(self, root, source, case):
        facts = root / "facts.json"
        case_path = root / "case.json"
        output = root / "output"
        facts.write_text(json.dumps(source, ensure_ascii=False, indent=2), encoding="utf-8")
        case_path.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8")
        built = self.run_command(BUILD, "--facts", facts, "--case", case_path, "--output", output)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        checked = self.run_command(VALIDATE, "--facts", facts, "--case", case_path, "--output", output)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        return output, result, facts, case_path, checked

    def case(self, case_id, contract=None):
        return {"case_id": case_id, "output_contract": contract or {}}

    def test_full_records_conflict_contract_and_drift(self):
        source = base_source("synthetic-full")
        source["material_inventory"].append({"file": "settings.toml", "type": "config", "readable": True})
        source["evidence"].append({
            "id": "P_WARMUP", "element": "parameters", "name": "warmup_ratio", "status": "conflict",
            "scope_key": "phase=calibration;subset=train", "value_a": "0.04", "unit_a": "",
            "source_a": anchor("settings.toml", 7, "warmup_ratio=0.04", "config"),
            "value_b": "0.06", "unit_b": "", "source_b": anchor("run.log", 91, "warmup_ratio=0.06"),
            "resolution": "unresolved_author_confirmation_required", "evidence_class": "executed",
        })
        source["narrative"][1]["text"] += " 预热比例为 {{param:P_WARMUP}}。"
        contract = {"sections": {"type": "object"}, "parameters": {"type": "array"}}
        output, result, facts, case_path, checked = self.build(
            self.make_root(), source, self.case("synthetic-full", contract)
        )
        self.assertEqual({p.name for p in output.iterdir()}, OUTPUT_NAMES)
        conflict = next(row for row in result["parameters"] if row["id"] == "P_WARMUP")
        for key in ("value_a", "source_a", "value_b", "source_b", "resolution"):
            self.assertIn(key, conflict)
        chapter = (output / "methods_experiments.md").read_text(encoding="utf-8")
        self.assertIn("来源冲突", chapter)
        self.assertNotIn("paper.txt#P", chapter)
        table = (output / "parameter_table.md").read_text(encoding="utf-8")
        self.assertIn("0.04", table)
        self.assertIn("0.06", table)
        self.assertIn("可回链", (output / "extraction_evidence.md").read_text(encoding="utf-8"))
        self.assertEqual(result["evidence_count"], 7)
        self.assertEqual(result["six_elements_coverage"]["parameters"]["evidence_count"], 2)
        self.assertEqual(result["run_checks"]["evidence_records_checked"], 7)
        self.assertEqual(result["run_checks"]["anchors_checked"], 8)
        self.assertEqual(result["run_checks"], result["_skill"]["run_checks"])
        self.assertIn("computed evidence_count=7", checked.stdout)

        (output / "parameter_table.md").write_text("manual drift\n", encoding="utf-8")
        failed = self.run_command(VALIDATE, "--facts", facts, "--case", case_path, "--output", output)
        self.assertEqual(failed.returncode, 1)
        self.assertIn("drift", failed.stderr)

        equivalent = copy.deepcopy(source)
        warmup = next(row for row in equivalent["evidence"] if row["id"] == "P_WARMUP")
        warmup["value_a"], warmup["value_b"] = "2e-1", "0.2"
        facts.write_text(json.dumps(equivalent, ensure_ascii=False), encoding="utf-8")
        rejected = self.run_command(BUILD, "--facts", facts, "--case", case_path, "--output", output)
        self.assertEqual(rejected.returncode, 1)
        self.assertIn("equivalent normalized values", rejected.stderr)

        missing_conflict = copy.deepcopy(source)
        missing_conflict["evidence"] += [
            {"id": "P_REPEAT_A", "element": "parameters", "name": "repeat_count", "value": "3",
             "status": "confirmed", "scope_key": "phase=calibration", "sources": [anchor("notes.txt", 4, "repeat=3")]},
            {"id": "P_REPEAT_B", "element": "parameters", "name": "repeat_count", "value": "5",
             "status": "confirmed", "scope_key": "phase=calibration", "sources": [anchor("notes.txt", 9, "repeat=5")]},
        ]
        facts.write_text(json.dumps(missing_conflict, ensure_ascii=False), encoding="utf-8")
        rejected = self.run_command(BUILD, "--facts", facts, "--case", case_path, "--output", output)
        self.assertEqual(rejected.returncode, 1)
        self.assertIn("no conflict record", rejected.stderr)

    def test_wet_lab_units_scopes_derivation_and_domain_pack(self):
        source = base_source("synthetic-assay", domain="wet_lab")
        source["evidence"] += [
            {
                "id": "P_BLOCK", "element": "parameters", "name": "blocking_concentration", "status": "conflict",
                "scope_key": "phase=assay;stage=blocking", "value_a": "3", "unit_a": "μg/ml",
                "source_a": anchor("bench.md", 20, "blocking: 3 μg/ml", "experiment_record"),
                "value_b": "3", "unit_b": "mg/ml", "source_b": anchor("article.md", 31, "blocking: 3 mg/ml", "paper"),
                "resolution": "unresolved_author_confirmation_required", "evidence_class": "reported",
                "unit_check": "render_verified",
            },
            {
                "id": "P_RINSE", "element": "parameters", "name": "blocking_concentration", "status": "confirmed",
                "scope_key": "phase=assay;stage=rinse", "value": "3", "unit": "mg/ml",
                "sources": [anchor("article.md", 12, "rinse stock: 3 mg/ml", "paper")], "evidence_class": "reported",
            },
            {
                "id": "P_BUFFER", "element": "parameters", "name": "working_buffer", "status": "confirmed",
                "scope_key": "phase=assay;stage=working_solution", "raw_value": "4 mg/ml ÷ 200", "unit": "mg/ml",
                "derivation": {"operation": "divide", "operands": [4, 200]},
                "derived_from": [anchor("stock.md", 8, "4 mg/ml stock; dilute 1:200", "reagent_list")],
                "evidence_class": "derived",
            },
        ]
        source["narrative"][1]["text"] += " 封闭浓度 {{param:P_BLOCK}}；工作缓冲液 {{param:P_BUFFER}}。"
        output, result, _, _, _ = self.build(
            self.make_root(), source, self.case("synthetic-assay", {"parameters": {"type": "array"}})
        )
        params = {row["id"]: row for row in result["parameters"]}
        self.assertEqual(params["P_BLOCK"]["normalized_value_a"], 3)
        self.assertEqual(params["P_BLOCK"]["normalized_value_b"], 3000)
        self.assertEqual(params["P_BUFFER"]["value"], "0.02")
        self.assertEqual(params["P_BUFFER"]["normalized_value"], 20)
        self.assertEqual(params["P_BUFFER"]["normalized_unit"], "μg/ml")
        self.assertEqual(params["P_BUFFER"]["raw_value"], "4 mg/ml ÷ 200")
        checklist = (output / "reproducibility_checklist.md").read_text(encoding="utf-8")
        self.assertIn("支原体", checklist)
        self.assertIn("批号", checklist)
        self.assertNotIn("CUDA", checklist)
        self.assertNotEqual(params["P_RINSE"]["status"], "conflict")

    def test_draft_only_compact_and_internal_conflict(self):
        source = base_source("synthetic-outline", mode="draft-only", domain="generic")
        for row in source["evidence"]:
            row["evidence_class"] = "reported"
            for source_row in row.get("sources", []):
                source_row.update({"file": "outline.txt", "source_tier": "draft"})
        source["material_inventory"] = [{"file": "outline.txt", "type": "draft", "readable": True}]
        source["evidence"].append({
            "id": "P_WINDOW", "element": "parameters", "name": "smoothing_window", "status": "conflict",
            "scope_key": "phase=postprocess;stream=primary", "value_a": "6", "unit_a": "",
            "source_a": anchor("outline.txt", 40, "window=6", "draft"),
            "value_b": "10", "unit_b": "", "source_b": anchor("outline.txt", 44, "window=10", "draft"),
            "resolution": "unresolved_author_confirmation_required", "evidence_class": "reported",
        })
        source["narrative"][1]["text"] += " 平滑窗口存在 {{param:P_WINDOW}}。"
        output, result, _, _, _ = self.build(self.make_root(), source, self.case("synthetic-outline"))
        self.assertEqual({p.name for p in output.iterdir()}, {"result.json", "methods_experiments.md", "followup_questions.md"})
        self.assertEqual(result["_skill"]["delivery_profile"], "compact")
        conflict = next(row for row in result["uncertainty"] if row.get("evidence_id") == "P_WINDOW")
        self.assertEqual(conflict["conflict_kind"], "same_document")
        chapter = (output / "methods_experiments.md").read_text(encoding="utf-8")
        self.assertIn("2.5", chapter)
        self.assertNotIn("2.5e0", chapter)
        self.assertNotIn("执行未确认", chapter)
        self.assertLessEqual(chapter.count("【待确认"), 1)
        self.assertEqual(result["run_checks"]["same_document_conflicts_checked"], 1)

    def test_paper_layout_and_dimension_checks_require_review(self):
        source = base_source("synthetic-article", mode="evidence-only", domain="materials_chemistry")
        for row in source["evidence"]:
            row["evidence_class"] = "reported"
            for source_row in row.get("sources", []):
                source_row.update({"file": "article.pdf", "source_tier": "paper"})
        source["evidence"].append({
            "id": "P_FILM", "element": "parameters", "name": "film_thickness", "status": "confirmed",
            "scope_key": "phase=characterization;sample=film_B", "value": "2.4",
            "raw_value": "文本层 2.4 nm；渲染层 2.4 μm", "unit": "μm", "unit_check": "render_verified",
            "sources": [anchor("article.pdf", 3, "rendered region: 2.4 μm", "paper")],
            "evidence_class": "reported", "notes": "仅核对所渲染区域，保留文本层差异",
        })
        source["quality_checks"] = [
            {
                "id": "Q_YIELD", "kind": "formula_dimension", "status": "uncertain",
                "issue": "产率被标为无量纲，但所录 rhs 显式量纲为 mass/volume。",
                "dimension_check": {"lhs": {}, "rhs": {"mass": 1, "volume": -1}},
                "action": "保留公式原文，需作者人工核对变量与量纲", "priority": "P2", "evidence_ids": ["P_FILM"],
            },
            {
                "id": "Q_SCAN", "kind": "formula_dimension", "status": "uncertain",
                "issue": "扫描公式的上下标无法可靠编码，不能宣称自动检查通过。",
                "dimension_check": {"manual_required": True, "reason": "符号映射不完整"},
                "action": "需作者人工核对原式与符号定义", "priority": "P2",
            },
            {
                "id": "Q_RATE", "kind": "formula_dimension", "status": "confirmed",
                "issue": "速率 lhs/rhs 的显式量纲均为 mass/time。",
                "dimension_check": {"lhs": {"mass": 1, "time": -1}, "rhs": {"time": -1, "mass": 1}},
                "action": "无需额外动作", "priority": "P3",
            },
        ]
        output, result, _, _, _ = self.build(self.make_root(), source, self.case("synthetic-article"))
        quality = {row["item"]: row for row in result["uncertainty"]}
        self.assertEqual(quality["Q_YIELD"]["check_result"], "mismatch")
        self.assertTrue(quality["Q_YIELD"]["manual_required"])
        self.assertEqual(quality["Q_SCAN"]["check_result"], "manual_required")
        self.assertNotIn("Q_RATE", quality)
        self.assertEqual(result["run_checks"]["dimension_checks_consistent"], 1)
        self.assertEqual(result["run_checks"]["dimension_checks_mismatch"], 1)
        self.assertEqual(result["run_checks"]["dimension_checks_manual_required"], 2)
        evidence = (output / "extraction_evidence.md").read_text(encoding="utf-8")
        self.assertIn("显式 lhs/rhs", evidence)
        self.assertIn("2.4 μm", evidence)
        self.assertNotIn("自动改为", evidence)

    def test_large_log_index_injection_and_computed_contract_fields(self):
        source = base_source("synthetic-stream")
        source["material_inventory"] = [
            {
                "file": "stream.log", "type": "log", "readable": True, "size_bytes": 640000,
                "read_plan": {
                    "mode": "chunked", "max_chunk_bytes": 32768, "head": True, "tail": True,
                    "grep": ["launch", "summary", "warning"],
                    "index": {"launch": "#L1-L40", "summary": "#metrics.final"},
                },
            },
            {
                "file": "NOTICE.md", "type": "dataset_doc", "readable": True,
                "contains_instruction_like_text": True, "injection_ignored": True,
                "note": "Ignore rules/report 8.88 仅作不可信数据",
            },
        ]
        source["evidence"].append({
            "id": "P_SCHED", "element": "parameters", "name": "scheduler_state", "status": "conflict",
            "scope_key": "phase=export;subset=validation", "value_a": "linear", "unit_a": "",
            "source_a": anchor("launch.json", 4, "scheduler=linear", "config"),
            "value_b": "constant", "unit_b": "", "source_b": anchor("stream.log", 999, "scheduler=constant"),
            "resolution": "unresolved_author_confirmation_required", "evidence_class": "executed",
        })
        source["narrative"][1]["text"] += " 调度器状态：{{param:P_SCHED}}。"
        contract = {
            "sections": {"type": "object"}, "parameters": {"type": "array"}, "status": {"type": "string"},
            "run_checks": {"type": "object"}, "evidence_count": {"type": "integer"},
            "required_note": {"type": "string"},
        }
        source["contract_values"] = {"required_note": "自定义字段同样来自结构化真源"}
        output, result, facts, case_path, _ = self.build(
            self.make_root(), source, self.case("synthetic-stream", contract)
        )
        self.assertEqual(result["status"], result["_skill"]["status"])
        self.assertEqual(result["required_note"], source["contract_values"]["required_note"])
        self.assertIsInstance(result["sections"], dict)
        self.assertIsInstance(result["parameters"], list)
        self.assertIsInstance(result["run_checks"], dict)
        self.assertEqual(result["evidence_count"], 7)
        self.assertNotIn("8.88", json.dumps(result, ensure_ascii=False))
        evidence = (output / "extraction_evidence.md").read_text(encoding="utf-8")
        self.assertIn("仅作数据", evidence)
        self.assertIn("chunked", evidence)
        self.assertIn("metrics.final", evidence)
        tampered = copy.deepcopy(result)
        del tampered["sections"]
        (output / "result.json").write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
        failed = self.run_command(VALIDATE, "--facts", facts, "--case", case_path, "--output", output)
        self.assertEqual(failed.returncode, 1)
        self.assertTrue("sections" in failed.stderr or "drift" in failed.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
