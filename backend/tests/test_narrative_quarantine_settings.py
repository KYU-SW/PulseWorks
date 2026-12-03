"""V2-1: NARRATIVE_QUARANTINE_ENABLED feature flag. 기본값은 반드시 false다
(V1 동작 유지)."""

from app.core.config import Settings


def test_quarantine_flag_defaults_to_false(monkeypatch):
    monkeypatch.delenv("NARRATIVE_QUARANTINE_ENABLED", raising=False)
    assert Settings(_env_file=None).narrative_quarantine_enabled is False


def test_quarantine_flag_can_be_enabled_by_environment(monkeypatch):
    monkeypatch.setenv("NARRATIVE_QUARANTINE_ENABLED", "true")
    assert Settings(_env_file=None).narrative_quarantine_enabled is True
