"""
AIForge Day 15 — Centralized DNAService
=======================================
Manages project graph isolation, caching, real-time generation updates, and error handling.
"""

import logging
import hashlib
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from backend.auth.ownership import find_generation

from backend.dna.models import EngineeringDNAGraph, ImpactAnalysisResult
from backend.dna.analyzer import global_dna_analyzer
from backend.dna.repository import global_graph_repository
from backend.dna.impact import global_impact_engine

_logger = logging.getLogger("aiforge.dna.service")

_SKIP = {"node_modules", ".venv", "venv", "dist", "build", "__pycache__", ".git"}


class DNAService:
    """
    Centralized service for Engineering DNA.
    """

    def __init__(self):
        self._digests: Dict[str, str] = {}

    def get_or_build_graph(
        self,
        project_id: str,
        files_map: Optional[Dict[str, str]] = None
    ) -> Optional[EngineeringDNAGraph]:
        """The graph of the project's own files, rebuilt when they change; None when it has none. (Without files this
        used to analyse a built-in demo project and present it as the user's.)"""
        existing = global_graph_repository.get_latest_graph(project_id)
        requirements = None
        if files_map is None:
            files_map, requirements = self._project_files(project_id)
        if not files_map:
            return existing
        digest = hashlib.sha256(json.dumps(files_map, sort_keys=True).encode("utf-8")).hexdigest()
        if existing and self._digests.get(project_id) == digest:
            return existing
        try:
            graph = global_dna_analyzer.analyze_project(project_id, files_map, requirements)
        except Exception as err:
            _logger.error(f"[DNAService] Graph analysis failed for project '{project_id}': {err}")
            return existing
        self._digests[project_id] = digest
        return graph

    @staticmethod
    def _project_files(project_id: str) -> Tuple[Dict[str, str], List[Dict[str, str]]]:
        """The source files of a generated project, and its request as the requirement."""
        rec = find_generation(project_id) or {}
        root = Path(str(rec.get("project_path") or ""))
        if not rec.get("project_path") or not root.is_dir():
            return {}, []
        files: Dict[str, str] = {}
        for f in sorted(root.rglob("*")):
            rel = f.relative_to(root)
            if (f.suffix not in (".py", ".js", ".jsx", ".ts", ".tsx", ".sql") or set(rel.parts) & _SKIP or f.is_symlink()
                    or not f.is_file() or f.stat().st_size > 200_000):
                continue
            files[rel.as_posix()] = f.read_text(encoding="utf-8", errors="replace")
            if len(files) >= 400:
                break
        prompt = str(rec.get("prompt") or "").strip()
        return files, ([{"id": "req_1", "text": prompt[:500]}] if prompt else [])

    def analyze_impact(self, project_id: str, node_id: str, change_type: str = "modify") -> ImpactAnalysisResult:
        # Ensure graph exists
        self.get_or_build_graph(project_id)
        return global_impact_engine.analyze_change_impact(project_id, node_id, change_type)


global_dna_service = DNAService()
