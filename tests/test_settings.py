"""Settings coverage.

Three times now a variable has existed in .env but not on the Settings model,
so the code that read it raised AttributeError the first time it ran — twice in
a background job, once in an email. Extra keys are ignored by design, which is
exactly why nothing caught it. This test does.
"""

import re
from pathlib import Path

import pytest

from app.core.config import Settings

ROOT = Path(__file__).resolve().parent.parent
KEY = re.compile(r"^([A-Z][A-Z0-9_]*)=", re.M)


def keys_in(path: Path) -> set[str]:
    return set(KEY.findall(path.read_text()))


@pytest.mark.parametrize("filename", [".env.example", ".env.dev"])
def test_every_documented_variable_exists_on_the_settings_model(filename):
    declared = {name.upper() for name in Settings.model_fields}
    documented = keys_in(ROOT / filename)

    # Owned by other tools: uvicorn reads PORT, the Google client libraries
    # read their own two, and E2E_* belongs to the CI workflow.
    external = {
        "PORT",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "STORAGE_EMULATOR_HOST",
        "E2E_BASE_URL",
        "E2E_TEST_USER_EMAIL",
        "E2E_TEST_USER_PASSWORD",
    }
    missing = documented - declared - external

    assert not missing, (
        f"{filename} documents variables the Settings model does not declare: "
        f"{sorted(missing)}. Anything reading them raises AttributeError at runtime."
    )


def test_the_example_file_documents_every_setting():
    """The reverse direction: a setting nobody documented is one nobody can set."""
    declared = {name.upper() for name in Settings.model_fields}
    documented = keys_in(ROOT / ".env.example")

    undocumented = declared - documented
    assert not undocumented, f".env.example is missing: {sorted(undocumented)}"


def test_declared_defaults_are_safe():
    """The tests set APP_ENV and friends in the environment, so the defaults
    have to be read off the model rather than off an instance."""
    defaults = {name: field.default for name, field in Settings.model_fields.items()}

    assert defaults["app_env"] == "local"
    assert defaults["push_enabled"] is False
    assert defaults["ws_enabled"] is False
    assert defaults["email_sandbox_redirect"] == ""
    # A value here points the app at a local emulator that does not exist in
    # production, and every upload fails.
    assert defaults["gcs_api_endpoint"] == ""
