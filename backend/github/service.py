"""The GitHub state of a project as far as AIForge knows it: the repository it was published to."""

from typing import Any, Dict

from backend.github.github_api_service import global_github_api_service
from backend.github.repo_store import global_github_repo_store


class GitHubService:
    def get_overview(self, project_id: str) -> Dict[str, Any]:
        """Pull requests, CI and reviews happen on GitHub and are not tracked here, so nothing is said about them."""
        meta = global_github_repo_store.get(project_id)
        return {
            "project_id": project_id,
            "token_configured": global_github_api_service.is_configured,
            "connected_repository": (f"{meta.owner}/{meta.repo_name}" if meta.owner else meta.repo_name) if meta else None,
            "repo_url": meta.repo_url if meta else None,
            "active_branch": meta.default_branch if meta else None,
            "recent_commits": [
                {"sha": meta.last_commit_sha[:7], "message": meta.last_commit_message, "author": None}
            ] if meta and meta.last_commit_sha else [],
        }


global_github_service = GitHubService()
