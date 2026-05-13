#!/usr/bin/env python3
"""
AppCat installation script for Java and .NET projects.
Detects the platform and installs the appropriate AppCat tool.
"""

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path


def get_home_dir():
    """Get user's home directory."""
    return Path.home()


def get_platform_info():
    """
    Detect platform and architecture for Java AppCat download.
    Returns: (platform, arch, extension)
    """
    system = platform.system().lower()
    machine = platform.machine().lower()

    # Map platform
    if system == "windows":
        plat = "windows"
        ext = "zip"
    elif system == "darwin":
        plat = "macos"
        ext = "tar.gz"
    elif system == "linux":
        plat = "linux"
        ext = "tar.gz"
    else:
        raise RuntimeError(f"Unsupported platform: {system}")

    # Map architecture
    if machine in ("x86_64", "amd64"):
        arch = "amd64"
    elif machine in ("arm64", "aarch64"):
        arch = "arm64"
    else:
        raise RuntimeError(f"Unsupported architecture: {machine}")

    return plat, arch, ext


def get_java_appcat_install_path():
    """Get the installation path for Java AppCat."""
    return get_home_dir() / ".appcat"


def get_java_appcat_executable():
    """Get the full path to the Java AppCat executable."""
    install_path = get_java_appcat_install_path()
    exe_name = "appcat.exe" if platform.system() == "Windows" else "appcat"
    return install_path / exe_name


def check_java_appcat_version(min_version="7.7.0.8"):
    """
    Check if Java AppCat is installed and meets minimum version.
    Returns: (is_valid, current_version, message)
    """
    appcat_exe = get_java_appcat_executable()

    if not appcat_exe.exists():
        return False, None, f"AppCat not found at {appcat_exe}"

    try:
        result = subprocess.run(
            [str(appcat_exe), "version", "--disable-telemetry"],
            capture_output=True,
            text=True,
            timeout=10
        )

        # Extract version using regex (format: x.y.z.w)
        match = re.search(r'\d+\.\d+\.\d+\.\d+', result.stdout)
        if not match:
            return False, None, "Could not detect AppCat version"

        current_version = match.group()

        # Compare versions
        current_parts = [int(x) for x in current_version.split('.')]
        min_parts = [int(x) for x in min_version.split('.')]

        if current_parts < min_parts:
            return False, current_version, f"AppCat version {current_version} is lower than required {min_version}"

        return True, current_version, f"AppCat {current_version} is installed"

    except Exception as e:
        return False, None, f"Failed to check AppCat version: {e}"


def download_file(url, dest_path, chunk_size=8192):
    """Download a file with progress indication."""
    print(f"Downloading from {url}...")

    with urllib.request.urlopen(url) as response:
        total_size = int(response.headers.get('Content-Length', 0))
        downloaded = 0

        with open(dest_path, 'wb') as f:
            while True:
                chunk = response.read(chunk_size)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)

                if total_size > 0:
                    percent = (downloaded / total_size) * 100
                    mb = downloaded / (1024 * 1024)
                    print(f"\rDownloading: {mb:.2f} MB ({percent:.1f}%)", end='', flush=True)

        print()  # New line after download


def extract_zip(archive_path, dest_path):
    """Extract ZIP archive, stripping top-level directory."""
    print(f"Extracting {archive_path}...")

    with zipfile.ZipFile(archive_path, 'r') as zf:
        # Find top-level directory
        top_level_dirs = [name for name in zf.namelist() if name.endswith('/') and name.count('/') == 1]

        if top_level_dirs:
            top_level = top_level_dirs[0]

            # Extract files, stripping top-level directory
            for member in zf.namelist():
                if member.startswith(top_level) and member != top_level:
                    # Remove top-level prefix
                    target_path = dest_path / member[len(top_level):]

                    if member.endswith('/'):
                        target_path.mkdir(parents=True, exist_ok=True)
                    else:
                        target_path.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(member) as source, open(target_path, 'wb') as target:
                            shutil.copyfileobj(source, target)
        else:
            # No top-level directory, extract directly
            zf.extractall(dest_path)


def extract_tar_gz(archive_path, dest_path):
    """Extract tar.gz archive, stripping top-level directory."""
    print(f"Extracting {archive_path}...")

    # Use tar command with --strip-components on Unix-like systems
    if platform.system() != "Windows":
        subprocess.run(
            ["tar", "-xzf", str(archive_path), "-C", str(dest_path), "--strip-components=2"],
            check=True
        )
    else:
        # Fallback: extract manually
        with tarfile.open(archive_path, 'r:gz') as tar:
            tar.extractall(dest_path)


def set_executable_permissions(file_path):
    """Set executable permissions on Unix-like systems."""
    if platform.system() != "Windows":
        os.chmod(file_path, 0o755)


def install_java_appcat(force=False):
    """Install Java AppCat."""
    print("=== Installing Java AppCat ===")

    # Check if already installed
    if not force:
        is_valid, version, message = check_java_appcat_version()
        if is_valid:
            print(f"✓ {message}")
            return True
        print(f"! {message}")

    # Get platform info
    plat, arch, ext = get_platform_info()

    # Construct download URL
    url = f"https://aka.ms/appcat/azure-migrate-appcat-for-java-cli-{plat}-{arch}.{ext}"

    # Create temporary directory
    with tempfile.TemporaryDirectory(prefix="appcat-install-") as temp_dir:
        temp_path = Path(temp_dir)
        archive_path = temp_path / f"appcat.{ext}"

        # Download
        try:
            download_file(url, archive_path)
        except Exception as e:
            print(f"✗ Failed to download AppCat: {e}")
            return False

        # Remove existing installation
        install_path = get_java_appcat_install_path()
        if install_path.exists():
            print(f"Removing existing installation at {install_path}...")
            shutil.rmtree(install_path)

        install_path.mkdir(parents=True, exist_ok=True)

        # Extract
        try:
            if ext == "zip":
                extract_zip(archive_path, install_path)
            else:
                extract_tar_gz(archive_path, install_path)
        except Exception as e:
            print(f"✗ Failed to extract AppCat: {e}")
            return False

        # Set executable permissions
        appcat_exe = get_java_appcat_executable()
        if not appcat_exe.exists():
            print(f"✗ Expected binary not found at {appcat_exe}")
            return False

        set_executable_permissions(appcat_exe)

    # Verify installation
    is_valid, version, message = check_java_appcat_version()
    if is_valid:
        print(f"✓ AppCat {version} installed successfully at {get_java_appcat_install_path()}")
        return True
    else:
        print(f"✗ Installation failed: {message}")
        return False


def check_dotnet_sdk():
    """
    Check if .NET SDK is installed and supported (version 8, 9, or 10).
    Returns: (is_installed, version, message)
    """
    try:
        result = subprocess.run(
            ["dotnet", "--version"],
            capture_output=True,
            text=True,
            timeout=10
        )

        if result.returncode != 0:
            return False, None, ".NET SDK not found"

        version = result.stdout.strip()

        # Extract major version
        match = re.match(r'^(\d+)\.', version)
        if not match:
            return False, version, f"Could not parse .NET version: {version}"

        major = int(match.group(1))

        if major not in (8, 9, 10):
            return False, version, f".NET SDK {version} is not supported (need 8, 9, or 10)"

        return True, version, f".NET SDK {version} is installed"

    except FileNotFoundError:
        return False, None, ".NET SDK not found in PATH"
    except Exception as e:
        return False, None, f"Failed to check .NET SDK: {e}"


def check_dotnet_appcat_version(min_version="1.0.878"):
    """
    Check if .NET AppCat is installed and meets minimum version.
    Returns: (is_valid, current_version, message)
    """
    try:
        result = subprocess.run(
            ["dotnet", "tool", "list", "-g"],
            capture_output=True,
            text=True,
            timeout=10
        )

        # Parse output to find dotnet-appcat
        for line in result.stdout.splitlines():
            if "dotnet-appcat" in line.lower():
                # Extract version (format: dotnet-appcat    1.0.878    dotnet-appcat)
                parts = line.split()
                if len(parts) >= 2:
                    current_version = parts[1]

                    # Compare versions
                    current_parts = [int(x) for x in current_version.split('.')]
                    min_parts = [int(x) for x in min_version.split('.')]

                    if current_parts < min_parts:
                        return False, current_version, f"dotnet-appcat {current_version} is lower than required {min_version}"

                    return True, current_version, f"dotnet-appcat {current_version} is installed"

        return False, None, "dotnet-appcat is not installed"

    except Exception as e:
        return False, None, f"Failed to check dotnet-appcat version: {e}"


def install_dotnet_appcat(force=False):
    """Install .NET AppCat."""
    print("=== Installing .NET AppCat ===")

    # Check .NET SDK
    is_sdk_installed, sdk_version, sdk_message = check_dotnet_sdk()
    if not is_sdk_installed:
        print(f"✗ {sdk_message}")
        print("Please install .NET SDK 8, 9, or 10 from https://dotnet.microsoft.com/download")
        return False

    print(f"✓ {sdk_message}")

    # Check if already installed
    if not force:
        is_valid, version, message = check_dotnet_appcat_version()
        if is_valid:
            print(f"✓ {message}")
            return True
        print(f"! {message}")

    # Install dotnet-appcat
    print("Installing dotnet-appcat via dotnet tool...")

    try:
        result = subprocess.run(
            [
                "dotnet", "tool", "install", "-g", "dotnet-appcat",
                "--version", "1.0.878",
                "--add-source", "https://api.nuget.org/v3/index.json"
            ],
            capture_output=True,
            text=True,
            timeout=120
        )

        if result.returncode != 0:
            # Check if it's already installed (not an error in this case)
            if "already installed" in result.stdout.lower() or "already installed" in result.stderr.lower():
                print("Tool is already installed, updating...")
                # Try updating instead
                result = subprocess.run(
                    ["dotnet", "tool", "update", "-g", "dotnet-appcat"],
                    capture_output=True,
                    text=True,
                    timeout=120
                )

        # Verify installation
        is_valid, version, message = check_dotnet_appcat_version()
        if is_valid:
            print(f"✓ dotnet-appcat {version} installed successfully")
            return True
        else:
            print(f"✗ Installation failed: {message}")
            print(f"stdout: {result.stdout}")
            print(f"stderr: {result.stderr}")
            return False

    except Exception as e:
        print(f"✗ Failed to install dotnet-appcat: {e}")
        return False


def main():
    parser = argparse.ArgumentParser(
        description="Install AppCat for Java or .NET projects"
    )
    parser.add_argument(
        "type",
        choices=["java", "dotnet", "both"],
        help="Type of AppCat to install"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force reinstall even if already installed"
    )

    args = parser.parse_args()

    success = True

    if args.type in ("java", "both"):
        if not install_java_appcat(force=args.force):
            success = False

    if args.type in ("dotnet", "both"):
        if not install_dotnet_appcat(force=args.force):
            success = False

    if success:
        print("\n✓ Installation completed successfully")
        return 0
    else:
        print("\n✗ Installation failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
