"""AWS S3 Files plugin for Hermes Agent.

Mount S3 buckets as local file systems via AWS S3 Files (NFS).
Uses amazon-efs-utils and `mount -t s3files` for TLS + IAM authentication.

Official docs: https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-files.html
"""

import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

DEFAULT_MOUNT_PATH = os.environ.get("S3FILES_MOUNT_PATH", "/mnt/s3files")


def _run_command(
    cmd: list[str], capture_output: bool = True, text: bool = True
) -> subprocess.CompletedProcess:
    """Run a command safely and return the result."""
    try:
        return subprocess.run(
            cmd, capture_output=capture_output, text=text, check=False
        )
    except Exception as e:
        logger.error(f"Command failed: {' '.join(cmd)}: {e}")
        raise


def _check_efs_utils_installed() -> bool:
    """Check if amazon-efs-utils is installed (provides mount.s3files)."""
    result = _run_command(["which", "mount.s3files"])
    return result.returncode == 0


def _install_efs_utils() -> tuple[bool, str]:
    """Install amazon-efs-utils via the official AWS installer script.

    This provides the `mount.s3files` helper used by `mount -t s3files`.

    Returns:
        (success: bool, message: str)
    """
    logger.info("Installing amazon-efs-utils via official installer...")
    result = _run_command(
        [
            "bash",
            "-c",
            "curl -s https://amazon-efs-utils.aws.com/efs-utils-installer.sh | sudo sh -s -- --install",
        ]
    )
    if result.returncode == 0:
        # Verify mount.s3files is now available
        if _check_efs_utils_installed():
            return True, "amazon-efs-utils installed successfully"
        return False, "Installer ran but mount.s3files not found"
    return False, f"Installation failed: {result.stderr or result.stdout}"


def _check_aws_credentials() -> bool:
    """Check if AWS credentials are available (IAM role or env vars)."""
    result = _run_command(["aws", "sts", "get-caller-identity"])
    return result.returncode == 0


def _is_mounted(mount_path: str) -> bool:
    """Check if the path is already mounted."""
    try:
        with open("/proc/mounts", "r") as f:
            for line in f:
                if mount_path in line:
                    return True
        return False
    except Exception:
        return False


def _get_mount_info() -> list[dict]:
    """Parse /proc/mounts for s3files mounts."""
    mounts = []
    try:
        with open("/proc/mounts", "r") as f:
            for line in f:
                # s3files mounts show as NFS4 with s3files indicators
                if "s3files" in line or (".s3-files." in line and "nfs" in line):
                    parts = line.split()
                    if len(parts) >= 4:
                        mounts.append(
                            {
                                "device": parts[0],
                                "mount_path": parts[1],
                                "filesystem_type": parts[2],
                                "mount_options": parts[3],
                            }
                        )
    except Exception as e:
        logger.error(f"Failed to parse /proc/mounts: {e}")
    return mounts


# ─── Tool Handlers ───────────────────────────────────────────────────────────


def s3files_mount_handler(args, **kwargs) -> str:
    """Mount an S3 Files file system as a local directory.

    Uses: sudo mount -t s3files <file_system_id> <mount_path>
    """
    try:
        file_system_id = args.get("file_system_id")
        if not file_system_id:
            return json.dumps({"error": "file_system_id parameter is required (e.g., fs-0123456789abcdef0)"})

        mount_path = args.get("mount_path", DEFAULT_MOUNT_PATH)

        # Check if already mounted
        if _is_mounted(mount_path):
            return json.dumps(
                {
                    "success": True,
                    "message": f"Already mounted at {mount_path}",
                    "mount_path": mount_path,
                }
            )

        # Ensure amazon-efs-utils is installed
        if not _check_efs_utils_installed():
            ok, msg = _install_efs_utils()
            if not ok:
                return json.dumps(
                    {
                        "error": f"amazon-efs-utils not installed: {msg}. "
                        "Run s3files_setup first, or manually: "
                        "curl https://amazon-efs-utils.aws.com/efs-utils-installer.sh | sudo sh -s -- --install"
                    }
                )

        # Create mount directory
        _run_command(["sudo", "mkdir", "-p", mount_path])

        # Mount using the official method
        mount_cmd = ["sudo", "mount", "-t", "s3files", file_system_id, mount_path]
        result = _run_command(mount_cmd)

        if result.returncode == 0:
            return json.dumps(
                {
                    "success": True,
                    "message": f"Successfully mounted {file_system_id} at {mount_path}",
                    "mount_path": mount_path,
                    "file_system_id": file_system_id,
                }
            )
        else:
            return json.dumps(
                {
                    "error": f"Mount failed: {result.stderr or result.stdout}",
                    "command": " ".join(mount_cmd),
                    "hint": "Check: 1) file_system_id is correct, 2) IAM role has s3files permissions, "
                    "3) Security group allows NFS (TCP 2049), 4) Mount target exists in your AZ",
                }
            )

    except Exception as e:
        return json.dumps({"error": f"Mount failed: {str(e)}"})


def s3files_unmount_handler(args, **kwargs) -> str:
    """Unmount an S3 Files mount point."""
    try:
        mount_path = args.get("mount_path")
        if not mount_path:
            return json.dumps({"error": "mount_path parameter is required"})

        if not _is_mounted(mount_path):
            return json.dumps(
                {
                    "success": True,
                    "message": f"Path {mount_path} is not currently mounted",
                }
            )

        result = _run_command(["sudo", "umount", mount_path])
        if result.returncode == 0:
            return json.dumps(
                {
                    "success": True,
                    "message": f"Successfully unmounted {mount_path}",
                    "mount_path": mount_path,
                }
            )
        else:
            return json.dumps(
                {
                    "error": f"Failed to unmount {mount_path}: {result.stderr or result.stdout}",
                    "hint": "If busy, try: sudo umount -l <path> (lazy unmount)",
                }
            )

    except Exception as e:
        return json.dumps({"error": f"Unmount failed: {str(e)}"})


def s3files_status_handler(args, **kwargs) -> str:
    """Get status of all S3 Files mounts."""
    try:
        mounts = _get_mount_info()
        return json.dumps(
            {
                "success": True,
                "mounts": mounts,
                "count": len(mounts),
                "message": f"Found {len(mounts)} S3 Files mount(s)"
                if mounts
                else "No S3 Files mounts found",
            }
        )
    except Exception as e:
        return json.dumps({"error": f"Status check failed: {str(e)}"})


def s3files_setup_handler(args, **kwargs) -> str:
    """Setup and verify S3 Files prerequisites.

    Installs amazon-efs-utils (provides mount.s3files) and checks AWS credentials.
    """
    try:
        checks = {}

        # Check AWS CLI
        result = _run_command(["aws", "--version"])
        checks["aws_cli"] = {
            "ok": result.returncode == 0,
            "detail": result.stdout.strip() if result.returncode == 0 else "Not found",
        }

        # Check AWS credentials
        cred_ok = _check_aws_credentials()
        checks["aws_credentials"] = {
            "ok": cred_ok,
            "detail": "IAM credentials available" if cred_ok else "No valid credentials found",
        }

        # Check/install amazon-efs-utils
        if _check_efs_utils_installed():
            checks["efs_utils"] = {
                "ok": True,
                "detail": "amazon-efs-utils already installed (mount.s3files available)",
            }
        else:
            ok, msg = _install_efs_utils()
            checks["efs_utils"] = {"ok": ok, "detail": msg}

        # Check default mount directory
        mount_path = DEFAULT_MOUNT_PATH
        try:
            _run_command(["sudo", "mkdir", "-p", mount_path])
            checks["mount_directory"] = {
                "ok": True,
                "detail": f"{mount_path} exists",
            }
        except Exception as e:
            checks["mount_directory"] = {"ok": False, "detail": str(e)}

        all_ok = all(c["ok"] for c in checks.values())

        return json.dumps(
            {
                "success": all_ok,
                "message": "All prerequisites met — ready to mount"
                if all_ok
                else "Some checks failed — see details",
                "checks": checks,
                "next_step": "Use s3files_mount with your file_system_id"
                if all_ok
                else "Fix the failed checks above, then retry",
            }
        )

    except Exception as e:
        return json.dumps({"error": f"Setup failed: {str(e)}"})


# ─── Tool Schemas ────────────────────────────────────────────────────────────

S3FILES_MOUNT_SCHEMA = {
    "name": "s3files_mount",
    "description": (
        "Mount an S3 Files file system as a local directory. "
        "Uses `mount -t s3files` with amazon-efs-utils for TLS + IAM authentication."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "file_system_id": {
                "type": "string",
                "description": "S3 Files file system ID (e.g., fs-0123456789abcdef0)",
            },
            "mount_path": {
                "type": "string",
                "description": f"Local path to mount (default: {DEFAULT_MOUNT_PATH})",
            },
        },
        "required": ["file_system_id"],
    },
}

S3FILES_UNMOUNT_SCHEMA = {
    "name": "s3files_unmount",
    "description": "Unmount an S3 Files NFS file system and optionally remove the mount directory.",
    "parameters": {
        "type": "object",
        "properties": {
            "mount_path": {
                "type": "string",
                "description": "Local mount path to unmount",
            }
        },
        "required": ["mount_path"],
    },
}

S3FILES_STATUS_SCHEMA = {
    "name": "s3files_status",
    "description": "Show status of all currently mounted S3 file systems.",
    "parameters": {"type": "object", "properties": {}},
}

S3FILES_SETUP_SCHEMA = {
    "name": "s3files_setup",
    "description": (
        "Install amazon-efs-utils and verify prerequisites for S3 Files. "
        "Run this before first mount."
    ),
    "parameters": {"type": "object", "properties": {}},
}


# ─── Plugin Registration ────────────────────────────────────────────────────


def register(ctx) -> None:
    """Register S3 Files tools with the Hermes plugin context."""
    ctx.register_tool(
        name="s3files_mount",
        toolset="s3files",
        schema=S3FILES_MOUNT_SCHEMA,
        handler=s3files_mount_handler,
        description="Mount S3 Files systems as local directories",
        emoji="🗂️",
    )

    ctx.register_tool(
        name="s3files_unmount",
        toolset="s3files",
        schema=S3FILES_UNMOUNT_SCHEMA,
        handler=s3files_unmount_handler,
        description="Unmount S3 file systems",
        emoji="⏏️",
    )

    ctx.register_tool(
        name="s3files_status",
        toolset="s3files",
        schema=S3FILES_STATUS_SCHEMA,
        handler=s3files_status_handler,
        description="Show S3 mount status",
        emoji="📊",
    )

    ctx.register_tool(
        name="s3files_setup",
        toolset="s3files",
        schema=S3FILES_SETUP_SCHEMA,
        handler=s3files_setup_handler,
        description="Setup S3 Files prerequisites",
        emoji="⚙️",
    )
