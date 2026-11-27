#!/usr/bin/env python3
"""Validate writing-09 files, anchors, states, conflict records and contract.

With --facts, validation rebuilds every expected file in memory and compares exact
UTF-8 content, so hand-edited Markdown/JSON drift is an error. Without --facts it
performs a smaller result-only audit; evidence_count recomputation requires --facts.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Isolated/embedded Python does not consistently add the script directory to
# sys.path. Load the sibling module explicitly rather than depending on the CLI
# invocation style or the caller's working directory.
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_result import (
    COMPACT_FILES, RESULT_STATES, SCHEMA_VERSION, STANDARD_FILES, STATES, ELEMENTS, SourceError,
    all_anchors, build_package, check_type, contract_type, has_symlink_component, load_json,
    normalize_contract, safe_output_file, validate_anchor,
)

EXPECTED_CONFLICT_FIELDS = ("value_a", "source_a", "value_b", "source_b", "resolution")


def validate_result(result: dict, case: dict | None, output: Path):
    errors = []
    if not isinstance(result, dict):
        return ["result.json root must be an object"]
    if not result.get("case_id"):
        errors.append("result.case_id is required")
    if result.get("status") not in RESULT_STATES:
        errors.append("result.status must be success/partial/cannot_determine/refuse")
    skill = result.get("_skill")
    if not isinstance(skill, dict):
        errors.append("result._skill is required and records canonical status/main_result/coverage")
        skill = {}
    if skill.get("status") != result.get("status"):
        errors.append("top-level status and _skill.status must be identical")
    if skill.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"result._skill.schema_version must be {SCHEMA_VERSION}")
    if not isinstance(result.get("evidence_count"), int) or result.get("evidence_count", -1) < 0:
        errors.append("result.evidence_count must be a non-negative script-computed integer")
    run_checks = result.get("run_checks")
    if not isinstance(run_checks, dict):
        errors.append("result.run_checks must be the script-computed object")
        run_checks = {}
    if skill.get("run_checks") != run_checks:
        errors.append("top-level run_checks and _skill.run_checks must be identical")
    for key in ("contract_fields_checked", "evidence_records_checked", "anchors_checked", "anchors_content_verified", "narrative_tokens_resolved", "narrative_duplicate_literals"):
        if not isinstance(run_checks.get(key), int) or run_checks.get(key, -1) < 0:
            errors.append(f"result.run_checks.{key} must be a non-negative integer")
    if run_checks.get("check_version") != SCHEMA_VERSION:
        errors.append(f"result.run_checks.check_version must be {SCHEMA_VERSION}")
    if run_checks.get("anchor_verification") not in {"passed", "not_run"}:
        errors.append("result.run_checks.anchor_verification must be passed or not_run")
    if run_checks.get("anchor_verification") == "not_run" and run_checks.get("anchors_content_verified") != 0:
        errors.append("unverified anchor audit cannot claim anchors_content_verified > 0")
    if run_checks.get("anchor_verification") == "passed" and run_checks.get("anchors_content_verified") != run_checks.get("anchors_checked"):
        errors.append("passed anchor audit must verify every evidence anchor")
    if not isinstance(run_checks.get("unmapped_units"), list) or not isinstance(run_checks.get("unmapped_unit_records"), dict):
        errors.append("result.run_checks.unmapped_units and unmapped_unit_records are required")
    for key in ("structured_facts", "contract_types", "single_source_render"):
        if run_checks.get(key) != "passed":
            errors.append(f"result.run_checks.{key} must be passed")
    for key in ("sources", "uncertainty", "change_records"):
        if not isinstance(result.get(key), list):
            errors.append(f"result.{key} must be an array")
    for index, anchor in enumerate(result.get("sources", [])):
        if isinstance(anchor, dict):
            errors.extend(validate_anchor(anchor, f"result.sources[{index}]"))
        else:
            errors.append(f"result.sources[{index}] must be an object")
    for index, item in enumerate(result.get("uncertainty", [])):
        if not isinstance(item, dict):
            errors.append(f"result.uncertainty[{index}] must be an object")
            continue
        if item.get("status") not in STATES - {"confirmed"}:
            errors.append(f"result.uncertainty[{index}] has invalid status")
        if item.get("status") == "conflict" and item.get("record_kind") != "quality_check":
            for key in EXPECTED_CONFLICT_FIELDS:
                if key not in item or item.get(key) in (None, "", {}):
                    errors.append(f"result.uncertainty[{index}] conflict requires {key}")
            if item.get("resolution") != "unresolved_author_confirmation_required":
                errors.append(f"result.uncertainty[{index}] cannot silently resolve conflict")
            for side in ("a", "b"):
                source = item.get(f"source_{side}")
                if isinstance(source, dict):
                    errors.extend(validate_anchor(source, f"result.uncertainty[{index}].source_{side}"))
    if result.get("status") == "success" and result.get("uncertainty"):
        errors.append("success cannot coexist with non-empty uncertainty")
    if result.get("status") == "success" and isinstance(result.get("reproducibility"), list):
        if any(isinstance(row, dict) and row.get("status") in {"缺口", "待确认", "missing", "uncertain"} for row in result["reproducibility"]):
            errors.append("success cannot coexist with missing/uncertain reproducibility items")
    if case is not None:
        if result.get("case_id") != case.get("case_id"):
            errors.append("result.case_id differs from case.case_id")
        try:
            contract = normalize_contract(case.get("output_contract", {}))
            for key, (spec, required) in contract.items():
                if required and key not in result:
                    errors.append(f"missing output_contract field: {key}")
                elif key in result and not check_type(result[key], contract_type(spec)):
                    errors.append(f"output_contract field {key} has wrong type; expected {contract_type(spec)}")
                elif required and key in {"parameters", "reproducibility", "extraction_evidence"} and contract_type(spec) == "array" and not result[key]:
                    errors.append(f"required output_contract field {key} cannot be an empty array")
        except SourceError as exc:
            errors.append(str(exc))
    coverage = result.get("six_elements_coverage", skill.get("six_elements_coverage"))
    if not isinstance(coverage, dict):
        errors.append("six_elements_coverage object is required")
    else:
        if set(coverage) != set(ELEMENTS):
            errors.append("six_elements_coverage must contain exactly the six writing-09 elements")
        for element, row in coverage.items():
            if not isinstance(row, dict) or not isinstance(row.get("evidence_count"), int):
                errors.append(f"coverage.{element}.evidence_count must be an integer")
            elif isinstance(row.get("evidence_ids"), list) and row["evidence_count"] != len(row["evidence_ids"]):
                errors.append(f"coverage.{element}.evidence_count differs from evidence_ids length")
        if all(isinstance(row, dict) and isinstance(row.get("evidence_count"), int) for row in coverage.values()):
            total = sum(row["evidence_count"] for row in coverage.values())
            if result.get("evidence_count") != total:
                errors.append(f"result.evidence_count={result.get('evidence_count')} differs from coverage sum={total}")
        if result.get("status") == "success" and any(not isinstance(row, dict) or not row.get("covered") for row in coverage.values()):
            errors.append("success requires all six elements to be covered")
    main_result = result.get("main_result")
    if not isinstance(main_result, dict) or not main_result:
        errors.append("result.main_result must be a non-empty object")
    elif not isinstance(skill.get("main_result"), dict) or skill.get("main_result") != main_result:
        errors.append("top-level main_result and _skill.main_result must be identical objects")
    if isinstance(main_result, dict):
        for label, relative in main_result.items():
            if not isinstance(relative, str) or Path(relative).is_absolute() or ".." in Path(relative).parts:
                errors.append(f"main_result.{label} must be a safe relative path")
            elif not safe_output_file(output, relative):
                errors.append(f"main_result.{label} points to missing file or symlink: {relative}")
    # Contract file adapters must also point to actual files, including in compact mode.
    if case is not None:
        for key in ("chapter", "methods_experiments", "parameter_table", "reproducibility_checklist", "followup_questions_file", "extraction_evidence_file"):
            if key in result:
                relative = result[key]
                if not safe_output_file(output, relative):
                    errors.append(f"contract file field {key} must point to an existing safe relative non-symlink file")
    chapter_path = output / "methods_experiments.md"
    if result.get("status") == "success" and chapter_path.is_file() and "【待确认" in chapter_path.read_text(encoding="utf-8"):
        errors.append("success cannot contain a parameter placeholder in methods_experiments.md")
    # Placeholders are legal in prose, never in machine-numeric normalized fields.
    def scan_numeric(value, path="result"):
        if isinstance(value, dict):
            for key, child in value.items():
                child_path = f"{path}.{key}"
                if key.startswith("normalized_value") and isinstance(child, str) and "待确认" in child:
                    errors.append(f"numeric placeholder in {child_path}")
                scan_numeric(child, child_path)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                scan_numeric(child, f"{path}[{index}]")
    scan_numeric(result)
    for name in ("methods_experiments.md", "parameter_table.md"):
        path = output / name
        if path.is_file() and "{{" in path.read_text(encoding="utf-8"):
            errors.append(f"unresolved structured-source token in {name}")
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate writing-09 Harbor output")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--case", default="/input/case.json", help="case.json; pass an existing path for contract validation")
    parser.add_argument("--facts", help="facts.json for exact rebuild, six-file and evidence_count validation")
    parser.add_argument("--materials", help="material root for exact anchor-content verification; requires --facts")
    args = parser.parse_args(argv)
    output = Path(args.output)
    if args.materials and not args.facts:
        print("[VALIDATE ERROR] --materials requires --facts; a subset of result.sources is not a full evidence audit", file=sys.stderr)
        return 2
    errors = []
    result = None
    case = None
    if has_symlink_component(output) or has_symlink_component(output / "result.json"):
        print("[VALIDATE ERROR] output path and result.json must not contain symlink components", file=sys.stderr)
        return 1
    try:
        result = load_json(output / "result.json")
    except (OSError, json.JSONDecodeError, SourceError) as exc:
        print(f"[VALIDATE ERROR] cannot read result.json: {exc}", file=sys.stderr)
        return 1
    try:
        case = load_json(args.case)
    except FileNotFoundError:
        if args.facts:
            errors.append(f"case file not found: {args.case}")
    except (OSError, json.JSONDecodeError, SourceError) as exc:
        errors.append(f"cannot read case.json: {exc}")
    errors.extend(validate_result(result, case, output))
    if args.facts:
        try:
            facts = load_json(args.facts)
            if case is None:
                raise SourceError("--case is required with --facts")
            package = build_package(facts, case, materials=args.materials)
            expected = set(package["files"])
            for name, text in package["files"].items():
                path = output / name
                if not path.is_file():
                    errors.append(f"missing required generated file: {name}")
                elif path.read_text(encoding="utf-8") != text:
                    errors.append(f"generated file differs from facts.json rebuild (Markdown/JSON drift): {name}")
            expected_count = sum(row["evidence_count"] for row in package["coverage"].values())
            if package["delivery_profile"] == "compact":
                for name in set(STANDARD_FILES) - set(package["files"]):
                    if (output / name).exists():
                        errors.append(f"stale standard-profile file remains in compact output: {name}")
            actual_count = sum(row.get("evidence_count", 0) for row in result.get("six_elements_coverage", {}).values())
            if expected_count != actual_count:
                errors.append(f"evidence_count mismatch: computed={expected_count}, result={actual_count}")
            print(f"[INFO] expected {len(expected)} files for {package['delivery_profile']} profile; computed evidence_count={expected_count}")
        except (OSError, json.JSONDecodeError, SourceError) as exc:
            errors.append(f"cannot rebuild from facts: {exc}")
    else:
        profile = result.get("_skill", {}).get("delivery_profile", "standard")
        expected = COMPACT_FILES if profile == "compact" else STANDARD_FILES
        for name in expected:
            if not (output / name).is_file():
                errors.append(f"missing required file: {name}")
        if profile == "compact":
            for name in set(STANDARD_FILES) - set(COMPACT_FILES):
                if (output / name).exists():
                    errors.append(f"stale standard-profile file remains in compact output: {name}")
        print("[INFO] result-only audit; pass --facts to recompute evidence_count and detect rendering drift")
    if errors:
        for error in errors:
            print(f"[ERROR] {error}", file=sys.stderr)
        print(f"[FAIL] {len(errors)} validation error(s)", file=sys.stderr)
        return 1
    if not args.facts:
        print(f"[OK] validated {output}; result-only structure and anchor FORMAT passed; anchor content NOT verified; facts rebuild NOT run")
    elif not args.materials:
        print(f"[OK] validated {output}; contract, states, files, drift and anchor FORMAT passed; anchor content NOT verified (pass --materials)")
    else:
        print(f"[OK] validated {output}; contract, states, files and drift passed; all {result['run_checks']['anchors_content_verified']} evidence anchors verified against materials")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
