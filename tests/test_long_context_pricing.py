"""Long-context rate cards, and current-model tier recommendations."""
import json
import unittest
from datetime import datetime, timezone
from unittest import mock

from models.model_tiers import TIERS, get_model_tier
from models.normalization import normalize_model_name
from models.pricing import LONG_CONTEXT_PRICING, PRICING_PER_MILLION, estimate_cost
from tests.test_token_meter_pricing import token_meter
from tools import bedrock_usage as bu
from tools.model_router import _recommend_model_impl

HAIKU = "us.anthropic.claude-haiku-5-5"
SOL = "us.openai.gpt-6.2-sol"
M = 1_000_000


def _cloudwatch(values: dict):
    """Fake CloudWatch: values maps (metric, stat) -> number."""
    cw = mock.Mock()
    cw.get_metric_data.side_effect = lambda **kw: {"MetricDataResults": [
        {"Id": q["Id"], "Values": [values.get(
            (q["MetricStat"]["Metric"]["MetricName"], q["MetricStat"]["Stat"]), 0)]}
        for q in kw["MetricDataQueries"]
    ]}
    cw.get_paginator.return_value.paginate.return_value = [{"Metrics": [
        {"Dimensions": [{"Name": "ModelId", "Value": HAIKU}]}]}]
    return cw


class PricingTests(unittest.TestCase):
    def test_gpt_62_models_are_priced(self):
        for model_id, name, cost in ((SOL, "gpt-6.2-sol", 14.60),
                                     ("global.openai.gpt-6.2-astra", "gpt-6.2-astra", 58.40)):
            with self.subTest(model_id=model_id):
                self.assertEqual(normalize_model_name(model_id), name)
                self.assertEqual(token_meter._normalize_model(model_id), name)
                self.assertEqual(estimate_cost(name, M, M, M, M), cost)

    def test_long_context_rates_apply_to_every_token_type(self):
        self.assertEqual(estimate_cost("claude-haiku-5.5", M, M, M, M, long_context=True), 3.675)
        self.assertEqual(estimate_cost("gpt-6.2-sol", M, M, M, M, long_context=True), 24.20)

    def test_long_context_flag_is_ignored_without_a_second_rate_card(self):
        self.assertEqual(estimate_cost("claude-sonnet-5.6", M, M, long_context=True), 12.00)


class TokenMeterTests(unittest.TestCase):
    def test_threshold_counts_cached_input_and_is_exclusive(self):
        at_limit = token_meter._cost(HAIKU, 10_000, 1_000, 90_000, 0)
        over = token_meter._cost(HAIKU, 10_001, 1_000, 90_000, 0)
        self.assertAlmostEqual(at_limit, (10_000 * .10 + 1_000 * .50 + 90_000 * .01) / M)
        self.assertAlmostEqual(over, (10_001 * .50 + 1_000 * 2.50 + 90_000 * .05) / M)

    def test_inline_long_context_table_matches_shared(self):
        self.assertEqual(token_meter.LONG_CONTEXT_PRICING, {
            m: (p["threshold"], p["input"], p["output"], p["cache_read"], p["cache_write"])
            for m, p in LONG_CONTEXT_PRICING.items()})


class BedrockUsageTests(unittest.TestCase):
    def _run(self, values):
        with mock.patch.object(bu.boto3, "client", return_value=_cloudwatch(values)):
            return json.loads(bu._bedrock_usage_impl("2026-12-15", "2026-12-16", ""))["by_model"][0]

    BASE = {("InputTokenCount", "Sum"): 500_000, ("OutputTokenCount", "Sum"): 10_000,
            ("Invocations", "Sum"): 10}

    def test_short_traffic_uses_standard_rates(self):
        row = self._run(self.BASE)
        self.assertAlmostEqual(row["estimated_cost_usd"], 0.055)
        self.assertNotIn("long_context_requests", row)

    def test_long_requests_bill_at_long_context_rates(self):
        row = self._run({**self.BASE, ("InputTokenCount", "TC(100000:)"): 2,
                         ("InputTokenCount", "TS(100000:)"): 300_000})
        # 200K short + 300K long input; 2 of 10 requests -> 2K of 10K output is long
        self.assertAlmostEqual(row["estimated_cost_usd"], 0.02 + 0.004 + 0.15 + 0.005)
        self.assertEqual(row["long_context_requests"], 2)
        self.assertEqual(row["input_tokens"], 500_000)

    def test_trimmed_stats_never_exceed_totals(self):
        # CloudWatch trimmed sums are approximate and can overshoot Sum slightly.
        row = self._run({**self.BASE, ("InputTokenCount", "TC(100000:)"): 11,
                         ("InputTokenCount", "TS(100000:)"): 501_000})
        self.assertAlmostEqual(row["estimated_cost_usd"], 0.275)

    def test_models_without_long_context_rates_make_no_extra_queries(self):
        cw = _cloudwatch({})
        now = datetime.now(timezone.utc)
        self.assertIsNone(bu._get_long_context_usage(cw, "us.anthropic.claude-sonnet-5-6", now, now))
        cw.get_metric_data.assert_not_called()


class TierTests(unittest.TestCase):
    def test_recommendations_are_current_and_priced(self):
        self.assertEqual(TIERS["reasoning"]["models"][0], "claude-opus-5.6")
        self.assertEqual(TIERS["execution"]["models"][0], "claude-sonnet-5.6")
        self.assertEqual(TIERS["polish"]["models"][0], "claude-haiku-5.5")
        for info in TIERS.values():
            for model in info["models"]:
                self.assertIn(model, PRICING_PER_MILLION)
                self.assertNotIn(model, ("claude-sonnet-4", "claude-opus-4"))

    def test_older_models_keep_their_tier_for_usage_analysis(self):
        for model, tier in (("claude-sonnet-4", "execution"), ("claude-opus-4.6", "reasoning"),
                            ("claude-fable-5", "reasoning"), ("claude-haiku-4.5", "polish"),
                            ("gpt-6.2-sol", "execution"), ("gpt-4o-mini", "polish"), ("o1", "reasoning")):
            self.assertEqual(get_model_tier(model), tier, model)

    def test_retired_current_model_still_gets_assessed(self):
        out = json.loads(_recommend_model_impl("fix typo", "claude-sonnet-4"))
        self.assertEqual(out["current_model_assessment"]["assessment"], "overkill")


if __name__ == "__main__":
    unittest.main()
