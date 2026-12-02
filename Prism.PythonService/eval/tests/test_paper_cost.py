"""Offline tests for eval/paper_cost.py. No DB, no LLM, no real logs/ directory
read - every test builds its own fake log tree under tmp_path."""
import json
from pathlib import Path

import pytest

from eval import paper_cost, pricing
from extraction.context_cache import MAX_TTL_S

MODEL = "gemini-3.6-flash"


def _write_log(logs_dir: Path, stage: str, chat_id: str, corr: str, body: dict, ts: str = "20261202T000000000000") -> Path:
    stage_dir = logs_dir / stage
    stage_dir.mkdir(parents=True, exist_ok=True)
    path = stage_dir / f"{ts}_{chat_id}_{corr}.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def _usage(prompt=0, cached=0, output=0, thought=0, tool_use=0) -> dict:
    return {
        "prompt_tokens": prompt, "cached_tokens": cached, "output_tokens": output,
        "thought_tokens": thought, "tool_use_tokens": tool_use, "total_tokens": None,
    }


def test_no_matching_files_is_reported_and_fails(tmp_path, capsys):
    exit_code = paper_cost.run(tmp_path, "missing-id")
    assert exit_code == 1
    assert "No log files found" in capsys.readouterr().out


def test_normal_case_matches_hand_computed_inr(tmp_path, capsys):
    chat_id = "chat-1"
    _write_log(tmp_path, "extraction", chat_id, "none", {
        "model_used": MODEL, "usage": _usage(prompt=1000, cached=0, output=200),
    }, ts="20261202T000000000001")
    _write_log(tmp_path, "audit", chat_id, "c1", {
        "model_used": MODEL, "usage": _usage(prompt=5000, cached=4000, output=300),
    }, ts="20261202T000000000002")
    _write_log(tmp_path, "audit", chat_id, "c2", {
        "model_used": MODEL, "usage": _usage(prompt=5000, cached=4000, output=300),
    }, ts="20261202T000000000003")

    records = paper_cost.find_records(tmp_path, chat_id)
    assert len(records) == 3
    stages = {sc.stage: sc for sc in paper_cost.summarize_stages(records)}

    expected_extraction_inr = pricing.strict_cost_usd_for_model(MODEL, 1000, 200) * pricing.INR_PER_USD
    expected_audit_inr = 2 * pricing.strict_cost_usd_for_model(MODEL, 5000, 300, cached=4000) * pricing.INR_PER_USD

    assert stages["extraction"].calls == 1
    assert stages["extraction"].inr == pytest.approx(expected_extraction_inr)
    assert stages["audit"].calls == 2
    assert stages["audit"].prompt_tokens == 10000
    assert stages["audit"].cached_tokens == 8000
    assert stages["audit"].inr == pytest.approx(expected_audit_inr)

    exit_code = paper_cost.run(tmp_path, chat_id)
    assert exit_code == 0
    out = capsys.readouterr().out
    total = expected_extraction_inr + expected_audit_inr
    assert f"INR {total:,.4f}" in out


def test_zero_cached_audit_call_is_flagged_separately_from_nonzero(tmp_path):
    chat_id = "chat-2"
    zero_path = _write_log(tmp_path, "audit", chat_id, "c1", {
        "model_used": MODEL, "usage": _usage(prompt=1000, cached=0, output=100),
    }, ts="20261202T000000000001")
    _write_log(tmp_path, "audit", chat_id, "c2", {
        "model_used": MODEL, "usage": _usage(prompt=1000, cached=500, output=100),
    }, ts="20261202T000000000002")

    records = paper_cost.find_records(tmp_path, chat_id)
    flagged = paper_cost.zero_cached_audit_calls(records)

    assert [p.name for p in flagged] == [zero_path.name]


def test_storage_upper_bound_uses_largest_cached_tokens(tmp_path):
    chat_id = "chat-3"
    _write_log(tmp_path, "audit", chat_id, "c1", {
        "model_used": MODEL, "usage": _usage(prompt=1000, cached=1000, output=100),
    }, ts="20261202T000000000001")
    _write_log(tmp_path, "audit", chat_id, "c2", {
        "model_used": MODEL, "usage": _usage(prompt=1000, cached=4000, output=100),
    }, ts="20261202T000000000002")

    records = paper_cost.find_records(tmp_path, chat_id)
    bound_inr, max_cached, hours = paper_cost.storage_upper_bound(records)

    assert max_cached == 4000
    assert hours == pytest.approx(MAX_TTL_S / 3600.0)
    expected = pricing.storage_cost_usd(4000, MAX_TTL_S / 3600.0, model="gemini-3.6-flash") * pricing.INR_PER_USD
    assert bound_inr == pytest.approx(expected)

    stages = paper_cost.summarize_stages(records)
    total_inr = sum(sc.inr for sc in stages)
    assert bound_inr > 0
    assert total_inr + bound_inr == pytest.approx(sum(sc.inr for sc in stages) + bound_inr)


def test_storage_upper_bound_is_zero_with_no_audit_calls(tmp_path):
    chat_id = "chat-4"
    _write_log(tmp_path, "extraction", chat_id, "none", {
        "model_used": MODEL, "usage": _usage(prompt=1000, cached=0, output=100),
    })

    records = paper_cost.find_records(tmp_path, chat_id)
    bound_inr, max_cached, hours = paper_cost.storage_upper_bound(records)

    assert (bound_inr, max_cached, hours) == (0.0, 0.0, 0.0)


def test_no_usage_data_is_counted_and_excluded_from_priced_total(tmp_path):
    chat_id = "chat-5"
    _write_log(tmp_path, "grounding", chat_id, "none", {
        "model_used": MODEL, "usage": _usage(prompt=2000, cached=0, output=500),
    }, ts="20261202T000000000001")
    # A call with usage explicitly null (e.g. provider returned no usage_metadata).
    _write_log(tmp_path, "grounding", chat_id, "none", {
        "model_used": MODEL, "usage": None,
    }, ts="20261202T000000000002")
    # A grounding-style record: no model_used, no usage key at all.
    _write_log(tmp_path, "grounding", chat_id, "none", {
        "timestamp": "2026-12-02T00:00:00+00:00", "chat_id": chat_id, "total_claims": 3,
    }, ts="20261202T000000000003")

    records = paper_cost.find_records(tmp_path, chat_id)
    stages = {sc.stage: sc for sc in paper_cost.summarize_stages(records)}
    grounding = stages["grounding"]

    assert grounding.calls == 3
    assert grounding.no_usage == 2
    expected_inr = pricing.strict_cost_usd_for_model(MODEL, 2000, 500) * pricing.INR_PER_USD
    assert grounding.inr == pytest.approx(expected_inr)


def test_unpriced_model_is_counted_separately(tmp_path):
    chat_id = "chat-6"
    _write_log(tmp_path, "audit", chat_id, "none", {
        "model_used": "some-future-model-not-in-rates", "usage": _usage(prompt=1000, cached=0, output=100),
    })

    records = paper_cost.find_records(tmp_path, chat_id)
    stages = {sc.stage: sc for sc in paper_cost.summarize_stages(records)}

    assert stages["audit"].calls == 1
    assert stages["audit"].unpriced == 1
    assert stages["audit"].inr == 0.0
