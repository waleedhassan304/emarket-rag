"""Application Default Credentials (ADC) environment guard.

Exports GOOGLE_APPLICATION_CREDENTIALS only when it names an existing, readable
file; otherwise removes it so ADC resolves via the metadata server (Workload
Identity). google.auth.default() treats the var as absolute — a missing file
raises DefaultCredentialsError instead of falling back. Idempotent; imports
nothing from Django so it is safe to call from settings at import time.
"""

import logging
import os

CREDENTIALS_ENV_VAR = "GOOGLE_APPLICATION_CREDENTIALS"

logger = logging.getLogger(__name__)


def _is_usable_key_file(path: str) -> bool:
    """True when path names an existing file the process can read."""
    return bool(path) and os.path.isfile(path) and os.access(path, os.R_OK)


def apply_adc_guard(candidate=None, log=None):
    """Normalise GOOGLE_APPLICATION_CREDENTIALS in os.environ.

    Returns the exported absolute path when a usable key file was found,
    otherwise None (the variable is removed from os.environ). Idempotent.
    """
    raw = os.environ.get(CREDENTIALS_ENV_VAR, "") if candidate is None else candidate
    path = str(raw or "").strip()

    if _is_usable_key_file(path):
        os.environ[CREDENTIALS_ENV_VAR] = path
        return path

    os.environ.pop(CREDENTIALS_ENV_VAR, None)
    (log or logger).warning(
        "%s is unset or not a readable file (%r); not exporting it so ADC "
        "falls back to the metadata server (Workload Identity).",
        CREDENTIALS_ENV_VAR,
        path,
    )
    return None
