"""Fetches and verifies the eval research PDFs listed in papers_manifest.json.

Every entry already on disk under --dest is checked against its pinned sha256
and never overwritten (a mismatch is an error, not a refetch). A missing entry
is downloaded from arXiv to a temp file in --dest, sha256-verified, then moved
into place with os.replace; a verification failure deletes the temp file and
is reported as an error, nothing is left half-written. Network requests run
one at a time, at least 3 seconds apart, with up to 2 retries (10s, 30s,
Retry-After honoured) on 429/5xx/timeout.

  uv run python scripts/fetch_papers.py
  uv run python scripts/fetch_papers.py --dest /tmp/papers
"""
import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SERVICE_ROOT = SCRIPT_DIR.parent
REPO_ROOT = SERVICE_ROOT.parent
MANIFEST_PATH = SCRIPT_DIR / "papers_manifest.json"
DEFAULT_DEST = REPO_ROOT / "docs" / "research_papers"

USER_AGENT = "Prism-eval-fetch/1.0 (+https://github.com/i-mouse/tenderAI)"
TIMEOUT_SECONDS = 60
MIN_REQUEST_INTERVAL_SECONDS = 3.0
RETRY_DELAYS_SECONDS = (10.0, 30.0)

_last_request_started: float | None = None


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _throttle() -> None:
    global _last_request_started
    if _last_request_started is not None:
        elapsed = time.monotonic() - _last_request_started
        remaining = MIN_REQUEST_INTERVAL_SECONDS - elapsed
        if remaining > 0:
            time.sleep(remaining)
    _last_request_started = time.monotonic()


def default_download(url: str, dest: Path) -> None:
    """Download `url` to `dest`, retrying on 429/5xx/timeout."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last_exc: Exception | None = None
    for retry_count in range(len(RETRY_DELAYS_SECONDS) + 1):
        _throttle()
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
                dest.write_bytes(resp.read())
            return
        except urllib.error.HTTPError as e:
            last_exc = e
            retryable = e.code == 429 or 500 <= e.code < 600
            if not retryable or retry_count >= len(RETRY_DELAYS_SECONDS):
                raise
            delay = RETRY_DELAYS_SECONDS[retry_count]
            retry_after = e.headers.get("Retry-After") if e.headers else None
            if retry_after is not None:
                try:
                    delay = max(0.0, float(retry_after))
                except ValueError:
                    pass
            time.sleep(delay)
        except (urllib.error.URLError, TimeoutError) as e:
            last_exc = e
            if retry_count >= len(RETRY_DELAYS_SECONDS):
                raise
            time.sleep(RETRY_DELAYS_SECONDS[retry_count])
    if last_exc is not None:
        raise last_exc


def fetch_one(entry: dict, dest_dir: Path, download=default_download) -> str:
    """Returns "ok_present", "fetched", "mismatch", or "error"."""
    dest = dest_dir / entry["filename"]
    expected_sha = entry["sha256"]

    if dest.exists():
        actual = sha256_file(dest)
        if actual == expected_sha:
            return "ok_present"
        print(f"ERROR: {entry['filename']}: sha256 mismatch on existing file "
              f"(expected {expected_sha}, got {actual}) - not overwriting", file=sys.stderr)
        return "mismatch"

    url = f"https://arxiv.org/pdf/{entry['arxiv_id']}{entry['version']}"
    tmp = dest_dir / f"{entry['filename']}.part"
    try:
        download(url, tmp)
    except Exception as e:
        print(f"ERROR: {entry['filename']}: download failed: {e}", file=sys.stderr)
        if tmp.exists():
            tmp.unlink()
        return "error"

    actual = sha256_file(tmp)
    if actual != expected_sha:
        tmp.unlink()
        print(f"ERROR: {entry['filename']}: downloaded sha256 mismatch "
              f"(expected {expected_sha}, got {actual}) - discarded, not saved", file=sys.stderr)
        return "mismatch"

    os.replace(tmp, dest)
    return "fetched"


def fetch_all(manifest: dict, dest_dir: Path, download=default_download) -> dict[str, str]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    results = {}
    for entry in manifest["papers"]:
        status = fetch_one(entry, dest_dir, download=download)
        results[entry["filename"]] = status
        print(f"{entry['filename']}: {status}")
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch and verify the eval research PDFs")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    args = parser.parse_args(argv)

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    results = fetch_all(manifest, args.dest, download=default_download)

    counts = {"ok_present": 0, "fetched": 0, "mismatch": 0, "error": 0}
    for status in results.values():
        counts[status] += 1
    failed = counts["mismatch"] + counts["error"]
    print(f"\n{len(results)} papers checked: {counts['ok_present']} already present, "
          f"{counts['fetched']} fetched, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
