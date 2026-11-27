#!/usr/bin/env python3
"""Second-pass hardening tests for v0.3.0, derived from independent review."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_regressions_v03 import base_facts, source_anchor

SKILL = Path(__file__).resolve().parents[1]
BUILD = SKILL / "scripts" / "build_result.py"
VALIDATE = SKILL / "scripts" / "validate.py"


class HardeningTests(unittest.TestCase):
    maxDiff = None

    def make_root(self):
        configured = os.environ.get("WRITING09_TEST_ROOT")
        if configured:
            root = Path(configured).resolve() / "hardening" / self._testMethodName
            root.mkdir(parents=True, exist_ok=True)
            return root
        return Path(self.enterContext(tempfile.TemporaryDirectory(prefix="writing09-hard-")))

    def command(self, *args):
        return subprocess.run([sys.executable, "-B", *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)

    def prepare(self, root, facts, contract=None):
        fp, cp, output = root / "facts.json", root / "case.json", root / "output"
        fp.write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
        cp.write_text(json.dumps({"case_id": facts["case_id"], "output_contract": contract or {}}, ensure_ascii=False), encoding="utf-8")
        return fp, cp, output

    def build(self, root, facts, contract=None):
        fp, cp, output = self.prepare(root, facts, contract)
        return self.command(BUILD, "--facts", fp, "--case", cp, "--output", output), fp, cp, output

    def test_confirmed_parameter_requires_value(self):
        facts = base_facts("confirmed-no-value")
        del next(row for row in facts["evidence"] if row["id"] == "P1")["value"]
        built, _, _, _ = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 1)
        self.assertIn("requires a non-empty value", built.stderr)

    def test_compact_evidence_file_contract_generates_target(self):
        facts = base_facts("compact-evidence-file")
        facts["authoring_mode"] = "draft-only"
        facts["domain"] = "generic"
        built, fp, cp, output = self.build(self.make_root(), facts, {"extraction_evidence_file": {"type": "string"}})
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["_skill"]["delivery_profile"], "standard")
        self.assertTrue((output / result["extraction_evidence_file"]).is_file())
        checked = self.command(VALIDATE, "--facts", fp, "--case", cp, "--output", output)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_json_schema_required_unknown_and_optional_empty_array(self):
        facts = base_facts("required-unknown")
        contract = {"type": "object", "properties": {}, "required": ["must_exist"]}
        built, _, _, _ = self.build(self.make_root(), facts, contract)
        self.assertEqual(built.returncode, 1)
        self.assertIn("must_exist", built.stderr)
        facts = base_facts("optional-empty")
        facts["evidence"] = [row for row in facts["evidence"] if row["id"] != "P1"]
        facts["narrative"][0]["text"] = "流程{{cite:S1}}；设置{{cite:S2}}；数据{{cite:S3}}；对照{{cite:S4}}；复现{{cite:S5}}。"
        contract = {"type": "object", "properties": {"parameters": {"type": "array"}}, "required": []}
        built, _, _, output = self.build(self.make_root(), facts, contract)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["parameters"], [])

    def test_third_value_and_boolean_conflicts_cannot_bypass(self):
        facts = base_facts("third-value")
        facts["evidence"] += [
            {"id": "P_OPT_CONFLICT", "element": "parameters", "name": "optimizer", "status": "conflict", "scope_key": "phase=train", "value_a": "SGD", "unit_a": "", "source_a": source_anchor(7, "SGD"), "value_b": "Adam", "unit_b": "", "source_b": source_anchor(8, "Adam"), "resolution": "unresolved_author_confirmation_required", "evidence_class": "reported"},
            {"id": "P_OPT_THIRD", "element": "parameters", "name": "optimizer", "value": "Nadam", "status": "confirmed", "scope_key": "phase=train", "sources": [source_anchor(1, "step alpha")], "evidence_class": "reported"},
        ]
        built, _, _, _ = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 1)
        self.assertIn("additional value", built.stderr)
        booleans = base_facts("boolean-conflict")
        for rid, value in (("P_TRUE", True), ("P_FALSE", False)):
            booleans["evidence"].append({"id": rid, "element": "parameters", "name": "shuffle", "value": value, "status": "confirmed", "scope_key": "phase=train", "sources": [source_anchor(1, "step alpha")], "evidence_class": "reported"})
        built, _, _, _ = self.build(self.make_root(), booleans)
        self.assertEqual(built.returncode, 1)
        self.assertIn("booleans", built.stderr)

    def test_uppercase_unknown_units_are_not_guessed(self):
        facts = base_facts("uppercase-units")
        for rid, unit in (("P_M", "M"), ("P_S", "S"), ("P_G", "G")):
            facts["evidence"].append({"id": rid, "element": "parameters", "name": rid, "value": "1", "unit": unit, "status": "confirmed", "scope_key": f"unit={unit}", "sources": [source_anchor(1, "step alpha")], "evidence_class": "reported"})
        built, _, _, output = self.build(self.make_root(), facts, {"parameters": {"type": "array"}})
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        params = {row["id"]: row for row in result["parameters"]}
        for rid, unit in (("P_M", "M"), ("P_S", "S"), ("P_G", "G")):
            self.assertEqual(params[rid]["normalized_unit"], unit)
            self.assertEqual(params[rid]["normalized_value"], 1)
        self.assertEqual(result["run_checks"]["unmapped_units"], ["G", "M", "S"])

    def test_computed_fields_and_conflict_single_value_are_forbidden(self):
        facts = base_facts("injected-normalized")
        parameter = next(row for row in facts["evidence"] if row["id"] == "P1")
        parameter["value"] = "SGD"
        parameter["normalized_value"] = 999
        built, _, _, _ = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 1)
        self.assertIn("computed by build_result", built.stderr)
        facts = base_facts("conflict-selected-value")
        facts["evidence"].append({"id": "P_OPT", "element": "parameters", "name": "optimizer", "status": "conflict", "scope_key": "phase=train", "value": "SGD", "value_a": "SGD", "unit_a": "", "source_a": source_anchor(7, "SGD"), "value_b": "Adam", "unit_b": "", "source_b": source_anchor(8, "Adam"), "resolution": "unresolved_author_confirmation_required", "evidence_class": "reported"})
        built, _, _, _ = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 1)
        self.assertIn("single selected value", built.stderr)
        facts = base_facts("injected-quality")
        facts["quality_checks"] = [{"id": "Q", "kind": "formula_dimension", "status": "confirmed", "issue": "x", "check_result": "consistent", "dimension_check": {"lhs": {}, "rhs": {}}, "action": "无"}]
        built, _, _, _ = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 1)
        self.assertIn("check_result is computed", built.stderr)

    def test_draft_only_repro_gaps_are_visible_and_compact_reference_exists(self):
        facts = base_facts("draft-visible-gaps")
        facts["authoring_mode"] = "draft-only"
        facts["domain"] = "generic"
        facts["evidence"].append({"id": "P_OPT", "element": "parameters", "name": "optimizer", "status": "conflict", "scope_key": "phase=train", "value_a": "SGD", "unit_a": "", "source_a": source_anchor(7, "SGD"), "value_b": "Adam", "unit_b": "", "source_b": source_anchor(8, "Adam"), "resolution": "unresolved_author_confirmation_required", "evidence_class": "reported"})
        facts["narrative"][0]["text"] += " 优化器 {{param:P_OPT}}。"
        built, _, _, output = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["_skill"]["delivery_profile"], "compact")
        self.assertTrue(any(row.get("evidence_id") == "repro:materials" for row in result["uncertainty"]))
        followups = (output / "followup_questions.md").read_text(encoding="utf-8")
        self.assertIn("对象来源", followups)
        chapter = (output / "methods_experiments.md").read_text(encoding="utf-8")
        self.assertIn("result.uncertainty", chapter)
        self.assertNotIn("见参数表", chapter)

    def test_narrative_english_boundaries_words_and_list_atoms(self):
        cases = []
        duplicate = base_facts("english-duplicate")
        duplicate["narrative"][0]["text"] = "Learning rate {{param:P1}} is 0.001."
        cases.append((duplicate, 1))
        independent = base_facts("english-independent")
        independent["narrative"][0]["text"] = "TGA uses 0.001, as recorded. DSC uses {{param:P1}}."
        cases.append((independent, 0))
        surname = base_facts("english-surname")
        next(row for row in surname["evidence"] if row["id"] == "P1")["value"] = "Adam"
        surname["narrative"][0]["text"] = "Adams 等讨论了方法，优化器 {{param:P1}}。"
        cases.append((surname, 0))
        ratio = base_facts("ratio-not-list")
        next(row for row in ratio["evidence"] if row["id"] == "P1")["value"] = "1:100"
        ratio["narrative"][0]["text"] = "Triton X-100 透化后，一抗比例 {{param:P1}}。"
        cases.append((ratio, 0))
        for case_id, literal in (("reordered-list", "4e-5/5e-5/3e-5"), ("partial-list", "5e-5")):
            listed = base_facts(case_id)
            next(row for row in listed["evidence"] if row["id"] == "P1")["value"] = "5e-5/4e-5/3e-5"
            listed["narrative"][0]["text"] = f"学习率候选 {literal}，实际为 {{{{param:P1}}}}。"
            cases.append((listed, 1))
        for facts, expected in cases:
            with self.subTest(case=facts["case_id"]):
                built, _, _, _ = self.build(self.make_root(), facts)
                self.assertEqual(built.returncode, expected, built.stdout + built.stderr)

    def test_nonfinite_underflow_and_excess_precision_are_rejected(self):
        for case_id, value in (("underflow", "1.1e-999"), ("precision", "0.123456789012345678901")):
            facts = base_facts(case_id)
            next(row for row in facts["evidence"] if row["id"] == "P1")["value"] = value
            built, _, _, _ = self.build(self.make_root(), facts)
            self.assertEqual(built.returncode, 1, built.stdout + built.stderr)
            self.assertIn("JSON number", built.stderr)
        facts = base_facts("nan-input")
        root = self.make_root()
        fp, cp, output = self.prepare(root, facts)
        fp.write_text(fp.read_text(encoding="utf-8").replace('"value": "0.001"', '"value": NaN'), encoding="utf-8")
        built = self.command(BUILD, "--facts", fp, "--case", cp, "--output", output)
        self.assertEqual(built.returncode, 1)
        self.assertIn("non-finite JSON", built.stderr)

    def test_result_only_requires_main_result(self):
        built, fp, cp, output = self.build(self.make_root(), base_facts("main-result-required"))
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        del result["main_result"]
        del result["_skill"]["main_result"]
        (output / "result.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        checked = self.command(VALIDATE, "--case", cp, "--output", output)
        self.assertEqual(checked.returncode, 1)
        self.assertIn("main_result", checked.stderr)

    def test_not_applicable_empty_reason_variants_are_rejected(self):
        for detail in (" 未提供 ", "不适用。", "N/A", "n/a"):
            facts = base_facts("na-reason")
            facts["domain"] = "clinical_behavior"
            facts["reproducibility"] = {"randomization": {"status": "not_applicable", "detail": detail}}
            built, _, _, _ = self.build(self.make_root(), facts)
            self.assertEqual(built.returncode, 1, detail)
            self.assertIn("concrete reason", built.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
