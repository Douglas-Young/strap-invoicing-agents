"""The API key check: the chosen model's key is asked for before any invoice is read."""

from __future__ import annotations

from strap import config


def test_a_missing_key_is_named_for_the_chosen_provider(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("XAI_API_KEY", raising=False)

    monkeypatch.setenv("STRAP_MODEL", "anthropic:claude-opus-5-5")
    assert "ANTHROPIC_API_KEY" in config.missing_key()

    monkeypatch.setenv("STRAP_MODEL", "xai:grok-4.7")
    assert "XAI_API_KEY" in config.missing_key()


def test_a_key_that_is_set_is_not_reported(monkeypatch):
    monkeypatch.setenv("STRAP_MODEL", "xai:grok-4.7")
    monkeypatch.setenv("XAI_API_KEY", "placeholder")
    assert config.missing_key() is None
