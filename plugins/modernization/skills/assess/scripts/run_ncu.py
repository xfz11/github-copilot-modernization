#!/usr/bin/env python3
"""
run_ncu.py

Runs npm-check-updates (ncu) for JavaScript/TypeScript pre-assessment.
Installs ncu v19.6.3 if not already present.

Usage:
    python run_ncu.py --package-json /path/to/package.json --output /path/to/output/
    python run_ncu.py --package-json /path/to/package.json --output /out/ --ncu-prefix ~/.custom/ncu
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

NCU_VERSION = "19.6.3"
DEFAULT_PREFIX = os.path.join(str(Path.home()), ".modernize-cli", "tools", "ncu")


def find_npm() -> str:
    """Find npm executable."""
    npm = shutil.which("npm")
    if npm:
        return npm
    # Windows: try npm.cmd
    npm_cmd = shutil.which("npm.cmd")
    if npm_cmd:
        return npm_cmd
    return ""


def find_ncu(prefix: str) -> str:
    """Find ncu executable in the given prefix."""
    # Check in prefix/node_modules/.bin/
    bin_dir = os.path.join(prefix, "node_modules", ".bin")
    ncu = shutil.which("ncu", path=bin_dir)
    if ncu:
        return ncu
    # Windows: check for .cmd
    ncu_cmd = os.path.join(bin_dir, "ncu.cmd")
    if os.path.isfile(ncu_cmd):
        return ncu_cmd
    ncu_exe = os.path.join(bin_dir, "ncu")
    if os.path.isfile(ncu_exe):
        return ncu_exe
    return ""


def check_ncu_version(ncu_path: str) -> str:
    """Get ncu version string, or empty on failure."""
    try:
        result = subprocess.run(
            [ncu_path, "--version"],
            capture_output=True, text=True, timeout=10
        )
        return result.stdout.strip()
    except Exception:
        return ""


def install_ncu(npm_path: str, prefix: str) -> bool:
    """Install npm-check-updates at the given prefix."""
    os.makedirs(prefix, exist_ok=True)
    print(f"Installing npm-check-updates@{NCU_VERSION} to {prefix}...")
    try:
        result = subprocess.run(
            [npm_path, "install", f"npm-check-updates@{NCU_VERSION}",
             "--prefix", prefix],
            capture_output=True, text=True, timeout=120
        )
        if result.returncode != 0:
            print(f"ERROR: npm install failed:\n{result.stderr}", file=sys.stderr)
            return False
        print(f"Installed npm-check-updates@{NCU_VERSION}")
        return True
    except subprocess.TimeoutExpired:
        print("ERROR: npm install timed out", file=sys.stderr)
        return False
    except Exception as e:
        print(f"ERROR: Failed to install ncu: {e}", file=sys.stderr)
        return False


def run_ncu(ncu_path: str, package_json: str) -> str:
    """Run ncu and return grouped output."""
    try:
        result = subprocess.run(
            [ncu_path, "--format", "group", "--packageFile", package_json],
            capture_output=True, text=True, timeout=120
        )
        # ncu returns exit code 1 when updates are found (not an error)
        return result.stdout
    except subprocess.TimeoutExpired:
        print("ERROR: ncu timed out", file=sys.stderr)
        return ""
    except Exception as e:
        print(f"ERROR: Failed to run ncu: {e}", file=sys.stderr)
        return ""


def parse_ncu_output(raw_output: str, package_json_path: str) -> str:
    """Parse ncu output into a markdown report."""
    lines = []
    lines.append("# JavaScript/TypeScript Dependency Assessment Report\n")
    lines.append(f"**Package file:** `{package_json_path}`\n")

    if not raw_output.strip():
        lines.append("No dependency updates found. All dependencies are up to date.\n")
        return "\n".join(lines)

    # Check if all dependencies are up to date
    if "all dependencies match" in raw_output.lower() or "no dependencies" in raw_output.lower():
        lines.append("All dependencies are up to date.\n")
        return "\n".join(lines)

    lines.append("## Update Analysis\n")
    lines.append("```")
    lines.append(raw_output.strip())
    lines.append("```\n")

    # Count updates by category
    patch_count = len(re.findall(r"→\s+\d+\.\d+\.\d+\s", raw_output))
    total_lines = [l for l in raw_output.splitlines() if "→" in l or "->" in l]

    lines.append("## Summary\n")
    lines.append(f"- **Total dependencies with updates:** {len(total_lines)}")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(
        description="Run npm-check-updates for JS/TS pre-assessment"
    )
    parser.add_argument(
        "--package-json", required=True,
        help="Path to package.json file"
    )
    parser.add_argument(
        "--output", required=True,
        help="Output directory for the report"
    )
    parser.add_argument(
        "--ncu-prefix", default=DEFAULT_PREFIX,
        help=f"Installation prefix for ncu (default: {DEFAULT_PREFIX})"
    )
    args = parser.parse_args()

    # Validate package.json exists
    if not os.path.isfile(args.package_json):
        print(f"ERROR: package.json not found at {args.package_json}", file=sys.stderr)
        return 1

    # Find npm
    npm_path = find_npm()
    if not npm_path:
        print("ERROR: npm not found. Install Node.js to use JS/TS assessment.", file=sys.stderr)
        return 1

    # Check if ncu is installed
    ncu_path = find_ncu(args.ncu_prefix)
    if ncu_path:
        version = check_ncu_version(ncu_path)
        if version:
            print(f"Found ncu {version} at {ncu_path}")
        else:
            ncu_path = ""

    # Install if needed
    if not ncu_path:
        if not install_ncu(npm_path, args.ncu_prefix):
            return 1
        ncu_path = find_ncu(args.ncu_prefix)
        if not ncu_path:
            print("ERROR: ncu not found after installation", file=sys.stderr)
            return 1

    # Run ncu
    print(f"Running ncu on {args.package_json}...")
    raw_output = run_ncu(ncu_path, args.package_json)

    # Generate report
    report_content = parse_ncu_output(raw_output, args.package_json)

    # Write output
    os.makedirs(args.output, exist_ok=True)
    report_path = os.path.join(args.output, "js-assessment-report.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(report_content)

    print(f"Report written to: {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
