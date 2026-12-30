"""The translation files stay in line with hassfest's rules.

hassfest warns when a config flow or options flow text appears twice in
strings.json: the copy has to be a reference ([%key:...%]) to the first one.
Home Assistant only fills in those references for core integrations, so the
translation files of this custom integration (translations/en.json and nl.json)
keep every text written out. These tests check both sides.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from custom_components.datasat_ap2x.const import DOMAIN

INTEGRATION = Path(__file__).resolve().parents[1] / "custom_components" / DOMAIN
RE_REFERENCE = re.compile(r"\[%key:(.+)%\]")
OWN_PREFIX = f"component::{DOMAIN}::"


def _load(name: str) -> dict[str, Any]:
    return json.loads((INTEGRATION / name).read_text(encoding="utf-8"))


def _literal(value: Any) -> str | None:
    """Return a text that is not a reference, or None."""
    if isinstance(value, str) and value and not RE_REFERENCE.match(value):
        return value
    return None


def _referenced_keys(strings: dict[str, Any], found: set[str]) -> set[str]:
    for value in strings.values():
        if isinstance(value, dict):
            _referenced_keys(value, found)
        elif isinstance(value, str) and (match := RE_REFERENCE.match(value)):
            found.add(match.group(1))
    return found


def find_duplicate_flow_strings(strings: dict[str, Any]) -> list[str]:
    """Report flow texts that hassfest wants as references (same rule as hassfest).

    Compared per kind: step descriptions, data fields, data_description fields,
    and abort/error messages. The original is the first one: config before
    options, the "user" step before the other steps, then alphabetical.
    """
    copies: dict[tuple[str, str], list[tuple[str, ...]]] = {}
    for flow in ("config", "options"):
        flow_strings = strings.get(flow)
        if not isinstance(flow_strings, dict):
            continue
        for step_id, step in flow_strings.get("step", {}).items():
            if value := _literal(step.get("description")):
                copies.setdefault(("description", value), []).append(
                    (flow, "step", step_id, "description")
                )
            for kind in ("data", "data_description"):
                for field, field_value in step.get(kind, {}).items():
                    if value := _literal(field_value):
                        copies.setdefault((kind, value), []).append(
                            (flow, "step", step_id, kind, field)
                        )
        for kind in ("abort", "error"):
            for key, message in flow_strings.get(kind, {}).items():
                if value := _literal(message):
                    copies.setdefault(("message", value), []).append((flow, kind, key))

    referenced = _referenced_keys(strings, set())
    problems = []
    for paths in copies.values():
        source, *duplicates = sorted(
            paths, key=lambda path: (path[0] != "config", path[2] != "user", path)
        )
        for duplicate in duplicates:
            # References go one level deep, so a text that is referenced stays.
            if f"{OWN_PREFIX}{'::'.join(duplicate)}" in referenced:
                continue
            problems.append(
                f"{'.'.join(duplicate)} duplicates {'.'.join(source)}; use "
                f"[%key:{OWN_PREFIX}{'::'.join(source)}%]"
            )
    return problems


def _resolve(strings: dict[str, Any], root: dict[str, Any]) -> dict[str, Any]:
    """Fill in references to this integration's own texts, one level deep."""
    resolved: dict[str, Any] = {}
    for key, value in strings.items():
        if isinstance(value, dict):
            resolved[key] = _resolve(value, root)
            continue
        match = RE_REFERENCE.fullmatch(value) if isinstance(value, str) else None
        if match is None:
            resolved[key] = value
            continue
        target = match.group(1)
        if not target.startswith(OWN_PREFIX):
            raise AssertionError(f"{key}: reference outside this integration: {value}")
        node: Any = root
        for part in target.removeprefix(OWN_PREFIX).split("::"):
            node = node[part]
        if _literal(node) is None:
            raise AssertionError(f"{key}: {value} points to a reference, not a text")
        resolved[key] = node
    return resolved


def test_no_duplicate_flow_strings() -> None:
    """No config or options flow text is written out twice in strings.json."""
    problems = find_duplicate_flow_strings(_load("strings.json"))
    assert not problems, "\n".join(problems)


def test_duplicate_check_reports_a_copy() -> None:
    """The check itself catches a copied text and names the reference to use."""
    strings = {
        "config": {
            "step": {
                "user": {"data": {"host": "IP address"}},
                "reconfigure": {"data": {"host": "IP address"}},
            },
            "abort": {"already_configured": "Already set up"},
            "error": {"cannot_connect": "Already set up"},
        },
        "options": {"step": {"init": {"data": {"host": "IP address"}}}},
    }
    problems = find_duplicate_flow_strings(strings)
    assert problems == [
        "config.step.reconfigure.data.host duplicates config.step.user.data.host; use "
        f"[%key:{OWN_PREFIX}config::step::user::data::host%]",
        "options.step.init.data.host duplicates config.step.user.data.host; use "
        f"[%key:{OWN_PREFIX}config::step::user::data::host%]",
        "config.error.cannot_connect duplicates config.abort.already_configured; use "
        f"[%key:{OWN_PREFIX}config::abort::already_configured%]",
    ]
    # A reference does not count as a copy.
    strings["config"]["step"]["reconfigure"]["data"]["host"] = (
        f"[%key:{OWN_PREFIX}config::step::user::data::host%]"
    )
    assert len(find_duplicate_flow_strings(strings)) == 2


def test_english_translation_is_strings_written_out() -> None:
    """translations/en.json is strings.json with every reference filled in."""
    strings = _load("strings.json")
    assert _load("translations/en.json") == _resolve(strings, strings)


def test_dutch_translation_has_no_references() -> None:
    """translations/nl.json writes out every text and has the same keys as English."""

    def keys(tree: dict[str, Any], prefix: str = "") -> set[str]:
        found = set()
        for key, value in tree.items():
            if isinstance(value, dict):
                found |= keys(value, f"{prefix}{key}.")
            else:
                assert not RE_REFERENCE.search(str(value)), f"{prefix}{key} is a reference"
                found.add(f"{prefix}{key}")
        return found

    assert keys(_load("translations/nl.json")) == keys(_load("translations/en.json"))
