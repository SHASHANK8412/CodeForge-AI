"""Pull requests are opened on GitHub or fail: no invented number, link, test result or review."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.github.github_api_service import GitHubAPIError, GitHubAPIService, GitHubAuthError
from backend.github.repo_store import global_github_repo_store
from backend.main import app

REPO = "someone/some-project"


def test_the_pull_request_carries_only_what_was_asked():
    api = GitHubAPIService(token="not-a-real-token")
    with patch.object(api, "_http_request", return_value=(201, {"number": 7, "html_url": f"https://github.com/{REPO}/pull/7"})) as http:
        pr = api.create_pull_request(REPO, "Fix pool", head="aiforge/fix", base="main", body="Pool timeout under load")
    assert pr["number"] == 7 and pr["html_url"].endswith("/pull/7")
    assert http.call_args.args[:2] == ("POST", f"/repos/{REPO}/pulls")
    assert http.call_args.kwargs["data"] == {"title": "Fix pool", "head": "aiforge/fix", "base": "main", "body": "Pool timeout under load"}


def test_failures_are_errors_not_pull_requests():
    with pytest.raises(GitHubAuthError), patch.object(GitHubAPIService, "token", ""):
        GitHubAPIService().create_pull_request(REPO, "t", head="h")
    api = GitHubAPIService(token="not-a-real-token")
    with pytest.raises(ValueError):
        api.create_pull_request("../../user", "t", head="h")
    with patch.object(api, "_http_request", return_value=(200, {})), pytest.raises(GitHubAPIError):
        api.create_pull_request(REPO, "t", head="h")


def test_the_api_reports_a_rejected_pull_request(monkeypatch):
    class Meta:
        owner, repo_name, repo_url, default_branch = "someone", "some-project", f"https://github.com/{REPO}", "main"
        last_commit_sha = last_commit_message = None
    monkeypatch.setattr(global_github_repo_store, "get", lambda pid: Meta if pid == "pr_proj" else None)
    monkeypatch.setenv("GITHUB_TOKEN", "not-a-real-token")
    body = {"project_id": "pr_proj", "title": "t", "head_branch": "aiforge/x", "body": "b"}
    client = TestClient(app)
    with patch.object(GitHubAPIService, "_http_request", side_effect=GitHubAPIError("No commits between main and aiforge/x", status_code=422)):
        r = client.post("/api/github/pull-request", json=body)
    assert r.status_code == 502 and "No commits between" in r.json()["detail"]
    with patch.object(GitHubAPIService, "_http_request", return_value=(201, {"number": 3, "html_url": f"https://github.com/{REPO}/pull/3"})):
        assert client.post("/api/github/pull-request", json=body).json()["pr_number"] == 3


def test_overview_and_removed_answers():
    client = TestClient(app)
    data = client.get("/api/github/overview?project_id=aiforge-demo").json()
    # Not published to GitHub: report nothing rather than sample data.
    assert data["token_configured"] is False
    assert data["connected_repository"] is None and data["recent_commits"] == []
    assert client.post("/api/github/copilot", json={"query": "Why did CI fail?"}).status_code == 404
