"""Single initialization entry for all Tushare calls.

The API token is intentionally read only from the environment and must never be
committed to source control.
"""

from __future__ import annotations

import os
from typing import Any

TUSHARE_HTTP_URL = "https://ttx.dailyfetch.top/"


class TushareConfigurationError(RuntimeError):
    """Raised when the optional Tushare client cannot be initialized safely."""


def create_tushare_client(api_token: str | None = None) -> Any:
    """Initialize the shared Pro client with the configured proxy endpoint."""
    token = (api_token or os.getenv("TUSHARE_API_TOKEN", "")).strip()
    if not token:
        raise TushareConfigurationError("TUSHARE_API_TOKEN is not configured")
    try:
        import tushare as ts
    except ImportError as exc:
        raise TushareConfigurationError("tushare package is not installed") from exc
    pro = ts.pro_api(token)
    pro._DataApi__http_url = os.getenv("TUSHARE_HTTP_URL", TUSHARE_HTTP_URL).strip()
    return pro


def fetch_pro_bar(pro: Any, **kwargs: Any) -> Any:
    """Call pro_bar with the initialized client, as required by the proxy API."""
    try:
        import tushare as ts
    except ImportError as exc:
        raise TushareConfigurationError("tushare package is not installed") from exc
    return ts.pro_bar(api=pro, **kwargs)
