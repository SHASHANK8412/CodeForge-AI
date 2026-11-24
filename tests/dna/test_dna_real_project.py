"""The DNA graph shows the project's own files - never a built-in demo project."""

from backend.dna.service import DNAService
from backend.generation.store import global_generation_store


def test_the_graph_is_built_from_the_projects_files_and_follows_changes(tmp_path, monkeypatch):
    (tmp_path / "backend").mkdir()
    source = tmp_path / "backend" / "billing.py"
    source.write_text("class InvoiceService:\n    def total(self):\n        return 1\n", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "x.js").write_text("export const hidden = 1\n", encoding="utf-8")
    rec = {"generation_id": "gen_dna_real", "project_path": str(tmp_path), "prompt": "Send invoices"}
    monkeypatch.setattr(global_generation_store, "get", lambda gid: rec if gid == "gen_dna_real" else None)
    svc = DNAService()
    text = svc.get_or_build_graph("gen_dna_real").model_dump_json()
    assert "InvoiceService" in text and "Send invoices" in text
    assert "payment_service" not in text and "hidden" not in text and "product catalog" not in text
    source.write_text("class CreditNote:\n    pass\n", encoding="utf-8")
    text = svc.get_or_build_graph("gen_dna_real").model_dump_json()
    assert "CreditNote" in text and "InvoiceService" not in text


def test_a_project_without_files_has_no_graph():
    assert DNAService().get_or_build_graph("gen_dna_missing_project") is None
