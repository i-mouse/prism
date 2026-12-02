"""CLI: per-paper cost report from this paper's structured JSON logs
(Prism.PythonService/logs/<stage>/<timestamp>_<chat_id>_<correlation_id>.json,
written by extraction/engine.py's _write_structured_log and
extraction/scope_check.py's _generate_scope_json).

Read-only, zero LLM calls, no network. Reads only "model_used" and the
"usage" sub-dict's token fields from each matching log file - never
"response_raw" or any other field that could carry paper text, since these
logs may contain excerpts of copyrighted paper content.

A call is "no usage data" when its log entry carries no usable "usage" dict
or no "model_used" (e.g. the metadata stage, whose provider sometimes
returns no usage_metadata; and every call under logs/grounding/, whose
_write_grounding_log schema has no usage or model_used key at all -
extraction/grounding.py). A call is "unpriced model" when model_used has no
entry in eval/pricing.py's RATES_BY_MODEL. Both are counted per stage,
separate from the priced total, so neither is ever hidden inside a 0.

Explicit-cache storage cost (eval/pricing.py's storage_cost_usd) needs the
cache's actual lifetime in hours, which is tracked only in-memory during a
run (extraction/context_cache.py's ContextCacheStats.lifetimes_s) and never
saved to these logs. Rather than omit storage cost, this tool reports a
deliberate worst-case upper bound: the largest cached_tokens seen on this
paper's audit-stage calls, held for the longest TTL the code ever sets
(extraction/context_cache.py's MAX_TTL_S), at the gemini-3.6-flash storage
rate. It is a bound, not a measurement.

Usage (from Prism.PythonService):
  uv run python -m eval.paper_cost --id <chat_id> [--logs-dir PATH]
"""
import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from eval import pricing
from extraction.context_cache import MAX_TTL_S

DEFAULT_LOGS_DIR = Path(__file__).parent.parent / "logs"
STORAGE_MODEL = "gemini-3.6-flash"
AUDIT_STAGE = "audit"


@dataclass
class CallRecord:
    """One log file's cost-relevant fields. has_usage is False when either
    "usage" or "model_used" is missing/not the expected type - the two kinds
    of log entry this tool cannot price (see module docstring)."""
    stage: str
    path: Path
    model_used: str | None
    prompt_tokens: float
    cached_tokens: float
    output_tokens: float
    thought_tokens: float
    tool_use_tokens: float
    has_usage: bool


@dataclass
class StageCost:
    stage: str
    calls: int = 0
    prompt_tokens: float = 0.0
    cached_tokens: float = 0.0
    output_tokens: float = 0.0
    inr: float = 0.0
    no_usage: int = 0
    unpriced: int = 0


def _load_record(stage: str, path: Path) -> CallRecord:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        body = {}
    model_used = body.get("model_used")
    usage = body.get("usage")
    has_usage = isinstance(model_used, str) and isinstance(usage, dict)
    usage = usage if isinstance(usage, dict) else {}

    def num(key: str) -> float:
        value = usage.get(key)
        return value if isinstance(value, (int, float)) else 0.0

    return CallRecord(
        stage=stage, path=path, model_used=model_used if isinstance(model_used, str) else None,
        prompt_tokens=num("prompt_tokens"), cached_tokens=num("cached_tokens"),
        output_tokens=num("output_tokens"), thought_tokens=num("thought_tokens"),
        tool_use_tokens=num("tool_use_tokens"), has_usage=has_usage,
    )


def find_records(logs_dir: Path, chat_id: str) -> list[CallRecord]:
    """Every log file under logs_dir whose filename carries chat_id, one stage
    per immediate subfolder of logs_dir (whatever subfolders actually exist -
    a stage added later is picked up without a code change)."""
    records: list[CallRecord] = []
    if not logs_dir.is_dir():
        return records
    for stage_dir in sorted(p for p in logs_dir.iterdir() if p.is_dir()):
        for path in sorted(stage_dir.glob(f"*_{chat_id}_*.json")):
            records.append(_load_record(stage_dir.name, path))
    return records


def _cost_inr(record: CallRecord) -> tuple[float, bool]:
    """(INR, unpriced). unpriced True (INR 0.0) when model_used has no price on file."""
    try:
        usd = pricing.strict_cost_usd_for_model(
            record.model_used, record.prompt_tokens, record.output_tokens,
            record.thought_tokens, record.cached_tokens, record.tool_use_tokens,
        )
        return usd * pricing.INR_PER_USD, False
    except pricing.UnpricedModelError:
        return 0.0, True


def summarize_stages(records: list[CallRecord]) -> list[StageCost]:
    by_stage: dict[str, StageCost] = {}
    for r in records:
        sc = by_stage.setdefault(r.stage, StageCost(stage=r.stage))
        sc.calls += 1
        if not r.has_usage:
            sc.no_usage += 1
            continue
        inr, unpriced = _cost_inr(r)
        if unpriced:
            sc.unpriced += 1
            continue
        sc.prompt_tokens += r.prompt_tokens
        sc.cached_tokens += r.cached_tokens
        sc.output_tokens += r.output_tokens
        sc.inr += inr
    return [by_stage[name] for name in sorted(by_stage)]


def zero_cached_audit_calls(records: list[CallRecord]) -> list[Path]:
    """Audit-stage calls with usage data whose cached_tokens is exactly 0 -
    a missing/unusable usage dict is excluded (unknown stays distinguishable
    from zero)."""
    return [
        r.path for r in records
        if r.stage == AUDIT_STAGE and r.has_usage and r.cached_tokens == 0
    ]


def storage_upper_bound(records: list[CallRecord]) -> tuple[float, float, float]:
    """(upper bound INR, max cached tokens it's based on, hours used). All
    zero when this paper has no audit-stage calls with usable usage data."""
    cached = [r.cached_tokens for r in records if r.stage == AUDIT_STAGE and r.has_usage]
    if not cached:
        return 0.0, 0.0, 0.0
    max_cached = max(cached)
    hours = MAX_TTL_S / 3600.0
    usd = pricing.storage_cost_usd(max_cached, hours, model=STORAGE_MODEL)
    return usd * pricing.INR_PER_USD, max_cached, hours


def render(chat_id: str, records: list[CallRecord]) -> list[str]:
    stages = summarize_stages(records)
    out = [f"Per-paper cost for chat_id={chat_id} ({len(records)} log files found)"]
    out.append("")
    out.append(f"{'stage':<14} {'calls':>6} {'input':>10} {'cached':>10} {'output':>10} {'INR':>10} {'no usage':>9} {'unpriced':>9}")
    for sc in stages:
        out.append(
            f"{sc.stage:<14} {sc.calls:>6} {sc.prompt_tokens:>10,.0f} {sc.cached_tokens:>10,.0f} "
            f"{sc.output_tokens:>10,.0f} {sc.inr:>10,.4f} {sc.no_usage:>9} {sc.unpriced:>9}"
        )
    total_inr = sum(sc.inr for sc in stages)
    out.append("")
    out.append(f"Total (priced calls only): INR {total_inr:,.4f}")

    zero_cached = zero_cached_audit_calls(records)
    out.append("")
    out.append(f"Audit calls with cached_tokens = 0 ({len(zero_cached)}):")
    for path in zero_cached:
        out.append(f"  {path.name}")
    if not zero_cached:
        out.append("  (none)")

    bound_inr, max_cached, hours = storage_upper_bound(records)
    out.append("")
    if max_cached == 0:
        out.append("Cache storage upper bound: INR 0.0000 (no audit-stage calls with usage data)")
    else:
        out.append(
            f"Cache storage upper bound: INR {bound_inr:,.4f} "
            f"(max cached_tokens on an audit call = {max_cached:,.0f}, "
            f"held for {hours:g} h = MAX_TTL_S from extraction/context_cache.py, "
            f"at the {STORAGE_MODEL} storage rate from eval/pricing.py; a bound, not a measurement - "
            "actual cache lifetime is not saved to these logs)"
        )
    out.append(f"Total incl. storage upper bound: INR {total_inr + bound_inr:,.4f}")
    return out


def run(logs_dir: Path, chat_id: str) -> int:
    records = find_records(logs_dir, chat_id)
    if not records:
        print(f"No log files found for chat_id={chat_id!r} under {logs_dir}")
        return 1
    for line in render(chat_id, records):
        print(line)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--id", required=True, dest="chat_id", help="the chat_id linking one paper's log files")
    parser.add_argument("--logs-dir", type=Path, default=DEFAULT_LOGS_DIR)
    args = parser.parse_args()
    sys.exit(run(args.logs_dir, args.chat_id))


if __name__ == "__main__":
    main()
