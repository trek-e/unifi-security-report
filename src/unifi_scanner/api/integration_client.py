"""Official UniFi Network Integration API (v11.0.104) client.

Supports both:
- Local Console access: https://{host}:{port}/proxy/network/integration/v1/...
- UniFi Cloud Connector: https://api.ui.com/v1/connector/consoles/{consoleId}/proxy/network/integration/v1/...

Authenticates via the `X-API-Key` header (Personal or Organization API Keys).
"""

from __future__ import annotations

import contextlib
from typing import Any

import httpx
import structlog

from unifi_scanner.config import UnifiSettings
from unifi_scanner.utils.crypto import create_pqc_ssl_context

from .exceptions import (
    AuthenticationError,
    MultipleSitesError,
    RateLimitError,
    SiteNotFoundError,
    UnifiAPIError,
)
from .exceptions import (
    ConnectionError as UnifiConnectionError,
)

logger = structlog.get_logger(__name__)

CLOUD_CONNECTOR_BASE = "https://api.ui.com/v1/connector/consoles"
CLOUD_CONNECTOR_MAX_TIMEOUT = 25.0
MAX_PAGE_LIMIT = 200


class UnifiIntegrationClient:
    """Client for the official UniFi Network Integration API v1 (v11.0.104+)."""

    def __init__(self, settings: UnifiSettings) -> None:
        if not settings.api_key or not settings.api_key.strip():
            raise AuthenticationError(
                message="UniFi Integration API key is required",
                hint="Set UNIFI_API_KEY from Settings -> API Keys (unifi.ui.com) or Local Integrations.",
            )

        self.settings = settings
        self._api_key = settings.api_key.strip()
        self._console_id = settings.console_id.strip() if settings.console_id else None
        self._client: httpx.Client | None = None
        self.base_url = self._build_base_url()

    def _build_base_url(self) -> str:
        """Build the integration API base URL for Cloud Connector or Local Console."""
        if self._console_id:
            return f"{CLOUD_CONNECTOR_BASE}/{self._console_id}/proxy/network/integration"
        port = self.settings.port or 443
        return f"https://{self.settings.host}:{port}/proxy/network/integration"

    @property
    def is_cloud_connector(self) -> bool:
        """Whether this client connects via the UniFi Cloud Connector proxy."""
        return bool(self._console_id)

    def connect(self) -> None:
        """Initialize the underlying HTTP client."""
        if self._client is not None:
            return
        verify_ssl = True if self.is_cloud_connector else self.settings.verify_ssl
        timeout = (
            min(float(self.settings.connect_timeout), CLOUD_CONNECTOR_MAX_TIMEOUT)
            if self.is_cloud_connector
            else float(self.settings.connect_timeout)
        )
        self._client = httpx.Client(
            verify=create_pqc_ssl_context(verify_ssl),
            timeout=timeout,
            headers={
                "X-API-Key": self._api_key,
                "Accept": "application/json",
            },
        )
        logger.info(
            "integration_client_initialized",
            base_url=self.base_url,
            cloud_connector=self.is_cloud_connector,
        )

    def disconnect(self) -> None:
        """Close the HTTP client."""
        if self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self) -> UnifiIntegrationClient:
        self.connect()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.disconnect()

    def _ensure_connected(self) -> httpx.Client:
        if self._client is None:
            raise RuntimeError("Integration client not connected. Call connect() first.")
        return self._client

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        """Execute an HTTP request against the official Integration API v1."""
        client = self._ensure_connected()
        url = f"{self.base_url}{path}"

        try:
            response = client.request(method, url, params=params, json=json_body)
        except httpx.RequestError as e:
            raise UnifiConnectionError(
                message=f"Integration API request failed: {e}",
            ) from e

        if response.status_code in (401, 403):
            err_msg, req_id = self._extract_error_details(response)
            raise AuthenticationError(
                message=f"Integration API authentication failed ({response.status_code}): {err_msg}",
                hint=(
                    "Verify UNIFI_API_KEY is valid and has permissions for this console"
                    + (f" (requestId={req_id})" if req_id else "")
                ),
            )

        if response.status_code == 429:
            retry_after: float | None = None
            raw_ra = response.headers.get("Retry-After")
            if raw_ra:
                with contextlib.suppress(ValueError):
                    retry_after = float(raw_ra)
            err_msg, _ = self._extract_error_details(response)
            raise RateLimitError(
                message=f"Integration API rate limit exceeded: {err_msg}",
                retry_after=retry_after,
            )

        if response.status_code >= 400:
            err_msg, req_id = self._extract_error_details(response)
            suffix = f" [requestId={req_id}]" if req_id else ""
            raise UnifiAPIError(
                message=f"Integration API error {response.status_code}: {err_msg}{suffix}",
            )

        try:
            return response.json()
        except Exception as e:
            raise UnifiAPIError(
                message=f"Invalid JSON from Integration API {path}: {e}",
            ) from e

    @staticmethod
    def _extract_error_details(response: httpx.Response) -> tuple[str, str | None]:
        """Parse official v11 Error Message schema."""
        try:
            payload = response.json()
            if isinstance(payload, dict):
                code = payload.get("code", "")
                msg = payload.get("message") or response.reason_phrase or "Unknown error"
                req_id = payload.get("requestId")
                full = f"{code}: {msg}" if code else str(msg)
                return full, str(req_id) if req_id else None
        except Exception:
            pass
        return response.reason_phrase or f"HTTP {response.status_code}", None

    def _paginate(
        self,
        path: str,
        *,
        limit: int = MAX_PAGE_LIMIT,
        filter_expr: str | None = None,
        extra_params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve all pages from a standard v1 paginated endpoint."""
        page_limit = max(1, min(int(limit), MAX_PAGE_LIMIT))
        offset = 0
        results: list[dict[str, Any]] = []

        while True:
            params: dict[str, Any] = {"offset": offset, "limit": page_limit}
            if filter_expr:
                params["filter"] = filter_expr
            if extra_params:
                params.update(extra_params)

            payload = self._request("GET", path, params=params)
            if isinstance(payload, dict):
                page_data = payload.get("data")
                if not isinstance(page_data, list):
                    break
                results.extend(page_data)
                total_count = payload.get("totalCount")
                offset += len(page_data)
                if not page_data or len(page_data) < page_limit:
                    break
                if isinstance(total_count, int) and offset >= total_count:
                    break
            elif isinstance(payload, list):
                results.extend(payload)
                break
            else:
                break

        return results

    # ------------------------------------------------------------------
    # Application Info & Sites
    # ------------------------------------------------------------------

    def get_application_info(self) -> dict[str, Any]:
        """GET /v1/info - Retrieve Network application info including version."""
        data = self._request("GET", "/v1/info")
        return data if isinstance(data, dict) else {}

    def get_application_version(self) -> str | None:
        """Return applicationVersion string from GET /v1/info, or None."""
        info = self.get_application_info()
        ver = info.get("applicationVersion")
        return str(ver) if ver else None

    def get_major_version(self) -> int | None:
        """Return major integer version (e.g., 11 for '11.0.104'), or None."""
        ver = self.get_application_version()
        if not ver:
            return None
        try:
            return int(ver.lstrip("vV").split(".")[0])
        except (ValueError, IndexError):
            return None

    def get_sites(self, filter_expr: str | None = None) -> list[dict[str, Any]]:
        """GET /v1/sites - List local sites managed by this Network application."""
        return self._paginate("/v1/sites", filter_expr=filter_expr)

    def select_site(self, site_name: str | None = None) -> dict[str, Any]:
        """Select a site dict by id, internalReference, or name."""
        sites = self.get_sites()
        if not sites:
            raise UnifiAPIError(message="No sites found via Integration API")

        if site_name:
            for site in sites:
                if site_name in (
                    site.get("id"),
                    site.get("internalReference"),
                    site.get("name"),
                ):
                    return site
            available = [
                str(s.get("internalReference") or s.get("name") or s.get("id"))
                for s in sites
            ]
            raise SiteNotFoundError(site_name=site_name, available_sites=available)

        if len(sites) == 1:
            return sites[0]

        available = [
            str(s.get("internalReference") or s.get("name") or s.get("id"))
            for s in sites
        ]
        raise MultipleSitesError(available_sites=available)

    # ------------------------------------------------------------------
    # Devices & Clients
    # ------------------------------------------------------------------

    def get_pending_devices(self, filter_expr: str | None = None) -> list[dict[str, Any]]:
        """GET /v1/pending-devices - List devices pending adoption."""
        return self._paginate("/v1/pending-devices", filter_expr=filter_expr)

    def get_devices(
        self, site_id: str, filter_expr: str | None = None
    ) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/devices - List adopted devices."""
        return self._paginate(f"/v1/sites/{site_id}/devices", filter_expr=filter_expr)

    def get_device_details(self, site_id: str, device_id: str) -> dict[str, Any]:
        """GET /v1/sites/{siteId}/devices/{deviceId} - Detailed adopted device info."""
        data = self._request("GET", f"/v1/sites/{site_id}/devices/{device_id}")
        return data if isinstance(data, dict) else {}

    def get_device_statistics(self, site_id: str, device_id: str) -> dict[str, Any]:
        """GET /v1/sites/{siteId}/devices/{deviceId}/statistics/latest."""
        data = self._request(
            "GET", f"/v1/sites/{site_id}/devices/{device_id}/statistics/latest"
        )
        return data if isinstance(data, dict) else {}

    def get_clients(
        self, site_id: str, filter_expr: str | None = None
    ) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/clients - List connected clients."""
        return self._paginate(f"/v1/sites/{site_id}/clients", filter_expr=filter_expr)

    def get_client_details(self, site_id: str, client_id: str) -> dict[str, Any]:
        """GET /v1/sites/{siteId}/clients/{clientId} - Connected client details."""
        data = self._request("GET", f"/v1/sites/{site_id}/clients/{client_id}")
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------------
    # Firewall, Networks, WiFi, ACL, DNS, Switching & Supporting
    # ------------------------------------------------------------------

    def get_firewall_zones(
        self, site_id: str, filter_expr: str | None = None
    ) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/firewall/zones."""
        return self._paginate(f"/v1/sites/{site_id}/firewall/zones", filter_expr=filter_expr)

    def get_firewall_policies(
        self, site_id: str, filter_expr: str | None = None
    ) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/firewall/policies."""
        return self._paginate(
            f"/v1/sites/{site_id}/firewall/policies", filter_expr=filter_expr
        )

    def get_networks(
        self, site_id: str, filter_expr: str | None = None
    ) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/networks."""
        return self._paginate(f"/v1/sites/{site_id}/networks", filter_expr=filter_expr)

    def get_wifi_broadcasts(
        self, site_id: str, filter_expr: str | None = None
    ) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/wifi/broadcasts."""
        return self._paginate(
            f"/v1/sites/{site_id}/wifi/broadcasts", filter_expr=filter_expr
        )

    def get_acl_rules(
        self, site_id: str, filter_expr: str | None = None
    ) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/acl-rules."""
        return self._paginate(f"/v1/sites/{site_id}/acl-rules", filter_expr=filter_expr)

    def get_dns_policies(
        self, site_id: str, filter_expr: str | None = None
    ) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/dns/policies."""
        return self._paginate(f"/v1/sites/{site_id}/dns/policies", filter_expr=filter_expr)

    def get_traffic_matching_lists(
        self, site_id: str, filter_expr: str | None = None
    ) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/traffic-matching-lists."""
        return self._paginate(
            f"/v1/sites/{site_id}/traffic-matching-lists", filter_expr=filter_expr
        )

    def get_switching_lags(self, site_id: str) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/switching/lags."""
        return self._paginate(f"/v1/sites/{site_id}/switching/lags")

    def get_switching_mc_lag_domains(self, site_id: str) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/switching/mc-lag-domains."""
        return self._paginate(f"/v1/sites/{site_id}/switching/mc-lag-domains")

    def get_switching_switch_stacks(self, site_id: str) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/switching/switch-stacks."""
        return self._paginate(f"/v1/sites/{site_id}/switching/switch-stacks")

    def get_wans(self, site_id: str) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/wans."""
        return self._paginate(f"/v1/sites/{site_id}/wans")

    def get_vpn_servers(self, site_id: str) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/vpn/servers."""
        return self._paginate(f"/v1/sites/{site_id}/vpn/servers")

    def get_vpn_tunnels(self, site_id: str) -> list[dict[str, Any]]:
        """GET /v1/sites/{siteId}/vpn/site-to-site-tunnels."""
        return self._paginate(f"/v1/sites/{site_id}/vpn/site-to-site-tunnels")
