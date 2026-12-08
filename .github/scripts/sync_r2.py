#!/usr/bin/env python3
"""Sync configured repository files to Cloudflare R2 via AWS CLI (S3-compatible API)."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import subprocess
import sys
from pathlib import Path

CONFIG_PATH = Path(".github/r2-sync.json")
INFRA_PATHS = {
    ".github/r2-sync.json",
    ".github/scripts/sync_r2.py",
    ".github/workflows/sync-r2.yml",
}
ZERO_SHA = "0" * 40


def load_config(path: Path) -> tuple[dict, list[dict]]:
    if not path.is_file():
        sys.exit(f"ERROR: Config file not found: {path}")

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        sys.exit(f"ERROR: Invalid JSON in {path}: {exc}")

    defaults = data.get("defaults", {})
    files = data.get("files")
    if not isinstance(files, list) or not files:
        sys.exit(f"ERROR: '{path}' must contain a non-empty 'files' array.")

    seen_targets: set[tuple[str, str]] = set()
    for idx, entry in enumerate(files):
        if not isinstance(entry, dict) or not entry.get("source"):
            sys.exit(f"ERROR: Entry #{idx} in {path} is missing a 'source' path.")
        source = entry["source"].replace("\\", "/").lstrip("/")
        entry["source"] = source
        target = entry.get("target", source).replace("\\", "/").lstrip("/")
        entry["target"] = target
        bucket_key = entry.get("bucket", "<default>")
        if (bucket_key, target) in seen_targets:
            sys.exit(f"ERROR: Duplicate target '{target}' for bucket '{bucket_key}' in {path}.")
        seen_targets.add((bucket_key, target))

    return defaults, files


def get_changed_files(before_sha: str, current_sha: str) -> set[str] | None:
    """Return added/modified files between before_sha and current_sha, or None if full sync is needed."""
    if not before_sha or before_sha == ZERO_SHA or not current_sha:
        return None

    result = subprocess.run(
        ["git", "diff", "--name-only", "--diff-filter=AM", before_sha, current_sha],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(f"WARN: git diff failed ({result.stderr.strip()}); falling back to full sync.")
        return None

    return {line.strip().replace("\\", "/") for line in result.stdout.splitlines() if line.strip()}


def validate_file(source: Path) -> None:
    if not source.is_file():
        sys.exit(f"ERROR: Tracked file not found: {source}")

    if source.suffix.lower() == ".json":
        try:
            json.loads(source.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            sys.exit(f"ERROR: Invalid JSON in {source}: {exc}")


def resolve_content_type(source: Path, override: str | None) -> str:
    if override:
        return override
    guessed, _ = mimetypes.guess_type(source.name)
    return guessed or "application/octet-stream"


def append_summary(lines: list[str]) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    with open(summary_path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync files from .github/r2-sync.json to Cloudflare R2.")
    parser.add_argument("--dry-run", action="store_true", help="Validate and print actions without uploading.")
    args = parser.parse_args()

    event_name = os.environ.get("EVENT_NAME", "")
    input_source = os.environ.get("INPUT_SOURCE", "").strip().replace("\\", "/").lstrip("/")
    input_dry_run = os.environ.get("INPUT_DRY_RUN", "").strip().lower() == "true"
    dry_run = args.dry_run or input_dry_run or event_name == "pull_request"

    defaults, entries = load_config(CONFIG_PATH)
    default_cache_control = defaults.get("cacheControl", "public, max-age=300")
    default_bucket = os.environ.get("R2_BUCKET_NAME", "").strip()
    account_id = os.environ.get("R2_ACCOUNT_ID", "").strip()

    if event_name == "workflow_dispatch" and input_source:
        selected = [e for e in entries if e["source"] == input_source]
        if not selected:
            sys.exit(f"ERROR: '{input_source}' is not listed in {CONFIG_PATH}.")
    elif event_name == "push":
        changed = get_changed_files(
            os.environ.get("BEFORE_SHA", "").strip(),
            os.environ.get("CURRENT_SHA", "").strip(),
        )
        if changed is None or changed.intersection(INFRA_PATHS):
            selected = entries
        else:
            selected = [e for e in entries if e["source"] in changed]
    else:
        selected = entries

    if not selected:
        print("No tracked files changed. Nothing to sync.")
        append_summary(["### R2 Sync", "No tracked files changed. Nothing to sync."])
        return

    if not dry_run:
        if not account_id:
            sys.exit("ERROR: R2_ACCOUNT_ID secret is required.")
        endpoint_url = f"https://{account_id}.r2.cloudflarestorage.com"
    else:
        endpoint_url = f"https://{account_id or '<R2_ACCOUNT_ID>'}.r2.cloudflarestorage.com"

    mode_label = "Dry Run" if dry_run else "Sync"
    summary_lines = [
        f"### Cloudflare R2 {mode_label}",
        "",
        "| Source | Bucket | Target Key | Content-Type | Cache-Control |",
        "| --- | --- | --- | --- | --- |",
    ]

    for entry in selected:
        source_path = Path(entry["source"])
        validate_file(source_path)

        bucket = entry.get("bucket") or default_bucket
        if not bucket:
            if dry_run:
                bucket = "<R2_BUCKET_NAME>"
            else:
                sys.exit(f"ERROR: No bucket configured for '{entry['source']}' (set R2_BUCKET_NAME or entry.bucket).")

        target_key = entry["target"]
        content_type = resolve_content_type(source_path, entry.get("contentType"))
        cache_control = entry.get("cacheControl", default_cache_control)
        destination = f"s3://{bucket}/{target_key}"

        cmd = [
            "aws",
            "s3",
            "cp",
            str(source_path),
            destination,
            "--endpoint-url",
            endpoint_url,
            "--content-type",
            content_type,
        ]
        if cache_control:
            cmd.extend(["--cache-control", cache_control])

        if dry_run:
            print(f"[DRY-RUN] {source_path} -> {destination} (Content-Type: {content_type}, Cache-Control: {cache_control})")
        else:
            print(f"Uploading {source_path} -> {destination} ...")
            result = subprocess.run(cmd, text=True)
            if result.returncode != 0:
                sys.exit(f"ERROR: Failed to upload {source_path} to {destination}")

        summary_lines.append(
            f"| `{entry['source']}` | `{bucket}` | `{target_key}` | `{content_type}` | `{cache_control}` |"
        )

    append_summary(summary_lines)
    print(f"R2 {mode_label} completed for {len(selected)} file(s).")


if __name__ == "__main__":
    main()
