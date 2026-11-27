#!/usr/bin/env python3
"""Regression probes for writing-09 v0.3.0; standard library only."""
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


def source_anchor(line=1, quote="step alpha", file="paper.txt", tier="paper"):
    return {"file": file, "location": f"#L{line}", "quote": quote, "source_tier": tier}


def base_facts(case_id="regression"):
    return {
        "case_id": case_id,
        "authoring_mode": "evidence-only",
        "domain": "ml",
        "narrative": [{
            "key": "methods", "title": "方法",
            "text": "流程{{cite:S1}}；设置{{cite:S2}}；学习率 {{param:P1}}；数据{{cite:S3}}；对照{{cite:S4}}；复现{{cite:S5}}。",
        }],
        "material_inventory": [{"file": "paper.txt", "type": "paper", "readable": True, "size_bytes": 100}],
        "evidence": [
            {"id": "S1", "element": "steps", "statement": "步骤", "status": "confirmed", "scope_key": "phase=train", "sources": [source_anchor(1, "step alpha")], "evidence_class": "reported"},
            {"id": "S2", "element": "setup", "statement": "环境", "status": "confirmed", "scope_key": "phase=train", "sources": [source_anchor(2, "setup beta")], "evidence_class": "reported"},
            {"id": "P1", "element": "parameters", "name": "learning_rate", "value": "0.001", "unit": "", "status": "confirmed", "scope_key": "phase=train", "sources": [source_anchor(3, "lr=0.001")], "evidence_class": "reported"},
            {"id": "S3", "element": "dataset", "statement": "数据", "status": "confirmed", "scope_key": "subset=train", "sources": [source_anchor(4, "dataset demo")], "evidence_class": "reported"},
            {"id": "S4", "element": "comparison", "statement": "对照", "status": "confirmed", "scope_key": "phase=eval", "sources": [source_anchor(5, "baseline X")], "evidence_class": "reported"},
            {"id": "S5", "element": "reproducibility", "statement": "入口", "status": "confirmed", "scope_key": "phase=reproduce", "sources": [source_anchor(6, "command run")], "evidence_class": "reported"},
        ],
    }


class RegressionTests(unittest.TestCase):
    maxDiff = None

    def make_root(self):
        configured = os.environ.get("WRITING09_TEST_ROOT")
        if configured:
            root = Path(configured).resolve() / "v03" / self._testMethodName
            root.mkdir(parents=True, exist_ok=True)
            return root
        return Path(self.enterContext(tempfile.TemporaryDirectory(prefix="writing09-v03-")))

    def command(self, *args, isolated=False):
        executable = [sys.executable]
        if isolated:
            executable.append("-I")
        executable.append("-B")
        return subprocess.run(
            [*executable, *map(str, args)], text=True, capture_output=True, check=False,
            encoding="utf-8", errors="replace", env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        )

    def prepare(self, root, facts, contract=None):
        facts_path = root / "facts.json"
        case_path = root / "case.json"
        facts_path.write_text(json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8")
        case_path.write_text(json.dumps({"case_id": facts["case_id"], "output_contract": contract or {}}, ensure_ascii=False), encoding="utf-8")
        return facts_path, case_path, root / "output"

    def build(self, root, facts, contract=None, materials=None):
        facts_path, case_path, output = self.prepare(root, facts, contract)
        args = [BUILD, "--facts", facts_path, "--case", case_path, "--output", output]
        if materials is not None:
            args += ["--materials", materials]
        return self.command(*args), facts_path, case_path, output

    def validate(self, facts_path, case_path, output, materials=None, facts=True, isolated=False):
        args = [VALIDATE, "--case", case_path, "--output", output]
        if facts:
            args += ["--facts", facts_path]
        if materials is not None:
            args += ["--materials", materials]
        return self.command(*args, isolated=isolated)

    def write_default_material(self, root):
        materials = root / "materials"
        materials.mkdir(exist_ok=True)
        (materials / "paper.txt").write_text(
            "step alpha\nsetup beta\nlr=0.001\ndataset demo\nbaseline X\ncommand run\nSGD\nAdam\n",
            encoding="utf-8",
        )
        return materials

    def test_anchor_content_line_page_json_pointer_and_field(self):
        root = self.make_root()
        materials = self.write_default_material(root)
        (materials / "pages.txt").write_text("page zero\fsetup beta on page two\fpage three", encoding="utf-8")
        (materials / "config.json").write_text(json.dumps({
            "training": {"lr": 0.001}, "dataset": {"name": "dataset demo"},
        }), encoding="utf-8")
        facts = base_facts("anchors-valid")
        by_id = {row["id"]: row for row in facts["evidence"]}
        by_id["S2"]["sources"] = [{"file": "pages.txt", "location": "#P2", "quote": "setup beta on page two", "source_tier": "config"}]
        by_id["P1"]["sources"] = [{"file": "config.json", "location": "#/training/lr", "quote": "0.001", "source_tier": "config"}]
        by_id["S3"]["sources"] = [{"file": "config.json", "location": "#dataset.name", "quote": "dataset demo", "source_tier": "dataset_doc"}]
        built, fp, cp, output = self.build(root, facts, materials=materials)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        checked = self.validate(fp, cp, output, materials=materials, isolated=True)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["run_checks"]["anchor_verification"], "passed")
        self.assertEqual(result["run_checks"]["anchors_content_verified"], 6)
        self.assertIn("all 6 evidence anchors verified", checked.stdout)

    def test_forged_line_anchor_and_quote_are_rejected(self):
        for label, location, quote in (("out-of-range", "#L9999", "step alpha"), ("wrong-quote", "#L1", "invented 0.987")):
            with self.subTest(label=label):
                root = self.make_root() / label
                root.mkdir(parents=True, exist_ok=True)
                materials = self.write_default_material(root)
                facts = base_facts("anchor-invalid-" + label)
                facts["evidence"][0]["sources"] = [source_anchor(1, quote)]
                facts["evidence"][0]["sources"][0]["location"] = location
                built, _, _, _ = self.build(root, facts, materials=materials)
                self.assertEqual(built.returncode, 1)
                self.assertTrue("line anchor" in built.stderr or "verbatim substring" in built.stderr)
        root = self.make_root() / "without-materials"
        root.mkdir(parents=True, exist_ok=True)
        facts = base_facts("anchor-format-only")
        facts["evidence"][0]["sources"] = [source_anchor(9999, "not present")]
        built, fp, cp, output = self.build(root, facts)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        self.assertIn("anchor_content=not_run", built.stdout)
        checked = self.validate(fp, cp, output)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn("anchor content NOT verified", checked.stdout)

    def test_materials_requires_facts_and_result_only_message_is_honest(self):
        root = self.make_root()
        built, fp, cp, output = self.build(root, base_facts("messages"))
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        shallow = self.validate(fp, cp, output, facts=False, isolated=True)
        self.assertEqual(shallow.returncode, 0, shallow.stdout + shallow.stderr)
        self.assertIn("result-only", shallow.stdout)
        self.assertIn("anchor content NOT verified", shallow.stdout)
        invalid = self.validate(fp, cp, output, materials=root, facts=False)
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("requires --facts", invalid.stderr)

    def test_declared_success_and_duplicate_literal_are_forbidden(self):
        facts = base_facts("status-forbidden")
        facts["status"] = "success"
        built, _, _, _ = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 1)
        self.assertIn("facts.status is forbidden", built.stderr)
        facts = base_facts("duplicate-literal")
        facts["narrative"][0]["text"] = "学习率为 0.001{{param:P1}}，流程见{{cite:S1}}。"
        built, _, _, _ = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 1)
        self.assertIn("hard-coded beside its token", built.stderr)
        listed = base_facts("duplicate-list")
        parameter = next(row for row in listed["evidence"] if row["id"] == "P1")
        parameter["value"] = "5e-5/4e-5/3e-5"
        listed["narrative"][0]["text"] = "候选学习率为 5e-5/4e-5/3e-5，即 {{param:P1}}。"
        built, _, _, _ = self.build(self.make_root(), listed)
        self.assertEqual(built.returncode, 1)
        self.assertIn("hard-coded beside its token", built.stderr)

    def test_success_tampering_is_rejected_even_without_facts(self):
        root = self.make_root()
        facts = base_facts("status-tamper")
        facts["evidence"].append({
            "id": "P_CONFLICT", "element": "parameters", "name": "optimizer", "status": "conflict", "scope_key": "phase=train",
            "value_a": "SGD", "unit_a": "", "source_a": source_anchor(7, "SGD"),
            "value_b": "Adam", "unit_b": "", "source_b": source_anchor(8, "Adam"),
            "resolution": "unresolved_author_confirmation_required", "evidence_class": "reported",
        })
        built, fp, cp, output = self.build(root, facts)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "partial")
        result["status"] = result["_skill"]["status"] = "success"
        (output / "result.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        checked = self.validate(fp, cp, output, facts=False)
        self.assertEqual(checked.returncode, 1)
        self.assertIn("success cannot coexist", checked.stderr)

    def test_text_conflicts_and_unicode_text_equivalence(self):
        facts = base_facts("text-conflict")
        for rid, value, line in (("P_SGD", "SGD", 7), ("P_ADAM", "Adam", 8)):
            facts["evidence"].append({
                "id": rid, "element": "parameters", "name": "optimizer", "value": value, "unit": "",
                "status": "confirmed", "scope_key": "phase=train", "sources": [source_anchor(line, value)], "evidence_class": "reported",
            })
        built, _, _, _ = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 1)
        self.assertIn("different normalized values/text", built.stderr)
        facts = base_facts("text-equivalent")
        for rid, value in (("P_TEXT_A", "ＳＧＤ"), ("P_TEXT_B", "sgd")):
            facts["evidence"].append({
                "id": rid, "element": "parameters", "name": "optimizer", "value": value, "unit": "",
                "status": "confirmed", "scope_key": "phase=train", "sources": [source_anchor(7, "SGD")], "evidence_class": "reported",
            })
        built, _, _, _ = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)

    def test_length_micro_sign_normalization_and_unmapped_units(self):
        facts = base_facts("length-equivalent")
        for rid, unit in (("P_LEN_A", "μm"), ("P_LEN_B", "µm")):
            facts["evidence"].append({
                "id": rid, "element": "parameters", "name": "pore_size", "value": "100", "unit": unit,
                "status": "confirmed", "scope_key": "stage=filter", "sources": [source_anchor(1, "step alpha")], "evidence_class": "reported",
            })
        facts["evidence"].append({
            "id": "P_UNKNOWN", "element": "parameters", "name": "distance", "value": "2", "unit": "furlong",
            "status": "confirmed", "scope_key": "stage=other", "sources": [source_anchor(1, "step alpha")], "evidence_class": "reported",
        })
        built, fp, cp, output = self.build(root=self.make_root(), facts=facts, contract={"parameters": {"type": "array"}})
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        self.assertIn("unmapped units", built.stdout)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        params = {row["id"]: row for row in result["parameters"]}
        self.assertEqual(params["P_LEN_A"]["normalized_value"], 100)
        self.assertEqual(params["P_LEN_B"]["normalized_unit"], "μm")
        self.assertEqual(result["run_checks"]["unmapped_units"], ["furlong"])
        checked = self.validate(fp, cp, output)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_derivation_mismatch_is_rejected_and_match_is_retained(self):
        mismatch = base_facts("derivation-mismatch")
        mismatch["evidence"].append({
            "id": "P_DERIVED", "element": "parameters", "name": "working", "value": "0.03", "raw_value": "0.03 mg/ml", "unit": "mg/ml",
            "derivation": {"operation": "divide", "operands": [4, 200]}, "status": "confirmed", "scope_key": "stage=working",
            "derived_from": [source_anchor(1, "step alpha")], "evidence_class": "derived",
        })
        built, _, _, _ = self.build(self.make_root(), mismatch)
        self.assertEqual(built.returncode, 1)
        self.assertIn("differs from derived value", built.stderr)
        matching = copy.deepcopy(mismatch)
        matching["case_id"] = "derivation-match"
        row = next(item for item in matching["evidence"] if item["id"] == "P_DERIVED")
        row["value"] = "0.02"
        row["raw_value"] = "4 mg/ml ÷ 200"
        built, _, _, output = self.build(self.make_root(), matching, contract={"parameters": {"type": "array"}})
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        row = next(item for item in result["parameters"] if item["id"] == "P_DERIVED")
        self.assertEqual(row["value"], "0.02")
        self.assertEqual(row["raw_value"], "4 mg/ml ÷ 200")

    def test_compact_reproducibility_contract_upgrades_standard(self):
        facts = base_facts("compact-repro")
        facts["authoring_mode"] = "draft-only"
        facts["domain"] = "generic"
        for row in facts["evidence"]:
            row["evidence_class"] = "reported"
            for anchor in row.get("sources", []):
                anchor["source_tier"] = "draft"
        built, fp, cp, output = self.build(self.make_root(), facts, contract={"reproducibility": {"type": "array"}})
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["_skill"]["delivery_profile"], "standard")
        self.assertTrue(result["reproducibility"])
        self.assertTrue((output / "reproducibility_checklist.md").is_file())
        checked = self.validate(fp, cp, output)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_domain_packs_and_not_applicable_do_not_create_false_gaps(self):
        ml = base_facts("domain-ml")
        built, _, _, output = self.build(self.make_root(), ml, contract={"reproducibility": {"type": "array"}})
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        keys = [row["key"] for row in result["reproducibility"]]
        self.assertEqual(keys[0], "code_commit")
        self.assertNotIn("repeats", keys)
        clinical = base_facts("domain-secondary")
        clinical["domain"] = "clinical_behavior"
        clinical["reproducibility"] = {
            "randomization": {"status": "not_applicable", "detail": "二次研究不实施原始试验随机化"},
            "ethics": {"status": "not_applicable", "detail": "本综述不直接招募受试者"},
        }
        built, _, _, output = self.build(self.make_root(), clinical, contract={"reproducibility": {"type": "array"}})
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        randomization = next(row for row in result["reproducibility"] if row["key"] == "randomization")
        self.assertEqual(randomization["status"], "不适用")
        followups = (output / "followup_questions.md").read_text(encoding="utf-8")
        self.assertNotIn("随机化序列生成", followups)
        wet = base_facts("domain-wet")
        wet["domain"] = "wet_lab"
        built, _, _, output = self.build(self.make_root(), wet, contract={"reproducibility": {"type": "array"}})
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        self.assertIn("repeats", [row["key"] for row in result["reproducibility"]])

    def test_presentation_conflict_units_ranges_and_followup_language(self):
        facts = base_facts("presentation")
        additions = [
            {"id": "P_IMG", "name": "held_out_images", "value": "25000", "unit": "images", "scope_key": "subset=minival"},
            {"id": "P_DB", "name": "databases", "value": "6", "unit": "databases", "scope_key": "stage=search"},
            {"id": "P_SMALL", "name": "fine_tune_lr", "value": "5e-5", "unit": "", "scope_key": "phase=finetune"},
            {"id": "P_RANGE", "name": "thickness", "value": "100–300", "unit": "μm", "scope_key": "stage=film"},
        ]
        for row in additions:
            row.update({"element": "parameters", "status": "confirmed", "sources": [source_anchor(1, "step alpha")], "evidence_class": "reported"})
            facts["evidence"].append(row)
        facts["evidence"].append({
            "id": "P_SOLID", "element": "parameters", "name": "solid", "status": "conflict", "scope_key": "stage=synthesis",
            "value_a": "30", "unit_a": "%", "source_a": source_anchor(1, "step alpha"),
            "value_b": "25", "unit_b": "%", "source_b": source_anchor(2, "setup beta"),
            "resolution": "unresolved_author_confirmation_required", "evidence_class": "reported",
        })
        facts["evidence"].append({
            "id": "P_MISSING", "element": "parameters", "name": "seed", "status": "missing", "scope_key": "phase=train", "evidence_class": "reported",
        })
        facts["narrative"][0]["text"] = (
            "留出 {{param:P_IMG}} 张图像；检索 {{param:P_DB}} 个数据库；微调学习率 {{param:P_SMALL}}；"
            "厚度 {{param:P_RANGE}}；固体含量 {{param:P_SOLID}}。"
        )
        built, _, _, output = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        chapter = (output / "methods_experiments.md").read_text(encoding="utf-8")
        self.assertIn("25,000 张图像", chapter)
        self.assertIn("6 个数据库", chapter)
        self.assertIn("0.00005", chapter)
        self.assertNotIn("images", chapter)
        self.assertNotIn("databases", chapter)
        self.assertNotIn("paper.txt#", chapter)
        table = (output / "parameter_table.md").read_text(encoding="utf-8")
        self.assertIn("A：30%；B：25%", table)
        self.assertIn("区间：100–300 μm", table)
        followups = (output / "followup_questions.md").read_text(encoding="utf-8")
        self.assertIn("（缺失）", followups)
        self.assertNotIn("（missing）", followups)

    def test_adjacent_but_distinct_semicolon_clause_is_not_duplicate(self):
        facts = base_facts("semicolon-not-duplicate")
        facts["narrative"][0]["text"] = "TGA 以 {{param:P1}} 记录测试值；DSC 以 0.001 记录另一独立条件。"
        built, _, _, _ = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
