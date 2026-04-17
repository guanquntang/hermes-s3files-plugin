# Hermes S3 Files Plugin

A [Hermes Agent](https://github.com/hermes-agent/hermes-agent) plugin that integrates AWS S3 Files — mount S3 buckets as local NFS file systems for seamless file access.

## What is S3 Files?

AWS S3 Files (GA April 2026) makes S3 buckets accessible as high-performance NFS v4.2 file systems. Built on EFS infrastructure, it delivers ~1ms latencies for active data with true bidirectional sync between NFS and S3.

## Features

- **Mount/Unmount** — Mount S3 Files systems as local directories via `mount -t s3files`
- **Status** — View all mounted S3 file systems
- **Setup** — Auto-install `amazon-efs-utils` and verify prerequisites
- **Local Index** — Track and search files stored on S3 Files with tags and descriptions

## Prerequisites

1. **AWS EC2 instance** with an IAM role that has `s3files:ClientMount` and `s3files:ClientWrite` permissions
2. **An existing S3 Files file system** — create one via AWS Console or CLI (`aws s3files create-file-system`)
3. **Security group** allowing NFS (TCP port 2049) between the mount target and your EC2 instance

## Installation

### As a Hermes Plugin

```bash
# Clone into Hermes plugins directory
git clone https://github.com/guanquntang/hermes-s3files-plugin ~/.hermes/plugins/s3files

# Restart Hermes — the plugin auto-registers its tools
```

### Standalone Index Tool

The file index tool can be used independently:

```bash
cp tools/index.py /path/to/your/scripts/
python3 index.py sync          # Index all files on mounted S3 Files
python3 index.py search code   # Search by name, tags, or description
python3 index.py list          # List all indexed files
```

## Tools Provided

### `s3files_mount`
Mount an S3 Files file system as a local directory.

| Parameter | Required | Description |
|-----------|----------|-------------|
| `file_system_id` | Yes | S3 Files file system ID (e.g., `fs-0123456789abcdef0`) |
| `mount_path` | No | Local path (default: `/mnt/s3files`) |

### `s3files_unmount`
Unmount an S3 Files mount point.

| Parameter | Required | Description |
|-----------|----------|-------------|
| `mount_path` | Yes | Local mount path to unmount |

### `s3files_status`
Show status of all currently mounted S3 file systems.

### `s3files_setup`
Install `amazon-efs-utils` and verify prerequisites.

## Quick Start (Manual)

If you just want to mount S3 Files without the plugin:

```bash
# 1. Install efs-utils
curl https://amazon-efs-utils.aws.com/efs-utils-installer.sh | sudo sh -s -- --install

# 2. Create mount point
sudo mkdir -p /mnt/s3files

# 3. Mount
sudo mount -t s3files <file-system-id> /mnt/s3files

# 4. Verify
ls /mnt/s3files
```

## File Index Tool

The index tool (`tools/index.py`) maintains a local JSON index of files stored on S3 Files:

```bash
# Sync index from mounted filesystem
python3 tools/index.py sync

# Add a file with tags and description
python3 tools/index.py add documents/report.md --tags quarterly,finance --desc "Q1 2026 report"

# Search files
python3 tools/index.py search report

# List all files (or by category)
python3 tools/index.py list
python3 tools/index.py list code

# Show statistics
python3 tools/index.py stats

# Remove from index (doesn't delete the file)
python3 tools/index.py remove old-file.txt
```

### Categories (auto-detected by extension)

| Category | Extensions |
|----------|-----------|
| `documents` | md, txt, pdf, doc, csv, json, yaml, xml, html... |
| `code` | py, js, ts, go, rs, java, c, cpp, sh, sql, ipynb... |
| `media` | png, jpg, gif, svg, mp3, mp4, wav, webm... |
| `archives` | zip, tar, gz, bz2, 7z, rar... |

## Directory Structure

```
hermes-s3files-plugin/
├── __init__.py          # Plugin code — tool handlers + registration
├── plugin.yaml          # Plugin metadata for Hermes
├── tools/
│   └── index.py         # Standalone file index tool
├── README.md
└── LICENSE
```

## Configuration

The plugin uses these defaults:

| Setting | Default | Description |
|---------|---------|-------------|
| `default_mount_path` | `/mnt/s3files` | Default mount point |
| `index_dir` | `~/.hermes/s3index` | Local index storage |

Override via environment variables:
- `S3FILES_MOUNT_PATH` — custom default mount path
- `S3FILES_INDEX_DIR` — custom index directory

## How It Works

1. **Setup** installs `amazon-efs-utils` (v3.0+) via the official AWS installer script
2. **Mount** uses `mount -t s3files <fs-id> <path>` — efs-utils handles TLS + IAM auth automatically
3. **Status** parses `/proc/mounts` to find active s3files/NFS mounts
4. **Index** walks the mounted filesystem and maintains a searchable JSON index locally

## License

MIT
