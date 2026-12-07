import json
import unittest
from unittest.mock import patch

from agent import analyze, model_report
from providers import HOUR, extract_accounting, market, market_window


class MarketTests(unittest.TestCase):
    @patch("providers.request")
    def test_provider_session_end_quote_is_not_an_hourly_bar(self, request):
        start = 1_800
        end = start + 6 * HOUR + 1_800
        request.return_value = json.dumps({"chart": {"result": [{
            "meta": {"tradingPeriods": [[{"start": start, "end": end}]]},
            "timestamp": [start, start + 6 * HOUR, end],
            "indicators": {"quote": [{"close": [100, 110, 120]}]},
        }]}})
        result = market()
        self.assertEqual(result["close"], 110)
        self.assertEqual(result["change_pct"], 10)

    def test_exact_six_hour_return(self):
        end = 10 * HOUR
        rows = [(end, 110), (end - 6 * HOUR, 100), (end - 7 * HOUR, 2)]
        result = market_window(rows)
        self.assertEqual(result["change_pct"], 10)
        self.assertEqual(len(result["observations"]), 2)

    def test_does_not_bridge_overnight_or_impute_missing_baseline(self):
        result = market_window([(HOUR, 100), (18 * HOUR, None), (24 * HOUR, 115)])
        self.assertIsNone(result["change_pct"])
        self.assertEqual(result["close"], 115)


class FilingTests(unittest.TestCase):
    def test_quarter_excludes_ytd_and_other_accessions(self):
        submissions = {"filings": {"recent": {
            "accessionNumber": ["new", "old"], "form": ["10-Q", "10-K"],
            "filingDate": ["2025-10-24", "2025-01-31"], "reportDate": ["2025-09-30", "2024-12-31"],
        }}}
        quarter = {"accn": "new", "end": "2025-09-30", "start": "2025-07-01", "val": 250}
        facts = {"facts": {"us-gaap": {"RevenueFromContractWithCustomerExcludingAssessedTax": {
            "units": {"USD": [
                {**quarter, "start": "2025-01-01", "val": 750},
                {**quarter, "accn": "old", "val": 175},
                quarter,
            ]},
        }}}}
        result = extract_accounting(submissions, facts)
        self.assertEqual(result["metrics"]["revenue"]["value"], 250)
        self.assertNotIn("net_income", result["metrics"])


class AgentTests(unittest.TestCase):
    def test_demo_never_calls_live_providers_or_model(self):
        with patch("agent.retrieve") as retrieve, patch("agent.model_report") as model:
            result = analyze("demo")
        retrieve.assert_not_called()
        model.assert_not_called()
        self.assertEqual(result["mode"], "demo")
        self.assertTrue(all(item["url"] is None for item in result["evidence"].values()))

    def test_live_outage_does_not_substitute_demo(self):
        with patch("agent.retrieve", return_value=(None, [], None, {"SEC EDGAR": "unavailable"})):
            result = analyze("live")
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["market"])
        self.assertEqual(result["report"], [])

    def test_partial_live_keeps_available_source(self):
        news = [{"title": "Policy update", "category": "policy", "url": "https://example.org"}]
        with patch.dict("os.environ", {}, clear=True), patch(
            "agent.retrieve", return_value=(None, news, None, {"SEC EDGAR": "unavailable"})
        ):
            result = analyze("live")
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["report"][0]["citations"], ["N1"])

    @patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"})
    @patch("agent.request")
    def test_invalid_model_citation_is_rejected(self, request):
        request.return_value = json.dumps({"choices": [{"message": {
            "content": json.dumps({"insights": [{"text": "분석", "citations": ["N42"]}]}),
        }}]})
        with self.assertRaises(ValueError):
            model_report({"M1": {"title": "TSLA"}})


if __name__ == "__main__":
    unittest.main()
