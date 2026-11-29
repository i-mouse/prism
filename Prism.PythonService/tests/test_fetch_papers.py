"""No network. Cross-checks papers_manifest.json against the sha256 pins in
eval/exp3_b4.py (dev) and scripts/build_leak_index.py (golden, never the
held-out row), then exercises fetch_papers with a fake downloader.
"""
import importlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"


def _import_module(name: str, path: Path):
    try:
        return importlib.import_module(name)
    except ImportError:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module


fetch_papers = _import_module("scripts.fetch_papers", SCRIPTS_DIR / "fetch_papers.py")
build_leak_index = _import_module("scripts.build_leak_index", SCRIPTS_DIR / "build_leak_index.py")

from eval.exp3_b4 import DEV_PAPER_PDFS  # noqa: E402


@pytest.fixture
def manifest() -> dict:
    return json.loads(fetch_papers.MANIFEST_PATH.read_text(encoding="utf-8"))


def test_manifest_has_15_unique_expected_entries(manifest):
    papers = manifest["papers"]
    assert len(papers) == 15
    filenames = [p["filename"] for p in papers]
    assert len(set(filenames)) == 15
    expected = {f"{fname}" for _, (fname, _) in DEV_PAPER_PDFS.items()} | {"cot.pdf", "react.pdf", "reflexion.pdf"}
    assert set(filenames) == expected


def test_manifest_sha256_matches_dev_pins(manifest):
    by_filename = {p["filename"]: p["sha256"] for p in manifest["papers"]}
    for _, (filename, sha256) in DEV_PAPER_PDFS.items():
        assert by_filename[filename] == sha256, f"{filename}: manifest pin does not match exp3_b4.py"


def test_manifest_sha256_matches_golden_pins():
    manifest = json.loads(fetch_papers.MANIFEST_PATH.read_text(encoding="utf-8"))
    by_filename = {p["filename"]: p["sha256"] for p in manifest["papers"]}
    for source_id, (path, sha256, is_heldout) in build_leak_index.SOURCES.items():
        if is_heldout:
            continue
        filename = path.name
        assert by_filename[filename] == sha256, f"{filename}: manifest pin does not match build_leak_index.py"


def _fake_download(good_bytes: bytes | None):
    calls = []

    def download(url: str, dest: Path) -> None:
        calls.append(url)
        if good_bytes is None:
            raise RuntimeError("simulated network failure")
        dest.write_bytes(good_bytes)

    return download, calls


def test_fetch_one_writes_good_bytes_when_missing(tmp_path):
    good_bytes = b"the actual paper bytes"
    entry = {
        "filename": "paper.pdf",
        "arxiv_id": "1234.56789",
        "version": "v1",
        "sha256": fetch_papers.hashlib.sha256(good_bytes).hexdigest(),
    }
    download, calls = _fake_download(good_bytes)

    status = fetch_papers.fetch_one(entry, tmp_path, download=download)

    assert status == "fetched"
    assert len(calls) == 1
    dest = tmp_path / "paper.pdf"
    assert dest.read_bytes() == good_bytes
    assert not (tmp_path / "paper.pdf.part").exists()


def test_fetch_one_bad_bytes_leaves_nothing_and_fails(tmp_path):
    entry = {
        "filename": "paper.pdf",
        "arxiv_id": "1234.56789",
        "version": "v1",
        "sha256": "0" * 64,
    }
    download, calls = _fake_download(b"wrong bytes entirely")

    status = fetch_papers.fetch_one(entry, tmp_path, download=download)

    assert status == "mismatch"
    assert not (tmp_path / "paper.pdf").exists()
    assert not (tmp_path / "paper.pdf.part").exists()


def test_fetch_one_matching_existing_file_skips_download(tmp_path):
    good_bytes = b"already have this one"
    entry = {
        "filename": "paper.pdf",
        "arxiv_id": "1234.56789",
        "version": "v1",
        "sha256": fetch_papers.hashlib.sha256(good_bytes).hexdigest(),
    }
    (tmp_path / "paper.pdf").write_bytes(good_bytes)
    download, calls = _fake_download(b"should never be used")

    status = fetch_papers.fetch_one(entry, tmp_path, download=download)

    assert status == "ok_present"
    assert calls == []
    assert (tmp_path / "paper.pdf").read_bytes() == good_bytes


def test_fetch_one_mismatched_existing_file_is_untouched(tmp_path):
    original_bytes = b"stale local copy"
    entry = {
        "filename": "paper.pdf",
        "arxiv_id": "1234.56789",
        "version": "v1",
        "sha256": "0" * 64,
    }
    (tmp_path / "paper.pdf").write_bytes(original_bytes)
    download, calls = _fake_download(b"should never be used")

    status = fetch_papers.fetch_one(entry, tmp_path, download=download)

    assert status == "mismatch"
    assert calls == []
    assert (tmp_path / "paper.pdf").read_bytes() == original_bytes


def test_main_exits_1_when_any_entry_fails(tmp_path, monkeypatch):
    good_bytes = b"good one"
    manifest = {
        "papers": [
            {"filename": "good.pdf", "arxiv_id": "1111.11111", "version": "v1",
             "sha256": fetch_papers.hashlib.sha256(good_bytes).hexdigest()},
            {"filename": "bad.pdf", "arxiv_id": "2222.22222", "version": "v1",
             "sha256": "0" * 64},
        ]
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    def download(url: str, dest: Path) -> None:
        if "1111" in url:
            dest.write_bytes(good_bytes)
        else:
            dest.write_bytes(b"not the right bytes")

    dest_dir = tmp_path / "dest"
    monkeypatch.setattr(fetch_papers, "MANIFEST_PATH", manifest_path)
    monkeypatch.setattr(fetch_papers, "default_download", download)

    exit_code = fetch_papers.main(["--dest", str(dest_dir)])

    assert exit_code == 1
    assert (dest_dir / "good.pdf").exists()
    assert not (dest_dir / "bad.pdf").exists()


def test_main_exits_0_when_all_present_or_fetched(tmp_path, monkeypatch):
    good_bytes = b"good one"
    manifest = {
        "papers": [
            {"filename": "good.pdf", "arxiv_id": "1111.11111", "version": "v1",
             "sha256": fetch_papers.hashlib.sha256(good_bytes).hexdigest()},
        ]
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    def download(url: str, dest: Path) -> None:
        dest.write_bytes(good_bytes)

    dest_dir = tmp_path / "dest"
    monkeypatch.setattr(fetch_papers, "MANIFEST_PATH", manifest_path)
    monkeypatch.setattr(fetch_papers, "default_download", download)

    exit_code = fetch_papers.main(["--dest", str(dest_dir)])

    assert exit_code == 0
