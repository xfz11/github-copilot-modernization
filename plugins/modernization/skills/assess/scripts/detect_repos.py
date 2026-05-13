#!/usr/bin/env python3
"""
detect_repos.py

Automates Stage 2 (Source Resolution) of the assessment pipeline.
Given source paths/URLs, detects repositories and their languages.

Replicates the logic from DirectoryRepoDetector.cs, GitUrlResolver.cs,
RepoConfigFileParser.cs, and LanguageDetector.cs.

Usage:
    python detect_repos.py --source /path/to/dir
    python detect_repos.py --source /path/to/dir --source https://github.com/org/repo.git
    python detect_repos.py --source repos.json
    python detect_repos.py --source /path/to/dir --output-format table
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Optional


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

EXCLUDED_DIRS = {
    "node_modules", "bin", "obj", ".git", ".vs", "target",
    ".idea", ".gradle", ".mvn", "out", "dist", "build",
    ".github", ".vscode",
}

# Project file patterns by language (priority order matches LanguageDetector.cs)
JAVA_FILES = {"pom.xml", "build.gradle", "build.gradle.kts"}
DOTNET_EXTENSIONS = {".csproj", ".fsproj", ".vbproj", ".sln", ".slnx"}
JS_FILES = {"package.json"}

# Git URL patterns
HTTPS_URL_PATTERN = re.compile(r"^https?://[^/]+/[^/]+/[^/]+?(\.git)?/?$")
SSH_URL_PATTERN = re.compile(r"^git@[^:]+:[^/]+/[^/]+?(\.git)?$")

# Name sanitization
INVALID_CHARS_PATTERN = re.compile(r'[/\\:*?"<>|]')
MULTI_DASH_PATTERN = re.compile(r"-{2,}")

MAX_NAME_LENGTH = 100


# ---------------------------------------------------------------------------
# Name sanitization (matches GitUrlResolver.SanitizeName)
# ---------------------------------------------------------------------------

def sanitize_name(name: str) -> str:
    """Replace invalid filesystem chars with dashes, collapse, trim, truncate."""
    result = INVALID_CHARS_PATTERN.sub("-", name)
    result = MULTI_DASH_PATTERN.sub("-", result)
    result = result.strip("-")
    if len(result) > MAX_NAME_LENGTH:
        result = result[:MAX_NAME_LENGTH].rstrip("-")
    return result


# ---------------------------------------------------------------------------
# Language detection (matches LanguageDetector.CheckDirectoryForLanguage)
# ---------------------------------------------------------------------------

def detect_language(directory: str) -> tuple[str, list[str]]:
    """
    Detect project language from files in the given directory.
    Returns (language, list_of_matching_project_files).
    Priority: Java > .NET > JavaScript.
    """
    try:
        entries = os.listdir(directory)
    except OSError:
        return "Unknown", []

    entries_lower = {e.lower(): e for e in entries}

    # Java (highest priority)
    java_matches = []
    for jf in JAVA_FILES:
        if jf.lower() in entries_lower:
            java_matches.append(entries_lower[jf.lower()])
    if java_matches:
        return "Java", java_matches

    # .NET
    dotnet_matches = []
    for entry in entries:
        ext = os.path.splitext(entry)[1].lower()
        if ext in DOTNET_EXTENSIONS:
            dotnet_matches.append(entry)
    if dotnet_matches:
        return ".NET", dotnet_matches

    # JavaScript/TypeScript
    js_matches = []
    for jf in JS_FILES:
        if jf.lower() in entries_lower:
            js_matches.append(entries_lower[jf.lower()])
    if js_matches:
        return "JavaScript/TypeScript", js_matches

    return "Unknown", []


def has_project_file(directory: str) -> bool:
    """Check if directory contains any recognized project file."""
    lang, _ = detect_language(directory)
    return lang != "Unknown"


# ---------------------------------------------------------------------------
# Git URL utilities (matches GitUrlResolver)
# ---------------------------------------------------------------------------

def is_git_url(source: str) -> bool:
    """Check if source looks like a Git URL."""
    return bool(HTTPS_URL_PATTERN.match(source) or SSH_URL_PATTERN.match(source))


def extract_repo_name_from_url(url: str) -> str:
    """Extract repository name from a Git URL."""
    cleaned = url.rstrip("/")
    # Strip .git suffix
    if cleaned.lower().endswith(".git"):
        cleaned = cleaned[:-4]

    # SSH format: git@host:org/repo
    if cleaned.startswith("git@"):
        colon_idx = cleaned.index(":")
        path_part = cleaned[colon_idx + 1:]
        segments = path_part.split("/")
        return sanitize_name(segments[-1]) if segments else sanitize_name(cleaned)

    # HTTPS format: extract last segment
    segments = cleaned.split("/")
    return sanitize_name(segments[-1]) if segments else sanitize_name(cleaned)


def normalize_url(url: str) -> str:
    """Normalize URL for deduplication."""
    cleaned = url.rstrip("/").lower()
    if cleaned.endswith(".git"):
        cleaned = cleaned[:-4]
    return cleaned


# ---------------------------------------------------------------------------
# Directory repo detection (matches DirectoryRepoDetector)
# ---------------------------------------------------------------------------

def detect_repos_in_directory(directory: str) -> list[dict]:
    """
    Detect repositories in a directory.
    If root has project files, treat as single repo.
    Otherwise, recursively scan subdirectories.
    """
    abs_path = os.path.abspath(directory)
    parent_name = os.path.basename(abs_path)
    if not parent_name:
        # Drive root — use drive letter
        parent_name = abs_path.replace(os.sep, "-").strip("-")
    parent_name = sanitize_name(parent_name)

    # Check if root itself is a repo
    if has_project_file(abs_path):
        lang, project_files = detect_language(abs_path)
        return [{
            "name": parent_name,
            "path": abs_path,
            "source_type": "directory",
            "language": lang,
            "project_files": project_files,
        }]

    # Recursively walk subdirectories
    repos = []
    visited = set()
    _walk_for_repos(abs_path, abs_path, parent_name, repos, visited)
    return repos


def _walk_for_repos(
    root: str,
    current: str,
    parent_source_name: str,
    repos: list[dict],
    visited: set[str],
) -> None:
    """Recursively walk directories looking for project files."""
    real_path = os.path.realpath(current)
    normalized = real_path.lower() if sys.platform == "win32" else real_path
    if normalized in visited:
        return
    visited.add(normalized)

    try:
        entries = sorted(os.listdir(current))
    except OSError:
        return

    for entry in entries:
        full_path = os.path.join(current, entry)
        if not os.path.isdir(full_path):
            continue

        # Skip hidden directories and excluded directories
        if entry.startswith("."):
            continue
        if entry.lower() in {d.lower() for d in EXCLUDED_DIRS}:
            continue

        if has_project_file(full_path):
            # Found a repo — compute relative path and name
            rel_path = os.path.relpath(full_path, root)
            dot_path = rel_path.replace(os.sep, ".")
            repo_name = sanitize_name(f"{parent_source_name}.{dot_path}")
            lang, project_files = detect_language(full_path)
            repos.append({
                "name": repo_name,
                "path": os.path.abspath(full_path),
                "source_type": "directory",
                "language": lang,
                "project_files": project_files,
            })
            # Stop recursing into this branch
        else:
            # Continue recursing
            _walk_for_repos(root, full_path, parent_source_name, repos, visited)


# ---------------------------------------------------------------------------
# JSON config parsing (matches RepoConfigFileParser)
# ---------------------------------------------------------------------------

def parse_json_config(json_path: str) -> list[dict]:
    """Parse a JSON config file and return resolved repo entries."""
    with open(json_path, encoding="utf-8") as f:
        raw = f.read()

    # Strip comments and parse
    data = json.loads(raw)

    # Detect format: V1 (array) vs V2 (object with repos[])
    if isinstance(data, list):
        # V1 format: array of {name, url}
        print("WARNING: Legacy V1 JSON format detected. Consider migrating to V2.", file=sys.stderr)
        repos_list = data
    elif isinstance(data, dict):
        repos_list = data.get("repos", [])
    else:
        print(f"ERROR: Unexpected JSON structure in {json_path}", file=sys.stderr)
        return []

    results = []
    seen_names = {}

    for entry in repos_list:
        name = entry.get("name", "")
        url = entry.get("url", "")
        path = entry.get("path", "")

        if not name:
            if url:
                name = extract_repo_name_from_url(url)
            elif path:
                name = sanitize_name(os.path.basename(os.path.abspath(path)))
            else:
                print("WARNING: Skipping repo entry with no name, url, or path", file=sys.stderr)
                continue

        # Deduplication
        name_lower = name.lower()
        if name_lower in seen_names:
            print(f"WARNING: Duplicate repo name '{name}', skipping", file=sys.stderr)
            continue
        seen_names[name_lower] = True

        repo_entry = {
            "name": sanitize_name(name),
            "source_type": "json_config",
            "project_files": [],
        }

        if url:
            repo_entry["url"] = url
            repo_entry["path"] = None
            repo_entry["language"] = "Unknown"  # Language detected after clone
        elif path:
            abs_path = os.path.abspath(path)
            repo_entry["path"] = abs_path
            if os.path.isdir(abs_path):
                lang, project_files = detect_language(abs_path)
                repo_entry["language"] = lang
                repo_entry["project_files"] = project_files
            else:
                repo_entry["language"] = "Unknown"
        else:
            print(f"WARNING: Repo '{name}' has neither url nor path, skipping", file=sys.stderr)
            continue

        if entry.get("branch"):
            repo_entry["branch"] = entry["branch"]
        if entry.get("include_paths") or entry.get("includePaths"):
            repo_entry["include_paths"] = entry.get("include_paths") or entry.get("includePaths")

        results.append(repo_entry)

    return results


# ---------------------------------------------------------------------------
# Source classification
# ---------------------------------------------------------------------------

def classify_source(source: str) -> str:
    """Classify a source as 'url', 'json', or 'directory'."""
    if is_git_url(source):
        return "url"
    if source.lower().endswith(".json") and os.path.isfile(source):
        return "json"
    if os.path.isdir(source):
        return "directory"
    # Fallback: check if it looks like a URL even if it doesn't match strict pattern
    if source.startswith("https://") or source.startswith("git@"):
        return "url"
    return "unknown"


# ---------------------------------------------------------------------------
# Deduplication and name collision resolution
# ---------------------------------------------------------------------------

def deduplicate_repos(repos: list[dict]) -> list[dict]:
    """Deduplicate repos by identity and resolve name collisions."""
    # Step 1: Deduplicate by identity
    seen_identities = {}
    unique = []
    for repo in repos:
        if repo.get("url"):
            identity = normalize_url(repo["url"])
        elif repo.get("path"):
            identity = os.path.normcase(os.path.abspath(repo["path"]))
        else:
            identity = repo["name"]

        if identity in seen_identities:
            print(f"WARNING: Duplicate repo '{repo['name']}' (same identity), skipping", file=sys.stderr)
            continue
        seen_identities[identity] = True
        unique.append(repo)

    # Step 2: Resolve name collisions
    name_counts: dict[str, list[int]] = {}
    for i, repo in enumerate(unique):
        name_lower = repo["name"].lower()
        name_counts.setdefault(name_lower, []).append(i)

    for name_lower, indices in name_counts.items():
        if len(indices) <= 1:
            continue
        # Add parent path segments to disambiguate
        for idx in indices:
            repo = unique[idx]
            if repo.get("path"):
                parent = os.path.basename(os.path.dirname(repo["path"]))
                unique[idx]["name"] = sanitize_name(f"{parent}.{repo['name']}")
            elif repo.get("url"):
                # Use org name from URL
                url = repo["url"]
                segments = url.rstrip("/").split("/")
                if len(segments) >= 2:
                    org = segments[-2]
                    unique[idx]["name"] = sanitize_name(f"{org}.{repo['name']}")

    return unique


# ---------------------------------------------------------------------------
# Output formatting
# ---------------------------------------------------------------------------

def format_table(repos: list[dict]) -> str:
    """Format repos as a human-readable table."""
    if not repos:
        return "No repositories found."

    lines = []
    lines.append(f"{'#':<4} {'Name':<40} {'Language':<20} {'Source':<10} {'Path/URL'}")
    lines.append("-" * 110)
    for i, repo in enumerate(repos, 1):
        path_or_url = repo.get("url") or repo.get("path") or "N/A"
        lines.append(
            f"{i:<4} {repo['name']:<40} {repo.get('language', 'Unknown'):<20} "
            f"{repo['source_type']:<10} {path_or_url}"
        )
    lines.append(f"\nTotal: {len(repos)} repositories")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Detect repositories and their languages from source paths/URLs"
    )
    parser.add_argument(
        "--source", action="append", required=True,
        help="Source path, Git URL, or JSON config file (repeatable)"
    )
    parser.add_argument(
        "--output-format", choices=["json", "table"], default="json",
        help="Output format (default: json)"
    )
    args = parser.parse_args()

    sources = args.source
    all_repos = []

    # Classify sources
    has_json = False
    has_non_json = False
    for source in sources:
        source_type = classify_source(source)
        if source_type == "json":
            has_json = True
        elif source_type in ("url", "directory"):
            has_non_json = True
        elif source_type == "unknown":
            print(f"ERROR: Cannot classify source '{source}' — not a valid URL, JSON file, or directory",
                  file=sys.stderr)
            sys.exit(1)

    if has_json and has_non_json:
        print("ERROR: JSON config file cannot be combined with other source types", file=sys.stderr)
        sys.exit(1)

    if has_json and len([s for s in sources if classify_source(s) == "json"]) > 1:
        print("ERROR: Only one JSON config file is allowed", file=sys.stderr)
        sys.exit(1)

    # Resolve each source
    for source in sources:
        source_type = classify_source(source)

        if source_type == "json":
            repos = parse_json_config(source)
            all_repos.extend(repos)

        elif source_type == "url":
            name = extract_repo_name_from_url(source)
            all_repos.append({
                "name": name,
                "url": source,
                "path": None,
                "source_type": "url",
                "language": "Unknown",  # Detected after clone
                "project_files": [],
            })

        elif source_type == "directory":
            repos = detect_repos_in_directory(source)
            all_repos.extend(repos)

    # Deduplicate and resolve name collisions
    all_repos = deduplicate_repos(all_repos)

    # Output
    if args.output_format == "json":
        print(json.dumps(all_repos, indent=2))
    else:
        print(format_table(all_repos))

    return 0


if __name__ == "__main__":
    sys.exit(main())
