"""Render an email to its HTML and plain-text halves.

Every message is sent as both. A text/plain alternative is not a courtesy: it
is what screen readers, watch notifications, and the inbox preview line read,
and its absence is a strong spam signal.
"""

import logging
from functools import lru_cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from app.core.config import settings

log = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).parent / "templates"


@lru_cache
def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        # StrictUndefined: a missing variable should fail loudly in tests, not
        # ship an email with a blank where someone's name goes.
        undefined=StrictUndefined,
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def render(name: str, **context) -> tuple[str, str]:
    """Returns (html, text) for a template pair."""
    shared = {
        "settings_url": f"{settings.api_base_url}/settings",
        "app_url": "achivy://open",
        "reply_to": settings.email_reply_to or "",
        # Only preference-driven mail gets a settings link. Offering one on a
        # password reset implies the reset itself is something you opted into.
        "show_settings_link": False,
        **context,
    }
    html = _env().get_template(f"{name}.html.j2").render(**shared)

    text_env = Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        undefined=StrictUndefined,
        autoescape=False,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    text = text_env.get_template(f"{name}.txt.j2").render(**shared)
    return html, text.strip() + "\n"


def first_name(full_name: str) -> str:
    return (full_name or "there").strip().split(" ")[0]


def number(value: int) -> str:
    """1840 reads as a serial number; 1,840 reads as an amount."""
    return f"{value:,}"
