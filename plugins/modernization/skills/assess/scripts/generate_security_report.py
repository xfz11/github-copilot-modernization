#!/usr/bin/env python3
"""
generate_security_report.py

Merges CVE and CWE security findings into a unified security assessment report.
Produces security-assessment.json, security-assessment.md, and optionally merges
findings into an existing report.json.

Usage:
    python generate_security_report.py \
      --security-dir <path/to/engines/security> \
      --output-dir <path/to/report-dir> \
      --project-path <path/to/project> \
      [--report-json <path/to/report.json>]
"""

import argparse
import glob
import json
import os
import sys
from datetime import datetime, timezone
from typing import Any


# ---------------------------------------------------------------------------
# Read CWE findings from result-cwe-*.json files
# ---------------------------------------------------------------------------

def read_cwe_findings(security_dir: str) -> tuple[list[dict], int]:
    """Returns (findings, total_rules_assessed)."""
    findings: list[dict] = []
    total_rules = 0

    pattern = os.path.join(security_dir, "result-cwe-*.json")
    for filepath in sorted(glob.glob(pattern)):
        try:
            with open(filepath, encoding="utf-8") as f:
                data = json.load(f)

            values = data.get("result", {}).get("values", [])
            if not isinstance(values, list):
                continue

            total_rules += len(values)

            for item in values:
                if item.get("status") != "FOUND":
                    continue
                evidence = item.get("evidence", {})
                if not isinstance(evidence, dict):
                    evidence = {}
                findings.append({
                    "id": item.get("id", ""),
                    "name": item.get("name", ""),
                    "category": item.get("category", ""),
                    "severity": item.get("severity", ""),
                    "storyPoint": item.get("storyPoint", 1),
                    "description": item.get("description") or f"Security issue: {item.get('name', '')}",
                    "files": evidence.get("files", []),
                    "explanation": evidence.get("explanation", ""),
                })
        except Exception as exc:
            print(f"Warning: failed to read {filepath}: {exc}", file=sys.stderr)

    return findings, total_rules


# ---------------------------------------------------------------------------
# Read CVE findings from cve-assessment-result.json
# ---------------------------------------------------------------------------

def read_cve_findings(security_dir: str) -> list[dict]:
    findings: list[dict] = []
    cve_path = os.path.join(security_dir, "cve-assessment-result.json")

    if not os.path.isfile(cve_path):
        return findings

    try:
        with open(cve_path, encoding="utf-8") as f:
            data = json.load(f)

        if not isinstance(data, list):
            return findings

        for element in data:
            if element.get("status") != "FOUND":
                continue
            evidence = element.get("evidence", {})
            if not isinstance(evidence, dict):
                evidence = {}
            files = evidence.get("files", [])
            if not isinstance(files, list):
                files = []
            explanation = evidence.get("explanation", "")

            findings.append({
                "id": element.get("id", ""),
                "name": element.get("name", ""),
                "category": element.get("category", "CVE"),
                "severity": element.get("severity", "unknown"),
                "storyPoint": element.get("storyPoint", 1),
                "description": explanation,
                "files": [f for f in files if f],
                "explanation": explanation,
            })
    except Exception as exc:
        print(f"Warning: failed to read {cve_path}: {exc}", file=sys.stderr)

    return findings


# ---------------------------------------------------------------------------
# Merge and build report
# ---------------------------------------------------------------------------

def merge_results(
    project_path: str, security_dir: str
) -> dict[str, Any]:
    cwe_findings, total_rules_assessed = read_cwe_findings(security_dir)
    cve_findings = read_cve_findings(security_dir)

    all_findings = cwe_findings + cve_findings

    by_severity: dict[str, int] = {}
    by_category: dict[str, int] = {}
    for f in all_findings:
        sev = f["severity"]
        cat = f["category"]
        by_severity[sev] = by_severity.get(sev, 0) + 1
        by_category[cat] = by_category.get(cat, 0) + 1

    rules_passed = max(0, total_rules_assessed - len(cwe_findings))

    return {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "projectPath": project_path,
        "summary": {
            "totalFindings": len(all_findings),
            "cveCount": len(cve_findings),
            "cweCount": len(cwe_findings),
            "bySeverity": by_severity,
            "byCategory": by_category,
            "totalRulesAssessed": total_rules_assessed,
            "rulesPassed": rules_passed,
        },
        "cveFindings": cve_findings,
        "cweFindings": cwe_findings,
    }


# ---------------------------------------------------------------------------
# Generate markdown report
# ---------------------------------------------------------------------------

def generate_markdown(report: dict) -> str:
    lines: list[str] = []
    summary = report["summary"]

    lines.append("# Security Assessment Report")
    lines.append("")
    lines.append(f"**Generated:** {report['generatedAt']}")
    lines.append("")

    # Summary table
    lines.append("## Summary")
    lines.append("")
    lines.append("| Metric | Count |")
    lines.append("|--------|-------|")
    lines.append(f"| Total Findings | {summary['totalFindings']} |")
    lines.append(f"| CVE Vulnerabilities | {summary['cveCount']} |")
    lines.append(f"| CWE Vulnerabilities | {summary['cweCount']} |")
    lines.append(f"| Total Rules Assessed | {summary['totalRulesAssessed']} |")
    lines.append(f"| Rules Passed | {summary['rulesPassed']} |")
    lines.append("")

    # By severity
    by_severity = summary.get("bySeverity", {})
    if by_severity:
        lines.append("### By Severity")
        lines.append("")
        lines.append("| Severity | Count |")
        lines.append("|----------|-------|")
        for sev in sorted(by_severity):
            lines.append(f"| {sev} | {by_severity[sev]} |")
        lines.append("")

    # CVE findings
    cve_findings = report.get("cveFindings", [])
    if cve_findings:
        lines.append("## CVE Findings (Dependency Vulnerabilities)")
        lines.append("")
        for f in cve_findings:
            lines.append(f"### {f['id']}: {f['name']}")
            lines.append("")
            lines.append(f"- **Severity:** {f['severity']}")
            lines.append(f"- **Story Points:** {f['storyPoint']}")
            if f.get("files"):
                lines.append(f"- **Files:** {', '.join(f['files'])}")
            lines.append("")
            if f.get("explanation"):
                lines.append(f["explanation"])
                lines.append("")

    # CWE findings
    cwe_findings = report.get("cweFindings", [])
    if cwe_findings:
        lines.append("## CWE Findings (Code-Level Vulnerabilities)")
        lines.append("")
        for f in cwe_findings:
            lines.append(f"### {f['id']}: {f['name']}")
            lines.append("")
            lines.append(f"- **Category:** {f['category']}")
            lines.append(f"- **Severity:** {f['severity']}")
            lines.append(f"- **Story Points:** {f['storyPoint']}")
            if f.get("files"):
                lines.append(f"- **Files:** {', '.join(f['files'])}")
            lines.append("")
            if f.get("explanation"):
                lines.append(f"> {f['explanation']}")
                lines.append("")

    if summary["totalFindings"] == 0:
        lines.append("## No security vulnerabilities found.")
        lines.append("")
        lines.append(
            "The assessment did not detect any CVE or CWE vulnerabilities in the codebase."
        )

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Merge into report.json
# ---------------------------------------------------------------------------

def to_unified_findings(report: dict) -> list[dict]:
    """Convert to the unified format used in report.json."""
    findings = []
    for f in report.get("cveFindings", []) + report.get("cweFindings", []):
        findings.append({
            "id": f["id"],
            "title": f["name"],
            "category": f["category"],
            "severity": f["severity"],
            "description": f.get("description", ""),
            "evidence": {
                "files": f.get("files", []),
                "explanation": f.get("explanation", ""),
            },
            "storyPoint": f.get("storyPoint", 1),
        })
    return findings


def merge_into_report_json(report_json_path: str, unified_findings: list[dict]) -> None:
    """Adds a top-level 'security' property to an existing report.json."""
    try:
        if os.path.isfile(report_json_path):
            with open(report_json_path, encoding="utf-8") as f:
                root = json.load(f)
        else:
            root = {
                "metadata": {
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "note": "Security-only report (AppCAT was not run or failed)",
                }
            }

        root["security"] = unified_findings

        os.makedirs(os.path.dirname(report_json_path) or ".", exist_ok=True)
        with open(report_json_path, "w", encoding="utf-8") as f:
            json.dump(root, f, indent=2)

        print(
            f"Security findings merged into {report_json_path} ({len(unified_findings)} findings)"
        )
    except Exception as exc:
        print(
            f"Warning: failed to merge security findings into report.json: {exc}",
            file=sys.stderr,
        )


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Merge CVE + CWE findings into a unified security assessment report"
    )
    parser.add_argument(
        "--security-dir",
        required=True,
        help="Path to engines/security directory containing result-cwe-*.json and cve-assessment-result.json",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Directory where security-assessment.json and security-assessment.md will be written",
    )
    parser.add_argument(
        "--project-path",
        default="",
        help="Project path to include in the report metadata",
    )
    parser.add_argument(
        "--report-json",
        default=None,
        help="Path to report.json to merge security findings into (optional)",
    )
    args = parser.parse_args()

    if not os.path.isdir(args.security_dir):
        print(f"Error: security directory does not exist: {args.security_dir}", file=sys.stderr)
        sys.exit(1)

    report = merge_results(args.project_path, args.security_dir)

    # Write JSON report
    os.makedirs(args.output_dir, exist_ok=True)
    json_path = os.path.join(args.output_dir, "security-assessment.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    # Write Markdown report
    md_path = os.path.join(args.output_dir, "security-assessment.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(generate_markdown(report))

    print(
        f"Security report written to {args.output_dir} "
        f"(CVE: {report['summary']['cveCount']}, CWE: {report['summary']['cweCount']})"
    )

    # Optionally merge into report.json
    if args.report_json:
        unified = to_unified_findings(report)
        merge_into_report_json(args.report_json, unified)


if __name__ == "__main__":
    main()
