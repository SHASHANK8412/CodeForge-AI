"""
tests/test_extraordinary_features.py
=====================================
Comprehensive tests for AIForge Extraordinary Features:
1. What-If Engineering Simulator
2. AI Engineering DNA Dependency Graph
3. Autonomous Security Hunter (Bug Bounty)
4. Multi-Agent Architectural Debate Arena
5. Talk to Your Software Assistant
6. Autonomous Production Readiness CTO Gate
"""

import pytest
from fastapi.testclient import TestClient

from backend.intelligence.cto_gate import global_cto_gate


@pytest.fixture()
def app_client():
    from backend.main import app
    return TestClient(app, raise_server_exceptions=True)


class TestExtraordinaryFeatures:

    def test_cto_gate_evaluation(self):
        # proj_demo has no recorded verification or integration run: nothing can be approved on evidence
        report = global_cto_gate.evaluate("proj_demo")
        assert report.decision == "BLOCKED"
        assert len(report.dimensions) == 6
        assert all(d.status == "NOT_EVALUATED" and d.score is None for d in report.dimensions)
        assert report.overall_score is None and any("was not evaluated" in b for b in report.blocking_issues)

        # an override is a recorded decision; it never raises a score or clears a blocking issue
        override = global_cto_gate.override("proj_demo", "alice", "demo release approved by the lead")
        assert override.decision == "APPROVED_BY_OVERRIDE"
        assert override.override["by"] == "alice" and override.override["reason"] == "demo release approved by the lead"
        assert [d.model_dump() for d in override.dimensions] == [d.model_dump() for d in report.dimensions]
        assert override.blocking_issues == report.blocking_issues and override.overall_score == report.overall_score

    def test_api_endpoints(self, app_client):
        # The canned simulator, bug bounty, debate and assistant answers are gone
        for method, url in (("post", "/api/simulator/simulate"), ("get", "/api/bug-bounty/proj_demo/report"),
                            ("post", "/api/software-assistant/chat")):
            assert getattr(app_client, method)(url).status_code == 404, url
        assert app_client.get("/api/dna/no-such-project/graph").json()["status"] == "unavailable"

        # CTO Gate API
        r_cto = app_client.get("/api/production-gate/proj_demo")
        assert r_cto.status_code == 200
