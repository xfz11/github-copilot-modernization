# Java Pre-Assessment

## AppCAT Static Analysis

### Installation

Check whether the MCP tool `appmod-install-appcat` is available:

- **MCP tool available** → Call `appmod-install-appcat` to install/verify AppCAT is ready for the target project.
- **MCP tool not available** → Install AppCAT via script:
   ```bash
   python scripts/install_appcat.py java
   ```

### Run Analysis

Run AppCAT analysis using the CLI directly:

```bash
~/.appcat/appcat analyze \
  --input <project-root> \
  --output <output-dir> \
  --mode issue-only \
  --target azure-aks,azure-appservice,azure-container-apps \
  --overwrite \
  --output-format json \
  --skip-static-report \
  --code-snips-number -1
```

Check output: AppCAT produces either `report.json` or `assessment.json` (version-dependent). If `assessment.json` exists, rename it to `report.json`.

**Special case:** If assessment config has `assessmentDomains: [security]` only, skip AppCAT entirely (applies to both flows).

## CVE Security Assessment

- Runs **in parallel** with AppCAT (as a background task)
- Controlled by feature flag `SecurityAssessment`
- Collects dependencies via Maven (`mvn dependency:list`) or Gradle (`gradle dependencies`)
- Queries **GitHub Security Advisories API** (requires `GITHUB_TOKEN` environment variable)
- Output: `{securityOutputDir}/cve-assessment-result.json`

## AppCAT Installation Details

- Install path: `~/.appcat/appcat` (Linux/macOS) or `%USERPROFILE%\.appcat\appcat.exe` (Windows)
- Minimum version: 7.7.0.8
- Verify: `appcat version --disable-telemetry`
- Force reinstall: `python scripts/install_appcat.py java --force`

## AppCAT Key Arguments

| Argument | Description |
|----------|-------------|
| `--input` | Root directory of Java project (Maven/Gradle) |
| `--output` | Directory where AppCAT writes output |
| `--target` | Azure targets to analyze against |
| `--mode issue-only` | Only report issues, skip automatic fixes |
| `--code-snips-number -1` | Include unlimited code snippets in report |
| `--output-format json` | JSON output for downstream processing |
| `--skip-static-report` | Skip HTML report (generated separately) |
