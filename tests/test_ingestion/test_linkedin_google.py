"""Tests for the LinkedIn/Google founder-signal adapter."""
from __future__ import annotations

import pytest

from simstealth.ingestion.sources.linkedin_google import LinkedInGoogleAdapter


@pytest.fixture
def adapter():
    return LinkedInGoogleAdapter()


# ── _extract_company_name ─────────────────────────────────────────────────────

class TestExtractCompanyName:
    def test_extracts_from_at_pattern(self, adapter):
        title = "Jane Smith - Founder at NeuralEdge AI | LinkedIn"
        assert adapter._extract_company_name(title, "") == "NeuralEdge AI"

    def test_extracts_from_comma_after_founder(self, adapter):
        title = "John Doe - Co-Founder, QuantumMesh Ltd | LinkedIn"
        assert adapter._extract_company_name(title, "") == "QuantumMesh Ltd"

    def test_extracts_building_pattern_from_snippet(self, adapter):
        title = "Alice Chen - Building something new | LinkedIn"
        snippet = "Previously at DeepMind. Now building BioSynthAI in stealth."
        assert adapter._extract_company_name(title, snippet) == "BioSynthAI"

    def test_rejects_generic_name_stealth(self, adapter):
        title = "Bob Lee - Founder at Stealth Startup | LinkedIn"
        assert adapter._extract_company_name(title, "") is None

    def test_rejects_known_org_as_company(self, adapter):
        title = "Eva Kim - Researcher at DeepMind | LinkedIn"
        assert adapter._extract_company_name(title, "") is None

    def test_falls_back_to_snippet(self, adapter):
        title = "Mark Jones - Founder | LinkedIn"
        snippet = "Co-Founder, RoboCore Systems. Ex-Boston Dynamics."
        assert adapter._extract_company_name(title, snippet) == "RoboCore Systems"

    def test_returns_none_when_no_match(self, adapter):
        title = "Random Person - Senior Engineer | LinkedIn"
        snippet = "Works in AI at a large company."
        assert adapter._extract_company_name(title, snippet) is None


# ── _is_valid_company_name ────────────────────────────────────────────────────

class TestIsValidCompanyName:
    def test_valid_name(self, adapter):
        assert adapter._is_valid_company_name("NeuralFab AI") is True

    def test_rejects_too_short(self, adapter):
        assert adapter._is_valid_company_name("AI") is False

    def test_rejects_too_long(self, adapter):
        assert adapter._is_valid_company_name("A" * 51) is False

    def test_rejects_lowercase_start(self, adapter):
        assert adapter._is_valid_company_name("stealth ai") is False

    def test_rejects_generic_phrase(self, adapter):
        assert adapter._is_valid_company_name("stealth startup") is False

    def test_rejects_known_org(self, adapter):
        assert adapter._is_valid_company_name("DeepMind") is False
        assert adapter._is_valid_company_name("deepmind") is False


# ── _extract_founder_name ─────────────────────────────────────────────────────

class TestExtractFounderName:
    def test_two_word_name(self, adapter):
        assert adapter._extract_founder_name("Jane Smith - Founder at Acme | LinkedIn") == "Jane Smith"

    def test_three_word_name(self, adapter):
        assert adapter._extract_founder_name("Jean-Pierre Dupont - CTO | LinkedIn") is None  # hyphen in first name

    def test_no_dash(self, adapter):
        assert adapter._extract_founder_name("NeuralEdge Company Page | LinkedIn") is None

    def test_lowercase_word_rejected(self, adapter):
        # "von" is lowercase — whole name rejected
        assert adapter._extract_founder_name("Klaus von Mayer - Founder | LinkedIn") is None


# ── _extract_prev_employer ────────────────────────────────────────────────────

class TestExtractPrevEmployer:
    def test_ex_prefix(self, adapter):
        result = adapter._extract_prev_employer("ex-DeepMind researcher building stealth AI")
        assert result == "DeepMind"

    def test_formerly_prefix(self, adapter):
        result = adapter._extract_prev_employer("formerly Google Brain, now founding something new")
        assert result == "Google Brain"

    def test_previously_at(self, adapter):
        result = adapter._extract_prev_employer("Previously at OpenAI. Now building in stealth.")
        assert result == "OpenAI"

    def test_returns_none_when_no_match(self, adapter):
        result = adapter._extract_prev_employer("Founder at a new AI startup in London")
        assert result is None

    def test_university(self, adapter):
        result = adapter._extract_prev_employer("ex-Cambridge AI lab researcher, now founding")
        assert result == "Cambridge"


# ── enabled property ──────────────────────────────────────────────────────────

class TestEnabled:
    def test_disabled_without_keys(self, monkeypatch):
        monkeypatch.delenv("GOOGLE_NEWS_API_KEY", raising=False)
        monkeypatch.delenv("GOOGLE_NEWS_CSE_ID", raising=False)
        a = LinkedInGoogleAdapter()
        assert a.enabled is False

    def test_disabled_with_only_api_key(self, monkeypatch):
        monkeypatch.setenv("GOOGLE_NEWS_API_KEY", "somekey")
        monkeypatch.delenv("GOOGLE_NEWS_CSE_ID", raising=False)
        a = LinkedInGoogleAdapter()
        assert a.enabled is False

    def test_enabled_with_both_keys(self, monkeypatch):
        monkeypatch.setenv("GOOGLE_NEWS_API_KEY", "somekey")
        monkeypatch.setenv("GOOGLE_NEWS_CSE_ID", "somecse")
        a = LinkedInGoogleAdapter()
        assert a.enabled is True
