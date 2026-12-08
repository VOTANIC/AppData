# Cloudflare R2 Sync

Files listed in [`.github/r2-sync.json`](./r2-sync.json) are automatically synced to Cloudflare R2 by [`.github/workflows/sync-r2.yml`](./workflows/sync-r2.yml).

## Adding a New File to Sync

Edit [`.github/r2-sync.json`](./r2-sync.json) and add an entry to the `files` array:

```json
{
  "defaults": {
    "cacheControl": "public, max-age=300"
  },
  "files": [
    {
      "source": "XRCC/AI/4.0.0/ProviderCatalog.json"
    },
    {
      "source": "Voyage360/example.json",
      "target": "custom/path/example.json",
      "bucket": "optional-other-bucket",
      "contentType": "application/json",
      "cacheControl": "no-cache"
    }
  ]
}
```

### Entry Fields

| Field | Required | Default | Description |
| --- | --- | --- | --- |
| `source` | Yes | — | Path to the file in this repository. |
| `target` | No | Same as `source` | Object key (path) inside the R2 bucket. |
| `bucket` | No | `R2_BUCKET_NAME` secret | Override the destination R2 bucket for this file. |
| `contentType` | No | Auto-detected from extension | HTTP `Content-Type` header on the uploaded object. |
| `cacheControl` | No | `defaults.cacheControl` (`public, max-age=300`) | HTTP `Cache-Control` header on the uploaded object. |

## How It Works

- **Push to `master`**: Uploads only tracked files that were added or modified in the push. If `.github/r2-sync.json` or the sync workflow/script itself changes, all tracked files are synced.
- **Pull Request to `master`**: Validates `.github/r2-sync.json` and any `.json` tracked files, and runs a dry-run preview without uploading.
- **Manual Run (`workflow_dispatch`)**: Trigger from **GitHub Actions → Sync Files to Cloudflare R2 → Run workflow** to sync all files or a single `source` path, with an optional `dry_run` flag.
- **Deletions**: The workflow only uploads/overwrites objects and never auto-deletes files from R2.

## Required Repository Secrets

Configured under **Settings → Secrets and variables → Actions**:

- `R2_ACCOUNT_ID` — Cloudflare Account ID
- `R2_ACCESS_KEY_ID` — R2 API Token Access Key ID (Object Read & Write)
- `R2_SECRET_ACCESS_KEY` — R2 API Token Secret Access Key
- `R2_BUCKET_NAME` — Default R2 bucket name (`xrcc-appdata`)
