#!/usr/bin/env python3
"""
generate_reports.py

Generates summary.md and report.html / index.html + per-app HTML pages
from AppCAT report.json output.

Usage:
    Single repo (creates summary.md + report.html):
        python generate_reports.py --report path/to/report.json --output path/to/output/

    Multi repo aggregate (creates summary.md + index.html + per-app HTML pages):
        python generate_reports.py --reports path/to/repo1/report.json path/to/repo2/report.json
                                   --repo-names repo1 repo2
                                   --output path/to/output/ --multi-repo

    Azure Migrate summary format:
        python generate_reports.py --report path/to/report.json --output path/to/output/
                                   --azure-migrate
"""

import argparse
import html
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime
from typing import Optional

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def get_array_as_string(node) -> Optional[str]:
    if isinstance(node, list):
        values = [str(v) for v in node if v is not None and str(v).strip()]
        return ", ".join(values) if values else None
    if isinstance(node, str) and node.strip():
        return node.strip()
    return None


def merge_distinct_csv(existing: str, additional: str) -> str:
    values = set()
    for source in [existing, additional]:
        if not source or source.upper() == "N/A":
            continue
        for token in source.split(","):
            t = token.strip()
            if t:
                values.add(t)
    if not values:
        return "N/A"
    return ", ".join(sorted(values, key=str.lower))


def get_app_anchor_id(app_name: str) -> str:
    lower = app_name.lower()
    chars = [c if c.isalnum() else "-" for c in lower]
    cleaned = "".join(chars)
    while "--" in cleaned:
        cleaned = cleaned.replace("--", "-")
    cleaned = cleaned.strip("-")
    return f"app-{cleaned}"


def get_severity_rank(severity: Optional[str]) -> int:
    if not severity:
        return 999
    return {"mandatory": 0, "potential": 1, "optional": 2, "information": 3}.get(
        severity.strip().lower(), 999
    )


def get_severity_score(severity: Optional[str]) -> int:
    if not severity:
        return 0
    return {"mandatory": 4, "potential": 3, "optional": 2, "information": 1}.get(
        severity.strip().lower(), 0
    )


def map_target_id_to_platform(target_id: str) -> Optional[str]:
    lower = target_id.lower()
    if "aks" in lower or "kubernetes" in lower:
        return "AKS"
    if lower == "aca" or "container-apps" in lower or "container_apps" in lower:
        return "ACA"
    if "appservice" in lower or "app-service" in lower or "app_service" in lower:
        return "AppService"
    return None


def is_dotnet_app(language: str) -> bool:
    return ".net" in language.lower() or "c#" in language.lower() or "vb.net" in language.lower()


PLATFORM_DISPLAY_NAMES = {
    "AppService": "Azure App Service",
    "AKS": "Azure Kubernetes Service",
    "ACA": "Azure Container Apps",
}

LOGICAL_PLATFORMS = ["AppService", "AKS", "ACA"]


def get_platform_preference_order(platform: str) -> int:
    return {"aks": 0, "aca": 1, "appservice": 2}.get(platform.lower(), 3)


def get_effort_label(effort: float) -> str:
    if effort <= 10:
        return "S"
    if effort <= 40:
        return "M"
    if effort <= 80:
        return "L"
    return "XL"


# ---------------------------------------------------------------------------
# Service recommendation mappings
# ---------------------------------------------------------------------------

def load_service_mapping(json_path: str) -> dict:
    """Loads a recommend-service-mapping.json file and returns a dict keyed by ruleId."""
    if not os.path.isfile(json_path):
        return {}
    with open(json_path, encoding="utf-8") as f:
        data = json.load(f)
    index = {}
    for entry in data.get("recommendations", []):
        rule_id = entry.get("ruleId", "")
        if rule_id and rule_id not in index:
            index[rule_id] = entry
    return index


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

class AppInfo:
    def __init__(self, name: str):
        self.name = name
        self.app_display_name = name
        self.repo_name = ""
        self.language = "N/A"
        self.frameworks = "N/A"
        self.build_tools = "N/A"
        self.properties: dict = {}
        self.total_incidents = 0
        self.cloud_incidents = 0
        self.upgrade_incidents = 0
        self.mandatory_incidents = 0
        self.potential_incidents = 0
        self.effort = 0.0
        self.rule_incident_counts: dict[str, int] = {}
        self.all_rules: set = set()
        self.cloud_rules: set = set()
        self.upgrade_rules: set = set()
        self.version_upgrade_rules: set = set()
        self.mandatory_rules: set = set()
        self.potential_rules: set = set()
        self.optional_rules: set = set()
        self.platform_severity_score: dict[str, int] = {}
        self.platform_effort: dict[str, float] = {}
        self.platform_mandatory_rules: dict[str, set] = {}
        self.platform_containerization_rules: dict[str, set] = {}

    @property
    def total_issues(self): return len(self.all_rules)
    @property
    def cloud_issues(self): return len(self.cloud_rules)
    @property
    def upgrade_issues(self): return len(self.upgrade_rules)
    @property
    def mandatory_issues(self): return len(self.mandatory_rules)
    @property
    def potential_issues(self): return len(self.potential_rules)
    @property
    def optional_issues(self): return len(self.optional_rules)


class IncidentDetail:
    def __init__(self, rule_id: str, severity: Optional[str], file_path: Optional[str],
                 line: Optional[int], aks_effort: float):
        self.rule_id = rule_id
        self.severity = severity
        self.file_path = file_path
        self.line = line
        self.aks_effort = aks_effort


def parse_projects_from_json(root: dict):
    rules: dict = root.get("rules", {})
    apps: dict[str, AppInfo] = {}
    app_incidents: dict[str, list[IncidentDetail]] = {}
    global_issues: dict[str, dict] = {}

    for project in root.get("projects", []):
        props = project.get("properties", {}) or {}
        repo_name = props.get("repo")
        app_key = repo_name if repo_name else (props.get("appName") or "Others")

        if app_key not in apps:
            app = AppInfo(app_key)
            display_name = props.get("appName") or app_key
            app.app_display_name = display_name
            app.repo_name = repo_name if (repo_name and repo_name != display_name) else ""
            app.language = get_array_as_string(props.get("languages")) or "N/A"
            app.frameworks = get_array_as_string(props.get("frameworks")) or "N/A"
            app.build_tools = get_array_as_string(props.get("tools")) or "N/A"
            app.properties = props
            apps[app_key] = app
        else:
            app = apps[app_key]
            new_lang = get_array_as_string(props.get("languages"))
            if new_lang:
                app.language = merge_distinct_csv(app.language, new_lang)
            new_fw = get_array_as_string(props.get("frameworks"))
            if new_fw:
                app.frameworks = merge_distinct_csv(app.frameworks, new_fw)
            new_tools = get_array_as_string(props.get("tools"))
            if new_tools:
                app.build_tools = merge_distinct_csv(app.build_tools, new_tools)
            if not app.properties and props:
                app.properties = props

        dotnet = is_dotnet_app(app.language)
        incidents_list = app_incidents.setdefault(app_key, [])

        for incident in project.get("incidents", []):
            rule_id = incident.get("ruleId", "")
            if not rule_id or rule_id not in rules:
                continue
            rule_obj = rules[rule_id]
            app.total_incidents += 1

            labels = [str(l) for l in rule_obj.get("labels", []) if l]
            has_domain_label = any(l.lower().startswith("domain=") for l in labels)
            is_cloud = any(l.lower() == "domain=cloud-readiness" for l in labels)
            is_upgrade = any(l.lower().endswith("-upgrade") for l in labels)
            is_containerization = any(l.lower() == "category=containerization" for l in labels)

            if not has_domain_label and dotnet:
                is_cloud = True

            if is_cloud:
                app.cloud_incidents += 1
            if is_upgrade:
                app.upgrade_incidents += 1

            app.rule_incident_counts[rule_id] = app.rule_incident_counts.get(rule_id, 0) + 1

            # Effort (per unique rule, AKS-first)
            if rule_id not in app.all_rules:
                aks_eff = 0.0
                targets = incident.get("targets", {})
                for tid, tdata in targets.items():
                    if isinstance(tdata, dict) and map_target_id_to_platform(tid) == "AKS":
                        aks_eff = float(tdata.get("effort", 0) or 0)
                        break
                if aks_eff == 0:
                    aks_eff = float(rule_obj.get("effort", 0) or 0)
                app.effort += aks_eff

            app.all_rules.add(rule_id)
            if is_cloud:
                app.cloud_rules.add(rule_id)
            if is_upgrade:
                app.upgrade_rules.add(rule_id)
                categories = [l[len("category="):] for l in labels if l.lower().startswith("category=")]
                is_deprecated_only = bool(categories) and all(c.lower() == "deprecated-apis" for c in categories)
                if not is_deprecated_only:
                    app.version_upgrade_rules.add(rule_id)

            severity = rule_obj.get("severity")
            if severity:
                sev_lower = severity.lower()
                if sev_lower == "mandatory":
                    app.mandatory_incidents += 1
                    app.mandatory_rules.add(rule_id)
                elif sev_lower == "potential":
                    app.potential_incidents += 1
                    app.potential_rules.add(rule_id)
                elif sev_lower == "optional":
                    app.optional_rules.add(rule_id)

            # Global issue tracking
            if rule_id not in global_issues:
                global_issues[rule_id] = {
                    "title": rule_obj.get("title", rule_id),
                    "apps": set(),
                    "incident_count": 0,
                }
            global_issues[rule_id]["apps"].add(app_key)
            global_issues[rule_id]["incident_count"] += 1

            # Per-platform metrics
            for tid, tdata in incident.get("targets", {}).items():
                if not isinstance(tdata, dict):
                    continue
                platform = map_target_id_to_platform(tid)
                if not platform:
                    continue
                t_sev = tdata.get("severity")
                score = get_severity_score(t_sev)
                t_eff = float(tdata.get("effort", 0) or 0)
                app.platform_severity_score[platform] = app.platform_severity_score.get(platform, 0) + score
                app.platform_effort[platform] = app.platform_effort.get(platform, 0.0) + t_eff
                if t_sev and t_sev.lower() == "mandatory":
                    app.platform_mandatory_rules.setdefault(platform, set()).add(rule_id)
                if is_containerization:
                    app.platform_containerization_rules.setdefault(platform, set()).add(rule_id)

            # IncidentDetail
            incident_aks_eff = 0.0
            for tid, tdata in incident.get("targets", {}).items():
                if isinstance(tdata, dict) and map_target_id_to_platform(tid) == "AKS":
                    incident_aks_eff = float(tdata.get("effort", 0) or 0)
                    break
            if incident_aks_eff == 0:
                incident_aks_eff = float(rule_obj.get("effort", 0) or 0)

            file_path = incident.get("location")
            line_val = incident.get("line")
            line = int(line_val) if line_val is not None else None
            incidents_list.append(IncidentDetail(rule_id, severity, file_path, line, incident_aks_eff))

    return apps, app_incidents, rules, global_issues


# ---------------------------------------------------------------------------
# Platform recommendation
# ---------------------------------------------------------------------------

def get_recommended_target_platform(app: AppInfo):
    if is_dotnet_app(app.language):
        if ".netframework" in app.frameworks.lower():
            return ("App Service MI",
                    "Legacy .NET Framework application recommended for App Service with Managed Instance for Windows compatibility.")
        return ("App Service (Linux)",
                "Modern .NET application recommended for App Service on Linux for best performance and cost efficiency.")

    candidates = []
    for platform in LOGICAL_PLATFORMS:
        mandatory_count = len(app.platform_mandatory_rules.get(platform, set()))
        effort = app.platform_effort.get(platform, 0.0)
        containerization_count = len(app.platform_containerization_rules.get(platform, set()))
        display = PLATFORM_DISPLAY_NAMES.get(platform, platform)
        pref = get_platform_preference_order(platform)
        candidates.append((platform, display, mandatory_count, effort, containerization_count, pref))

    candidates.sort(key=lambda x: (x[2], x[3], x[4], x[5]))
    best = candidates[0]
    runner_up = candidates[1]

    if best[2] != runner_up[2]:
        rationale = f"Fewest mandatory blockers ({best[2]}) among target platforms."
    elif abs(best[3] - runner_up[3]) > 0.01:
        rationale = f"Tied on mandatory blockers ({best[2]}). Lowest migration effort among target platforms."
    elif best[4] != runner_up[4]:
        rationale = (f"Tied on mandatory blockers ({best[2]}) and effort. "
                     f"Fewest containerization issues ({best[4]}) among target platforms.")
    else:
        rationale = (f"Tied on mandatory blockers ({best[2]}), effort, and containerization issues. "
                     "Preferred platform for container-ready workloads.")

    return (best[1], rationale)


# ---------------------------------------------------------------------------
# summary.md generation
# ---------------------------------------------------------------------------

def generate_standard_summary(root: dict) -> str:
    metadata = root.get("metadata", {})
    target_names = metadata.get("targetDisplayNames", [])
    target_services_text = ", ".join(str(t) for t in target_names) if target_names else "N/A"

    producer = str(root.get("producer", ""))
    is_java = "java" in producer.lower()

    rules = root.get("rules", {})
    projects = root.get("projects", [])

    # Group projects by appName
    projects_by_app: dict[str, list] = {}
    for p in projects:
        props = p.get("properties", {}) or {}
        app_name = props.get("appName") or "Others"
        projects_by_app.setdefault(app_name, []).append(p)

    # Statistics section
    stats_lines = []
    for app_name, app_projects in projects_by_app.items():
        rule_ids: set = set()
        for p in app_projects:
            for inc in p.get("incidents", []):
                if isinstance(inc, dict):
                    rid = inc.get("ruleId")
                    labels = [str(l) for l in rules.get(rid, {}).get("labels", []) if l] if rid else []
                    # Java: only type=violation
                    if is_java and "type=violation" not in labels:
                        continue
                    if rid:
                        rule_ids.add(rid)

        mandatory = potential = optional = 0
        for rid in rule_ids:
            sev = (rules.get(rid) or {}).get("severity", "").lower()
            if sev == "mandatory":
                mandatory += 1
            elif sev == "potential":
                potential += 1
            elif sev == "optional":
                optional += 1

        stats_lines.append(f"**Name: {app_name}**\n"
                            f"- Mandatory: {mandatory} issues\n"
                            f"- Potential: {potential} issues\n"
                            f"- Optional: {optional} issues\n")

    stats_section = (
        "## Overall Statistics\n\n"
        f"**Total Applications**: {len(projects_by_app)}\n\n"
        + "\n".join(stats_lines)
        + "\n> **Severity Levels Explained:**\n"
        "> - **Mandatory**: The issue has to be resolved for the migration to be successful.\n"
        "> - **Potential**: This issue may be blocking in some situations but not in others. "
        "These issues should be reviewed to determine whether a change is required or not.\n"
        "> - **Optional**: The issue discovered is real issue fixing which could improve the app "
        "after migration, however it is not blocking."
    )

    # Application profiles
    profile_parts = []
    for app_name, app_projects in projects_by_app.items():
        first = app_projects[0]
        props = first.get("properties", {}) or {}
        frameworks = get_array_as_string(props.get("frameworks")) or "N/A"
        languages = get_array_as_string(props.get("languages")) or "N/A"
        tools = get_array_as_string(props.get("tools")) or "N/A"

        # Collect rule incidents with language-specific filtering
        rule_incidents: dict[str, int] = {}
        for p in app_projects:
            for inc in p.get("incidents", []):
                if not isinstance(inc, dict):
                    continue
                rid = inc.get("ruleId")
                if not rid:
                    continue
                labels = [str(l) for l in inc.get("labels", []) if l]
                if is_java and "type=violation" not in labels:
                    continue
                rule_incidents[rid] = rule_incidents.get(rid, 0) + 1

        # Group by severity
        issues_by_severity: dict[str, list] = {}
        for rid, count in rule_incidents.items():
            rule = rules.get(rid)
            if not rule:
                continue
            sev = rule.get("severity", "information").lower()
            # Java: skip rules without domain label; .NET: include all
            if is_java:
                rule_labels = [str(l) for l in rule.get("labels", []) if l]
                domain = next((l[len("domain="):] for l in rule_labels if l.lower().startswith("domain=")), None)
                if not domain:
                    continue
            title = rule.get("title", rid)
            issues_by_severity.setdefault(sev, []).append((rid, title, count))

        key_findings_parts = []
        for sev in ["mandatory", "potential", "optional"]:
            if sev not in issues_by_severity:
                continue
            issues = issues_by_severity[sev]
            total_incidents = sum(c for _, _, c in issues)
            cap = sev[0].upper() + sev[1:]
            issue_lines = "\n".join(
                f"  - <!--ruleid={rid}-->{title} ({count} location{'s' if count > 1 else ''} found)"
                for rid, title, count in issues
            )
            key_findings_parts.append(f"- **{cap} Issues ({total_incidents} locations)**:\n{issue_lines}")

        key_findings = "\n".join(key_findings_parts)

        # Java: add JDK version
        extra = ""
        if is_java:
            jdk = props.get("jdkVersion")
            if jdk and jdk != "N/A":
                extra = f"- **JDK Version**: {jdk}\n"

        profile = (
            f"### Name: {app_name}\n"
            f"{extra}"
            f"- **Frameworks**: {frameworks}\n"
            f"- **Languages**: {languages}\n"
            f"- **Build Tools**: {tools}\n\n"
            f"**Key Findings**:\n{key_findings}" if key_findings else
            f"### Name: {app_name}\n"
            f"{extra}"
            f"- **Frameworks**: {frameworks}\n"
            f"- **Languages**: {languages}\n"
            f"- **Build Tools**: {tools}\n\n"
            f"**Key Findings**:"
        )
        profile_parts.append(profile)

    profiles_section = "\n\n".join(profile_parts)

    return (
        "# Modernization Assessment Summary\n\n"
        f"**Target Azure Services**: {target_services_text}\n\n"
        f"{stats_section}\n\n"
        "## Applications Profile\n\n"
        f"{profiles_section}\n\n"
        "## Next Steps\n\n"
        "For comprehensive migration guidance and best practices, visit:\n"
        "- [GitHub Copilot modernization](https://aka.ms/ghcp-appmod)\n\n"
        "Have questions or suggestions? [Share your feedback](https://aka.ms/ghcp-appmod/feedback)\n"
    )


def generate_azure_migrate_summary(root: dict) -> str:
    metadata = root.get("metadata", {})
    target_ids = [str(t) for t in metadata.get("targetIds", [])]
    azure_targets = {
        "azure-appservice", "azure-aks", "azure-container-apps",
        "AppService.Windows", "AppService.Linux", "AKS.Linux", "AKS.Windows",
        "ACA", "AppServiceContainer.Linux", "AppServiceContainer.Windows",
        "AppServiceManagedInstance.Windows",
    }
    filtered_targets = [t for t in target_ids if t in azure_targets]
    if not filtered_targets:
        return ""

    rules = root.get("rules", {})
    rows = []

    for project in root.get("projects", []):
        props = project.get("properties", {}) or {}
        app_name = props.get("appName")
        if not app_name:
            continue

        incidents_by_rule: dict[str, dict] = {}
        for inc in project.get("incidents", []):
            if not isinstance(inc, dict):
                continue
            rid = inc.get("ruleId")
            if not rid:
                continue
            labels = [str(l) for l in inc.get("labels", []) if l]
            if labels and "type=violation" not in labels:
                continue
            ent = incidents_by_rule.setdefault(rid, {"count": 0, "targets": inc.get("targets", {})})
            ent["count"] += 1

        for rid, data in incidents_by_rule.items():
            rule = rules.get(rid)
            if not rule:
                continue
            links_parts = []
            for link in rule.get("links", []):
                url = link.get("url", "")
                title = link.get("title", "Link")
                if url:
                    links_parts.append(f"[{title}]({url})")
            links_str = ",".join(links_parts)

            # Group targets by severity-effort
            target_groups: dict[str, list] = {}
            for tid, tdata in data["targets"].items():
                if tid not in filtered_targets:
                    continue
                if not isinstance(tdata, dict):
                    continue
                t_sev = tdata.get("severity") or rule.get("severity", "")
                t_eff = tdata.get("effort") or rule.get("effort", 0)
                key = f"{t_sev}-{t_eff}"
                target_groups.setdefault(key, []).append(tid)

            for group_key, tids in target_groups.items():
                parts = group_key.split("-", 1)
                severity = parts[0]
                effort = int(parts[1]) if len(parts) > 1 else 0
                target_services = ",".join(tids)
                rows.append({
                    "app_name": app_name,
                    "target_services": target_services,
                    "rule_id": rid,
                    "title": rule.get("title", ""),
                    "criticality": severity,
                    "effort": effort,
                    "links": links_str,
                    "incident_count": data["count"],
                })

    if not rows:
        return ""

    table_rows = "\n".join(
        f"| {i+1} | {r['app_name']} | {r['target_services']} | {r['rule_id']} | "
        f"{r['title']} | {r['criticality']} | {r['effort']} | {r['links']} | {r['incident_count']} |"
        for i, r in enumerate(rows)
    )

    return (
        "# Assessment Report - Issues Summary\n\n"
        "| # | Web-app name | Target Ids | Issue Id | Issue Title | Criticality | Effort | Links | Incident Number |\n"
        "|-|-|-|-|-|-|-|-|-|\n"
        f"{table_rows}\n"
    )


# ---------------------------------------------------------------------------
# CSS shared between HTML pages
# ---------------------------------------------------------------------------

APP_PAGE_CSS = """
body{font-family:Segoe UI,Arial,sans-serif;margin:0;background:#fff;color:#1f2933;}
.main{max-width:1440px;margin:24px auto;padding:24px 32px;background:#fff;border-radius:10px;box-shadow:0 4px 24px rgba(15,23,42,0.10), 0 1.5px 6px rgba(15,23,42,0.06);}
h1{font-weight:600;font-size:24px;margin:0 0 8px 0;color:#111827;}
h2{font-weight:600;font-size:18px;margin:18px 0 8px 0;color:#111827;}
table{border-collapse:collapse;width:100%;margin:16px 0;background:#fff;}
th,td{border:none;border-bottom:1px solid #e5e7eb;padding:8px 10px;font-size:13px;}
th{text-align:left;color:#111827;font-weight:600;}
.cards{display:flex;flex-wrap:wrap;gap:12px;margin:16px 0 20px 0;}
.card{flex:1 1 220px;background:#fff;border-radius:8px;border:1px solid #e5e7eb;box-shadow:0 1px 2px rgba(15,23,42,0.08);padding:10px 14px;}
.card-title{font-size:13px;color:#111827;margin-bottom:4px;}
.card-value{font-size:22px;font-weight:600;color:#111827;}
.muted{color:#6b7280;font-size:13px;}
a{color:#2563eb;text-decoration:none;}
a:hover{text-decoration:underline;}
.crit-badge{display:inline-block;padding:2px 10px;border-radius:4px;font-size:12px;font-weight:500;text-align:center;}
.crit-mandatory{border:1px solid #dc2626;color:#dc2626;}
.crit-potential{border:1px solid #2563eb;color:#2563eb;}
.crit-optional{border:1px solid #6b7280;color:#6b7280;}
details.issue-row{margin:0;}
details.issue-row>summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:8px;}
details.issue-row>summary::before{content:'\\276F';font-size:11px;color:#6b7280;transition:transform 0.2s;flex-shrink:0;}
details.issue-row[open]>summary::before{transform:rotate(90deg);}
.incident-table{margin:8px 0 4px 20px;width:auto;}
.incident-table th,.incident-table td{font-size:13px;padding:6px 8px;color:#374151;}
"""

AGGREGATE_CSS = """
body{font-family:Segoe UI,Arial,sans-serif;margin:0;background:#fff;color:#1f2933;}
.main{max-width:1440px;margin:24px auto;padding:24px 32px;background:#fff;border-radius:10px;box-shadow:0 4px 24px rgba(15,23,42,0.10), 0 1.5px 6px rgba(15,23,42,0.06);}
h1{font-weight:600;font-size:26px;margin:0 0 8px 0;color:#111827;}
h2{font-weight:600;font-size:18px;margin:18px 0 8px 0;color:#111827;}
h3{font-weight:600;font-size:15px;margin:16px 0 6px 0;color:#111827;}
table{border-collapse:collapse;width:100%;margin:16px 0;background:#fff;}
th,td{border:none;border-bottom:1px solid #e5e7eb;padding:8px 10px;font-size:13px;}
th{text-align:left;color:#111827;font-weight:600;}
.table-compact th,.table-compact td{padding:10px 16px;}
.col-num{text-align:center;width:180px;}
.cards{display:flex;flex-wrap:wrap;gap:12px;margin:16px 0;}
.card{flex:1 1 180px;background:#fff;border-radius:8px;border:1px solid #e5e7eb;box-shadow:0 1px 2px rgba(15,23,42,0.08);padding:10px 14px;}
.card-title{font-size:13px;color:#111827;margin-bottom:4px;}
.card-value{font-size:22px;font-weight:600;color:#111827;}
.card-value.orange{color:#ea580c;}
.card-value.red{color:#dc2626;}
.section{background:#fff;border-radius:8px;border:1px solid #e5e7eb;box-shadow:0 1px 2px rgba(15,23,42,0.04);padding:12px 16px;margin:16px 0;}
a{color:#2563eb;text-decoration:none;}
a:hover{text-decoration:underline;}
.report-header{display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:20px;}
.report-header .header-left h1{margin:0 0 4px 0;}
.report-header .header-left .subtitle{font-size:14px;color:#6b7280;margin:0;}
.report-header .header-right{text-align:right;font-size:14px;color:#111827;line-height:1.7;}
.nav-tabs{display:flex;gap:0;border-bottom:2px solid #e5e7eb;margin-bottom:20px;}
.nav-tabs a{padding:10px 18px;font-size:14px;font-weight:500;color:#6b7280;text-decoration:none;border-bottom:2px solid transparent;margin-bottom:-2px;transition:color 0.15s,border-color 0.15s;}
.nav-tabs a:hover{color:#2563eb;border-bottom-color:#93c5fd;}
.nav-tabs a.active{color:#2563eb;border-bottom-color:#2563eb;font-weight:600;}
details.report-section{border:none;border-radius:0;margin:0 0 24px 0;background:transparent;box-shadow:none;}
details.report-section>summary{padding:8px 12px;cursor:pointer;list-style:none;display:flex;align-items:center;gap:10px;margin-bottom:4px;border-radius:6px;transition:background 0.15s;}
.section-header{flex:1;}
details.report-section>summary:hover{background:#f3f4f6;}
details.report-section>summary::before{content:'\\276F';font-size:13px;color:#6b7280;transition:transform 0.2s;flex-shrink:0;}
details.report-section[open]>summary::before{transform:rotate(90deg);}
details.report-section[open]>summary{border-bottom:none;}
.section-header .section-title{font-weight:600;font-size:18px;color:#111827;margin:0;}
.section-header .section-desc{font-size:13px;color:#6b7280;margin:2px 0 0 0;}
details.report-section .section-body{padding:0;}
.badge{display:inline-block;padding:2px 10px;border-radius:4px;font-size:12px;font-weight:600;min-width:36px;text-align:center;}
.badge-green{background:#dcfce7;color:#166534;}
.badge-yellow{background:#fef9c3;color:#854d0e;}
.badge-red{background:#fee2e2;color:#991b1b;}
.badge-blue{background:#dbeafe;color:#1e40af;}
.badge-num{display:inline-block;width:28px;height:28px;line-height:28px;border-radius:4px;font-size:12px;font-weight:600;text-align:center;margin:0 2px;}
.badge-num.m{background:#fee2e2;color:#991b1b;}
.badge-num.p{background:#dbeafe;color:#1e40af;}
.badge-num.o{background:#f3f4f6;color:#6b7280;}
.matrix-legend{display:flex;gap:18px;font-size:13px;color:#374151;align-items:center;flex-shrink:0;}
.matrix-legend span::before{content:'';display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px;vertical-align:middle;}
.matrix-legend .leg-m::before{background:#dc2626;}
.matrix-legend .leg-p::before{background:#2563eb;}
.matrix-legend .leg-o::before{background:#9ca3af;}
.callout{display:flex;align-items:flex-start;gap:10px;padding:14px 18px;border-radius:8px;border:1px solid #e5e7eb;background:#f9fafb;font-size:13px;color:#374151;margin:12px 0;}
.callout b{color:#111827;}
.grid-2{display:flex;flex-wrap:wrap;gap:16px;margin:16px 0;}
.grid-2 .panel{flex:1 1 260px;background:#fff;border-radius:8px;border:1px solid #e5e7eb;box-shadow:0 1px 2px rgba(15,23,42,0.04);padding:12px 16px;}
.muted{color:#6b7280;font-size:12px;}
"""

AGGREGATE_JS = """
document.addEventListener('DOMContentLoaded',function(){
  document.querySelectorAll('.nav-tabs a').forEach(function(tab){
    tab.addEventListener('click',function(e){
      e.preventDefault();
      document.querySelectorAll('.nav-tabs a').forEach(function(t){t.classList.remove('active');});
      tab.classList.add('active');
      var target=document.querySelector(tab.getAttribute('href'));
      if(target){
        if(target.tagName==='DETAILS') target.open=true;
        target.scrollIntoView({behavior:'smooth',block:'start'});
      }
    });
  });
});
"""


# ---------------------------------------------------------------------------
# Per-app HTML page
# ---------------------------------------------------------------------------

def write_per_app_page(app: AppInfo, incidents: list[IncidentDetail],
                       folder: str, rules: dict, file_name: Optional[str]):
    parts = []
    parts.append(f'<!DOCTYPE html>\n<html><head><meta charset="utf-8" />')
    parts.append(f'<title>Assessment - {html.escape(app.name)}</title>')
    parts.append(f'<style>{APP_PAGE_CSS}</style></head><body><div class="main">')

    if file_name is None:
        parts.append('<p class="muted"><a href="./index.html">&#8592; Back to aggregate dashboard</a></p>')

    parts.append(f'<h1>{html.escape(app.name)}</h1>')

    # Summary cards
    parts.append('<div class="cards">')
    parts.append(f'  <div class="card"><div class="card-title">Total Issues</div>'
                 f'<div class="card-value">{app.total_issues}</div></div>')
    parts.append(f'  <div class="card"><div class="card-title">Mandatory Blockers</div>'
                 f'<div class="card-value">{app.mandatory_issues}</div></div>')
    parts.append(f'  <div class="card"><div class="card-title">Potential Issues</div>'
                 f'<div class="card-value">{app.potential_issues}</div></div>')
    parts.append('</div>')

    # Application info table
    parts.append('<h2>Application Information</h2>')
    parts.append('<table><colgroup><col style="width:30%"/><col style="width:70%"/></colgroup><tbody>')
    parts.append(f'<tr><td style="font-weight:600">Language</td><td>{html.escape(app.language)}</td></tr>')
    parts.append(f'<tr><td style="font-weight:600">Frameworks</td><td>{html.escape(app.frameworks)}</td></tr>')
    parts.append(f'<tr><td style="font-weight:600">Build tools</td><td>{html.escape(app.build_tools)}</td></tr>')

    props = app.properties or {}
    for field, label in [
        ("jdkVersion", "JDK version"), ("description", "Description"),
        ("applicationType", "Application type"), ("linesOfCode", "Lines of code"),
        ("storyPoints", "Story points"),
    ]:
        val = props.get(field)
        if val and str(val).strip():
            parts.append(f'<tr><td style="font-weight:600">{label}</td><td>{html.escape(str(val))}</td></tr>')

    tags = get_array_as_string(props.get("tags"))
    if tags:
        parts.append(f'<tr><td style="font-weight:600">Tags</td><td>{html.escape(tags)}</td></tr>')

    parts.append('</tbody></table>')

    # Issues sections
    if incidents:
        dotnet = is_dotnet_app(app.language)
        by_rule: dict[str, list[IncidentDetail]] = {}
        for inc in incidents:
            by_rule.setdefault(inc.rule_id, []).append(inc)

        cloud_groups = []
        upgrade_groups = []

        for rule_id, group in by_rule.items():
            rule_obj = rules.get(rule_id, {}) or {}
            labels = [str(l) for l in rule_obj.get("labels", []) if l]
            has_domain = any(l.lower().startswith("domain=") for l in labels)
            is_cloud = any(l.lower() == "domain=cloud-readiness" for l in labels)
            is_upgrade = any(l.lower().endswith("-upgrade") for l in labels)
            if not has_domain and dotnet:
                is_cloud = True
            if is_cloud:
                cloud_groups.append((rule_id, group))
            if is_upgrade:
                upgrade_groups.append((rule_id, group))

        def render_section(title: str, groups):
            if not groups:
                return
            # Sort: severity rank ASC, count DESC
            groups_sorted = sorted(
                groups,
                key=lambda x: (get_severity_rank((rules.get(x[0]) or {}).get("severity")), -len(x[1]))
            )
            parts.append(f'<h2>{html.escape(title)}</h2>')
            parts.append('<table><colgroup><col style="width:50%"/><col style="width:25%"/>'
                         '<col style="width:25%"/></colgroup>'
                         '<thead><tr><th>Issue Name</th><th>Criticality</th>'
                         '<th>Story Point</th></tr></thead><tbody>')

            for rule_id, group in groups_sorted:
                rule_obj = rules.get(rule_id, {}) or {}
                title_text = rule_obj.get("title", rule_id)
                sev = (rule_obj.get("severity") or "").strip().lower()
                story_point = group[0].aks_effort

                crit_label, crit_css = {
                    "mandatory": ("Mandatory", "crit-mandatory"),
                    "potential": ("Potential", "crit-potential"),
                }.get(sev, ("Optional", "crit-optional"))

                parts.append('<tr><td colspan="3" style="padding:0;border-bottom:none;">')
                parts.append('<details class="issue-row"><summary>')
                parts.append('<table style="margin:0;width:100%;border:none;">'
                             '<colgroup><col style="width:50%"/><col style="width:25%"/>'
                             '<col style="width:25%"/></colgroup><tr style="border:none;">'
                             f'<td style="border:none;border-bottom:1px solid #e5e7eb;">'
                             f'{html.escape(title_text)}</td>'
                             f'<td style="border:none;border-bottom:1px solid #e5e7eb;">'
                             f'<span class="crit-badge {crit_css}">{crit_label}</span></td>'
                             f'<td style="border:none;border-bottom:1px solid #e5e7eb;">'
                             f'{story_point:g}</td>'
                             '</tr></table>')
                parts.append('</summary>')
                parts.append('<table class="incident-table"><thead><tr><th>File</th>'
                             '<th>Line</th></tr></thead><tbody>')
                for inc in group:
                    fp = inc.file_path or "N/A"
                    ln = str(inc.line) if inc.line is not None else "N/A"
                    parts.append(f'<tr><td>{html.escape(fp)}</td><td>{html.escape(ln)}</td></tr>')
                parts.append('</tbody></table></details></td></tr>')

            parts.append('</tbody></table>')

        render_section("Cloud Readiness Issues", cloud_groups)
        render_section("Upgrade Issues", upgrade_groups)

    parts.append('<p class="muted" style="text-align:center;margin-top:24px;">'
                 'Your feedback is invaluable &mdash; '
                 '<a href="https://aka.ms/ghcp-appmod/feedback">Share your thoughts</a></p>')
    parts.append('</div></body></html>')

    anchor_id = file_name if file_name else get_app_anchor_id(app.name)
    out_path = os.path.join(folder, f"{anchor_id}.html")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))
    return out_path


# ---------------------------------------------------------------------------
# Aggregate index.html generation
# ---------------------------------------------------------------------------

def build_azure_recommendations(apps: dict[str, AppInfo], java_mapping: dict, dotnet_mapping: dict) -> list[dict]:
    rec_hits: dict[str, dict] = {}
    for app_name, app in apps.items():
        dotnet = is_dotnet_app(app.language)
        index = dotnet_mapping if dotnet else java_mapping
        for rule_id in app.all_rules:
            entry = index.get(rule_id)
            if not entry:
                continue
            key = f"{entry.get('dependency','')}__{entry.get('recommendation','')}"
            if key not in rec_hits:
                rec_hits[key] = {"entry": entry, "apps": set()}
            rec_hits[key]["apps"].add(app_name)

    result = []
    for v in rec_hits.values():
        entry = v["entry"]
        result.append({
            "dependency": entry.get("dependency", ""),
            "recommendation": entry.get("recommendation", ""),
            "rationale": entry.get("rationale", ""),
            "detected_in": sorted(v["apps"])
        })
    result.sort(key=lambda x: -len(x["detected_in"]))
    return result


def app_names_tooltip(names) -> str:
    names_list = sorted(names)
    if not names_list:
        return ""
    return f' title="{html.escape(", ".join(names_list))}"'


def generate_aggregate_html(root: dict, output_folder: str,
                            java_mapping: dict, dotnet_mapping: dict,
                            dependency_analysis: Optional[dict] = None,
                            skip_per_app_pages: bool = False,
                            repo_html_links: Optional[dict] = None) -> str:
    apps, app_incidents, rules, global_issues = parse_projects_from_json(root)
    if not apps:
        return ""

    os.makedirs(output_folder, exist_ok=True)
    assessment_date = datetime.now().strftime("%B %-d, %Y") if os.name != "nt" else datetime.now().strftime("%B %d, %Y").lstrip()

    total_mandatory = sum(a.mandatory_issues for a in apps.values())
    total_potential = sum(a.potential_issues for a in apps.values())

    upgrade_apps = [a.name for a in apps.values() if a.upgrade_issues > 0]

    # Framework distribution
    fw_dist: dict[str, set] = {}
    for app in apps.values():
        for fw in app.frameworks.split(","):
            fw = fw.strip()
            if fw and fw.upper() != "N/A":
                fw_dist.setdefault(fw, set()).add(app.name)
    fw_dist_sorted = sorted(fw_dist.items(), key=lambda x: (-len(x[1]), x[0]))

    # Effort buckets
    effort_buckets: dict[str, list[str]] = {"S": [], "M": [], "L": [], "XL": []}
    for app in apps.values():
        effort_buckets[get_effort_label(app.effort)].append(app.name)

    azure_recs = build_azure_recommendations(apps, java_mapping, dotnet_mapping)

    # Platform recommendations
    platform_recs: dict[str, list] = {}
    for app in apps.values():
        plat, rationale = get_recommended_target_platform(app)
        if plat not in platform_recs:
            platform_recs[plat] = {"apps": [], "rationale": rationale}
        platform_recs[plat]["apps"].append(app.name)
    platform_recs_sorted = sorted(platform_recs.items(), key=lambda x: -len(x[1]["apps"]))

    # Migration waves
    wave1, wave2, wave3 = [], [], []
    for app in sorted(apps.values(), key=lambda a: a.name):
        mandatory = app.mandatory_issues
        needs_upgrade = app.upgrade_issues > 0
        if mandatory < 5 and not needs_upgrade:
            wave1.append(app.name)
        elif mandatory > 10 and needs_upgrade:
            wave3.append(app.name)
        else:
            wave2.append(app.name)

    # Build HTML
    h = []
    h.append('<!DOCTYPE html>\n<html><head><meta charset="utf-8" />')
    h.append('<title>Consolidated Assessment Report</title>')
    h.append(f'<style>{AGGREGATE_CSS}</style>')
    h.append(f'<script>{AGGREGATE_JS}</script>')
    h.append('</head><body><div class="main">')

    # Header
    h.append('<div class="report-header">')
    h.append('  <div class="header-left">')
    h.append('    <h1>Consolidated Assessment Report</h1>')
    h.append('    <p class="subtitle">Code Assessment Summary</p>')
    h.append('  </div>')
    h.append('  <div class="header-right">')
    h.append(f'    Assessment Date: {assessment_date}<br/>')
    h.append(f'    Applications Assessed: {len(apps)}')
    h.append('  </div>')
    h.append('</div>')

    # Nav tabs
    h.append('<nav class="nav-tabs">')
    h.append('  <a href="#section-dashboard" class="active">Dashboard</a>')
    h.append('  <a href="#section-recommendations">Recommendations</a>')
    h.append('  <a href="#section-app-matrix">Application Assessment Matrix</a>')
    h.append('</nav>')

    # Dashboard section
    h.append('<details class="report-section" id="section-dashboard" open>')
    h.append('<summary><div class="section-header">'
             '<div class="section-title">Dashboard</div>'
             '<div class="section-desc">High-level consolidation assessment of application health and cloud readiness across tech stacks.</div>'
             '</div></summary>')
    h.append('<div class="section-body">')

    h.append('<div class="cards">')
    h.append(f'  <div class="card"><div class="card-title">Total Apps</div>'
             f'<div class="card-value"{app_names_tooltip(apps.keys())}>{len(apps)}</div></div>')
    h.append(f'  <div class="card"><div class="card-title">Upgrades Needed</div>'
             f'<div class="card-value orange"{app_names_tooltip(upgrade_apps)}>{len(upgrade_apps)}</div></div>')
    h.append(f'  <div class="card"><div class="card-title">Mandatory Blockers</div>'
             f'<div class="card-value red">{total_mandatory}</div></div>')
    h.append(f'  <div class="card"><div class="card-title">Potential Issues</div>'
             f'<div class="card-value">{total_potential}</div></div>')
    h.append('</div>')

    h.append('<div class="grid-2">')

    # Technology distribution
    h.append('<div class="panel"><h3>Technology Distribution</h3>')
    upgrade_paths = (dependency_analysis or {}).get("upgradePaths", [])
    if upgrade_paths:
        h.append('<table class="table-compact"><thead><tr><th>Framework</th><th class="col-num">Apps</th></tr></thead><tbody>')
        for up in upgrade_paths:
            fw_name = up.get("framework", "")
            detected_in = up.get("detectedIn", [])
            h.append(f'<tr><td>{html.escape(fw_name)}</td>'
                     f'<td class="col-num"><span{app_names_tooltip(detected_in)}>{up.get("apps", len(detected_in))}</span></td></tr>')
        h.append('</tbody></table>')
    elif fw_dist_sorted:
        h.append('<table class="table-compact"><thead><tr><th>Framework</th><th class="col-num">Apps</th></tr></thead><tbody>')
        for fw, app_names in fw_dist_sorted:
            fw_title = " ".join(w[0].upper() + w[1:] for w in fw.split() if w)
            h.append(f'<tr><td>{html.escape(fw_title)}</td>'
                     f'<td class="col-num"><span{app_names_tooltip(app_names)}>{len(app_names)}</span></td></tr>')
        h.append('</tbody></table>')
    else:
        h.append('<p class="muted">No framework data available.</p>')
    h.append('</div>')

    # Effort summary
    h.append('<div class="panel"><h3>Effort and Resource Summary</h3>')
    h.append('<table class="table-compact"><thead><tr><th>Effort</th><th class="col-num">Apps</th></tr></thead><tbody>')
    for label in ["S", "M", "L", "XL"]:
        names = effort_buckets.get(label, [])
        h.append(f'<tr><td>{label}</td>'
                 f'<td class="col-num"><span{app_names_tooltip(names)}>{len(names)}</span></td></tr>')
    h.append('</tbody></table>')
    h.append('</div>')

    h.append('</div>')  # grid-2
    h.append('</div></details>')  # Dashboard

    # Recommendations section
    h.append('<details class="report-section" id="section-recommendations" open>')
    h.append('<summary><div class="section-header">'
             '<div class="section-title">Recommendations</div>'
             '<div class="section-desc">Key architectural decisions and recommended migration sequencing.</div>'
             '</div></summary>')
    h.append('<div class="section-body">')
    h.append('<div class="callout">'
             '<span><b>Important:</b> These architectural recommendations represent key decision points '
             'required to move forward with migration. Review them now to avoid delays.</span></div>')

    if azure_recs:
        h.append('<h3>Recommended Azure Services</h3>')
        h.append('<table><colgroup><col style="width:20%"/><col style="width:7%"/>'
                 '<col style="width:30%"/><col style="width:43%"/></colgroup>'
                 '<thead><tr><th>Dependency</th><th class="col-num">Apps</th>'
                 '<th>Recommendation</th><th>Rationale</th></tr></thead><tbody>')
        for rec in azure_recs:
            h.append(f'<tr><td>{html.escape(rec["dependency"])}</td>'
                     f'<td class="col-num"><span{app_names_tooltip(rec["detected_in"])}>{len(rec["detected_in"])}</span></td>'
                     f'<td>{html.escape(rec["recommendation"])}</td>'
                     f'<td>{html.escape(rec["rationale"])}</td></tr>')
        h.append('</tbody></table>')

    if platform_recs_sorted:
        h.append('<h3>Recommended Target Platform</h3>')
        h.append('<table><colgroup><col style="width:18%"/><col style="width:7%"/>'
                 '<col style="width:25%"/><col style="width:50%"/></colgroup>'
                 '<thead><tr><th>Recommendation</th><th class="col-num">Apps</th>'
                 '<th></th><th>Rationale</th></tr></thead><tbody>')
        for plat, data in platform_recs_sorted:
            h.append(f'<tr><td>{html.escape(plat)}</td>'
                     f'<td class="col-num"><span{app_names_tooltip(data["apps"])}>{len(data["apps"])}</span></td>'
                     f'<td></td><td>{html.escape(data["rationale"])}</td></tr>')
        h.append('</tbody></table>')

    if upgrade_paths:
        h.append('<h3>Recommended Upgrade Path</h3>')
        h.append('<table><colgroup><col style="width:18%"/><col style="width:7%"/>'
                 '<col style="width:25%"/><col style="width:50%"/></colgroup>'
                 '<thead><tr><th>Framework</th><th class="col-num">Apps</th>'
                 '<th>Recommendation</th><th>Rationale</th></tr></thead><tbody>')
        for up in upgrade_paths:
            fw_name = up.get("framework", "")
            detected_in = up.get("detectedIn", [])
            rec = up.get("recommendation", "-") or "-"
            rat = up.get("rationale", "-") or "-"
            h.append(f'<tr><td>{html.escape(fw_name)}</td>'
                     f'<td class="col-num"><span{app_names_tooltip(detected_in)}>{up.get("apps", len(detected_in))}</span></td>'
                     f'<td>{html.escape(rec)}</td>'
                     f'<td>{html.escape(rat)}</td></tr>')
        h.append('</tbody></table>')

    if not azure_recs and not platform_recs_sorted and not upgrade_paths:
        h.append('<p class="muted">No Azure service recommendations or upgrade paths detected.</p>')

    # Migration wave plan
    h.append('<h3>Migration Wave Plan</h3>')
    h.append('<table><colgroup><col style="width:18%"/><col style="width:32%"/>'
             '<col style="width:50%"/></colgroup>'
             '<thead><tr><th>Phase</th><th>Applications</th><th>Rationale</th></tr></thead><tbody>')
    h.append(f'<tr><td>Wave 1 - Quick Wins</td>'
             f'<td>{html.escape(", ".join(wave1)) if wave1 else "-"}</td>'
             f'<td>Quick Wins — migrate now with minimal effort and risk. '
             f'Fewer than 5 mandatory issues, no version upgrade issues.</td></tr>')
    h.append(f'<tr><td>Wave 2 - Core Cloud</td>'
             f'<td>{html.escape(", ".join(wave2)) if wave2 else "-"}</td>'
             f'<td>Moderate effort — applications that do not qualify as quick wins or long-term bets.</td></tr>')
    h.append(f'<tr><td>Wave 3 - Long term Bets</td>'
             f'<td>{html.escape(", ".join(wave3)) if wave3 else "-"}</td>'
             f'<td>Long-term Bets — more than 10 mandatory issues and has version upgrade issues '
             f'requiring significant framework migration.</td></tr>')
    h.append('</tbody></table>')

    h.append('</div></details>')  # Recommendations

    # Application Assessment Matrix
    h.append('<details class="report-section" id="section-app-matrix" open>')
    h.append('<summary>'
             '<div class="section-header">'
             '<div class="section-title">Application Assessment Matrix</div>'
             '<div class="section-desc">Detailed framework upgrade plan with readiness assessment and migration requirements.</div>'
             '</div>'
             '<div class="matrix-legend">'
             '<span class="leg-m">M = Mandatory</span>'
             '<span class="leg-p">P = Potential</span>'
             '<span class="leg-o">O = Optional</span>'
             '</div></summary>')
    h.append('<div class="section-body">')

    # Build per-app framework and upgrade recommendation lookups from dependency analysis
    ai_frameworks_by_app: dict[str, list[str]] = {}
    upgrade_rec_by_app: dict[str, list[str]] = {}
    if upgrade_paths:
        for up in upgrade_paths:
            for repo_name in up.get("detectedIn", []):
                ai_frameworks_by_app.setdefault(repo_name, []).append(up.get("framework", ""))
                rec = up.get("recommendation")
                if rec:
                    upgrade_rec_by_app.setdefault(repo_name, []).append(rec)

    h.append('<table><thead><tr>'
             '<th>Application</th><th>Repo</th><th>Framework</th><th>Recommended target platform</th>'
             '<th>Upgrade recommendation</th><th>Issues (M/P/O)</th><th>Effort</th>'
             '<th>Decision</th></tr></thead><tbody>')

    for app in sorted(apps.values(), key=lambda a: (-a.total_issues, a.name)):
        effort_label = get_effort_label(app.effort)
        decision = "Ready" if app.mandatory_issues == 0 else "Blocked"

        # Framework: prefer versioned from dependency analysis, fallback to raw
        if app.name in ai_frameworks_by_app:
            fw_display = ", ".join(ai_frameworks_by_app[app.name])
        else:
            fw_display = app.frameworks if app.frameworks and app.frameworks.upper() != "N/A" else "N/A"

        # Upgrade recommendation from dependency analysis
        upgrade_rec_display = ", ".join(upgrade_rec_by_app[app.name]) if app.name in upgrade_rec_by_app else "-"

        recommended_platform, _ = get_recommended_target_platform(app)
        if repo_html_links and app.name in repo_html_links:
            app_href = repo_html_links[app.name]
        else:
            anchor = get_app_anchor_id(app.name)
            app_href = f"./{anchor}.html"
        h.append(f'<tr>'
                 f'<td><a href="{html.escape(app_href)}" style="font-weight:600">{html.escape(app.app_display_name)}</a></td>'
                 f'<td class="muted">{html.escape(app.repo_name)}</td>'
                 f'<td>{html.escape(fw_display)}</td>'
                 f'<td>{html.escape(recommended_platform)}</td>'
                 f'<td>{html.escape(upgrade_rec_display)}</td>'
                 f'<td>'
                 f'<span class="badge-num m">{app.mandatory_issues}</span>'
                 f'<span class="badge-num p">{app.potential_issues}</span>'
                 f'<span class="badge-num o">{app.optional_issues}</span>'
                 f'</td>'
                 f'<td>{effort_label}</td>'
                 f'<td>{decision}</td>'
                 f'</tr>')

    h.append('</tbody></table>')
    h.append('</div></details>')

    h.append('<p class="muted" style="text-align:center;margin-top:24px;">'
             'Your feedback is invaluable &mdash; '
             '<a href="https://aka.ms/ghcp-appmod/feedback">Share your thoughts</a></p>')
    h.append('</div></body></html>')

    index_path = os.path.join(output_folder, "index.html")
    with open(index_path, "w", encoding="utf-8") as f:
        f.write("\n".join(h))

    # Per-app pages (skipped in consolidated mode)
    if not skip_per_app_pages:
        for app in apps.values():
            incidents = app_incidents.get(app.name, [])
            write_per_app_page(app, incidents, output_folder, rules, file_name=None)

    return index_path


# ---------------------------------------------------------------------------
# Single-repo report.html
# ---------------------------------------------------------------------------

def generate_single_repo_html(root: dict, output_folder: str) -> Optional[str]:
    apps, app_incidents, rules, _ = parse_projects_from_json(root)
    if not apps:
        return None
    os.makedirs(output_folder, exist_ok=True)
    app = next(iter(apps.values()))
    incidents = app_incidents.get(app.name, [])
    return write_per_app_page(app, incidents, output_folder, rules, file_name="report")


# ---------------------------------------------------------------------------
# Aggregate report.json from multiple per-repo report.json files
# ---------------------------------------------------------------------------

def aggregate_reports(report_paths: list[str], repo_names: Optional[list[str]]) -> Optional[dict]:
    existing = [p for p in report_paths if os.path.isfile(p)]
    if not existing:
        print("No report files found.", file=sys.stderr)
        return None

    aggregated = None
    all_projects = []
    all_rules: dict = {}
    all_target_ids: set = set()
    all_target_display_names: set = set()
    all_producers: set = set()

    for i, report_path in enumerate(existing):
        repo_name = (repo_names[i] if repo_names and i < len(repo_names) else None) or \
                    os.path.basename(os.path.dirname(report_path)) or "unknown-repo"
        try:
            with open(report_path, encoding="utf-8") as f:
                node = json.load(f)
        except Exception as e:
            print(f"Skipping {report_path}: {e}", file=sys.stderr)
            continue

        if aggregated is None:
            aggregated = {
                "version": node.get("version"),
                "producer": node.get("producer"),
                "metadata": node.get("metadata"),
                "summary": {"totalProjects": 0, "totalIssues": 0, "totalIncidents": 0, "totalEffort": 0},
                "projects": [],
                "rules": {},
            }

        # Tag each project with repo name
        for proj in node.get("projects", []):
            cloned = json.loads(json.dumps(proj))
            props = cloned.setdefault("properties", {})
            props["repo"] = repo_name
            all_projects.append(cloned)

        # Merge rules
        for rid, rule in node.get("rules", {}).items():
            if rid not in all_rules:
                all_rules[rid] = rule

        # Metadata
        meta = node.get("metadata", {}) or {}
        for tid in meta.get("targetIds", []):
            if tid:
                all_target_ids.add(str(tid))
        for tname in meta.get("targetDisplayNames", []):
            if tname:
                all_target_display_names.add(str(tname))

        producer = node.get("producer", "")
        if producer:
            all_producers.add(str(producer))

    if aggregated is None:
        return None

    aggregated["projects"] = all_projects
    aggregated["rules"] = all_rules
    meta = aggregated.setdefault("metadata", {}) or {}
    meta["targetIds"] = sorted(all_target_ids)
    meta["targetDisplayNames"] = sorted(all_target_display_names)
    aggregated["metadata"] = meta

    if len(all_producers) > 1:
        has_java = any("java" in p.lower() for p in all_producers)
        has_dotnet = any(".net" in p.lower() for p in all_producers)
        aggregated["producer"] = "Mixed Java and .NET AppCAT CLI" if (has_java and has_dotnet) else next(iter(all_producers))

    return aggregated


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def find_report_file(directory_or_file):
    """
    Find the AppCat report file. Handles both assessment.json and report.json.

    Args:
        directory_or_file: Path to a directory or file

    Returns:
        Path to the report file, or None if not found
    """
    if os.path.isfile(directory_or_file):
        return directory_or_file

    if os.path.isdir(directory_or_file):
        # Check for report.json first (preferred name)
        report_json = os.path.join(directory_or_file, "report.json")
        if os.path.isfile(report_json):
            return report_json

        # Fallback to assessment.json (some AppCat versions use this)
        assessment_json = os.path.join(directory_or_file, "assessment.json")
        if os.path.isfile(assessment_json):
            return assessment_json

    return None


def main():
    parser = argparse.ArgumentParser(description="Generate summary.md and HTML reports from AppCAT report.json.")
    parser.add_argument("--report", help="Path to report.json file or directory containing it")
    parser.add_argument("--reports", nargs="+", help="Paths to multiple report.json files or directories (multi-repo)")
    parser.add_argument("--repo-names", nargs="+", help="Repository names matching --reports order")
    parser.add_argument("--output", required=True, help="Output directory")
    parser.add_argument("--multi-repo", action="store_true", help="Generate aggregate HTML dashboard")
    parser.add_argument("--consolidated", action="store_true",
                        help="Build consolidated report: copy report.json per repo, generate report.html, "
                             "index.html, and aggregate-report.json. Skips summary.md and app-*.html.")
    parser.add_argument("--azure-migrate", action="store_true", help="Use Azure Migrate summary format")
    parser.add_argument("--java-mapping", help="Path to java-recommend-service-mapping.json", default="")
    parser.add_argument("--dotnet-mapping", help="Path to dotnet-recommend-service-mapping.json", default="")
    parser.add_argument("--dependency-analysis", help="Path to dependency-analysis.json with framework upgrade paths", default="")
    args = parser.parse_args()

    os.makedirs(args.output, exist_ok=True)

    # Load optional service mappings
    java_mapping = load_service_mapping(args.java_mapping) if args.java_mapping else {}
    dotnet_mapping = load_service_mapping(args.dotnet_mapping) if args.dotnet_mapping else {}

    # Load optional dependency analysis
    dependency_analysis = None
    if args.dependency_analysis and os.path.isfile(args.dependency_analysis):
        with open(args.dependency_analysis, encoding="utf-8") as f:
            dependency_analysis = json.load(f)

    if args.consolidated:
        # Consolidated report mode: copy report.json per repo, generate report.html,
        # index.html, and aggregate-report.json. No summary.md or app-*.html.
        report_inputs = args.reports or []
        repo_names = args.repo_names or []
        if len(report_inputs) != len(repo_names):
            print("ERROR: --reports and --repo-names must have the same number of entries.", file=sys.stderr)
            sys.exit(1)

        report_paths = []
        for inp in report_inputs:
            resolved = find_report_file(inp)
            if resolved:
                report_paths.append(resolved)
            else:
                print(f"WARNING: Could not find report at {inp}, skipping", file=sys.stderr)

        # Copy report.json per repo and generate report.html
        repos_dir = os.path.join(args.output, "repos")
        os.makedirs(repos_dir, exist_ok=True)
        for i, report_path in enumerate(report_paths):
            repo_name = repo_names[i] if i < len(repo_names) else f"repo-{i}"
            repo_out_dir = os.path.join(repos_dir, repo_name)
            os.makedirs(repo_out_dir, exist_ok=True)

            # Copy report.json
            dest_report = os.path.join(repo_out_dir, "report.json")
            import shutil
            shutil.copy2(report_path, dest_report)
            print(f"Copied report.json for '{repo_name}'")

            # Generate report.html
            with open(report_path, encoding="utf-8") as f:
                repo_root = json.load(f)
            html_path = generate_single_repo_html(repo_root, repo_out_dir)
            if html_path:
                print(f"Generated report.html for '{repo_name}'")

        # Aggregate and generate index.html
        root = aggregate_reports(report_paths, repo_names)
        if root is None:
            print("ERROR: Could not aggregate reports.", file=sys.stderr)
            sys.exit(1)

        agg_json_path = os.path.join(args.output, "aggregate-report.json")
        with open(agg_json_path, "w", encoding="utf-8") as f:
            json.dump(root, f, indent=2)
        print(f"Aggregate JSON: {agg_json_path}")

        repo_html_links = {name: f"./repos/{name}/report.html" for name in repo_names}

        index_path = generate_aggregate_html(root, args.output, java_mapping, dotnet_mapping,
                                             dependency_analysis, skip_per_app_pages=True,
                                             repo_html_links=repo_html_links)
        if index_path:
            print(f"HTML dashboard: {index_path}")

    elif args.multi_repo:
        report_inputs = args.reports or []
        # Resolve each report path (handles both files and directories)
        report_paths = []
        for inp in report_inputs:
            resolved = find_report_file(inp)
            if resolved:
                report_paths.append(resolved)
            else:
                print(f"WARNING: Could not find report at {inp}, skipping", file=sys.stderr)

        root = aggregate_reports(report_paths, args.repo_names)
        if root is None:
            print("ERROR: Could not aggregate reports.", file=sys.stderr)
            sys.exit(1)

        # Save aggregate JSON
        agg_json_path = os.path.join(args.output, "aggregate-report.json")
        with open(agg_json_path, "w", encoding="utf-8") as f:
            json.dump(root, f, indent=2)
        print(f"Aggregate JSON: {agg_json_path}")

        # Generate summary.md
        if args.azure_migrate:
            summary_content = generate_azure_migrate_summary(root)
        else:
            summary_content = generate_standard_summary(root)
        if summary_content:
            summary_path = os.path.join(args.output, "summary.md")
            with open(summary_path, "w", encoding="utf-8") as f:
                f.write(summary_content)
            print(f"Summary: {summary_path}")

        # Generate HTML dashboard
        index_path = generate_aggregate_html(root, args.output, java_mapping, dotnet_mapping, dependency_analysis)
        if index_path:
            print(f"HTML dashboard: {index_path}")

    else:
        report_input = args.report
        if not report_input:
            print("ERROR: --report path is required for single-repo mode.", file=sys.stderr)
            sys.exit(1)

        report_path = find_report_file(report_input)
        if not report_path:
            print(f"ERROR: Could not find report.json or assessment.json at {report_input}", file=sys.stderr)
            sys.exit(1)

        with open(report_path, encoding="utf-8") as f:
            root = json.load(f)

        # Generate summary.md
        if args.azure_migrate:
            summary_content = generate_azure_migrate_summary(root)
        else:
            summary_content = generate_standard_summary(root)

        if summary_content:
            summary_path = os.path.join(args.output, "summary.md")
            with open(summary_path, "w", encoding="utf-8") as f:
                f.write(summary_content)
            print(f"Summary: {summary_path}")
        else:
            print("No issues found — summary.md not written.")

        # Generate report.html
        html_path = generate_single_repo_html(root, args.output)
        if html_path:
            print(f"HTML report: {html_path}")


if __name__ == "__main__":
    main()
