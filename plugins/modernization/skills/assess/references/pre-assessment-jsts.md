# JavaScript/TypeScript Pre-Assessment

## npm-check-updates Analysis

Run the pre-assessment script:

```bash
python scripts/run_ncu.py --package-json <path/to/package.json> --output <output-dir>
```

This:
1. Verifies npm is available
2. Installs npm-check-updates v19.6.3 to `~/.modernize-cli/tools/ncu/` if not present
3. Runs `ncu --format group --packageFile <path>`
4. Produces `js-assessment-report.md` with dependency update categories

## Output Categories

| Category | Description |
|----------|-------------|
| **Patch** | Bug fix updates (e.g., 1.0.0 → 1.0.1) |
| **Minor** | Feature additions, backward-compatible (e.g., 1.0.0 → 1.1.0) |
| **Major** | Breaking changes (e.g., 1.0.0 → 2.0.0) |
| **Zero-major** | Pre-release major updates (e.g., 0.x → 1.x) |

## Custom Install Prefix

Override the ncu install location:

```bash
python scripts/run_ncu.py --package-json <path> --output <dir> --ncu-prefix ~/.custom/ncu
```

## Prerequisites

- **Node.js/npm** must be installed and available in PATH
- No .NET SDK or Java required
