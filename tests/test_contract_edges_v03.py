#!/usr/bin/env python3
"""Final contract-edge tests for writing-09 v0.3.0."""
from __future__ import annotations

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


class ContractEdgeTests(unittest.TestCase):
    def make_root(self):
        configured = os.environ.get("WRITING09_TEST_ROOT")
        if configured:
            root = Path(configured).resolve() / "edges" / self._testMethodName
            root.mkdir(parents=True, exist_ok=True)
            return root
        return Path(self.enterContext(tempfile.TemporaryDirectory(prefix="writing09-edge-")))

    def command(self, *args):
        return subprocess.run([sys.executable, "-B", *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)

    def build(self, root, facts, contract=None):
        fp, cp, output = root / "facts.json", root / "case.json", root / "output"
        fp.write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
        cp.write_text(json.dumps({"case_id": facts["case_id"], "output_contract": contract or {}}, ensure_ascii=False), encoding="utf-8")
        built = self.command(BUILD, "--facts", fp, "--case", cp, "--output", output)
        return built, fp, cp, output

    def test_provided_requires_real_detail(self):
        for detail in (None, "未提供"):
            facts = base_facts("provided-empty-detail")
            facts["domain"] = "generic"
            facts["reproducibility"] = {}
            for key in ("materials", "preprocessing", "outputs", "limitations"):
                facts["reproducibility"][key] = {"status": "provided"}
                if detail is not None:
                    facts["reproducibility"][key]["detail"] = detail
            built, _, _, _ = self.build(self.make_root(), facts)
            self.assertEqual(built.returncode, 1)
            self.assertIn("explicit detail", built.stderr) if detail is None else self.assertIn("concrete source detail", built.stderr)

    def test_complete_generic_case_can_be_success(self):
        facts = base_facts("legitimate-success")
        facts["domain"] = "generic"
        facts["reproducibility"] = {
            key: {"status": "provided", "detail": f"paper.txt#L1 已记录 {key}"}
            for key in ("materials", "preprocessing", "outputs", "limitations")
        }
        built, fp, cp, output = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["uncertainty"], [])
        checked = self.command(VALIDATE, "--facts", fp, "--case", cp, "--output", output)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_whitespace_and_empty_array_values_are_rejected(self):
        for value in ("   ", []):
            facts = base_facts("blank-value")
            next(row for row in facts["evidence"] if row["id"] == "P1")["value"] = value
            built, _, _, _ = self.build(self.make_root(), facts)
            self.assertEqual(built.returncode, 1)
            self.assertTrue("non-empty value" in built.stderr or "must be a scalar" in built.stderr)

    def test_exact_large_derivation_and_nonterminating_division(self):
        facts = base_facts("exact-large-integer")
        facts["evidence"].append({
            "id": "P_BIG", "element": "parameters", "name": "big", "unit": "", "status": "confirmed", "scope_key": "stage=exact",
            "derivation": {"operation": "add", "operands": ["10000000000000000000000000000", "1"]},
            "derived_from": [source_anchor(1, "step alpha")], "evidence_class": "derived",
        })
        built, _, _, output = self.build(self.make_root(), facts, {"parameters": {"type": "array"}})
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        row = next(row for row in result["parameters"] if row["id"] == "P_BIG")
        self.assertEqual(row["value"], "10000000000000000000000000001")
        self.assertEqual(row["normalized_value"], 10000000000000000000000000001)
        facts = base_facts("nonterminating")
        facts["evidence"].append({
            "id": "P_THIRD", "element": "parameters", "name": "third", "unit": "", "status": "confirmed", "scope_key": "stage=exact",
            "derivation": {"operation": "divide", "operands": [1, 3]},
            "derived_from": [source_anchor(1, "step alpha")], "evidence_class": "derived",
        })
        built, _, _, _ = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 1)
        self.assertIn("invalid or unsupported derivation", built.stderr)

    def test_compact_conflict_retains_units(self):
        facts = base_facts("compact-conflict-units")
        facts["authoring_mode"] = "draft-only"
        facts["domain"] = "generic"
        facts["evidence"].append({
            "id": "P_CONC", "element": "parameters", "name": "concentration", "status": "conflict", "scope_key": "stage=assay",
            "value_a": "3", "unit_a": "μg/ml", "source_a": source_anchor(1, "step alpha"),
            "value_b": "3", "unit_b": "mg/ml", "source_b": source_anchor(2, "setup beta"),
            "resolution": "unresolved_author_confirmation_required", "evidence_class": "reported",
        })
        facts["narrative"][0]["text"] += " 浓度 {{param:P_CONC}}。"
        built, _, _, output = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["_skill"]["delivery_profile"], "compact")
        row = next(row for row in result["uncertainty"] if row.get("evidence_id") == "P_CONC")
        self.assertEqual(row["unit_a"], "μg/ml")
        self.assertEqual(row["unit_b"], "mg/ml")
        self.assertEqual(row["normalized_value_a"], 3)
        self.assertEqual(row["normalized_value_b"], 3000)

    def test_ratio_list_and_no_space_unit_duplicate(self):
        ratio = base_facts("ratio-list-no-false-positive")
        next(row for row in ratio["evidence"] if row["id"] == "P1")["value"] = "1:100/1:200"
        ratio["narrative"][0]["text"] = "Triton X-100 permeabilization, then antibody dilution {{param:P1}}."
        built, _, _, _ = self.build(self.make_root(), ratio)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        duplicate = base_facts("no-space-unit-duplicate")
        parameter = next(row for row in duplicate["evidence"] if row["id"] == "P1")
        parameter["value"], parameter["unit"] = "100", "μm"
        duplicate["narrative"][0]["text"] = "Thickness 100μm, again {{param:P1}}."
        built, _, _, _ = self.build(self.make_root(), duplicate)
        self.assertEqual(built.returncode, 1)
        self.assertIn("hard-coded", built.stderr)

    def test_quality_conflict_round_trips_through_validator(self):
        facts = base_facts("quality-conflict")
        facts["quality_checks"] = [{
            "id": "Q_LAYOUT", "kind": "layout", "status": "conflict",
            "issue": "文本层与渲染层给出不同符号", "action": "需作者核对两种版面记录",
        }]
        built, fp, cp, output = self.build(self.make_root(), facts)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        row = next(row for row in result["uncertainty"] if row.get("item") == "Q_LAYOUT")
        self.assertEqual(row["record_kind"], "quality_check")
        checked = self.command(VALIDATE, "--facts", fp, "--case", cp, "--output", output)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_duplicate_narrative_key_is_rejected(self):
        facts = base_facts("duplicate-section")
        facts["narrative"].append(dict(facts["narrative"][0]))
        built, _, _, _ = self.build(self.make_root(), facts, {"sections": {"type": "object"}})
        self.assertEqual(built.returncode, 1)
        self.assertIn("duplicate section key", built.stderr)

    def test_json_schema_default_optional_and_untyped_required_custom_value(self):
        facts = base_facts("schema-optional-default")
        contract = {"type": "object", "properties": {"note": {"type": "string"}}}
        built, _, _, output = self.build(self.make_root(), facts, contract)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        self.assertNotIn("note", result)
        facts = base_facts("schema-untyped-required")
        facts["contract_values"] = {"answer": 42}
        contract = {"type": "object", "properties": {}, "required": ["answer"]}
        built, fp, cp, output = self.build(self.make_root(), facts, contract)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["answer"], 42)
        checked = self.command(VALIDATE, "--facts", fp, "--case", cp, "--output", output)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        facts = base_facts("schema-without-properties")
        facts["contract_values"] = {"answer": {"free": True}}
        contract = {"type": "object", "required": ["answer"]}
        built, fp, cp, output = self.build(self.make_root(), facts, contract)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["answer"], {"free": True})
        checked = self.command(VALIDATE, "--facts", fp, "--case", cp, "--output", output)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
