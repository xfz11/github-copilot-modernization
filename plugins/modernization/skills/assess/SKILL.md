---
name: assess
argument-hint: "<path-or-url> | assess --source repos.json | assess ./my-app"
description: |
    Run a full modernization assessment on Java, .NET, or JavaScript/TypeScript repositories.
    Guides through the 6-stage pipeline: source resolution, preparation, per-repo assessment
    (AppCAT, npm-check-updates, AI skills), report generation, and distribution.
---

# Assessment Skill

Run modernization assessments on Java, .NET, or JS/TS repositories. Produces per-repo reports and an aggregate HTML dashboard.

## Quick Start

| Pattern | Example |
|---------|---------|
| Single local repo | `assess .` or `assess /path/to/project` |
| Multiple repos from parent dir | `assess /path/to/parent-folder` |
| JSON config | `assess --source repos.json` |

**Inputs:**
- **Sources** (required): local directory paths, Git repo URLs, or a single JSON config file
- **Output path** (optional): defaults to `.github/modernize/`
- **Assessment config** (optional): YAML file overriding default evaluation parameters
- **AiAnalysis** (optional): whether to run AI skills during assessment. Defaults to `no`. Ask the user if they want to enable AI analysis before starting the pipeline

**Outputs:**
- `index.html` — aggregate HTML dashboard
- `aggregate-report.json` — summary of all repos
- Per-repo `report.json` (Java/.NET) or `js-assessment-report.md` (JS/TS)
- Per-repo `report.html` — HTML rendering

---

## Pipeline Overview

```
Stage 1        Stage 2           Stage 3      Stage 4       Stage 5      Stage 6
Input    -->  Source       -->  Prepare  -->  Assess   -->  Report  -->  Distribution
Parsing       Resolution        Repos        (per repo)     Generation
```

All 6 stages execute sequentially. Each stage completes before the next begins.

| Stage | Input | Output | On Failure |
|-------|-------|--------|------------|
| 1. Input Parsing | Raw source strings | Classified sources (URL/JSON/dir) | Abort |
| 2. Source Resolution | Classified sources | Resolved repos with paths + names | Abort |
| 3. Prepare | Resolved repos | Cloned/validated repos on disk | Warn + skip failed repo |
| 4. Assess | Repo on disk | Assessment result per repo (report.json / md) | Warn + skip failed repo |
| 5. Report | All assessment results | HTML dashboard + aggregate JSON | Abort |
| 6. Distribution | Reports + app config | Reports at output destinations | Warn |

---

## Stage 1: Input Parsing

Classify each source provided by the user:

| Source Type | Detection | Example |
|-------------|-----------|---------|
| **Git URL** | Starts with `https://`, `git@`, or ends with `.git` | `https://github.com/org/repo.git` |
| **JSON config** | File path ending in `.json` | `repos.json` |
| **Local directory** | Path exists and is a directory | `./my-app` or `/home/user/projects` |

**Constraints:**
- JSON config is **mutually exclusive** with other source types — cannot mix JSON with URLs or directories
- Only **one** JSON config file is allowed
- If no source provided, ask the user what they want to assess

### Assessment Config

The `assess-config` input:
1. Auto-discovered from `<workspace>/.github/modernize/assessment/reports/assessment-config.yaml`
2. Built-in defaults
3. User-provided

---

## Stage 2: Source Resolution

Use `scripts/detect_repos.py` to automate repo detection:

```bash
python scripts/detect_repos.py --source <path-or-url> [--source <another>]
```

This outputs a JSON array of resolved repos with detected languages (see script section below).

### Directory Detection Algorithm

```
Root directory has project file (pom.xml, build.gradle, *.sln, *.csproj, package.json)?
  YES → Treat root as a single repository
  NO  → Recursively scan subdirectories:
         - Each subdirectory containing a project file becomes an independent repo
         - Stop descending once a project file is found in a branch
```

**Skipped directories:** `node_modules`, `bin`, `obj`, `.git`, `.vs`, `target`, `.idea`, `.gradle`, `.mvn`, `out`, `dist`, `build`, `.github`, `.vscode`

**Sub-repo naming:** `parent-name.relative-path` (dots replace path separators)
Example: `monorepo.serviceA.moduleB`

### JSON Config Parsing

JSON config file schema:
```json
{
  "repos": [
    {
      "url": "https://github.com/org/repo.git",
      "branch": "main",
      "include_paths": ["service-a", "service-b"]
    }
  ],
  "apps": [
    {
      "name": "my-app",
      "repos": ["repo"],
      "output": { "type": "local", "path": "./output" }
    }
  ]
}
```

### Deduplication

After resolving all sources:
1. Deduplicate by identity key (normalized Git URL or absolute local path)
2. Resolve name collisions by prepending ancestor path segments until unique

---

## Stage 3: Prepare

For each resolved repo entry:
- **Git URL** → Clone to local directory via `git clone`; if already cloned, `git pull`
- **Local directory** → Validate path exists
- **Branch** → Checkout specified branch if set in config

Individual clone failures produce a warning and skip the repo — they do not abort the pipeline.

---

## Stage 4: Core Assessment

Each repo is assessed through all 3 phases before moving to the next. Use /fleet to run assessments in parallel across repos, with a max concurrency of 12.

### 4.1 Language Detection

Language detection checks project files at the repo root:

| Language | Project Files |
|----------|--------------|
| Java | `pom.xml`, `build.gradle` |
| .NET | `*.sln`, `*.csproj` |
| JavaScript/TypeScript | `package.json` |
| Unknown | None detected → mark repo as FAILED, skip |

### 4.2 Phase 1: Pre-Assessment

Pre-assessment tools and CVE security scan run in parallel. See language-specific details:

| Language | Guide | Tool |
|----------|-------|------|
| Java | [pre-assessment-java.md](references/pre-assessment-java.md) | AppCAT (via MCP tools if available, else scripts) + CVE security scan |
| .NET | [pre-assessment-dotnet.md](references/pre-assessment-dotnet.md) | AppCAT |
| JS/TS | [pre-assessment-jsts.md](references/pre-assessment-jsts.md) | npm-check-updates |

**CVE security scan** (Java only): Only run when **both** conditions are met:
1. `SecurityAssessment` feature flag is enabled
2. `GITHUB_TOKEN` environment variable is set

If either condition is missing, skip CVE scan entirely and continue with the rest of the assessment.

### 4.3 Phase 2: AI Skills Execution

Controlled by feature flag `AiAnalysis`. Each skill has a **10-minute timeout**.

#### Skills by Language

Consult the reference file for each language to get the full list of required AI skills:

| Language | Skills Reference |
|----------|-----------------|
| Java | [skills-java.md](references/skills-java.md) |
| .NET | [skills-dotnet.md](references/skills-dotnet.md) |
| JS/TS | [skills-jsts.md](references/skills-jsts.md) |

#### Skill Types

Each skill in [`assessment-skills/`](assessment-skills/) falls into one of two types:

| Type | How to Execute |
|------|---------------|
| **AI skill** (`SKILL.md` with prompt + instructions) | Follow the skill's prompt and instructions to generate the output using AI |
| **Script skill** (`analyze.sh` / `analyze.ps1`) | Run the script to generate the output |

#### Skill Execution

Execute all AI skills for each project **in parallel** — consider using background agents for concurrency across repos (max **32 concurrent** tasks). Each skill writes its result to `{assessmentDir}/engines/facts/result-{skill-id}.json`.

### 4.4 Phase 3: Post-Processing

Runs after Phase 2 completes. All paths are relative to `{repo}/.github/modernize/assessment/`:

1. **Archive report** — copy `engines/appcat/result/report.json` to `reports/report-{reportId}/report.json`
2. **Generate summary** — write `summary.md` to `reports/report-{reportId}/`
3. **Generate Facts summary** (`project-facts.md`) — run the aggregation script:
   ```bash
   python scripts/generate_facts_summary.py \
     --facts-dir {repo}/.github/modernize/assessment/engines/facts \
     --output-dir {repo}/.github/modernize/assessment/reports/report-{reportId}
   ```
   This script reads all `result-*.json` files, counts statuses, categorizes successful findings by topic, and writes a formatted `project-facts.md`.
4. **Consolidate supplementary files** — copy `engines/architecture-diagram.md` and `engines/dependency-map.md` to `reports/report-{reportId}/`
5. **Merge security results** (CVE + CWE) — run the security report script:
   ```bash
   python scripts/generate_security_report.py \
     --security-dir {repo}/.github/modernize/assessment/engines/security \
     --output-dir {repo}/.github/modernize/assessment/reports/report-{reportId} \
     --project-path {repo} \
     --report-json {repo}/.github/modernize/assessment/reports/report-{reportId}/report.json
   ```
   This script reads `result-cwe-*.json` and `cve-assessment-result.json`, merges all FOUND findings,
   writes `security-assessment.json` + `security-assessment.md`, and adds a `"security"` property to `report.json`.
6. Merge security results into `report.json`

### 4.5 Per-Repo Result

Each assessed repo produces a result:

| Field | Description |
|-------|-------------|
| `Outcome` | `Success` or `Failed` |
| `PrimaryReportPath` | `report.json` (Java/.NET) or `js-assessment-report.md` (JS/TS) |
| `Language` | Detected language |

---

## Stage 5: Report Generation

### Directory Structure

**Per-repo working directory** (`{repo}/.github/modernize/assessment/`):
```
{repo}/.github/modernize/assessment/
├── engines/
│   ├── appcat/result/report.json               ← AppCAT output
│   ├── facts/
│   │   └── result-*.json                       ← Individual skill outputs
│   ├── security/
│   │   └── result-cwe-*.json                   ← Security skill outputs
│   ├── architecture-diagram.md                 ← Written by skill
│   └── dependency-map.md                       ← Written by skill
└── reports/
    └── report-{reportId}/
        ├── report.json                         ← Archived from engines/appcat
        ├── summary.md                          ← Markdown summary
        ├── project-facts.md                    ← Aggregated skill findings
        ├── architecture-diagram.md             ← Copied from engines/
        ├── dependency-map.md                   ← Copied from engines/
        └── security-assessment.json            ← Security findings
```

**Consolidated report** (`{cwd}/.github/modernize/consolidated-report-{timestamp}/`) — final deliverable:
```
{cwd}/.github/modernize/consolidated-report-{timestamp}/
├── index.html                                  ← HTML dashboard
├── aggregate-report.json                       ← Aggregated data
└── repos/
    └── {repo-name}/
        ├── report.json                         ← Per-repo report (Java/.NET)
        │   or js-assessment-report.md          ← Per-repo report (JS/TS)
        └── report.html                         ← HTML rendering
```

Only `report.json` and `report.html` go into the consolidated report per repo. All other files (facts, diagrams, project-facts.md) remain in the per-repo working directory.

Default consolidated output: `{cwd}/.github/modernize/consolidated-report-{timestamp}/`
Override with `--output-path`.

### Building the Consolidated Report

Run `generate_reports.py` with `--consolidated` to build the final deliverable. This copies `report.json` per repo, generates `report.html` per repo, and produces `index.html` + `aggregate-report.json` — without `summary.md` or `app-*.html`:

```bash
python scripts/generate_reports.py \
  --consolidated \
  --reports <repo1-report.json> <repo2-report.json> ... \
  --repo-names <name1> <name2> ... \
  --output {cwd}/.github/modernize/consolidated-report-{timestamp} \
  --java-mapping .claude/skills/assess/resources/java-recommend-service-mapping.json \
  --dotnet-mapping .claude/skills/assess/resources/dotnet-recommend-service-mapping.json \
  --dependency-analysis <path/to/dependency-analysis.json>
```

**Only these files belong in the consolidated report:**
- `index.html` (top level)
- `aggregate-report.json` (top level)
- `repos/{name}/report.json` (per repo, copied)
- `repos/{name}/report.html` (per repo, generated)

Do NOT place `summary.md`, `project-facts.md`, `architecture-diagram.md`, `dependency-map.md`, or `app-*.html` in the consolidated report. These stay in the per-repo working directory.

### Report Renderers

| Language | Input → Output |
|----------|----------------|
| Java/.NET | JSON → HTML |
| JS/TS | Markdown → HTML |

### Generate Reports

Before generating reports, perform **framework detection** to produce versioned technology data. See [framework-detection.md](references/framework-detection.md) for how to analyze build files (`pom.xml`, `build.gradle`, `*.csproj`) and produce a `dependency-analysis.json` file containing framework upgrade path recommendations.

**Single repo:**
```bash
python scripts/generate_reports.py \
  --report <path/to/report.json-or-directory> \
  --output <output-dir> \
  --java-mapping .claude/skills/assess/resources/java-recommend-service-mapping.json \
  --dotnet-mapping .claude/skills/assess/resources/dotnet-recommend-service-mapping.json \
  --dependency-analysis <path/to/dependency-analysis.json>
```

**Multi-repo aggregate:**
```bash
python scripts/generate_reports.py \
  --reports <repo1-dir> <repo2-dir> ... \
  --repo-names <name1> <name2> ... \
  --output <output-dir> \
  --multi-repo \
  --java-mapping .claude/skills/assess/resources/java-recommend-service-mapping.json \
  --dotnet-mapping .claude/skills/assess/resources/dotnet-recommend-service-mapping.json \
  --dependency-analysis <path/to/dependency-analysis.json>
```

**Azure Migrate format:**
```bash
python scripts/generate_reports.py --report report.json --output out/ --azure-migrate
```

**Required arguments for accurate reports:**
- `--java-mapping` / `--dotnet-mapping` — enables the "Recommended Azure Services" table by mapping AppCAT rule IDs to Azure service recommendations
- `--dependency-analysis` — enables versioned "Technology Distribution", "Recommended Upgrade Path", and per-app framework/upgrade columns in the Application Assessment Matrix

### Aggregate Report

All successful repos are consolidated into `aggregate-report.json`. Only repos with `Outcome = Success` are included.

---

## Stage 6: Distribution

Only applies when JSON config defines apps with output destinations.

For each app, the distributor:
1. Filters reports to repos associated with the app
2. Copies/uploads the report subset to the configured destination

Distribution failures are **warnings**, not fatal errors. The canonical local report is always the primary output.

---

## Output Artifacts Reference

### Consolidated Report (`{cwd}/.github/modernize/consolidated-report-{timestamp}/`)

| File | Content | Produced By |
|------|---------|-------------|
| `index.html` | Aggregate HTML dashboard | Stage 5 |
| `aggregate-report.json` | Cross-repo summary data | Stage 5 |
| `repos/{name}/report.json` | Per-repo report (copied) | Stage 5 |
| `repos/{name}/report.html` | Per-repo HTML report | Stage 5 |

### Per-Repo Working Directory (`{repo}/.github/modernize/assessment/`)

| File | Content | Produced By |
|------|---------|-------------|
| `engines/appcat/result/report.json` | AppCAT raw output | Stage 4, Phase 1 |
| `engines/facts/result-*.json` | Individual skill outputs | Stage 4, Phase 2 |
| `engines/security/result-cwe-*.json` | Security skill outputs | Stage 4, Phase 2 |
| `engines/architecture-diagram.md` | Architecture diagram | Stage 4, Phase 2 |
| `engines/dependency-map.md` | Dependency map | Stage 4, Phase 2 |
| `reports/report-{id}/report.json` | Archived report | Stage 4, Phase 3 |
| `reports/report-{id}/summary.md` | Markdown summary | Stage 4, Phase 3 |
| `reports/report-{id}/project-facts.md` | Aggregated skill findings | Stage 4, Phase 3 |
| `reports/report-{id}/architecture-diagram.md` | Architecture diagram (copied) | Stage 4, Phase 3 |
| `reports/report-{id}/dependency-map.md` | Dependency map (copied) | Stage 4, Phase 3 |
| `reports/report-{id}/security-assessment.json` | Security findings | Stage 4, Phase 3 |

---

## Assessment Config

YAML configuration:

```yaml
java:
  assessmentDomains:          # cloud-readiness, java-upgrade, security
    - cloud-readiness
    - java-upgrade
    - security
  analysisCoverage: full      # issue-only | source-only | full
  targetRuntime: openjdk21    # openjdk11 | openjdk17 | openjdk21
  targetComputeServices:
    - azure-appservice
    - azure-aks
    - azure-container-apps
  targetOS:
    - linux
    - windows
  enableContainerization: true

dotnet:
  assessmentDomains:
    - cloud-readiness
  targetComputeServices:
    - AppService.Windows
    - AppService.Linux
    - AKS
```

**Special behavior:** If Java `assessmentDomains` contains **only** `security`, AppCAT pre-assessment is skipped entirely.

---

## Error Handling

| Condition | Behavior |
|-----------|----------|
| Language not detected | Mark repo FAILED, continue to next repo |
| AppCAT install failure | Mark repo FAILED, continue |
| AppCAT run failure | Mark repo FAILED, continue |
| `report.json` not generated | Mark repo FAILED, continue |
| Individual repo failure in multi-repo | Warning, other repos continue |
| All repos fail | No aggregate report generated |

---


## Troubleshooting

| Problem | Solution |
|---------|----------|
| AppCAT not found after install | Check `~/.appcat/appcat` (Java) or `dotnet tool list -g` (.NET) |
| `report.json` missing after AppCAT | Check for `assessment.json` instead — rename to `report.json` |
| .NET AppCAT install fails | Ensure .NET SDK 8, 9, or 10 is installed (`dotnet --version`) |
| npm not found (JS/TS) | npm is required for npm-check-updates; install Node.js |
| "No assessable projects found" | Project files not at expected locations; check repo structure |
| CVE scan not running | Requires `SecurityAssessment` feature flag and `GITHUB_TOKEN` env var |
| AI skills not running | Requires `AiAnalysis` feature flag |
| AppCAT version mismatch | Java: need >= 7.7.0.8; .NET: need >= 1.0.878. Use `--force` to reinstall |
