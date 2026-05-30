"""HTML report renderer using Jinja2."""
from __future__ import annotations

import os
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from simstealth.alerting.immediate_alerts import AlertEvent
from simstealth.reporting.builder import ReportContext

_TEMPLATES_DIR = Path(__file__).parent / "templates"


def _get_env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(_TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "j2"]),
    )


def render_report(context: ReportContext) -> str:
    env = _get_env()
    template = env.get_template("report.html.j2")
    return template.render(ctx=context)


def render_alert(alert: AlertEvent) -> str:
    env = _get_env()
    template = env.get_template("alert.html.j2")
    return template.render(alert=alert)
