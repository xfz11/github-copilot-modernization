# .NET Pre-Assessment

## AppCAT Static Analysis

1. Install AppCAT if needed:
   ```bash
   python scripts/install_appcat.py dotnet
   ```

2. Run analysis:
   ```bash
   appcat analyze \
     --source Solution \
     --serializer APPMODJSON \
     --code \
     --privacyMode Restricted \
     --non-interactive \
     --target Any \
     --report <output-path> \
     <solution-path>
   ```

3. Check output: AppCAT produces either `report.json` or `assessment.json` (version-dependent). If `assessment.json` exists, rename it to `report.json`.

## AppCAT Installation Details

- Requires .NET SDK 8, 9, or 10 (`dotnet --version`)
- Installed as global tool: `dotnet tool install -g dotnet-appcat --version 1.0.878 --add-source https://api.nuget.org/v3/index.json`
- Minimum version: 1.0.878
- Verify: `dotnet tool list -g` and check for `dotnet-appcat`
- Force reinstall: `python scripts/install_appcat.py dotnet --force`

## AppCAT Key Arguments

| Argument | Description |
|----------|-------------|
| `--source Solution` | Analyze .NET solution |
| `<solution-path>` | Path to `.sln` file |
| `--report` | Directory where AppCAT writes output |
| `--target Any` | Analyze for any Azure target |
| `--serializer APPMODJSON` | JSON output format |
| `--code` | Include code analysis |
| `--privacyMode Restricted` | Limit data collection |
| `--non-interactive` | No interactive prompts |
