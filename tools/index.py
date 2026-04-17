#!/usr/bin/env python3
"""
S3 Files Local Index — tracks files stored on /mnt/s3files with metadata.

Usage:
    python index.py add <s3path> [--tags tag1,tag2] [--desc "description"]
    python index.py search <query>          # search by name, tags, or description
    python index.py list [category]         # list all or by category
    python index.py sync                    # re-index from /mnt/s3files
    python index.py remove <s3path>         # remove from index (not from S3)
    python index.py stats                   # summary statistics
"""

import json
import os
import sys
import time

from pathlib import Path
from datetime import datetime, timezone

INDEX_DIR = Path(os.environ.get("S3FILES_INDEX_DIR", str(Path.home() / ".hermes" / "s3index")))
INDEX_FILE = INDEX_DIR / "file_index.json"
S3FILES_MOUNT = Path(os.environ.get("S3FILES_MOUNT_PATH", "/mnt/s3files"))

CATEGORIES = {
    "documents": ["md", "txt", "pdf", "doc", "docx", "rst", "html", "csv", "json", "yaml", "yml", "toml", "xml"],
    "code": ["py", "js", "ts", "jsx", "tsx", "go", "rs", "java", "c", "cpp", "h", "sh", "bash", "rb", "php", "sql", "r", "ipynb"],
    "media": ["png", "jpg", "jpeg", "gif", "svg", "webp", "mp3", "mp4", "wav", "ogg", "webm"],
    "archives": ["zip", "tar", "gz", "bz2", "xz", "7z", "rar"],
}

def detect_category(filepath: str) -> str:
    ext = Path(filepath).suffix.lstrip(".").lower()
    for cat, exts in CATEGORIES.items():
        if ext in exts:
            return cat
    return "other"

def load_index() -> dict:
    if INDEX_FILE.exists():
        with open(INDEX_FILE) as f:
            return json.load(f)
    return {"version": 1, "files": {}, "updated_at": None}

def save_index(index: dict):
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    index["updated_at"] = datetime.now(timezone.utc).isoformat()
    with open(INDEX_FILE, "w") as f:
        json.dump(index, f, indent=2, ensure_ascii=False)

def file_meta(filepath: Path) -> dict:
    stat = filepath.stat()
    return {
        "size": stat.st_size,
        "created": datetime.fromtimestamp(stat.st_ctime, timezone.utc).isoformat(),
        "modified": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
    }

def add_file(s3path: str, tags: list = None, desc: str = ""):
    index = load_index()
    full_path = S3FILES_MOUNT / s3path.lstrip("/")
    
    if not full_path.exists():
        print(f"⚠️  File not found on S3 Files: {full_path}")
        return
    
    meta = file_meta(full_path)
    category = detect_category(s3path)
    
    entry = {
        "path": s3path,
        "category": category,
        "tags": tags or [],
        "description": desc,
        "size": meta["size"],
        "created": meta["created"],
        "modified": meta["modified"],
        "indexed_at": datetime.now(timezone.utc).isoformat(),
    }
    
    index["files"][s3path] = entry
    save_index(index)
    print(f"✅ Indexed: {s3path} [{category}] ({format_size(meta['size'])})")
    if tags:
        print(f"   Tags: {', '.join(tags)}")
    if desc:
        print(f"   Desc: {desc}")

def search_files(query: str):
    index = load_index()
    query_lower = query.lower()
    results = []
    
    for path, entry in index["files"].items():
        score = 0
        # Search in path
        if query_lower in path.lower():
            score += 3
        # Search in tags
        for tag in entry.get("tags", []):
            if query_lower in tag.lower():
                score += 2
        # Search in description
        if query_lower in entry.get("description", "").lower():
            score += 1
        # Search in category
        if query_lower == entry.get("category", "").lower():
            score += 2
        
        if score > 0:
            results.append((score, entry))
    
    results.sort(key=lambda x: x[0], reverse=True)
    
    if not results:
        print(f"🔍 No results for '{query}'")
        return
    
    print(f"🔍 Found {len(results)} result(s) for '{query}':\n")
    for score, entry in results:
        tags_str = f" [{', '.join(entry['tags'])}]" if entry.get("tags") else ""
        desc_str = f" — {entry['description']}" if entry.get("description") else ""
        print(f"  📄 {entry['path']}  ({format_size(entry['size'])}, {entry['category']}){tags_str}{desc_str}")

def list_files(category: str = None):
    index = load_index()
    files = index["files"]
    
    if category:
        files = {k: v for k, v in files.items() if v.get("category") == category}
    
    if not files:
        target = f" in '{category}'" if category else ""
        print(f"📂 No files indexed{target}")
        return
    
    # Group by category
    by_cat = {}
    for path, entry in files.items():
        cat = entry.get("category", "other")
        by_cat.setdefault(cat, []).append(entry)
    
    total_size = sum(e["size"] for e in files.values())
    print(f"📂 S3 Files Index — {len(files)} file(s), {format_size(total_size)} total\n")
    
    for cat in sorted(by_cat.keys()):
        entries = sorted(by_cat[cat], key=lambda e: e["modified"], reverse=True)
        cat_size = sum(e["size"] for e in entries)
        print(f"  [{cat}] ({len(entries)} files, {format_size(cat_size)})")
        for entry in entries:
            tags_str = f" [{', '.join(entry['tags'])}]" if entry.get("tags") else ""
            desc_str = f" — {entry['description']}" if entry.get("description") else ""
            print(f"    {entry['path']}  ({format_size(entry['size'])}){tags_str}{desc_str}")
        print()

def sync_index():
    """Walk /mnt/s3files and index all files found."""
    index = load_index()
    count_new = 0
    count_updated = 0
    
    if not S3FILES_MOUNT.exists():
        print("❌ S3 Files not mounted at /mnt/s3files")
        return
    
    for filepath in S3FILES_MOUNT.rglob("*"):
        if filepath.is_dir():
            continue
        if filepath.name.startswith("."):
            continue
        
        rel_path = str(filepath.relative_to(S3FILES_MOUNT))
        meta = file_meta(filepath)
        category = detect_category(rel_path)
        
        if rel_path in index["files"]:
            # Update metadata if changed
            existing = index["files"][rel_path]
            if existing["modified"] != meta["modified"] or existing["size"] != meta["size"]:
                existing["modified"] = meta["modified"]
                existing["size"] = meta["size"]
                count_updated += 1
        else:
            index["files"][rel_path] = {
                "path": rel_path,
                "category": category,
                "tags": [],
                "description": "",
                "size": meta["size"],
                "created": meta["created"],
                "modified": meta["modified"],
                "indexed_at": datetime.now(timezone.utc).isoformat(),
            }
            count_new += 1
    
    # Remove entries for files that no longer exist
    count_removed = 0
    to_remove = []
    for path in index["files"]:
        if not (S3FILES_MOUNT / path).exists():
            to_remove.append(path)
    for path in to_remove:
        del index["files"][path]
        count_removed += 1
    
    save_index(index)
    print(f"🔄 Sync complete: {count_new} new, {count_updated} updated, {count_removed} removed")
    print(f"   Total indexed: {len(index['files'])} files")

def remove_file(s3path: str):
    index = load_index()
    if s3path in index["files"]:
        del index["files"][s3path]
        save_index(index)
        print(f"🗑️  Removed from index: {s3path}")
    else:
        print(f"⚠️  Not in index: {s3path}")

def stats():
    index = load_index()
    files = index["files"]
    
    if not files:
        print("📊 Index is empty")
        return
    
    by_cat = {}
    for entry in files.values():
        cat = entry.get("category", "other")
        by_cat.setdefault(cat, []).append(entry)
    
    total_size = sum(e["size"] for e in files.values())
    all_tags = set()
    for e in files.values():
        all_tags.update(e.get("tags", []))
    
    print(f"📊 S3 Files Index Stats")
    print(f"   Total files: {len(files)}")
    print(f"   Total size:  {format_size(total_size)}")
    print(f"   Categories:  {', '.join(f'{k}({len(v)})' for k, v in sorted(by_cat.items()))}")
    if all_tags:
        print(f"   Tags:        {', '.join(sorted(all_tags))}")
    print(f"   Last sync:   {index.get('updated_at', 'never')}")

def format_size(size: int) -> str:
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size < 1024:
            return f"{size:.1f}{unit}" if unit != "B" else f"{size}{unit}"
        size /= 1024
    return f"{size:.1f}PB"

def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    
    cmd = sys.argv[1]
    
    if cmd == "add":
        if len(sys.argv) < 3:
            print("Usage: index.py add <s3path> [--tags tag1,tag2] [--desc 'description']")
            return
        s3path = sys.argv[2]
        tags = []
        desc = ""
        i = 3
        while i < len(sys.argv):
            if sys.argv[i] == "--tags" and i + 1 < len(sys.argv):
                tags = [t.strip() for t in sys.argv[i + 1].split(",")]
                i += 2
            elif sys.argv[i] == "--desc" and i + 1 < len(sys.argv):
                desc = sys.argv[i + 1]
                i += 2
            else:
                i += 1
        add_file(s3path, tags, desc)
    
    elif cmd == "search":
        if len(sys.argv) < 3:
            print("Usage: index.py search <query>")
            return
        search_files(" ".join(sys.argv[2:]))
    
    elif cmd == "list":
        category = sys.argv[2] if len(sys.argv) > 2 else None
        list_files(category)
    
    elif cmd == "sync":
        sync_index()
    
    elif cmd == "remove":
        if len(sys.argv) < 3:
            print("Usage: index.py remove <s3path>")
            return
        remove_file(sys.argv[2])
    
    elif cmd == "stats":
        stats()
    
    else:
        print(f"Unknown command: {cmd}")
        print(__doc__)

if __name__ == "__main__":
    main()
