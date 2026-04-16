from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
APP_CONFIG_DIR = os.path.join(REPO_ROOT, "config", "application")
APPS_DIR = os.path.join(REPO_ROOT, "apps")
APP_ID_PATTERN = re.compile(r"^[a-z0-9_]+$")


@dataclass
class RuleResult:
    rule: str
    passed: bool
    detail: str


@dataclass
class ValidationReport:
    app_id: str
    path: str
    passed: bool
    rules: List[RuleResult]
    errors: List[str]


def _safe_load_yaml(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        if yaml is not None:
            loaded = yaml.safe_load(handle) or {}
            return loaded if isinstance(loaded, dict) else {}

        parsed: Dict[str, Any] = {}
        current_section = ""
        for line in handle:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue

            indent = len(line) - len(line.lstrip())

            if stripped.endswith(":") and indent == 0:
                current_section = stripped[:-1]
                parsed[current_section] = {}
                continue

            if ":" in stripped and indent == 0:
                key, value = stripped.split(":", 1)
                parsed[key.strip()] = value.strip().strip('"').strip("'")
                current_section = ""
                continue

            if ":" in stripped and current_section and indent > 0:
                key, value = stripped.split(":", 1)
                section = parsed.get(current_section)
                if isinstance(section, dict):
                    section[key.strip()] = value.strip().strip('"').strip("'")

        return parsed


def _as_app(raw_cfg: Dict[str, Any]) -> Dict[str, Any]:
    app_cfg = raw_cfg.get("app", raw_cfg)
    return app_cfg if isinstance(app_cfg, dict) else {}


def _mk_rule(name: str, passed: bool, detail: str) -> RuleResult:
    return RuleResult(rule=name, passed=passed, detail=detail)


def _validate_required_keys(app_cfg: Dict[str, Any]) -> Tuple[RuleResult, List[str]]:
    required = ["app_id", "name", "entry_point", "default_agent"]
    missing = [key for key in required if not str(app_cfg.get(key, "")).strip()]
    if missing:
        detail = f"Missing required key(s): {', '.join(missing)}"
        return _mk_rule("required_keys", False, detail), [detail]
    return _mk_rule("required_keys", True, "All required keys are present"), []


def _validate_app_id(expected_app_id: Optional[str], path: str, app_cfg: Dict[str, Any]) -> Tuple[RuleResult, List[str]]:
    errors: List[str] = []
    cfg_app_id = str(app_cfg.get("app_id", "")).strip()

    filename = os.path.splitext(os.path.basename(path))[0]
    if filename != "app" and cfg_app_id != filename:
        errors.append(f"app_id '{cfg_app_id}' must match filename '{filename}'")

    if not APP_ID_PATTERN.fullmatch(cfg_app_id):
        errors.append(f"app_id '{cfg_app_id}' must match pattern {APP_ID_PATTERN.pattern}")

    if expected_app_id and cfg_app_id != expected_app_id:
        errors.append(f"app_id '{cfg_app_id}' does not match requested app id '{expected_app_id}'")

    if errors:
        return _mk_rule("app_id", False, "; ".join(errors)), errors
    return _mk_rule("app_id", True, f"app_id '{cfg_app_id}' is valid"), []


def _validate_deployment(app_cfg: Dict[str, Any]) -> Tuple[List[RuleResult], List[str]]:
    deployment = app_cfg.get("deployment")
    if deployment in (None, ""):
        return [_mk_rule("deployment", True, "No deployment block present")], []

    if not isinstance(deployment, dict):
        detail = "deployment must be a mapping if present"
        return [_mk_rule("deployment", False, detail)], [detail]

    logical_instances = deployment.get("logical_instances")
    if not isinstance(logical_instances, list) or not logical_instances:
        detail = "deployment.logical_instances must be a non-empty list"
        return [_mk_rule("deployment.logical_instances", False, detail)], [detail]

    rules: List[RuleResult] = []
    errors: List[str] = []
    li_default_agents: List[str] = []

    for idx, logical_instance in enumerate(logical_instances):
        prefix = f"deployment.logical_instances[{idx}]"
        if not isinstance(logical_instance, dict):
            detail = f"{prefix} must be a mapping"
            rules.append(_mk_rule(prefix, False, detail))
            errors.append(detail)
            continue

        logical_id = str(logical_instance.get("id", "")).strip()
        default_agent = str(logical_instance.get("default_agent", "")).strip()
        physical_instances_raw = logical_instance.get("physical_instances")

        if not logical_id:
            detail = f"{prefix}.id is required"
            rules.append(_mk_rule(f"{prefix}.id", False, detail))
            errors.append(detail)
        else:
            rules.append(_mk_rule(f"{prefix}.id", True, f"id='{logical_id}'"))

        if not default_agent:
            detail = f"{prefix}.default_agent is required"
            rules.append(_mk_rule(f"{prefix}.default_agent", False, detail))
            errors.append(detail)
        else:
            rules.append(_mk_rule(f"{prefix}.default_agent", True, f"default_agent='{default_agent}'"))
            li_default_agents.append(default_agent)

        try:
            physical_instances = int(physical_instances_raw)
            if physical_instances <= 0:
                raise ValueError
            rules.append(_mk_rule(f"{prefix}.physical_instances", True, f"physical_instances={physical_instances}"))
        except Exception:
            detail = f"{prefix}.physical_instances must be a positive integer"
            rules.append(_mk_rule(f"{prefix}.physical_instances", False, detail))
            errors.append(detail)

    top_level_default_agent = str(app_cfg.get("default_agent", "")).strip()
    if li_default_agents and top_level_default_agent not in li_default_agents:
        detail = "top-level default_agent must match one logical_instances default_agent"
        rules.append(_mk_rule("deployment.default_agent_consistency", False, detail))
        errors.append(detail)
    else:
        rules.append(_mk_rule("deployment.default_agent_consistency", True, "default agent consistency ok"))

    return rules, errors


def validate_app_descriptor(path: str, expected_app_id: Optional[str] = None) -> ValidationReport:
    raw_cfg = _safe_load_yaml(path)
    app_cfg = _as_app(raw_cfg)

    inferred_app_id = str(app_cfg.get("app_id", "")).strip() or os.path.splitext(os.path.basename(path))[0]
    report_app_id = expected_app_id or inferred_app_id

    rules: List[RuleResult] = []
    errors: List[str] = []

    if not raw_cfg:
        detail = "YAML file is empty or unreadable"
        rules.append(_mk_rule("yaml_parse", False, detail))
        errors.append(detail)
        return ValidationReport(
            app_id=report_app_id,
            path=path,
            passed=False,
            rules=rules,
            errors=errors,
        )

    required_rule, required_errors = _validate_required_keys(app_cfg)
    rules.append(required_rule)
    errors.extend(required_errors)

    app_id_rule, app_id_errors = _validate_app_id(expected_app_id, path, app_cfg)
    rules.append(app_id_rule)
    errors.extend(app_id_errors)

    deployment_rules, deployment_errors = _validate_deployment(app_cfg)
    rules.extend(deployment_rules)
    errors.extend(deployment_errors)

    passed = not errors and all(rule.passed for rule in rules)
    return ValidationReport(
        app_id=report_app_id,
        path=path,
        passed=passed,
        rules=rules,
        errors=errors,
    )


def _discover_descriptor_paths() -> List[Tuple[str, str]]:
    discovered: Dict[str, str] = {}

    if os.path.isdir(APP_CONFIG_DIR):
        for filename in os.listdir(APP_CONFIG_DIR):
            if filename.endswith(".yaml"):
                app_id = os.path.splitext(filename)[0]
                discovered.setdefault(app_id, os.path.join(APP_CONFIG_DIR, filename))

    if os.path.isdir(APPS_DIR):
        for app_id in os.listdir(APPS_DIR):
            app_dir = os.path.join(APPS_DIR, app_id)
            if not os.path.isdir(app_dir):
                continue
            local_path = os.path.join(app_dir, "app.yaml")
            if os.path.exists(local_path):
                discovered.setdefault(app_id, local_path)

    return sorted(discovered.items())


def validate_all_app_descriptors() -> List[ValidationReport]:
    reports: List[ValidationReport] = []
    for app_id, path in _discover_descriptor_paths():
        reports.append(validate_app_descriptor(path, expected_app_id=app_id))
    return reports


def _print_report(report: ValidationReport) -> None:
    print(f"[{report.app_id}] {report.path}")
    for rule in report.rules:
        status = "PASS" if rule.passed else "FAIL"
        print(f"  - {status} {rule.rule}: {rule.detail}")
    print(f"  => {'PASS' if report.passed else 'FAIL'}")
    if report.errors:
        print("  errors:")
        for err in report.errors:
            print(f"    - {err}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Validate IAS app descriptor YAML files")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--app-id", help="Validate one app by id")
    mode.add_argument("--all", action="store_true", help="Validate all discovered app descriptors")
    args = parser.parse_args(argv)

    if args.all:
        reports = validate_all_app_descriptors()
    else:
        candidate_paths = [
            os.path.join(APP_CONFIG_DIR, f"{args.app_id}.yaml"),
            os.path.join(APPS_DIR, args.app_id, "app.yaml"),
        ]
        path = next((candidate for candidate in candidate_paths if os.path.exists(candidate)), None)
        if not path:
            print(f"[{args.app_id}] descriptor not found", file=sys.stderr)
            return 1
        reports = [validate_app_descriptor(path, expected_app_id=args.app_id)]

    for report in reports:
        _print_report(report)
        print()

    return 0 if all(report.passed for report in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
