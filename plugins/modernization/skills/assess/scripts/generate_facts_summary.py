#!/usr/bin/env python3
"""
generate_facts_summary.py

Aggregates individual skill result files (result-*.json) from the facts directory
into a single project-facts.md report.

Usage:
    python generate_facts_summary.py --facts-dir <path/to/engines/facts> --output-dir <path/to/report-dir>
"""

import argparse
import glob
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any


# ---------------------------------------------------------------------------
# Category mapping for assessment findings
# ---------------------------------------------------------------------------

CATEGORY_RULES = [
    (["logging", "instrumentation", "telemetry"], "\U0001f4ca Observability & Monitoring"),
    (["container", "docker", "image", "base image"], "\U0001f433 Containerization"),
    (["test", "testing"], "\U0001f9ea Testing"),
    (["language", "embedded", "script"], "\U0001f4bb Programming Languages"),
    (["xml", "config", "settings", "profile"], "\u2699\ufe0f Configuration"),
    (["servlet", "server", "runtime", "environment"], "\U0001f5a5\ufe0f Runtime Environment"),
    (["port", "network", "protocol", "communication"], "\U0001f310 Networking & Communication"),
    (["service", "external", "dependency", "dependencies"], "\U0001f517 Dependencies & Services"),
    (["orchestration", "compose", "kubernetes"], "\u26a1 Orchestration"),
    (["health", "readiness", "liveness"], "\u2764\ufe0f Health Monitoring"),
    (["application name", "application type", "version", "operating system"], "\U0001f4e6 Application Metadata"),
    (["architecture", "pattern"], "\U0001f3d7\ufe0f Architecture"),
    (["security", "auth", "license", "compliance"], "\U0001f512 Security & Compliance"),
    (["data", "storage", "volume"], "\U0001f4be Data & Storage"),
    (["resource", "hardware", "limits"], "\u26a1 Resources"),
]


def categorize(item_name: str) -> str:
    lower = item_name.lower()
    for keywords, category in CATEGORY_RULES:
        if any(kw in lower for kw in keywords):
            return category
    return "\U0001f4cb General"


# ---------------------------------------------------------------------------
# Evidence selection — determines when and which evidence to display
# and SelectKeyEvidence
# ---------------------------------------------------------------------------

def should_show_evidence(item_name: str, finding: str, confidence: str, result_data: dict) -> bool:
    name = (item_name or "").lower()
    ft = (finding or "").lower()

    # Quantitative findings
    if any(tok in ft for tok in ["mb", "gb", "cpu", "memory", "replica", "port", "version"]):
        return True
    # Security
    if any(tok in name for tok in ["security", "auth", "compliance"]):
        return True
    # Architecture
    if any(tok in name for tok in ["architecture", "pattern", "orchestration"]):
        return True
    # Low confidence
    if confidence in ("medium", "low"):
        return True
    # Structured data present
    if any(k in result_data for k in ["instrumentation_details", "log_levels", "container_config"]):
        return True
    # Negative / trivial
    if "not detected" in ft or "no " in ft:
        return False
    # Non-trivial text
    return finding is not None and len(finding) > 50


def select_key_evidence(item_name: str, result_data: dict) -> list[str]:
    evidence: list[str] = []
    name = (item_name or "").lower()

    raw = result_data.get("evidence", [])
    if not isinstance(raw, list):
        raw = []
    all_ev = [str(e) for e in raw if e]

    if all_ev:
        if any(tok in name for tok in ["config", "settings", "environment"]):
            evidence.extend(e for e in all_ev if any(c in e for c in ["=", ":", "json", "yaml"]))
            evidence = evidence[:3]
        elif any(tok in name for tok in ["logging", "instrumentation", "monitoring"]):
            evidence.extend(e for e in all_ev if any(c in e for c in ["framework", "provider", "level", "usage"]))
            evidence = evidence[:3]
        elif any(tok in name for tok in ["container", "image", "docker"]):
            evidence.extend(e for e in all_ev if any(c in e for c in ["mcr.", "MB", "stage", "layer"]))
            evidence = evidence[:3]
        elif any(tok in name for tok in ["dependencies", "package", "language"]):
            evidence.extend(e for e in all_ev if any(c in e for c in ["package", "version", "dependency"]))
            evidence = evidence[:4]
        elif any(tok in name for tok in ["security", "auth"]):
            evidence.extend(all_ev[:5])
        elif any(tok in name for tok in ["architecture", "pattern", "type"]):
            evidence.extend(e for e in all_ev if any(c in e for c in ["class", "layer", "service", "pattern"]))
            evidence = evidence[:3]
        else:
            prioritized = sorted(all_ev, key=lambda e: (-len(e.split()), -int("." in e or ":" in e)))
            evidence.extend(prioritized[:3])

    # Structured evidence fallback
    if len(evidence) < 3:
        _add_structured_evidence(evidence, name, result_data)

    return evidence[:5]


def _add_structured_evidence(evidence: list[str], name: str, result_data: dict) -> None:
    if any(tok in name for tok in ["logging", "instrumentation"]):
        details = result_data.get("instrumentation_details", {})
        if isinstance(details, dict):
            fw = details.get("logging_framework")
            if fw:
                evidence.append(f"Framework: {fw}")
            providers = details.get("log_providers", [])
            if isinstance(providers, list) and providers:
                evidence.append(f"Log providers: {', '.join(str(p) for p in providers if p)}")

    if any(tok in name for tok in ["port", "network"]):
        vals = result_data.get("values", [])
        if isinstance(vals, list) and vals:
            evidence.append(f"Ports: {', '.join(str(v) for v in vals if v)}")

    if any(tok in name for tok in ["resource", "hardware"]):
        vals = result_data.get("values", [])
        if isinstance(vals, list):
            for v in vals:
                vs = str(v)
                if any(tok in vs for tok in ["CPU", "memory", "GB"]):
                    evidence.append(vs)


# ---------------------------------------------------------------------------
# Markdown generation
# ---------------------------------------------------------------------------

def generate_markdown(aggregated: dict) -> str:
    lines: list[str] = []
    data = aggregated.get("data", aggregated)
    detailed_results = data.get("detailed_results", [])

    lines.append("# Application Assessment Report")
    lines.append("")

    if not isinstance(detailed_results, list):
        return "\n".join(lines)

    categories: dict[str, list[dict]] = defaultdict(list)
    for result in detailed_results:
        status = result.get("status", "unknown")
        if status != "success":
            continue
        item_name = result.get("input_name", "Unknown")
        result_data = result.get("result", {})
        if not isinstance(result_data, dict):
            continue
        finding = result_data.get("finding", "")
        if finding:
            cat = categorize(item_name or "")
            categories[cat].append(result)

    if categories:
        lines.append("## Key Findings")
        lines.append("")
        for cat in sorted(categories):
            lines.append(f"### {cat}")
            lines.append("")
            for result in categories[cat]:
                item_name = result.get("input_name", "Unknown")
                result_data = result.get("result", {})
                finding = result_data.get("finding", "")
                confidence = result_data.get("confidence", "high")

                lines.append(f"**{item_name}**  ")
                lines.append(finding)

                if should_show_evidence(item_name, finding, confidence, result_data):
                    ev = select_key_evidence(item_name, result_data)
                    if ev:
                        lines.append("")
                        for e in ev:
                            lines.append(f"  - {e}")

                lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Aggregation — reads and combines all fact result files
# ---------------------------------------------------------------------------

def aggregate_facts(facts_dir: str) -> dict[str, Any] | None:
    pattern = os.path.join(facts_dir, "result-*.json")
    files = sorted(glob.glob(pattern))
    if not files:
        print(f"No result files found in {facts_dir}", file=sys.stderr)
        return None

    results: list[dict] = []
    success_count = 0
    na_count = 0
    failed_count = 0

    for f in files:
        try:
            with open(f, encoding="utf-8") as fh:
                data = json.load(fh)
            results.append(data)
            status = data.get("status", "")
            if status == "success":
                success_count += 1
            elif status == "not_applicable":
                na_count += 1
            elif status in ("failed", "error"):
                failed_count += 1
        except Exception as exc:
            print(f"Warning: failed to read {f}: {exc}", file=sys.stderr)

    return {
        "total_items": len(files),
        "success_count": success_count,
        "not_applicable_count": na_count,
        "failed_count": failed_count,
        "data": {
            "metadata": {
                "project_path": facts_dir,
                "analysis_completed": datetime.now(timezone.utc).isoformat(),
            },
            "detailed_results": results,
        },
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Aggregate fact skill results into project-facts.md"
    )
    parser.add_argument(
        "--facts-dir",
        required=True,
        help="Path to engines/facts directory containing result-*.json files",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Directory where project-facts.md will be written",
    )
    args = parser.parse_args()

    if not os.path.isdir(args.facts_dir):
        print(f"Error: facts directory does not exist: {args.facts_dir}", file=sys.stderr)
        sys.exit(1)

    aggregated = aggregate_facts(args.facts_dir)
    if aggregated is None:
        sys.exit(0)

    markdown = generate_markdown(aggregated)

    os.makedirs(args.output_dir, exist_ok=True)
    out_path = os.path.join(args.output_dir, "project-facts.md")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(markdown)

    print(f"project-facts.md written to {out_path} "
          f"({aggregated['success_count']}/{aggregated['total_items']} successful)")


if __name__ == "__main__":
    main()
