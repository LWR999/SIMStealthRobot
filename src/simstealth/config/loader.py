"""Load and validate all YAML config files into AppConfig."""
from __future__ import annotations

import logging
from pathlib import Path

import yaml
from pydantic import ValidationError

from simstealth.config.models import (
    AppConfig,
    FirmsConfig,
    PolicyConfig,
    ScoringConfig,
    SourcesConfig,
    ThemesConfig,
)

logger = logging.getLogger(__name__)

_CONFIG_FILES = {
    "firms": ("firms.yaml", FirmsConfig),
    "themes": ("themes.yaml", ThemesConfig),
    "policy": ("policy.yaml", PolicyConfig),
    "scoring": ("scoring.yaml", ScoringConfig),
    "sources": ("sources.yaml", SourcesConfig),
}


def load_config(config_dir: Path) -> AppConfig:
    """Load all five YAML config files and return a validated AppConfig.

    Raises ValueError with a clear message if any file is missing or invalid.
    """
    parsed: dict = {}

    for key, (filename, model_cls) in _CONFIG_FILES.items():
        path = config_dir / filename
        if not path.exists():
            raise FileNotFoundError(f"Config file not found: {path}")

        with path.open() as fh:
            try:
                raw = yaml.safe_load(fh)
            except yaml.YAMLError as exc:
                raise ValueError(f"Invalid config in {filename}:\n{exc}") from exc

        if raw is None:
            raise ValueError(f"Config file is empty: {path}")

        try:
            parsed[key] = model_cls.model_validate(raw)
        except ValidationError as exc:
            raise ValueError(f"Invalid config in {filename}:\n{exc}") from exc

        logger.debug("Loaded %s from %s", key, path)

    return AppConfig(
        firms=parsed["firms"],
        themes=parsed["themes"],
        policy=parsed["policy"],
        scoring=parsed["scoring"],
        sources=parsed["sources"],
    )
