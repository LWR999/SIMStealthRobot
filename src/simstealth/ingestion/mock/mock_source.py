"""Mock source adapter for demo mode and testing.

Returns fixture startups that exercise all code paths:
  - NeuralFab Ltd: overlap candidate (UK VC + research-led)
  - QuantumSoft AI: UK VC only, T1 firm match
  - NeuroMesh Robotics: research-led, ex-DeepMind founders
  - ThermalEdge Inc: US-based, foundation model training infra
  - BioSynthAI Ltd: UK spinout, vertical AI in HCLS
"""
from __future__ import annotations

from datetime import datetime, timezone

import httpx

from simstealth.config.models import AppConfig
from simstealth.entity.model import (
    Major3PPresence,
    RawSignal,
    ReportingAdvantage,
    SourceClass,
    SourceVisibility,
)
from simstealth.ingestion.base import SourceAdapter

_NOW = datetime(2026, 5, 30, 9, 0, 0, tzinfo=timezone.utc)


_FIXTURE_SIGNALS: list[dict] = [
    # ── NeuralFab Ltd ─────────────────────────────────────────────────────────
    {
        "startup_name": "NeuralFab Ltd",
        "snippet": (
            "NeuralFab Ltd (company #15234876) is an active private limited company "
            "incorporated 2026-01-14, based in Edinburgh, Scotland. SIC: 72190 (R&D on natural "
            "sciences and engineering). Directors include Dr. Priya Sharma and James Okafor."
        ),
        "source_url": "https://find-and-update.company-information.service.gov.uk/company/15234876",
        "source_class": "registry",
        "source_name": "Companies House",
        "source_visibility": "obscure_public",
        "major_3p_presence": "none",
        "reporting_advantage": "pre_3p",
        "raw_metadata": {
            "location": "Edinburgh, Scotland",
            "company_number": "15234876",
            "date_of_creation": "2026-01-14",
            "sic_codes": ["72190"],
        },
    },
    {
        "startup_name": "NeuralFab Ltd",
        "snippet": (
            'Paper "Efficient On-Device Neural Architecture Compilation for Edge Inference" '
            "(NeuralFab Ltd; Sharma et al., 2026). Authors affiliated with NeuralFab Ltd, "
            "University of Edinburgh. Suggests researcher-to-entrepreneur transition."
        ),
        "source_url": "https://arxiv.org/abs/2605.09123",
        "source_class": "publication",
        "source_name": "arXiv",
        "source_visibility": "obscure_public",
        "major_3p_presence": "none",
        "reporting_advantage": "pre_3p",
        "raw_metadata": {
            "arxiv_title": "Efficient On-Device Neural Architecture Compilation for Edge Inference",
            "affiliations": ["NeuralFab Ltd", "University of Edinburgh"],
            "company_affiliations": ["NeuralFab Ltd"],
        },
    },
    {
        "startup_name": "NeuralFab",
        "snippet": (
            "Atomico portfolio page now lists NeuralFab — AI chip design spinout from Edinburgh "
            "University's Institute for Computing Systems Architecture. Founding team hold PhDs "
            "in computer architecture; spun out 2026. Building custom ASICs and AI infrastructure "
            "for edge AI inference and on-device AI model training. Stealth mode — no public site."
        ),
        "source_url": "https://www.atomico.com/portfolio",
        "source_class": "portfolio",
        "source_name": "Atomico Portfolio",
        "source_visibility": "mainstream_public",
        "major_3p_presence": "same_day",
        "reporting_advantage": "same_day_3p",
        "raw_metadata": {
            "firm_name": "Atomico",
            "firm_tier": "T1_strategic",
            "description": "AI chip design for on-device LLM inference",
        },
    },

    # ── QuantumSoft AI ────────────────────────────────────────────────────────
    {
        "startup_name": "QuantumSoft AI Ltd",
        "snippet": (
            "QuantumSoft AI raises £4.2M seed led by Index Ventures. "
            "The London-based startup is building agentic AI infrastructure for enterprise "
            "software teams. Co-founders previously at Palantir and Google DeepMind."
        ),
        "source_url": "https://sifted.eu/articles/quantumsoft-ai-seed-round",
        "source_class": "newsletter",
        "source_name": "Sifted",
        "source_visibility": "mainstream_public",
        "major_3p_presence": "none",
        "reporting_advantage": "pre_3p",
        "raw_metadata": {
            "location": "London, UK",
            "funding_amount_usd": 5300000,
            "round_type": "seed",
        },
    },
    {
        "startup_name": "QuantumSoft AI",
        "snippet": (
            "QuantumSoft AI Ltd (#15301445) incorporated 2025-11-03, London. "
            "SIC: 62012 (Business and domestic software development)."
        ),
        "source_url": "https://find-and-update.company-information.service.gov.uk/company/15301445",
        "source_class": "registry",
        "source_name": "Companies House",
        "source_visibility": "obscure_public",
        "major_3p_presence": "none",
        "reporting_advantage": "pre_3p",
        "raw_metadata": {
            "location": "London, UK",
            "company_number": "15301445",
            "date_of_creation": "2025-11-03",
        },
    },

    # ── NeuroMesh Robotics ────────────────────────────────────────────────────
    {
        "startup_name": "NeuroMesh Robotics",
        "snippet": (
            'arXiv: "Distributed Mesh Sensing for Dexterous Robotic Manipulation" '
            "(NeuroMesh Robotics; Kim, Petrov et al., 2026). Authors affiliated with "
            "NeuroMesh Robotics. Former Google DeepMind robotics research team. "
            "Suggests physical AI spinout commercialising sim-to-real manipulation research."
        ),
        "source_url": "https://arxiv.org/abs/2605.11892",
        "source_class": "publication",
        "source_name": "arXiv",
        "source_visibility": "obscure_public",
        "major_3p_presence": "none",
        "reporting_advantage": "pre_3p",
        "raw_metadata": {
            "arxiv_title": "Distributed Mesh Sensing for Dexterous Robotic Manipulation",
            "affiliations": ["NeuroMesh Robotics", "formerly Google DeepMind Robotics"],
            "company_affiliations": ["NeuroMesh Robotics"],
        },
    },
    {
        "startup_name": "NeuroMesh Robotics",
        "snippet": (
            "Spinout.fyi: NeuroMesh Robotics — physical AI startup focused on dexterous "
            "manipulation for industrial automation. Founders: Jae-Won Kim (ex-DeepMind, "
            "PhD robotics MIT) and Dmitri Petrov (ex-DeepMind, PhD Stanford). "
            "Pre-seed, undisclosed investors. Operating in stealth."
        ),
        "source_url": "https://www.spinout.fyi/startups/neuromesh-robotics",
        "source_class": "newsletter",
        "source_name": "Spinout.fyi",
        "source_visibility": "obscure_public",
        "major_3p_presence": "none",
        "reporting_advantage": "pre_3p",
        "raw_metadata": {
            "location": "London, UK",
            "founder_type": "academic_serial",
            "description": "Dexterous manipulation for industrial automation",
        },
    },

    # ── ThermalEdge Inc ──────────────────────────────────────────────────────
    {
        "startup_name": "ThermalEdge Inc",
        "snippet": (
            "SemiAnalysis: ThermalEdge is building liquid cooling infrastructure purpose-built "
            "for GPU clusters used in LLM pre-training. $8M seed raised from General Catalyst "
            "and NEA. HQ: San Jose, CA. Co-founder and CTO previously led thermal engineering "
            "at NVIDIA Data Center."
        ),
        "source_url": "https://www.semianalysis.com/thermaledge-seed",
        "source_class": "newsletter",
        "source_name": "SemiAnalysis",
        "source_visibility": "mainstream_public",
        "major_3p_presence": "none",
        "reporting_advantage": "pre_3p",
        "raw_metadata": {
            "location": "San Jose, CA, US",
            "funding_amount_usd": 8000000,
            "round_type": "seed",
        },
    },

    # ── BioSynthAI Ltd ────────────────────────────────────────────────────────
    {
        "startup_name": "BioSynthAI Ltd",
        "snippet": (
            "BioSynthAI Ltd (#15198034) incorporated 2025-09-22, Cambridge, UK. "
            "SIC: 72190. Directors: Prof. Sarah Chen (UCL Dept of Structural Biology), "
            "Dr. Amir Patel. Company operating in stealth with no public website."
        ),
        "source_url": "https://find-and-update.company-information.service.gov.uk/company/15198034",
        "source_class": "registry",
        "source_name": "Companies House",
        "source_visibility": "obscure_public",
        "major_3p_presence": "none",
        "reporting_advantage": "pre_3p",
        "raw_metadata": {
            "location": "Cambridge, UK",
            "company_number": "15198034",
            "date_of_creation": "2025-09-22",
        },
    },
    {
        "startup_name": "BioSynthAI",
        "snippet": (
            'UKRI grant: "AI-driven protein structure prediction for drug discovery" '
            "awarded to BioSynthAI Ltd, £750k Innovate UK grant. PI: Prof. Sarah Chen, "
            "UCL spinout. Focus: applying transformer architectures to structural biology "
            "for pharma applications."
        ),
        "source_url": "https://www.ukri.org/opportunity/biosynthai-protein-ai",
        "source_class": "grant",
        "source_name": "UKRI News",
        "source_visibility": "obscure_public",
        "major_3p_presence": "none",
        "reporting_advantage": "pre_3p",
        "raw_metadata": {
            "location": "Cambridge, UK",
            "grant_amount": "£750,000",
            "funder": "Innovate UK",
            "description": "AI-driven protein structure prediction for drug discovery",
        },
    },
]


class MockSourceAdapter(SourceAdapter):
    source_id = "mock"
    source_name = "Mock Data (Demo Mode)"
    source_class = "other"

    async def fetch(self, config: AppConfig, client: httpx.AsyncClient) -> list[RawSignal]:
        return [
            RawSignal(
                startup_name=d["startup_name"],
                snippet=d["snippet"],
                source_url=d["source_url"],
                source_class=SourceClass(d["source_class"]),
                source_name=d["source_name"],
                observed_at=_NOW,
                source_visibility=SourceVisibility(d["source_visibility"]),
                major_3p_presence=Major3PPresence(d["major_3p_presence"]),
                reporting_advantage=ReportingAdvantage(d["reporting_advantage"]),
                raw_metadata=d.get("raw_metadata", {}),
            )
            for d in _FIXTURE_SIGNALS
        ]
