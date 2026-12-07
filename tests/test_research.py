import hashlib
import json
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

import store
from agent import model_report
from app import app
from ingest import parse_document
from research import answer


class PassageTests(unittest.TestCase):
    def test_model_rejects_numbers_absent_from_cited_passage(self):
        evidence = {"D1": {"excerpt": "Gross margin increased from 16.1% to 18.0%."}}
        completion = {"choices": [{"message": {"content": json.dumps({
            "insights": [{"text": "Gross margin was 20.0%.", "citations": ["D1"]}],
        })}}]}
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test", "MODEL_BACKEND": ""}), patch(
            "agent.request", return_value=json.dumps(completion)
        ), self.assertRaisesRegex(ValueError, "number missing"):
            model_report(evidence, "What was the margin?")

    def test_document_parser_preserves_section_and_anchor(self):
        html = """
        <h2 id="financials">Liquidity and capital resources</h2>
        <ix:header>Invisible financial facts should never be included in retrieval.</ix:header>
        <p>Operating cash flows support capital expenditures and investments in manufacturing capacity.</p>
        """
        self.assertEqual(parse_document(html), [
            ("Liquidity and capital resources", "financials",
             "Operating cash flows support capital expenditures and investments in manufacturing capacity.")
        ])

    def test_mapped_korean_terms(self):
        self.assertIn("margin", store.search_terms("테슬라의 마진 설명"))
        self.assertIn("inflation", store.search_terms("인플레이션 정책"))

    def test_no_passages_skips_model(self):
        with patch("research.store.search", return_value=[]), patch("research.model_report") as model:
            result = answer("analyst", "What is the gross margin?")
        model.assert_not_called()
        self.assertEqual(result["status"], "no_evidence")

    def test_failed_model_returns_original_passage(self):
        row = {"title": "Filing", "url": "https://example.org/filing", "section": "Results",
               "body": "Gross margin was stable.", "fragment": "results", "passage": 1}
        with patch("research.store.search", return_value=[row]), patch(
            "research.backend", return_value="local"
        ), patch("research.model_report", side_effect=ValueError):
            result = answer("analyst", "What is the gross margin?")
        self.assertEqual(result["report"], [{"text": row["body"], "citations": ["D1"]}])
        self.assertEqual(result["evidence"]["D1"]["url"], "https://example.org/filing#results")


@unittest.skipUnless(os.getenv("DATABASE_URL"), "PostgreSQL integration requires DATABASE_URL")
class PostgresTests(unittest.TestCase):
    def test_permissions_history_and_citations(self):
        suffix = uuid4().hex
        owner_a, owner_b = f"analyst-a-{suffix}", f"analyst-b-{suffix}"
        token_a, token_b = f"token-a-{suffix}", f"token-b-{suffix}"
        hashes = {owner: hashlib.sha256(token.encode()).hexdigest()
                  for owner, token in [(owner_a, token_a), (owner_b, token_b)]}
        marker = "scope" + suffix
        public_url = f"https://example.org/{suffix}/public"
        secret_url = f"https://example.org/{suffix}/private"
        configs = {"RADAR_TOKEN_HASHES": json.dumps(hashes), "OPENAI_API_KEY": "", "MODEL_BACKEND": ""}
        auth_a = {"Authorization": "Bearer " + token_a}
        auth_b = {"Authorization": "Bearer " + token_b}
        try:
            with patch.dict(os.environ, configs), TestClient(app) as client:
                store.save_document(owner_a, "Private", secret_url,
                                    [("Profit", "profit", f"Confidential margin details {marker}")])
                store.save_document("public", "Public", public_url,
                                    [("Cash", "cash", f"Public cash-flow data {marker}")])
                self.assertEqual(client.post("/api/v1/research", json={"question": marker}).status_code, 401)
                first = client.post("/api/v1/research", json={"question": marker}, headers=auth_a)
                second = client.post("/api/v1/research", json={"question": marker}, headers=auth_b)
                self.assertEqual(first.status_code, 201, first.text)
                self.assertEqual(second.status_code, 201, second.text)
                result = first.json()
                self.assertIn(secret_url + "#profit", [row["url"] for row in result["evidence"].values()])
                self.assertEqual([row["url"] for row in second.json()["evidence"].values()],
                                 [public_url + "#cash"])
                run_id = result["id"]
                self.assertEqual(client.get(f"/api/v1/runs/{run_id}", headers=auth_b).status_code, 404)
                self.assertEqual(client.get("/api/v1/runs", headers=auth_a).json()[0]["id"], run_id)
            with patch.dict(os.environ, configs), TestClient(app) as restarted:
                self.assertEqual(restarted.get(f"/api/v1/runs/{run_id}", headers=auth_a).json(), result)
        finally:
            with store.connect() as db:
                db.execute("DELETE FROM analysis_runs WHERE owner IN (%s, %s)", (owner_a, owner_b))
                db.execute("DELETE FROM documents WHERE url IN (%s, %s)", (public_url, secret_url))


if __name__ == "__main__":
    unittest.main()
