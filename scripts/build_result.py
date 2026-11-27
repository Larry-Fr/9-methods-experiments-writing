#!/usr/bin/env python3
"""Build writing-09 deliverables from one structured JSON source.

Only Python's standard library is required. Narrative parameter tokens are rendered
from evidence records; Markdown and result.json are never independent sources.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import re
import sys
import unicodedata
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from urllib.parse import unquote

SCHEMA_VERSION = "0.3.0"
STATES = {"confirmed", "uncertain", "conflict", "missing"}
RESULT_STATES = {"success", "partial", "cannot_determine", "refuse"}
ELEMENTS = ("steps", "setup", "parameters", "dataset", "comparison", "reproducibility")
STANDARD_FILES = (
    "result.json",
    "methods_experiments.md",
    "parameter_table.md",
    "reproducibility_checklist.md",
    "followup_questions.md",
    "extraction_evidence.md",
)
COMPACT_FILES = ("result.json", "methods_experiments.md", "followup_questions.md")
TOKEN_RE = re.compile(r"\{\{(param|cite):([A-Za-z0-9_.:-]+)\}\}")
NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
ANCHOR_REQUIRED = ("file", "location", "quote")
LOCATION_RE = re.compile(
    r"^#(?:L\d+(?:-L?\d+)?|P\d+(?:-P?\d+)?|/[^\r\n]+|[A-Za-z_][A-Za-z0-9_.:/-]*)$"
)
DIMENSION_KINDS = {"formula_dimension", "unit_dimension"}


class SourceError(ValueError):
    """The structured source cannot be rendered safely."""


def parse_json_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value) or (value == 0 and Decimal(text) != 0) or Decimal(str(value)) != Decimal(text):
        raise SourceError(f"JSON numeric literal loses precision or is non-finite: {text}; use a decimal string for exact source values")
    return value


def reject_json_constant(text: str):
    raise SourceError(f"non-finite JSON constant is forbidden: {text}")


def load_json(path: str | Path) -> dict:
    with Path(path).open("r", encoding="utf-8-sig") as handle:
        value = json.load(handle, parse_float=parse_json_float, parse_constant=reject_json_constant)
    if not isinstance(value, dict):
        raise SourceError(f"JSON root must be an object: {path}")
    return value


def has_content(value) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (dict, list, tuple, set)):
        return bool(value)
    return True


def decimal_value(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        if isinstance(value, float) and not math.isfinite(value):
            return None
        text = str(value)
    elif isinstance(value, str):
        text = value.strip().replace("−", "-")
    else:
        return None
    if not NUMBER_RE.fullmatch(text):
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def json_number(value: Decimal):
    if value == value.to_integral_value():
        return int(value)
    converted = float(value)
    if not math.isfinite(converted) or (converted == 0 and value != 0) or Decimal(str(converted)) != value:
        raise SourceError(f"normalized decimal cannot be represented safely as a JSON number: {value}; reduce precision explicitly in the source")
    return converted


def decimal_text(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in {"-0", ""} else text


def normalize_unit(unit) -> str:
    """Normalize typography without guessing an unknown unit's meaning."""
    text = unicodedata.normalize("NFKC", str(unit or "")).strip()
    return text.replace("µ", "μ").replace("−", "-")


# Multipliers map a value to the canonical unit. Offset units (°C) are deliberately
# not converted to kelvin: automatic scientific conversion is outside this checker.
UNIT_MAP = {
    "": ("", Decimal(1)), "—": ("", Decimal(1)), "1": ("", Decimal(1)),
    "%": ("%", Decimal(1)), "wt%": ("wt%", Decimal(1)),
    "ug/ml": ("μg/ml", Decimal(1)), "μg/ml": ("μg/ml", Decimal(1)),
    "mg/ml": ("μg/ml", Decimal(1000)), "mg/mL": ("μg/ml", Decimal(1000)),
    "g/ml": ("μg/ml", Decimal(1000000)), "g/mL": ("μg/ml", Decimal(1000000)),
    "mg/l": ("μg/ml", Decimal(1)), "mg/L": ("μg/ml", Decimal(1)),
    "g/l": ("μg/ml", Decimal(1000)), "g/L": ("μg/ml", Decimal(1000)),
    "kg": ("g", Decimal(1000)), "g": ("g", Decimal(1)),
    "mg": ("g", Decimal("0.001")), "ug": ("g", Decimal("0.000001")),
    "μg": ("g", Decimal("0.000001")),
    "l": ("ml", Decimal(1000)), "L": ("ml", Decimal(1000)),
    "ml": ("ml", Decimal(1)), "mL": ("ml", Decimal(1)),
    "ul": ("ml", Decimal("0.001")), "μl": ("ml", Decimal("0.001")),
    "μL": ("ml", Decimal("0.001")),
    "s": ("s", Decimal(1)), "ms": ("s", Decimal("0.001")),
    "min": ("s", Decimal(60)), "h": ("s", Decimal(3600)),
    "day": ("s", Decimal(86400)), "days": ("s", Decimal(86400)),
    "k": ("K", Decimal(1)), "K": ("K", Decimal(1)),
    "°c": ("°C", Decimal(1)), "°C": ("°C", Decimal(1)), "℃": ("°C", Decimal(1)),
    "m": ("μm", Decimal(1000000)), "cm": ("μm", Decimal(10000)),
    "mm": ("μm", Decimal(1000)), "um": ("μm", Decimal(1)), "μm": ("μm", Decimal(1)),
    "nm": ("μm", Decimal("0.001")), "Å": ("μm", Decimal("0.0001")),
    "angstrom": ("μm", Decimal("0.0001")),
}

# Count units are comparable only to themselves. Their Chinese display forms are
# presentational; normalized_value keeps the canonical source unit.
COUNT_UNITS = (
    "patient", "patients", "database", "databases", "image", "images",
    "rct", "rcts", "cell", "cells", "sequence", "sequences", "token", "tokens",
    "step", "steps", "epoch", "epochs", "replicate", "replicates", "study",
    "studies", "trial", "trials", "point", "points", "scan", "scans", "tpu", "tpus",
)
for _unit in COUNT_UNITS:
    UNIT_MAP[_unit] = (_unit, Decimal(1))
    UNIT_MAP[_unit.upper()] = (_unit, Decimal(1))
    UNIT_MAP[_unit.capitalize()] = (_unit, Decimal(1))
UNIT_MAP["RCTs"] = ("rcts", Decimal(1))
UNIT_MAP["TPUs"] = ("tpus", Decimal(1))

ZH_COUNT_UNITS = {
    "patient": "例", "patients": "例", "database": "个数据库", "databases": "个数据库",
    "image": "张图像", "images": "张图像", "rct": "项 RCT", "rcts": "项 RCT",
    "cell": "个细胞", "cells": "个细胞", "sequence": "条序列", "sequences": "条序列",
    "step": "步", "steps": "步", "epoch": "轮", "epochs": "轮",
    "replicate": "次重复", "replicates": "次重复", "study": "项研究", "studies": "项研究",
    "trial": "项试验", "trials": "项试验", "point": "个数据点", "points": "个数据点",
    "scan": "次扫描", "scans": "次扫描", "tpu": "个 TPU", "tpus": "个 TPU",
}
ZH_COUNTER_PREFIXES = ("例", "个", "张", "项", "条", "步", "轮", "次")


def unit_conversion(unit) -> tuple[str, Decimal, bool]:
    canonical_unit = normalize_unit(unit)
    if canonical_unit in UNIT_MAP:
        canonical, multiplier = UNIT_MAP[canonical_unit]
        return canonical, multiplier, True
    # No generic casefold fallback: M/S/G and other uppercase symbols can denote
    # different quantities. Every convertible alias must be explicitly reviewed.
    return canonical_unit, Decimal(1), False


def normalized_text(value) -> str:
    text = unicodedata.normalize("NFKC", str(value)).casefold().replace("µ", "μ")
    text = re.sub(r"\s+", "", text)
    return text.rstrip("。．.,;；:：")


def comparison_key(value, unit="", derivation=None):
    """Return a typed key for numeric, textual and boolean conflict detection."""
    if isinstance(value, bool):
        return "boolean", value
    norm = normalized(value, unit, derivation)
    if norm is not None:
        return "number", norm[1], norm[0]
    if value is None or isinstance(value, (dict, list)):
        return None
    text = normalized_text(value)
    return ("text", normalize_unit(unit), text) if text else None


def is_range_value(value) -> bool:
    return bool(re.search(r"\d\s*(?:–|—|~|～|\.\.)\s*\d", str(value or "")))


def fraction_decimal(value: Fraction) -> Decimal | None:
    """Convert an exact fraction only when its decimal expansion terminates."""
    denominator = value.denominator
    twos = 0
    fives = 0
    while denominator % 2 == 0:
        denominator //= 2
        twos += 1
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    if denominator != 1:
        return None
    scale = max(twos, fives)
    scaled = value.numerator * (2 ** (scale - twos)) * (5 ** (scale - fives))
    # The Decimal constructor is exact and does not use the arithmetic context's
    # default 28-digit precision.
    return Decimal(f"{scaled}e-{scale}")


def derive(derivation) -> Decimal | None:
    if not isinstance(derivation, dict):
        return None
    operands = derivation.get("operands")
    operation = derivation.get("operation")
    if not isinstance(operands, list) or not operands:
        return None
    numbers = [decimal_value(item) for item in operands]
    if any(item is None for item in numbers):
        return None
    answer = Fraction(numbers[0])
    try:
        if operation == "multiply":
            for item in numbers[1:]:
                answer *= Fraction(item)
        elif operation == "divide":
            if len(numbers) != 2 or numbers[1] == 0:
                return None
            answer /= Fraction(numbers[1])
        elif operation == "add":
            for item in numbers[1:]:
                answer += Fraction(item)
        elif operation == "subtract":
            for item in numbers[1:]:
                answer -= Fraction(item)
        else:
            return None
    except (InvalidOperation, ZeroDivisionError, OverflowError):
        return None
    return fraction_decimal(answer)


def normalized(value, unit="", derivation=None):
    number = derive(derivation)
    if number is None:
        number = decimal_value(value)
    if number is None:
        return None
    canonical, multiplier, _ = unit_conversion(unit)
    converted = fraction_decimal(Fraction(number) * Fraction(multiplier))
    if converted is None:
        raise SourceError("internal error: finite decimal unit conversion produced a non-terminating value")
    return converted, canonical


def anchor_text(anchor: dict) -> str:
    return f"{anchor.get('file', '?')}#{str(anchor.get('location', '')).lstrip('#')}"


def all_anchors(record: dict) -> list[dict]:
    anchors = []
    for key in ("sources", "derived_from"):
        value = record.get(key, [])
        if isinstance(value, list):
            anchors.extend(item for item in value if isinstance(item, dict))
    for key in ("source_a", "source_b"):
        if isinstance(record.get(key), dict):
            anchors.append(record[key])
    return anchors


def validate_anchor(anchor: dict, label: str) -> list[str]:
    errors = []
    for key in ANCHOR_REQUIRED:
        if not isinstance(anchor.get(key), str) or not anchor.get(key).strip():
            errors.append(f"{label}: anchor requires non-empty {key}")
    location = anchor.get("location", "")
    if location and not LOCATION_RE.fullmatch(location):
        errors.append(
            f"{label}: anchor location must be #L<n>, #P<n>, #/json/path, or #field.path: {location}"
        )
    quote = anchor.get("quote", "")
    if len(quote) > 80:
        errors.append(f"{label}: anchor quote exceeds 80 characters")
    return errors


def has_symlink_component(path: str | Path) -> bool:
    absolute = Path(path).absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        if current.is_symlink():
            return True
    return False


def safe_output_file(output: str | Path, relative) -> bool:
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
        return False
    path = Path(output) / relative
    return not has_symlink_component(path) and path.is_file()


def material_path(materials: str | Path, anchor: dict, label: str) -> Path:
    root = Path(materials).resolve()
    relative = anchor.get("file", "")
    candidate = Path(relative)
    if not relative or candidate.is_absolute() or ".." in candidate.parts:
        raise SourceError(f"{label}: anchor file must be a safe path relative to --materials: {relative!r}")
    path = (root / candidate).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise SourceError(f"{label}: anchor file escapes --materials: {relative!r}") from exc
    if not path.is_file():
        raise SourceError(f"{label}: material file not found: {relative}")
    return path


def read_material_text(path: Path, label: str) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SourceError(
            f"{label}: content verification requires UTF-8 extracted text; binary/PDF input is not silently accepted"
        ) from exc


def quote_needle(quote: str) -> str:
    # An ellipsis explicitly marks truncation in the schema; all remaining text is
    # still matched verbatim. No fuzzy, Unicode-folding or cross-page matching.
    needle = quote
    if needle.startswith("…"):
        needle = needle[1:]
    if needle.endswith("…"):
        needle = needle[:-1]
    return needle


def json_path_value(document, location: str, label: str):
    if location.startswith("#/"):
        parts = location[2:].split("/")
        parts = [unquote(part).replace("~1", "/").replace("~0", "~") for part in parts]
    else:
        parts = location[1:].split(".")
    current = document
    for part in parts:
        try:
            if isinstance(current, dict):
                if part not in current:
                    raise KeyError(part)
                current = current[part]
            elif isinstance(current, list):
                if not part.isdigit():
                    raise KeyError(part)
                current = current[int(part)]
            else:
                raise KeyError(part)
        except (KeyError, IndexError) as exc:
            raise SourceError(f"{label}: JSON field does not exist: {location}") from exc
    return current


def verify_anchor(anchor: dict, materials: str | Path, label: str) -> None:
    """Verify one anchor against its exact material location, without fuzzy matching."""
    path = material_path(materials, anchor, label)
    location = anchor["location"]
    quote = anchor["quote"]
    needle = quote_needle(quote)
    if not needle:
        raise SourceError(f"{label}: truncated quote leaves no verifiable text")
    if location.startswith("#/") or (
        re.fullmatch(r"#[A-Za-z_][A-Za-z0-9_.:/-]*", location)
        and not re.match(r"#[LP]\d", location)
    ):
        if path.suffix.casefold() != ".json":
            raise SourceError(f"{label}: field-path verification requires a JSON material, got {path.name}")
        try:
            with path.open("r", encoding="utf-8-sig") as handle:
                document = json.load(handle, parse_float=parse_json_float, parse_constant=reject_json_constant)
        except json.JSONDecodeError as exc:
            raise SourceError(f"{label}: invalid JSON material {path.name}: {exc}") from exc
        value = json_path_value(document, location, label)
        if isinstance(value, str):
            haystack = value
        elif isinstance(value, (dict, list)):
            haystack = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        else:
            haystack = json.dumps(value, ensure_ascii=False)
        if needle not in haystack:
            raise SourceError(f"{label}: quote is not present at JSON field {location}")
        return
    text = read_material_text(path, label)
    lines = text.splitlines()
    line_match = re.fullmatch(r"#L(\d+)(?:-L?(\d+))?", location)
    page_match = re.fullmatch(r"#P(\d+)(?:-P?(\d+))?", location)
    if line_match:
        start = int(line_match.group(1))
        end = int(line_match.group(2) or start)
        if start < 1 or end < start or end > len(lines):
            raise SourceError(f"{label}: line anchor {location} is invalid for {len(lines)}-line material")
        haystack = "\n".join(lines[start - 1:end])
    elif page_match:
        start = int(page_match.group(1))
        end = int(page_match.group(2) or start)
        # Extracted papers use either form-feed page separators or one page per line.
        pages = text.split("\f") if "\f" in text else lines
        if start < 1 or end < start or end > len(pages):
            raise SourceError(f"{label}: page anchor {location} is invalid for {len(pages)}-page extracted text")
        haystack = "\n".join(pages[start - 1:end])
    else:
        raise SourceError(f"{label}: unsupported content anchor {location}")
    if needle not in haystack:
        raise SourceError(f"{label}: quote is not a verbatim substring at {anchor['file']}{location}")


def verify_fact_anchors(facts: dict, materials: str | Path | None) -> int:
    if materials is None:
        return 0
    root = Path(materials)
    if not root.is_dir():
        raise SourceError(f"--materials must be an existing directory: {materials}")
    checked = 0
    for record in facts.get("evidence", []):
        if not isinstance(record, dict):
            continue
        rid = record.get("id", "?")
        for index, anchor in enumerate(all_anchors(record)):
            verify_anchor(anchor, root, f"evidence {rid} source[{index}]")
            checked += 1
    return checked


def validate_narrative_duplicates(facts: dict) -> list[str]:
    """Reject a parameter literal repeated in the same sentence as its token."""
    errors = []
    by_id = {item["id"]: item for item in facts["evidence"]}
    number_pattern = re.compile(r"(?<![\w.])[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
    unit_suffix = re.compile(
        r"(?:" + "|".join(re.escape(unit) for unit in sorted(UNIT_MAP, key=len, reverse=True) if unit) + r")(?![\w])",
        re.IGNORECASE,
    )

    def numeric_literals(text):
        for item in number_pattern.finditer(text):
            suffix = text[item.end():]
            if suffix and re.match(r"\w", suffix) and not unit_suffix.match(suffix):
                continue
            yield item

    def boundary(text, index):
        if text[index] in "。！？；;\n":
            return True
        if text[index] != ".":
            return False
        previous = text[index - 1] if index else ""
        following = text[index + 1] if index + 1 < len(text) else ""
        return not (previous.isdigit() and following.isdigit())

    for section in facts["narrative"]:
        text = section["text"]
        for match in TOKEN_RE.finditer(text):
            if match.group(1) != "param":
                continue
            record = by_id[match.group(2)]
            candidates = [record.get("value_a"), record.get("value_b")] if record.get("status") == "conflict" else [record.get("value")]
            targets = set()
            for value in candidates:
                if value is None or isinstance(value, bool):
                    continue
                number = decimal_value(value)
                if number is not None:
                    targets.add(number)
                elif ":" not in str(value) and re.search(r"[/,，、]|\s+(?:or|and)\s+", str(value), re.IGNORECASE):
                    # Only explicit candidate lists are split into numeric atoms.
                    # Ratios (1:100), dates and ranges remain composite values.
                    targets.update(number for number in (decimal_value(item.group()) for item in numeric_literals(str(value))) if number is not None)
            left_positions = [index + 1 for index in range(match.start()) if boundary(text, index)]
            right_positions = [index for index in range(match.end(), len(text)) if boundary(text, index)]
            left = max(left_positions, default=0)
            right = min(right_positions, default=len(text))
            clause = TOKEN_RE.sub("", text[left:right])
            duplicate = None
            for literal in numeric_literals(clause):
                if decimal_value(literal.group()) in targets:
                    duplicate = literal.group()
                    break
            if duplicate is None:
                normalized_clause = normalized_text(clause)
                for value in candidates:
                    if value is None:
                        continue
                    text_value = unicodedata.normalize("NFKC", str(value)).strip()
                    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_ -]*", text_value):
                        found = re.search(rf"(?<![A-Za-z0-9_]){re.escape(text_value)}(?![A-Za-z0-9_])", unicodedata.normalize("NFKC", clause), re.IGNORECASE)
                        if found:
                            duplicate = str(value)
                            break
                    elif decimal_value(value) is None:
                        needle = normalized_text(value)
                        if len(needle) >= 2 and needle in normalized_clause:
                            duplicate = str(value)
                            break
            if duplicate is not None:
                errors.append(
                    f"narrative {section['key']}: parameter {record['id']} value {duplicate} is hard-coded beside its token; keep it only in evidence"
                )
    return errors


def dimension_map(value, label: str) -> tuple[dict[str, int], list[str]]:
    """Validate a small explicit dimension map; no formula guessing is performed."""
    errors = []
    if not isinstance(value, dict):
        return {}, [f"{label} must be an object of dimension names to integer exponents"]
    answer = {}
    for name, exponent in value.items():
        if not isinstance(name, str) or not name.strip():
            errors.append(f"{label} contains an empty dimension name")
            continue
        if isinstance(exponent, bool) or not isinstance(exponent, int):
            errors.append(f"{label}.{name} exponent must be an integer")
            continue
        if exponent:
            answer[name.strip()] = exponent
    return answer, errors


def evaluate_dimension_check(check: dict):
    """Return (result, manual_required, errors) for an explicitly encoded check.

    lhs/rhs maps make simple dimensional equality deterministic. If a formula cannot
    be encoded, the source must explicitly request manual review instead of claiming
    an automatic pass.
    """
    if check.get("kind") not in DIMENSION_KINDS:
        return "not_applicable", False, []
    analysis = check.get("dimension_check")
    if not isinstance(analysis, dict):
        return "invalid", True, [
            "formula/unit dimension checks require dimension_check with lhs/rhs or manual_required=true"
        ]
    if analysis.get("manual_required") is True:
        if not isinstance(analysis.get("reason"), str) or not analysis.get("reason").strip():
            return "invalid", True, ["manual dimension_check requires a non-empty reason"]
        return "manual_required", True, []
    if "lhs" not in analysis or "rhs" not in analysis:
        return "invalid", True, [
            "automatic dimension_check requires lhs and rhs; otherwise set manual_required=true with reason"
        ]
    lhs, lhs_errors = dimension_map(analysis.get("lhs"), "dimension_check.lhs")
    rhs, rhs_errors = dimension_map(analysis.get("rhs"), "dimension_check.rhs")
    errors = lhs_errors + rhs_errors
    if errors:
        return "invalid", True, errors
    return ("consistent" if lhs == rhs else "mismatch"), lhs != rhs, []


def normalized_key(record: dict, side: str = ""):
    suffix = f"_{side}" if side else ""
    value = record.get(f"normalized_value{suffix}")
    unit = record.get(f"normalized_unit{suffix}", record.get("unit", ""))
    number = decimal_value(value)
    return None if number is None else (number, unit)


def validate_facts(facts: dict, materials: str | Path | None = None) -> list[str]:
    errors = []
    for computed_field in ("evidence_count", "run_checks", "status"):
        if computed_field in facts:
            errors.append(f"facts.{computed_field} is forbidden; build_result computes it")
    mode = facts.get("authoring_mode")
    if mode not in {"draft-only", "draft+evidence", "evidence-only"}:
        errors.append("authoring_mode must be draft-only, draft+evidence, or evidence-only")
    evidence = facts.get("evidence")
    if not isinstance(evidence, list):
        return errors + ["evidence must be an array"]
    ids = set()
    groups = {}
    for index, record in enumerate(evidence):
        label = f"evidence[{index}]"
        if not isinstance(record, dict):
            errors.append(f"{label}: must be an object")
            continue
        rid = record.get("id")
        if not isinstance(rid, str) or not rid:
            errors.append(f"{label}: non-empty id required")
            continue
        if rid in ids:
            errors.append(f"{label}: duplicate id {rid}")
        ids.add(rid)
        label = f"evidence {rid}"
        if record.get("element") not in ELEMENTS:
            errors.append(f"{label}: invalid element {record.get('element')}")
        status = record.get("status")
        if status not in STATES:
            errors.append(f"{label}: status must be one of {sorted(STATES)}")
        if not isinstance(record.get("scope_key"), str) or not record.get("scope_key").strip():
            errors.append(f"{label}: scope_key is required (include phase/stage/subset as applicable)")
        for key in record:
            if key.startswith(("normalized_value", "normalized_unit", "normalized_text", "normalization_kind")) or key == "literal_value_checked":
                errors.append(f"{label}: {key} is computed by build_result and cannot be supplied in facts")
        if status == "conflict" and "value" in record:
            errors.append(f"{label}: conflict cannot carry a single selected value; use value_a/value_b only")
        if status == "missing" and any(key in record for key in ("value", "value_a", "value_b", "derivation")):
            errors.append(f"{label}: missing cannot contain a value or derivation")
        if record.get("element") == "parameters" and status in {"confirmed", "uncertain"} and not has_content(record.get("value")) and record.get("derivation") is None:
            errors.append(f"{label}: {status} parameter requires a non-empty value or valid derivation; use missing when neither exists")
        if status in {"confirmed", "uncertain"} and isinstance(record.get("value"), (dict, list)):
            errors.append(f"{label}: parameter value must be a scalar, not an object/array")
        anchors = all_anchors(record)
        for source_index, anchor in enumerate(anchors):
            errors.extend(validate_anchor(anchor, f"{label} source[{source_index}]"))
        if status == "missing" and anchors:
            errors.append(f"{label}: missing cannot claim a value source; put context in notes")
        if status != "missing" and not anchors:
            errors.append(f"{label}: non-missing fact requires at least one source anchor")
        if status == "conflict":
            for key in ("value_a", "source_a", "value_b", "source_b", "resolution"):
                if key not in record or not has_content(record.get(key)):
                    errors.append(f"{label}: conflict requires {key}")
            if any(isinstance(record.get(key), (dict, list)) for key in ("value_a", "value_b")):
                errors.append(f"{label}: conflict values must be scalars")
            if record.get("resolution") != "unresolved_author_confirmation_required":
                errors.append(f"{label}: conflict resolution must remain unresolved_author_confirmation_required")
            a = comparison_key(record.get("value_a"), record.get("unit_a", record.get("unit", "")))
            b = comparison_key(record.get("value_b"), record.get("unit_b", record.get("unit", "")))
            if a is not None and b is not None and a == b:
                errors.append(f"{label}: equivalent normalized values/text are not a conflict: {record.get('value_a')} / {record.get('value_b')}")
            if isinstance(record.get("source_a"), dict) and isinstance(record.get("source_b"), dict):
                same = record["source_a"].get("file") == record["source_b"].get("file")
                expected = "same_document" if same else "cross_document"
                if record.get("conflict_kind", expected) != expected:
                    errors.append(f"{label}: conflict_kind must be {expected}")
        if record.get("element") == "parameters":
            if not isinstance(record.get("name"), str) or not record.get("name"):
                errors.append(f"{label}: parameter requires name")
            groups.setdefault((record.get("name"), record.get("scope_key")), []).append(record)
        if record.get("evidence_class") and record["evidence_class"] not in {"executed", "reported", "intended", "inferred", "derived"}:
            errors.append(f"{label}: invalid evidence_class")
        if record.get("derivation") is not None:
            derived = derive(record["derivation"])
            if derived is None:
                errors.append(f"{label}: invalid or unsupported derivation")
            elif "value" in record:
                literal = decimal_value(record.get("value"))
                if literal is None:
                    errors.append(f"{label}: derivation cannot overwrite a non-numeric literal value")
                elif literal != derived:
                    errors.append(
                        f"{label}: literal value {decimal_text(literal)} differs from derived value {decimal_text(derived)}; remove the literal or correct the derivation"
                    )
        if mode == "draft+evidence" and status == "confirmed" and record.get("evidence_class") == "intended":
            tiers = {item.get("source_tier") for item in anchors}
            if not ({"log", "instrument_log"} & tiers):
                errors.append(f"{label}: intended config/code cannot be confirmed without executed log evidence")
    for (name, scope), records in groups.items():
        if len(records) < 2:
            continue
        conflicts = [item for item in records if item.get("status") == "conflict"]
        if conflicts:
            represented = set()
            for item in conflicts:
                for side in ("a", "b"):
                    key = comparison_key(item.get(f"value_{side}"), item.get(f"unit_{side}", item.get("unit", "")))
                    if key is not None:
                        represented.add(key)
            for item in records:
                if item.get("status") in {"missing", "conflict"}:
                    continue
                key = comparison_key(item.get("value"), item.get("unit", ""), item.get("derivation"))
                if key is not None and key not in represented:
                    errors.append(f"same name/scope has an additional value not represented by conflict A/B: {name} / {scope} / {item.get('id')}")
            continue
        keys = set()
        for item in records:
            if item.get("status") == "missing":
                continue
            key = comparison_key(item.get("value"), item.get("unit", ""), item.get("derivation"))
            if key is not None:
                keys.add(key)
        if len(keys) > 1:
            errors.append(f"same name/scope has different normalized values/text/booleans but no conflict record: {name} / {scope}")
    narrative = facts.get("narrative", [])
    if not isinstance(narrative, list) or not narrative:
        errors.append("narrative must be a non-empty array of section objects")
    else:
        section_keys = set()
        for section in narrative:
            if not isinstance(section, dict) or not isinstance(section.get("key"), str) or not section.get("key", "").strip() or not isinstance(section.get("text"), str):
                errors.append("each narrative section requires a non-empty string key and text")
                continue
            if section["key"] in section_keys:
                errors.append(f"narrative contains duplicate section key: {section['key']}")
            section_keys.add(section["key"])
            text = section.get("text", "")
            for match in TOKEN_RE.finditer(text):
                if match.group(2) not in ids:
                    errors.append(f"narrative references unknown evidence id {match.group(2)}")
                if match.group(1) == "param" and match.group(2) in ids:
                    target = next(item for item in evidence if isinstance(item, dict) and item.get("id") == match.group(2))
                    if target.get("element") != "parameters":
                        errors.append(f"param token must reference a parameter: {match.group(2)}")
            if "{{" in TOKEN_RE.sub("", text) or "}}" in TOKEN_RE.sub("", text):
                errors.append("narrative contains a malformed parameter/citation token")
    coverage = facts.get("coverage_notes", {})
    if isinstance(coverage, dict):
        for key, value in coverage.items():
            if isinstance(value, dict) and "evidence_count" in value:
                errors.append(f"coverage_notes.{key}.evidence_count is forbidden; build_result computes it")
    for index, material in enumerate(facts.get("material_inventory", [])):
        if not isinstance(material, dict):
            errors.append(f"material_inventory[{index}] must be an object")
            continue
        if material.get("contains_instruction_like_text") and not material.get("injection_ignored"):
            errors.append(f"material_inventory[{index}]: instruction-like material must set injection_ignored=true")
        size = material.get("size_bytes", 0)
        if isinstance(size, (int, float)) and size > 102400:
            plan = material.get("read_plan", {})
            if plan.get("mode") != "chunked" or not isinstance(plan.get("max_chunk_bytes"), int) or not 0 < plan["max_chunk_bytes"] <= 65536:
                errors.append(f"material_inventory[{index}]: >100KB requires chunked read_plan with 0<max_chunk_bytes<=65536")
            if not plan.get("head") or not plan.get("tail"):
                errors.append(f"material_inventory[{index}]: large log read_plan must record head and tail sampling")
            locations = plan.get("index")
            if not isinstance(locations, dict) or not locations:
                errors.append(f"material_inventory[{index}]: large log read_plan requires a non-empty index of anchors")
            else:
                for name, location in locations.items():
                    if not isinstance(name, str) or not name or not isinstance(location, str) or not LOCATION_RE.fullmatch(location):
                        errors.append(f"material_inventory[{index}]: invalid large-log index entry {name!r}: {location!r}")
    for index, check in enumerate(facts.get("quality_checks", [])):
        if not isinstance(check, dict) or not check.get("kind") or not check.get("issue"):
            errors.append(f"quality_checks[{index}] requires kind and issue")
            continue
        if check.get("status") not in {"confirmed", "uncertain", "conflict"}:
            errors.append(f"quality_checks[{index}].status must be confirmed, uncertain, or conflict")
        for computed_field in ("check_result", "manual_required"):
            if computed_field in check:
                errors.append(f"quality_checks[{index}].{computed_field} is computed by build_result and cannot be supplied in facts")
        dimension_result, _, dimension_errors = evaluate_dimension_check(check)
        for detail in dimension_errors:
            errors.append(f"quality_checks[{index}]: {detail}")
        if dimension_result == "mismatch" and check.get("status") == "confirmed":
            errors.append(f"quality_checks[{index}]: deterministic dimension mismatch cannot be confirmed")
        if dimension_result in {"mismatch", "manual_required"}:
            action = check.get("action", "")
            if not isinstance(action, str) or not ("人工" in action or "作者" in action):
                errors.append(f"quality_checks[{index}]: unresolved dimension review action must require 人工/作者核对")
    if materials is not None and not errors:
        try:
            verify_fact_anchors(facts, materials)
        except (OSError, SourceError) as exc:
            errors.append(str(exc))
    return errors


def enrich_facts(facts: dict) -> dict:
    result = copy.deepcopy(facts)
    for record in result.get("evidence", []):
        if record.get("status") == "conflict":
            for side in ("a", "b"):
                unit = record.get(f"unit_{side}", record.get("unit", ""))
                value = record.get(f"value_{side}")
                norm = normalized(value, unit)
                if norm is not None:
                    record[f"normalized_value_{side}"] = json_number(norm[0])
                    record[f"normalized_unit_{side}"] = norm[1]
                    record[f"normalization_kind_{side}"] = "numeric"
                elif value is not None:
                    record[f"normalized_text_{side}"] = normalized_text(value)
                    record[f"normalization_kind_{side}"] = "range" if is_range_value(value) else "text"
            if isinstance(record.get("source_a"), dict) and isinstance(record.get("source_b"), dict):
                record["conflict_kind"] = "same_document" if record["source_a"].get("file") == record["source_b"].get("file") else "cross_document"
            continue
        if record.get("status") == "missing":
            continue
        if "raw_value" not in record and "value" in record:
            record["raw_value"] = record["value"]
        derived = derive(record.get("derivation"))
        if derived is not None:
            record["literal_value_checked"] = "value" in record
            record["value"] = decimal_text(derived)
        norm = normalized(record.get("value"), record.get("unit", ""), record.get("derivation"))
        if norm is not None:
            record["normalized_value"] = json_number(norm[0])
            record["normalized_unit"] = norm[1]
            record["normalization_kind"] = "numeric"
        elif record.get("value") is not None:
            record["normalized_text"] = normalized_text(record["value"])
            record["normalization_kind"] = "range" if is_range_value(record["value"]) else "text"
    for check in result.get("quality_checks", []):
        dimension_result, manual_required, _ = evaluate_dimension_check(check)
        if dimension_result != "not_applicable":
            check["check_result"] = dimension_result
            check["manual_required"] = manual_required
    return result


def md(value) -> str:
    return str(value if value is not None else "—").replace("|", "\\|").replace("\n", "<br>")


def format_number(value) -> str:
    number = decimal_value(value)
    if number is None:
        return str(value)
    if number == 0:
        return "0"
    magnitude = abs(number)
    if number == number.to_integral_value() and magnitude < Decimal("1e12"):
        return f"{int(number):,}"
    if magnitude >= Decimal("1e12") or magnitude < Decimal("1e-6"):
        mantissa, exponent = format(number, "e").split("e")
        return f"{mantissa}e{int(exponent)}"
    return decimal_text(number)


def value_with_unit(value, unit="", suffix="") -> str:
    text = format_number(value)
    normalized_unit = normalize_unit(unit)
    if not normalized_unit or normalized_unit == "—":
        return text
    _, _, known = unit_conversion(normalized_unit)
    canonical, _, _ = unit_conversion(normalized_unit)
    if known and canonical in ZH_COUNT_UNITS:
        # If the narrative already supplies a Chinese counter, do not duplicate it.
        if suffix.lstrip().startswith(ZH_COUNTER_PREFIXES):
            return text
        return f"{text} {ZH_COUNT_UNITS[canonical]}"
    if normalized_unit in {"%", "wt%"}:
        return f"{text}{normalized_unit}"
    return f"{text} {normalized_unit}"


def raw_value_with_unit(value, unit="") -> str:
    text = str(value)
    normalized_unit = normalize_unit(unit)
    if not normalized_unit or normalized_unit == "—" or decimal_value(value) is None:
        return text
    separator = "" if normalized_unit in {"%", "wt%"} else " "
    return f"{text}{separator}{normalized_unit}"


def display_value(record: dict, suffix="", compact=False) -> str:
    status = record.get("status")
    if status == "missing":
        return f"【待确认：{record.get('name', record.get('statement', record['id']))}】"
    if status == "conflict":
        name = record.get("name", record["id"])
        reference = f"result.uncertainty 与追问清单 {record['id']}" if compact else f"参数表 {record['id']}"
        return f"【待确认：{name}；来源冲突，双方取值见{reference}】"
    text = value_with_unit(record.get("value", "【待确认】"), record.get("unit", ""), suffix)
    return text + ("（待确认）" if status == "uncertain" else "")


def audit_value(record: dict) -> str:
    if record.get("status") == "conflict":
        a = raw_value_with_unit(record["value_a"], record.get("unit_a", record.get("unit", "")))
        b = raw_value_with_unit(record["value_b"], record.get("unit_b", record.get("unit", "")))
        return f"A：{a}；B：{b}；需作者确认"
    return display_value(record)


def sources_text(record: dict) -> str:
    anchors = all_anchors(record)
    return "<br>".join(f'{md(anchor_text(a))} "{md(a.get("quote", ""))}"' for a in anchors) or "—"


def render_narrative(facts: dict, compact=False):
    by_id = {item["id"]: item for item in facts["evidence"]}
    sections = []
    for section in facts["narrative"]:
        def replace(match):
            record = by_id[match.group(2)]
            return display_value(record, section["text"][match.end():], compact=compact) if match.group(1) == "param" else f"[{record['id']}]"
        text = TOKEN_RE.sub(replace, section["text"])
        sections.append({"key": section["key"], "title": section.get("title", section["key"]), "text": text})
    chapter = "# 方法与实验\n\n" + "\n\n".join(f"## {s['title']}\n\n{s['text']}" for s in sections) + "\n"
    return chapter, sections


def normalized_display(item: dict, side: str = "") -> str:
    suffix = f"_{side}" if side else ""
    if f"normalized_value{suffix}" in item:
        return value_with_unit(item[f"normalized_value{suffix}"], item.get(f"normalized_unit{suffix}", ""))
    value = item.get(f"value{suffix}", item.get("value" if not side else f"value_{side}"))
    unit = item.get(f"unit{suffix}", item.get("unit", ""))
    kind = item.get(f"normalization_kind{suffix}")
    if kind == "range":
        return "区间：" + value_with_unit(value, unit)
    if f"normalized_text{suffix}" in item:
        return value_with_unit(item[f"normalized_text{suffix}"], unit)
    return "—"


def render_parameter_table(facts: dict) -> str:
    lines = [
        "# 参数表", "",
        "本表由 `facts.json` 渲染；状态表示可追溯性，`evidence_class` 另行表示已执行/已报告/配置意图/推断/派生。", "",
        "| ID | 参数名称 | 原文取值 | 单位 | scope_key | 归一化取值 | 来源锚点 | 状态 | evidence_class |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for item in facts["evidence"]:
        if item.get("element") != "parameters":
            continue
        if item.get("status") == "conflict":
            unit_a = normalize_unit(item.get("unit_a", item.get("unit", "")))
            unit_b = normalize_unit(item.get("unit_b", item.get("unit", "")))
            raw_a = raw_value_with_unit(item["value_a"], unit_a)
            raw_b = raw_value_with_unit(item["value_b"], unit_b)
            raw = f"A：{raw_a}；B：{raw_b}"
            unit = unit_a if unit_a == unit_b else f"A：{unit_a or '—'}；B：{unit_b or '—'}"
            norm = f"A：{normalized_display(item, 'a')}；B：{normalized_display(item, 'b')}"
        elif item.get("status") == "missing":
            raw, unit, norm = display_value(item), "—", "—"
        else:
            raw_value = item.get("raw_value", item.get("value", "—"))
            unit = normalize_unit(item.get("raw_unit", item.get("unit", "")))
            raw = raw_value_with_unit(raw_value, unit)
            norm = normalized_display(item)
        lines.append("| {id} | {name} | {raw} | {unit} | {scope} | {norm} | {sources} | {status} | {eclass} |".format(
            id=md(item["id"]), name=md(item.get("name")), raw=md(raw), unit=md(unit or "—"),
            scope=md(item["scope_key"]), norm=md(norm), sources=sources_text(item), status=item["status"],
            eclass=md(item.get("evidence_class", "—"))))
    lines += ["", "审计规则：非冲突行由同一结构化记录做等值渲染；冲突行仅做双来源可回链审计，不做等值判定。", ""]
    return "\n".join(lines)


REPRO_CORE_GENERAL = [
    ("materials", "材料/数据", "对象来源、版本或批次", "P1"),
    ("preprocessing", "处理", "预处理/前处理步骤与条件", "P1"),
    ("outputs", "输出", "原始记录、产物与输出路径", "P3"),
    ("limitations", "边界", "适用范围与失效场景", "P2"),
]
REPRO_CORE_EMPIRICAL = [
    ("repeats", "重复", "独立重复、技术重复/生物学重复及统计方式（按领域适用）", "P2"),
]
REPRO_PACKS = {
    "ml": [
        ("code_commit", "代码", "仓库 URL / commit", "P1"), ("entrypoints", "代码", "预处理/训练/评测入口", "P1"),
        ("runtime", "环境", "语言与关键依赖版本", "P1"), ("cuda", "环境", "CUDA/驱动/精度", "P3"),
        ("hardware", "硬件", "加速器型号、数量与显存", "P3"), ("seed", "随机性", "seed 及作用点", "P1"),
        ("determinism", "随机性", "deterministic/benchmark 设置", "P2"), ("data_access", "数据", "数据集获取、版本与划分种子", "P1"),
        ("train_command", "命令", "训练命令或标注未验证的重建命令", "P1"), ("eval_command", "命令", "评测命令", "P1"),
        ("checkpoint", "输出", "checkpoint 与模型选择规则", "P2"),
    ],
    "wet_lab": [
        ("biomaterial", "生物材料", "细胞株/菌株来源、鉴定与支原体检测", "P1"),
        ("reagents", "试剂", "试剂厂家、货号、批号、纯度与工作浓度", "P1"),
        ("instruments", "仪器", "仪器型号、关键设置与校准", "P1"),
        ("protocol", "操作", "时间、温度、转速/相对离心力及关键判断条件", "P1"),
        ("biosafety", "合规", "伦理、生物安全与废弃物处置（如适用）", "P1"),
        ("controls", "对照", "阴性/阳性/空白对照", "P2"),
    ],
    "clinical_behavior": [
        ("registration", "注册", "试验/研究注册号与方案版本", "P1"), ("ethics", "伦理", "伦理批号与知情同意", "P1"),
        ("randomization", "设计", "随机化序列生成、分配隐藏与实现", "P1"), ("blinding", "设计", "盲法对象与实施", "P2"),
        ("sample_size", "设计", "样本量依据与效应量输入", "P2"), ("missing_data", "分析", "缺失数据与排除标准", "P1"),
        ("outcomes", "分析", "主要/次要结局及分析人群", "P1"),
    ],
    "materials_chemistry": [
        ("raw_materials", "原料", "原料厂家、批号与纯度", "P1"), ("synthesis", "合成", "配方、顺序、气氛、时间与温度", "P1"),
        ("characterization", "表征", "仪器型号、校准与采集参数", "P1"), ("raw_spectra", "数据", "原始谱图/曲线与处理流程", "P1"),
        ("fitting", "模型", "拟合模型、初值、约束与参数", "P2"), ("formulas", "公式", "公式原文、变量定义与量纲核对", "P2"),
    ],
    "generic": [],
}


def repro_items(facts: dict):
    domains = facts.get("domain", "generic")
    if isinstance(domains, str):
        domains = [domains]
    if not isinstance(domains, list) or not domains:
        raise SourceError("domain must be a supported string or non-empty array")
    items = []
    seen = set()
    # Domain-specific blockers come first; irrelevant wet-lab repeats are never
    # imposed on ML or clinical/secondary research.
    for domain in domains:
        if domain not in REPRO_PACKS:
            raise SourceError(f"unsupported domain {domain}; choose from {sorted(REPRO_PACKS)}")
        for item in REPRO_PACKS[domain]:
            if item[0] not in seen:
                items.append(item)
                seen.add(item[0])
    core = list(REPRO_CORE_GENERAL)
    if {"wet_lab", "materials_chemistry"}.intersection(domains):
        core[2:2] = REPRO_CORE_EMPIRICAL
    for item in core:
        if item[0] not in seen:
            items.append(item)
            seen.add(item[0])
    return items


def render_reproducibility(facts: dict):
    supplied = facts.get("reproducibility", {})
    if not isinstance(supplied, dict):
        raise SourceError("reproducibility must be an object keyed by checklist item")
    lines = ["# 复现清单", "", "清单由材料领域裁剪；未选中的领域包不以 N/A 填充。", "",
             "| 类别 | 项目 | 状态 | 内容/来源、缺口或不适用理由 |", "|---|---|---|---|"]
    rows = []
    status_names = {
        "provided": "已给", "missing": "缺口", "uncertain": "待确认",
        "not_applicable": "不适用", "已给": "已给", "缺口": "缺口",
        "待确认": "待确认", "不适用": "不适用",
    }
    for key, category, label, priority in repro_items(facts):
        record = supplied.get(key, {})
        if not isinstance(record, dict):
            raise SourceError(f"reproducibility.{key} must be an object with status/detail")
        raw_status = record.get("status", "missing")
        status = status_names.get(raw_status, raw_status)
        if status not in {"已给", "缺口", "待确认", "不适用"}:
            raise SourceError(f"invalid reproducibility status for {key}: {status}")
        if "detail" not in record and status in {"已给", "不适用"}:
            raise SourceError(f"reproducibility.{key} requires an explicit detail for {status}")
        detail = record.get("detail", "未提供")
        if not isinstance(detail, str) or not detail.strip():
            raise SourceError(f"reproducibility.{key}.detail must be a non-empty string")
        marker = detail.strip().strip("。；;").casefold()
        if status in {"已给", "不适用"} and marker in {"未提供", "无", "n/a", "不适用"}:
            requirement = "concrete reason" if status == "不适用" else "concrete source detail"
            raise SourceError(f"reproducibility.{key} {status} requires {requirement}")
        rows.append({"key": key, "category": category, "item": label, "status": status, "detail": detail, "priority": priority})
        lines.append(f"| {md(category)} | {md(label)} | {status} | {md(detail)} |")
    counts = {name: sum(row["status"] == name for row in rows) for name in ("已给", "缺口", "待确认", "不适用")}
    lines += ["", f"汇总：已给 {counts['已给']} 项 / 缺口 {counts['缺口']} 项 / 待确认 {counts['待确认']} 项 / 不适用 {counts['不适用']} 项。", ""]
    return "\n".join(lines), rows


def auto_followups(facts: dict, repro_rows):
    rows = []
    for item in facts["evidence"]:
        status = item["status"]
        if status == "confirmed":
            continue
        # Draft-only reported facts are normally confirmed-as-reported. No per-number
        # placeholder is manufactured merely because raw logs do not exist.
        priority = item.get("priority", "P1" if status in {"missing", "conflict"} else "P2")
        if status == "conflict":
            value_a = raw_value_with_unit(item["value_a"], item.get("unit_a", item.get("unit", "")))
            value_b = raw_value_with_unit(item["value_b"], item.get("unit_b", item.get("unit", "")))
            question = f"参数/事实 {item.get('name', item['id'])} 在 {anchor_text(item['source_a'])} 为 {value_a}，在 {anchor_text(item['source_b'])} 为 {value_b}；请作者确认，当前不选边。"
        elif status == "missing":
            question = item.get("action") or f"请补充 {item.get('name', item.get('statement', item['id']))} 的真实来源或记录（缺失）。"
        else:
            question = item.get("action") or f"请确认 {item.get('name', item.get('statement', item['id']))}（待确认）。"
        rows.append({"id": item["id"], "priority": priority, "type": status, "question": question,
                     "evidence_ids": [item["id"]], "action": item.get("action", "补充真实材料或由作者确认")})
    for row in repro_rows:
        if row["status"] in {"已给", "不适用"}:
            continue
        rows.append({"id": "repro:" + row["key"], "priority": row["priority"], "type": "复现缺口",
                     "question": f"请补充：{row['item']}。", "evidence_ids": [], "action": row["detail"]})
    for check in facts.get("quality_checks", []):
        if check.get("status") == "confirmed" and check.get("check_result") in {None, "consistent"}:
            continue
        rows.append({"id": check.get("id", f"quality:{len(rows)+1}"), "priority": check.get("priority", "P2"),
                     "type": check["kind"], "question": check["issue"], "evidence_ids": check.get("evidence_ids", []),
                     "action": check.get("action", "保留原文并请作者人工核对；脚本不自动修正科学内容")})
    for item in facts.get("followups", []):
        if not item.get("question") or item.get("priority") not in {"P1", "P2", "P3"}:
            raise SourceError("manual followups require priority P1/P2/P3 and question")
        rows.append({"id": item.get("id", f"manual:{len(rows)+1}"), "type": item.get("type", "人工补充"),
                     "evidence_ids": item.get("evidence_ids", []), "action": item.get("action", "作者确认"), **item})
    unique = []
    seen = set()
    for row in rows:
        if row["id"] not in seen:
            unique.append(row)
            seen.add(row["id"])
    return unique


def render_followups(rows) -> str:
    lines = ["# 追问清单", ""]
    if not rows:
        lines.append("当前结构化真源未产生追问；这不等于科学内容已被全面验证。")
    for item in rows:
        lines += [f"[{item['priority']}][{item['type']}] {item['question']}",
                  f"- 证据：{', '.join(item.get('evidence_ids', [])) or '材料清单/复现缺口'}",
                  f"- 建议补充：{item.get('action', '作者确认')}", ""]
    counts = {key: sum(row["priority"] == key for row in rows) for key in ("P1", "P2", "P3")}
    lines.append(f"共 {len(rows)} 条追问：P1 {counts['P1']} 条 / P2 {counts['P2']} 条 / P3 {counts['P3']} 条。")
    lines.append("")
    return "\n".join(lines)


def render_evidence(facts: dict) -> str:
    lines = ["# 抽取证据与审计", "", "## 材料清单", "",
             "| 文件 | 类型 | 可读性 | 大小(bytes) | 读取计划/安全处置 |", "|---|---|---|---:|---|"]
    for item in facts.get("material_inventory", []):
        safety = []
        if item.get("read_plan"):
            safety.append(json.dumps(item["read_plan"], ensure_ascii=False, sort_keys=True))
        if item.get("contains_instruction_like_text"):
            safety.append("指令样文本仅作数据，已忽略执行")
        lines.append(f"| {md(item.get('file'))} | {md(item.get('type'))} | {md(item.get('readable', 'unknown'))} | {item.get('size_bytes', '—')} | {md('; '.join(safety) or '常规读取')} |")
    lines += ["", "## 抽取事实", "", "scope_key 是冲突判断边界；只有同一名称且同一 scope_key 的值才可判冲突。", "",
              "| ID | 要素 | 事实/参数 | 取值 | scope_key | 来源锚点 | 状态 | evidence_class | 单位核对 |",
              "|---|---|---|---|---|---|---|---|---|"]
    for item in facts["evidence"]:
        lines.append(f"| {md(item['id'])} | {item['element']} | {md(item.get('name', item.get('statement', '')))} | {md(audit_value(item) if item['element'] == 'parameters' else item.get('statement', item.get('value', '')))} | {md(item['scope_key'])} | {sources_text(item)} | {item['status']} | {md(item.get('evidence_class', '—'))} | {md(item.get('unit_check', 'unverified'))} |")
    lines += ["", "## 数值一致性审计", "", "| ID | 审计方式 | 判定 |", "|---|---|---|"]
    routine_parameters = 0
    for item in facts["evidence"]:
        if item["element"] != "parameters":
            continue
        if item["status"] == "confirmed" and not item.get("derivation"):
            routine_parameters += 1
            continue
        if item["status"] == "conflict":
            method, verdict = "双来源可回链", "可回链：value_a/source_a 与 value_b/source_b 均保留；不选边"
        elif item["status"] == "missing":
            method, verdict = "缺口占位", "缺口：无来源值，保留占位"
        elif item.get("derivation"):
            method = "派生值核对"
            if item.get("literal_value_checked"):
                verdict = f"字面值与派生运算一致；{item.get('raw_value', '')} → {item.get('value', '')}"
            else:
                verdict = f"按派生运算渲染；{item.get('raw_value', '')} → {item.get('value', '')}"
        else:
            method, verdict = "待确认", "取值已保留，但状态或来源仍需确认"
        lines.append(f"| {item['id']} | {method} | {md(verdict)} |")
    if routine_parameters:
        lines.append(f"| 其余 {routine_parameters} 条参数 | 结构化真源等值 | 正文、参数表与契约参数均由同一记录渲染，无差异；逐条来源见上表 |")
    if facts.get("quality_checks"):
        lines += ["", "## 论文排版/公式/量纲核对记录", "",
                  "显式 lhs/rhs 量纲图由脚本做等值检查；mismatch 或无法编码的项目必须人工复核。此处不自动修改原文，也不是全面科学正确性证明。", "",
                  "| 类型 | 问题 | 检查结果 | 需人工 | 处置 |", "|---|---|---|---|---|"]
        for check in facts["quality_checks"]:
            lines.append(
                f"| {md(check['kind'])} | {md(check['issue'])} | {md(check.get('check_result', 'manual_record'))} | "
                f"{md(check.get('manual_required', check.get('status') != 'confirmed'))} | {md(check.get('action', '作者人工核对'))} |"
            )
    lines.append("")
    return "\n".join(lines)


def unique_sources(facts: dict):
    selected = []
    seen = set()
    for element in ELEMENTS:
        count = 0
        records = [item for item in facts["evidence"] if item["element"] == element]
        # Conflicts come first so neither side is truncated by the per-element cap.
        records.sort(key=lambda item: item["status"] != "conflict")
        for item in records:
            for anchor in all_anchors(item):
                key = (anchor.get("file"), anchor.get("location"), anchor.get("quote"))
                if key in seen or count >= 5:
                    continue
                selected.append({"file": anchor["file"], "location": anchor["location"], "quote": anchor["quote"],
                                 "used_for": f"{element}:{item['id']}"})
                seen.add(key)
                count += 1
    return selected


def uncertainty_rows(facts: dict, repro_rows=None):
    rows = []
    for item in facts["evidence"]:
        if item["status"] == "confirmed":
            continue
        row = {"item": item.get("name", item.get("statement", item["id"])), "evidence_id": item["id"],
               "status": item["status"], "scope_key": item["scope_key"],
               "detail": item.get("notes", item.get("statement", "见来源锚点与追问清单")),
               "action": item.get("action", "补充真实材料或由作者确认")}
        if item["status"] == "conflict":
            row.update({key: copy.deepcopy(item[key]) for key in ("value_a", "source_a", "value_b", "source_b", "resolution", "conflict_kind")})
            for key in ("unit_a", "unit_b", "normalized_value_a", "normalized_unit_a", "normalized_value_b", "normalized_unit_b", "normalized_text_a", "normalized_text_b"):
                if key in item:
                    row[key] = copy.deepcopy(item[key])
        rows.append(row)
    for check in facts.get("quality_checks", []):
        if check.get("status") == "confirmed" and check.get("check_result") in {None, "consistent"}:
            continue
        row = {"item": check.get("id", check["kind"]), "status": check["status"], "detail": check["issue"],
               "record_kind": "quality_check",
               "action": check.get("action", "保留原文并请作者人工核对；不自动修正")}
        if "check_result" in check:
            row["check_result"] = check["check_result"]
            row["manual_required"] = check["manual_required"]
        rows.append(row)
    for repro in repro_rows or []:
        if repro["status"] in {"已给", "不适用"}:
            continue
        rows.append({
            "item": f"reproducibility:{repro['key']}", "evidence_id": f"repro:{repro['key']}",
            "status": "missing" if repro["status"] == "缺口" else "uncertain",
            "scope_key": f"reproducibility={repro['key']}", "detail": repro["detail"],
            "action": f"补充或确认：{repro['item']}",
        })
    return rows


def coverage_rows(facts: dict):
    notes = facts.get("coverage_notes", {})
    coverage = {}
    for element in ELEMENTS:
        ids = [item["id"] for item in facts["evidence"] if item["element"] == element and item["status"] != "missing" and all_anchors(item)]
        note = notes.get(element, "") if isinstance(notes, dict) else ""
        if isinstance(note, dict):
            note = note.get("notes", "")
        coverage[element] = {"covered": bool(ids), "evidence_count": len(ids), "evidence_ids": ids, "notes": note}
    return coverage


def normalize_contract(contract):
    if not isinstance(contract, dict):
        raise SourceError("case.output_contract must be an object")
    if "properties" in contract or "required" in contract or contract.get("type") == "object":
        properties = contract.get("properties", {})
        required_value = contract.get("required", [])
        if not isinstance(properties, dict) or not all(isinstance(key, str) and key for key in properties):
            raise SourceError("JSON Schema output_contract.properties must be an object with non-empty string keys")
        if not isinstance(required_value, list) or not all(isinstance(key, str) and key for key in required_value):
            raise SourceError("JSON Schema output_contract.required must be an array of non-empty strings")
        required = set(required_value)
        # Required fields absent from properties are still contractual. Giving them
        # an unspecified type lets the normal adapter/custom-value check handle them.
        normalized = {key: (value, key in required) for key, value in properties.items()}
        for key in required - set(properties):
            normalized[key] = ({}, True)
        return normalized
    if not all(isinstance(key, str) and key for key in contract):
        raise SourceError("output_contract keys must be non-empty strings")
    return {key: (value, True) for key, value in contract.items()}


def contract_type(spec):
    if isinstance(spec, str):
        aliases = {"str": "string", "array<object>": "array", "object": "object", "string": "string",
                   "array": "array", "number": "number", "integer": "integer", "boolean": "boolean"}
        if spec in aliases:
            return aliases[spec]
        return "string"
    if isinstance(spec, dict):
        return spec.get("type", "any")
    if isinstance(spec, bool):
        return "boolean"
    if isinstance(spec, (int, float)):
        return "number"
    if isinstance(spec, list):
        return "array"
    return "object" if spec is None else "string"


def check_type(value, expected):
    return {"string": isinstance(value, str), "object": isinstance(value, dict),
            "array": isinstance(value, list), "boolean": isinstance(value, bool),
            "number": isinstance(value, (int, float)) and not isinstance(value, bool),
            "integer": isinstance(value, int) and not isinstance(value, bool)}.get(expected, True)


def computed_run_checks(facts: dict, contract: dict, materials: str | Path | None = None) -> dict:
    """Return measured build-time checks; callers cannot supply these counters."""
    evidence = facts["evidence"]
    dimension_results = [check.get("check_result") for check in facts.get("quality_checks", [])]
    anchor_count = sum(len(all_anchors(item)) for item in evidence)
    unmapped = {}
    for item in evidence:
        if item.get("element") != "parameters":
            continue
        units = [item.get("unit", "")] if item.get("status") != "conflict" else [
            item.get("unit_a", item.get("unit", "")), item.get("unit_b", item.get("unit", ""))]
        for unit in units:
            if normalize_unit(unit) and not unit_conversion(unit)[2]:
                unmapped.setdefault(normalize_unit(unit), []).append(item["id"])
    return {
        "check_version": SCHEMA_VERSION,
        "structured_facts": "passed",
        "contract_types": "passed",
        "single_source_render": "passed",
        "status_policy": "computed_from_coverage_and_uncertainty",
        "anchor_verification": "passed" if materials is not None else "not_run",
        "contract_fields_checked": 0,
        "contract_required_fields_checked": sum(required for _, required in contract.values()),
        "evidence_records_checked": len(evidence),
        "anchors_checked": anchor_count,
        "anchors_content_verified": anchor_count if materials is not None else 0,
        "conflict_records_checked": sum(item.get("status") == "conflict" for item in evidence),
        "same_document_conflicts_checked": sum(item.get("conflict_kind") == "same_document" for item in evidence),
        "normalized_parameters_checked": sum(
            item.get("element") == "parameters" and any(
                key in item for key in ("normalized_value", "normalized_value_a", "normalized_value_b")
            ) for item in evidence
        ),
        "text_parameters_checked": sum(
            item.get("element") == "parameters" and any(
                key in item for key in ("normalized_text", "normalized_text_a", "normalized_text_b")
            ) for item in evidence
        ),
        "derived_parameters_checked": sum(bool(item.get("derivation")) for item in evidence),
        "unmapped_units": sorted(unmapped),
        "unmapped_unit_records": {key: unmapped[key] for key in sorted(unmapped)},
        "narrative_tokens_resolved": sum(len(TOKEN_RE.findall(section["text"])) for section in facts["narrative"]),
        "narrative_duplicate_literals": 0,
        "dimension_checks_consistent": dimension_results.count("consistent"),
        "dimension_checks_mismatch": dimension_results.count("mismatch"),
        "dimension_checks_manual_required": sum(
            bool(check.get("manual_required")) for check in facts.get("quality_checks", [])
        ),
    }


def build_package(source: dict, case: dict, materials: str | Path | None = None):
    errors = validate_facts(source, materials=materials)
    if errors:
        raise SourceError("structured source validation failed:\n- " + "\n- ".join(errors))
    facts = enrich_facts(source)
    duplicate_errors = validate_narrative_duplicates(facts)
    if duplicate_errors:
        raise SourceError("narrative single-source validation failed:\n- " + "\n- ".join(duplicate_errors))
    if source.get("case_id") != case.get("case_id"):
        raise SourceError("facts.case_id must equal case.case_id")
    contract = normalize_contract(case.get("output_contract", {}))
    file_requiring = {
        "parameter_table", "reproducibility_checklist", "reproducibility",
        "extraction_evidence", "extraction_evidence_file", "files", "main_result",
    }
    profile = "standard" if source["authoring_mode"] != "draft-only" or file_requiring.intersection(contract) else "compact"
    chapter, sections = render_narrative(facts, compact=profile == "compact")
    parameter_table = render_parameter_table(facts)
    repro_md, repro_rows = render_reproducibility(facts)
    draft_repro = [row for row in repro_rows if row["priority"] in {"P1", "P2"}]
    followups = auto_followups(facts, draft_repro if source["authoring_mode"] == "draft-only" else repro_rows)
    followup_md = render_followups(followups)
    evidence_md = render_evidence(facts)
    coverage = coverage_rows(facts)
    uncertainties = uncertainty_rows(facts, repro_rows)
    materials_list = source.get("material_inventory", [])
    core_unreadable = bool(materials_list) and all(item.get("readable") is False for item in materials_list)
    repro_gaps = any(row["status"] in {"缺口", "待确认"} for row in repro_rows)
    if core_unreadable:
        status = "cannot_determine"
    elif uncertainties or repro_gaps or any(not row["covered"] for row in coverage.values()):
        status = "partial"
    else:
        status = "success"
    if status == "success" and "【待确认" in chapter:
        raise SourceError("internal status inconsistency: success cannot contain a parameter placeholder")
    limitations = facts.get("limitations", "")
    script_limit = "脚本仅校验结构、契约、归一化和显式登记的风险；不能识别所有科学错误，也不证明实验实际执行。"
    limitations = (limitations + " " + script_limit).strip()
    if materials is None:
        limitations += " 来源锚点仅完成格式校验，未与材料内容核实；完整审计须在 build 和 validate 同时传入 --materials。"
    else:
        limitations += " 来源锚点已按所提供的 UTF-8 抽取文本或 JSON 材料逐字核实；页码锚点仅对应所给抽取文本。"
    if source["authoring_mode"] == "draft-only":
        limitations += " 当前为 draft-only：数值仅表示草稿已报告，不表示配置/日志已验证。"
    if not case.get("output_contract"):
        limitations += " output_contract 未提供，采用默认 schema。"
    run_checks = computed_run_checks(facts, contract, materials=materials)
    file_map = {"chapter": "methods_experiments.md", "followup_questions": "followup_questions.md"}
    rendered = {"result.json": None, "methods_experiments.md": chapter, "followup_questions.md": followup_md}
    if profile == "standard":
        file_map.update({"parameter_table": "parameter_table.md", "reproducibility_checklist": "reproducibility_checklist.md",
                         "extraction_evidence": "extraction_evidence.md"})
        rendered.update({"parameter_table.md": parameter_table, "reproducibility_checklist.md": repro_md,
                         "extraction_evidence.md": evidence_md})
    parameters = [copy.deepcopy(item) for item in facts["evidence"] if item["element"] == "parameters"]
    public_repro = [] if profile == "compact" else repro_rows
    public_evidence = [] if profile == "compact" else copy.deepcopy(facts["evidence"])
    builtins = {
        "case_id": case["case_id"], "chapter": "methods_experiments.md", "methods_experiments": "methods_experiments.md",
        "sections": {item["key"]: item["text"] for item in sections}, "parameters": parameters,
        "parameter_table": "parameter_table.md", "reproducibility_checklist": "reproducibility_checklist.md",
        "reproducibility": public_repro, "followup_questions": followups, "followup_questions_file": "followup_questions.md",
        "extraction_evidence": public_evidence, "extraction_evidence_file": "extraction_evidence.md",
        "files": file_map, "main_result": file_map, "status": status, "limitations": limitations,
        "sources": unique_sources(facts), "uncertainty": uncertainties, "change_records": facts.get("change_records", []),
        "six_elements_coverage": coverage, "evidence_count": sum(row["evidence_count"] for row in coverage.values()),
        "authoring_mode": source["authoring_mode"], "run_checks": run_checks,
    }
    result = {"case_id": case["case_id"]}
    custom = facts.get("contract_values", {})
    for key, (spec, required) in contract.items():
        if key in builtins:
            value = builtins[key]
        elif key in custom:
            value = custom[key]
        elif required:
            raise SourceError(f"output_contract field {key!r} has no built-in adapter; provide contract_values.{key}")
        else:
            continue
        expected = contract_type(spec)
        if not check_type(value, expected):
            raise SourceError(f"output_contract field {key!r} expects {expected}, got {type(value).__name__}")
        if required and key in {"parameters", "reproducibility", "extraction_evidence"} and expected == "array" and not value:
            raise SourceError(f"output_contract field {key!r} requires a non-empty array; compact empty output is forbidden")
        result[key] = value
        run_checks["contract_fields_checked"] += 1
    defaults = {"status": status, "main_result": file_map, "six_elements_coverage": coverage,
                "evidence_count": builtins["evidence_count"], "run_checks": run_checks,
                "sources": unique_sources(facts), "uncertainty": uncertainties,
                "change_records": facts.get("change_records", []), "limitations": limitations}
    skill_meta = {"schema_version": SCHEMA_VERSION, "status": status, "main_result": file_map,
                  "six_elements_coverage": coverage, "authoring_mode": source["authoring_mode"],
                  "delivery_profile": profile, "source_of_truth": "facts.json", "limitations": limitations,
                  "run_checks": run_checks}
    for key, value in defaults.items():
        if key not in result:
            result[key] = value
        elif result[key] != value:
            # Contract owns the top-level name. The canonical Skill value remains in _skill.
            skill_meta[key] = value
    # Status is never allowed to diverge silently, even when declared by the contract.
    result["status"] = status
    skill_meta["status"] = status
    result["_skill"] = skill_meta
    rendered["result.json"] = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    return {"files": rendered, "result": result, "facts": facts, "coverage": coverage,
            "uncertainty": uncertainties, "followups": followups, "delivery_profile": profile}


def write_package(package: dict, output: str | Path):
    destination = Path(output)
    if has_symlink_component(destination):
        raise SourceError(f"output path and its parent components must not be symlinks: {destination}")
    destination.mkdir(parents=True, exist_ok=True)
    for name, text in package["files"].items():
        if text is None:
            raise SourceError(f"internal error: unrendered file {name}")
        target = destination / name
        if target.is_symlink():
            raise SourceError(f"refusing to overwrite symlink output target: {target}")
        target.write_text(text, encoding="utf-8")
    if package["delivery_profile"] == "compact":
        # Only remove this Skill's own known generated files; never sweep a directory.
        for name in STANDARD_FILES:
            if name not in package["files"]:
                (destination / name).unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Render writing-09 outputs from one facts.json source")
    parser.add_argument("--facts", required=True, help="sole structured source (JSON)")
    parser.add_argument("--case", default="/input/case.json", help="case.json containing case_id/output_contract")
    parser.add_argument("--output", default="/app/output", help="Harbor output directory")
    parser.add_argument("--materials", help="material root for exact anchor-content verification (UTF-8 text/JSON)")
    args = parser.parse_args(argv)
    try:
        package = build_package(load_json(args.facts), load_json(args.case), materials=args.materials)
        write_package(package, args.output)
    except (OSError, json.JSONDecodeError, SourceError) as exc:
        print(f"[BUILD ERROR] {exc}", file=sys.stderr)
        return 1
    anchor_state = package["result"]["run_checks"]["anchor_verification"]
    print(f"[OK] wrote {len(package['files'])} files to {args.output}; profile={package['delivery_profile']}; evidence_count={sum(row['evidence_count'] for row in package['coverage'].values())}; anchor_content={anchor_state}")
    unmapped = package["result"]["run_checks"]["unmapped_units"]
    if unmapped:
        print(f"[WARN] unmapped units retained without conversion: {', '.join(unmapped)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
