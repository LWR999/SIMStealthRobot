#!/usr/bin/env python
"""Manual pipeline trigger. Runs the full pipeline once and exits.

Usage:
  python scripts/run_once.py
  python scripts/run_once.py --demo       # Use mock data
  python scripts/run_once.py --mode precision
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# Allow running from project root without installing
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from dotenv import load_dotenv


def main() -> None:
    load_dotenv()

    parser = argparse.ArgumentParser(description="Run the SIMStealthRobot pipeline once")
    parser.add_argument("--demo", action="store_true", help="Use mock data (no live API calls)")
    parser.add_argument("--mode", choices=["precision", "balanced", "recall"], help="Override ranking mode")
    parser.add_argument("--config-dir", default="config", help="Path to config directory")
    args = parser.parse_args()

    from simstealth.config.loader import load_config
    from simstealth.persistence.database import init_db

    config = load_config(Path(args.config_dir))

    if args.demo:
        config.policy.demo_mode = True
        print("Demo mode enabled — using mock data")

    if args.mode:
        config.policy.report.ranking_mode = args.mode
        print(f"Ranking mode overridden to: {args.mode}")

    init_db()

    from simstealth.main import run_pipeline
    asyncio.run(run_pipeline(config))


if __name__ == "__main__":
    main()
