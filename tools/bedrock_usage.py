import json
from datetime import datetime, timedelta, timezone

import boto3
from strands import tool

from agent.tracing import get_tracer
from models.normalization import normalize_model_name
from models.pricing import LONG_CONTEXT_PRICING, estimate_cost
from models.schemas import TokenUsageRecord


@tool
def bedrock_usage(
    start_date: str = "",
    end_date: str = "",
    model_filter: str = "",
    group_by: str = "model",
) -> str:
    """Get AWS Bedrock token usage, grouped by model (default) or by attribution dimension.

    Default path queries CloudWatch for Bedrock model invocation metrics
    (input/output/cache tokens + invocation counts) broken down by model.

    When ``group_by`` asks for an attribution dimension that CloudWatch
    can't slice by (IAM principal, cost-allocation tag), this tool
    delegates to ``attribution_breakdown`` in ``tools/attribution.py``
    (Cost Explorer-backed, requires CUR 2.0 attribution data).

    Args:
        start_date: Start date in YYYY-MM-DD format. Defaults to 7 days ago.
        end_date: End date in YYYY-MM-DD format. Defaults to today.
        model_filter: Optional model ID substring to filter by (e.g. 'claude', 'nova').
            Only applied when ``group_by == "model"``.
        group_by: Grouping dimension.
            * ``"model"`` (default) — CloudWatch path, per-model token breakdown.
            * ``"principal"`` — per-IAM-principal Bedrock spend (delegates to
              ``attribution_breakdown``).
            * ``"tag:<key>"`` — per cost-allocation tag (e.g. ``tag:team``),
              delegates to ``attribution_breakdown``.
    """
    tracer = get_tracer()
    with tracer.start_as_current_span(
        "tool.bedrock_usage",
        attributes={
            "token_cop.provider": "bedrock",
            "token_cop.group_by": group_by,
        },
    ):
        if group_by == "model":
            return _bedrock_usage_impl(start_date, end_date, model_filter)
        if group_by == "principal" or group_by.startswith("tag:"):
            # Lazy import to avoid a circular dependency (attribution.py
            # imports tracing; bedrock_usage.py is imported by agent.py
            # alongside attribution in parallel).
            from tools.attribution import attribution_breakdown
            return attribution_breakdown(
                dimension=group_by,
                start_date=start_date,
                end_date=end_date,
            )
        return json.dumps({
            "error": (
                f"Unsupported group_by '{group_by}'. Use 'model', "
                "'principal', or 'tag:<key>'."
            ),
        })


def _bedrock_usage_impl(start_date: str, end_date: str, model_filter: str) -> str:
    now = datetime.now(timezone.utc)
    start = _parse_date(start_date) if start_date else now - timedelta(days=7)
    end = _parse_date(end_date, end_of_day=True) if end_date else now

    cw = boto3.client("cloudwatch")

    # List all Bedrock models that have reported metrics in the period
    model_ids = _discover_bedrock_models(cw, start, end)

    if model_filter:
        model_ids = [m for m in model_ids if model_filter.lower() in m.lower()]

    if not model_ids:
        return json.dumps({
            "provider": "bedrock",
            "start_date": start.strftime("%Y-%m-%d"),
            "end_date": end.strftime("%Y-%m-%d"),
            "message": "No Bedrock model usage found in this period.",
            "records": [],
        })

    # Aggregate by normalized model name (us. and global. prefixes merge)
    aggregated: dict[str, dict] = {}
    for model_id in model_ids:
        input_tokens, output_tokens, invocations, cache_read, cache_write = _get_model_metrics(
            cw, model_id, start, end
        )
        normalized = normalize_model_name(model_id)
        if normalized not in aggregated:
            aggregated[normalized] = {
                "input_tokens": 0, "output_tokens": 0, "invocations": 0,
                "cache_read_tokens": 0, "cache_write_tokens": 0,
                "cost": 0.0, "long_requests": 0,
            }
        aggregated[normalized]["input_tokens"] += input_tokens
        aggregated[normalized]["output_tokens"] += output_tokens
        aggregated[normalized]["invocations"] += invocations
        aggregated[normalized]["cache_read_tokens"] += cache_read
        aggregated[normalized]["cache_write_tokens"] += cache_write
        cost, long_requests = _estimate_model_cost(
            normalized, input_tokens, output_tokens, invocations, cache_read, cache_write,
            _get_long_context_usage(cw, model_id, start, end),
        )
        aggregated[normalized]["cost"] += cost
        aggregated[normalized]["long_requests"] += long_requests

    date_range = f"{start.strftime('%Y-%m-%d')} to {end.strftime('%Y-%m-%d')}"
    records = []
    for model, usage in aggregated.items():
        inp, out = usage["input_tokens"], usage["output_tokens"]
        cache_read, cache_write = usage["cache_read_tokens"], usage["cache_write_tokens"]
        if inp == 0 and out == 0:
            continue  # Skip models with no usage in the period
        records.append(TokenUsageRecord(
            provider="bedrock",
            model=model,
            date=date_range,
            input_tokens=inp,
            output_tokens=out,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
            request_count=usage["invocations"],
            estimated_cost_usd=round(usage["cost"], 4),
        ))

    total_input = sum(r.input_tokens for r in records)
    total_output = sum(r.output_tokens for r in records)
    total_cache_read = sum(r.cache_read_tokens for r in records)
    total_cache_write = sum(r.cache_write_tokens for r in records)
    total_cost = sum(r.estimated_cost_usd for r in records)
    total_requests = sum(r.request_count for r in records)

    result = {
        "provider": "bedrock",
        "start_date": start.strftime("%Y-%m-%d"),
        "end_date": end.strftime("%Y-%m-%d"),
        "total_input_tokens": total_input,
        "total_output_tokens": total_output,
        "total_tokens": total_input + total_output + total_cache_read + total_cache_write,
        "total_cache_read_tokens": total_cache_read,
        "total_cache_write_tokens": total_cache_write,
        "total_requests": total_requests,
        "total_estimated_cost_usd": round(total_cost, 2),
        "by_model": [
            {
                "model": r.model,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "total_tokens": r.total_tokens,
                "cache_read_tokens": r.cache_read_tokens,
                "cache_write_tokens": r.cache_write_tokens,
                "requests": r.request_count,
                "estimated_cost_usd": r.estimated_cost_usd,
                **({"long_context_requests": aggregated[r.model]["long_requests"]}
                   if aggregated[r.model]["long_requests"] else {}),
            }
            for r in sorted(records, key=lambda r: r.total_tokens, reverse=True)
        ],
    }
    return json.dumps(result, indent=2)


_PROMPT_METRICS = {
    "input": "InputTokenCount",
    "cache_read": "CacheReadInputTokenCount",
    "cache_write": "CacheWriteInputTokenCount",
}


def _get_long_context_usage(cw, model_id: str, start: datetime, end: datetime) -> dict | None:
    """Count requests over the model's long-context threshold, with their prompt tokens.

    Uses CloudWatch trimmed statistics (``TC``/``TS`` = count/sum of samples above
    a value). Input and cache tokens are separate metrics that cannot be joined
    per request, so a prompt that only crosses the threshold when they are added
    together is missed: the result is a lower bound. Returns None for models with
    a single rate card.
    """
    rates = LONG_CONTEXT_PRICING.get(normalize_model_name(model_id))
    if not rates:
        return None
    queries = [
        {
            "Id": f"{key}_{stat.lower()}",
            "MetricStat": {
                "Metric": {
                    "Namespace": "AWS/Bedrock",
                    "MetricName": metric,
                    "Dimensions": [{"Name": "ModelId", "Value": model_id}],
                },
                "Period": 86400,
                "Stat": f"{stat}({rates['threshold']}:)",
            },
        }
        for key, metric in _PROMPT_METRICS.items() for stat in ("TC", "TS")
    ]
    totals = {q["Id"]: 0.0 for q in queries}
    kwargs = {"MetricDataQueries": queries, "StartTime": start, "EndTime": end}
    while True:
        response = cw.get_metric_data(**kwargs)
        for result in response["MetricDataResults"]:
            totals[result["Id"]] += sum(result["Values"])
        if not response.get("NextToken"):
            break
        kwargs["NextToken"] = response["NextToken"]
    return {
        "requests": round(max(totals[f"{k}_tc"] for k in _PROMPT_METRICS)),
        **{k: int(totals[f"{k}_ts"]) for k in _PROMPT_METRICS},
    }


def _estimate_model_cost(model: str, inp: int, out: int, invocations: int,
                         cache_read: int, cache_write: int,
                         long_usage: dict | None) -> tuple[float, int]:
    """Return (cost, long-context request count), splitting tokens across rate cards.

    Output tokens are split by share of requests because CloudWatch does not tie
    them to prompt size. Trimmed sums are approximate, so they are capped at totals.
    """
    if not long_usage or not long_usage["requests"] or not invocations:
        return estimate_cost(model, inp, out, cache_read, cache_write), 0
    long_requests = min(long_usage["requests"], invocations)
    long_in = min(long_usage["input"], inp)
    long_read = min(long_usage["cache_read"], cache_read)
    long_write = min(long_usage["cache_write"], cache_write)
    long_out = round(out * long_requests / invocations)
    cost = (
        estimate_cost(model, long_in, long_out, long_read, long_write, long_context=True)
        + estimate_cost(model, inp - long_in, out - long_out, cache_read - long_read, cache_write - long_write)
    )
    return cost, long_requests


def _parse_date(date_str: str, end_of_day: bool = False) -> datetime:
    """Parse a date string. Raises ValueError on failure."""
    from utils.dates import parse_date
    return parse_date(date_str, end_of_day=end_of_day)


def _discover_bedrock_models(cw, start: datetime, end: datetime) -> list[str]:
    """Find all Bedrock model IDs that have metrics in the time range.

    Only collects metrics where ModelId is the sole dimension to avoid
    double-counting from multi-dimension metrics (e.g. ContextWindow+ModelId).
    """
    model_ids = set()
    paginator = cw.get_paginator("list_metrics")
    for page in paginator.paginate(
        Namespace="AWS/Bedrock",
        MetricName="InputTokenCount",
    ):
        for metric in page["Metrics"]:
            dims = metric["Dimensions"]
            # Only single-dimension ModelId metrics (avoids double-counting)
            if len(dims) == 1 and dims[0]["Name"] == "ModelId":
                model_ids.add(dims[0]["Value"])
    return sorted(model_ids)


def _get_model_metrics(
    cw, model_id: str, start: datetime, end: datetime
) -> tuple[int, int, int, int, int]:
    """Get aggregated token counts and invocation count for a model.

    Handles CloudWatch pagination via NextToken to avoid silently
    truncating results for long time ranges.
    """
    queries = [
        {
            "Id": "input_tokens",
            "MetricStat": {
                "Metric": {
                    "Namespace": "AWS/Bedrock",
                    "MetricName": "InputTokenCount",
                    "Dimensions": [{"Name": "ModelId", "Value": model_id}],
                },
                "Period": 86400,  # 1 day
                "Stat": "Sum",
            },
        },
        {
            "Id": "output_tokens",
            "MetricStat": {
                "Metric": {
                    "Namespace": "AWS/Bedrock",
                    "MetricName": "OutputTokenCount",
                    "Dimensions": [{"Name": "ModelId", "Value": model_id}],
                },
                "Period": 86400,
                "Stat": "Sum",
            },
        },
        {
            "Id": "invocations",
            "MetricStat": {
                "Metric": {
                    "Namespace": "AWS/Bedrock",
                    "MetricName": "Invocations",
                    "Dimensions": [{"Name": "ModelId", "Value": model_id}],
                },
                "Period": 86400,
                "Stat": "Sum",
            },
        },
        {
            "Id": "cache_read_tokens",
            "MetricStat": {
                "Metric": {
                    "Namespace": "AWS/Bedrock",
                    "MetricName": "CacheReadInputTokenCount",
                    "Dimensions": [{"Name": "ModelId", "Value": model_id}],
                },
                "Period": 86400,
                "Stat": "Sum",
            },
        },
        {
            "Id": "cache_write_tokens",
            "MetricStat": {
                "Metric": {
                    "Namespace": "AWS/Bedrock",
                    "MetricName": "CacheWriteInputTokenCount",
                    "Dimensions": [{"Name": "ModelId", "Value": model_id}],
                },
                "Period": 86400,
                "Stat": "Sum",
            },
        },
    ]

    # Accumulate across all pages
    totals = {"input_tokens": 0, "output_tokens": 0, "invocations": 0,
              "cache_read_tokens": 0, "cache_write_tokens": 0}

    kwargs = {"MetricDataQueries": queries, "StartTime": start, "EndTime": end}
    while True:
        response = cw.get_metric_data(**kwargs)
        for result in response["MetricDataResults"]:
            totals[result["Id"]] += int(sum(result["Values"]))

        next_token = response.get("NextToken")
        if not next_token:
            break
        kwargs["NextToken"] = next_token

    return (totals["input_tokens"], totals["output_tokens"], totals["invocations"],
            totals["cache_read_tokens"], totals["cache_write_tokens"])
