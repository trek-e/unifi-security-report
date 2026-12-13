"""Tests for official UniFi Network Integration API v11.0.104 client."""

from unittest.mock import MagicMock

import httpx
import pytest

from unifi_scanner.api.exceptions import (
    AuthenticationError,
    MultipleSitesError,
    RateLimitError,
    SiteNotFoundError,
    UnifiAPIError,
)
from unifi_scanner.api.integration_client import UnifiIntegrationClient
from unifi_scanner.config import UnifiSettings


def _make_response(status_code: int, payload: object, headers: dict | None = None) -> MagicMock:
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    resp.reason_phrase = "Error" if status_code >= 400 else "OK"
    resp.json.return_value = payload
    resp.headers = headers or {}
    return resp


class TestIntegrationClientURLs:
    """Tests for local vs Cloud Connector URL construction."""

    def test_local_console_url(self):
        settings = UnifiSettings(host="192.168.1.1", api_key="test-key", api_mode="integration")
        client = UnifiIntegrationClient(settings)
        assert client.base_url == "https://192.168.1.1:443/proxy/network/integration"
        assert client.is_cloud_connector is False

    def test_cloud_connector_url(self):
        settings = UnifiSettings(
            console_id="console-abc-123",
            api_key="test-key",
            api_mode="integration",
        )
        client = UnifiIntegrationClient(settings)
        assert (
            client.base_url
            == "https://api.ui.com/v1/connector/consoles/console-abc-123/proxy/network/integration"
        )
        assert client.is_cloud_connector is True

    def test_missing_api_key_raises(self):
        settings = UnifiSettings(host="192.168.1.1", username="admin")
        with pytest.raises(AuthenticationError):
            UnifiIntegrationClient(settings)


class TestIntegrationClientEndpoints:
    """Tests for v11.0.104 endpoints, pagination, and error handling."""

    @pytest.fixture
    def client(self):
        settings = UnifiSettings(
            host="192.168.1.1",
            api_key="my-secret-api-key",
            api_mode="integration",
            verify_ssl=False,
        )
        ic = UnifiIntegrationClient(settings)
        ic._client = MagicMock(spec=httpx.Client)
        return ic

    def test_application_info_and_version(self, client):
        client._client.request.return_value = _make_response(
            200, {"applicationVersion": "11.0.104"}
        )
        assert client.get_application_version() == "11.0.104"
        assert client.get_major_version() == 11

    def test_pagination_collects_all_pages(self, client):
        page1 = {
            "offset": 0,
            "limit": 2,
            "count": 2,
            "totalCount": 3,
            "data": [{"id": "d1"}, {"id": "d2"}],
        }
        page2 = {
            "offset": 2,
            "limit": 2,
            "count": 1,
            "totalCount": 3,
            "data": [{"id": "d3"}],
        }
        client._client.request.side_effect = [
            _make_response(200, page1),
            _make_response(200, page2),
        ]

        devices = client._paginate("/v1/sites/site-1/devices", limit=2, filter_expr="state.eq('ONLINE')")
        assert [d["id"] for d in devices] == ["d1", "d2", "d3"]
        assert client._client.request.call_count == 2
        first_params = client._client.request.call_args_list[0][1]["params"]
        assert first_params["filter"] == "state.eq('ONLINE')"

    def test_select_site_matches_internal_reference_or_name(self, client):
        client._client.request.return_value = _make_response(
            200,
            {
                "offset": 0,
                "limit": 200,
                "count": 2,
                "totalCount": 2,
                "data": [
                    {"id": "uuid-1", "internalReference": "default", "name": "Home"},
                    {"id": "uuid-2", "internalReference": "lab", "name": "Lab"},
                ],
            },
        )
        selected = client.select_site("Home")
        assert selected["id"] == "uuid-1"

        with pytest.raises(SiteNotFoundError):
            client.select_site("nonexistent")

    def test_select_site_multiple_without_name_raises(self, client):
        client._client.request.return_value = _make_response(
            200,
            {
                "offset": 0,
                "limit": 200,
                "count": 2,
                "totalCount": 2,
                "data": [
                    {"id": "uuid-1", "internalReference": "default", "name": "Home"},
                    {"id": "uuid-2", "internalReference": "lab", "name": "Lab"},
                ],
            },
        )
        with pytest.raises(MultipleSitesError):
            client.select_site(None)

    def test_error_handling_auth_and_rate_limit(self, client):
        client._client.request.return_value = _make_response(
            401,
            {
                "code": "api.authentication.invalid-key",
                "message": "Invalid API Key",
                "requestId": "req-123",
            },
        )
        with pytest.raises(AuthenticationError, match="req-123"):
            client.get_application_info()

        client._client.request.return_value = _make_response(
            429,
            {"code": "api.rate-limit", "message": "Too many requests"},
            headers={"Retry-After": "12"},
        )
        with pytest.raises(RateLimitError) as exc_info:
            client.get_sites()
        assert exc_info.value.retry_after == 12.0

        client._client.request.return_value = _make_response(
            500,
            {"code": "api.internal", "message": "Boom", "requestId": "req-500"},
        )
        with pytest.raises(UnifiAPIError, match="req-500"):
            client.get_pending_devices()

    def test_v11_read_endpoints_route_correctly(self, client):
        client._client.request.return_value = _make_response(
            200, {"offset": 0, "limit": 200, "count": 0, "totalCount": 0, "data": []}
        )
        client.get_clients("s1")
        client.get_firewall_zones("s1")
        client.get_firewall_policies("s1")
        client.get_networks("s1")
        client.get_wifi_broadcasts("s1")
        client.get_acl_rules("s1")
        client.get_dns_policies("s1")
        client.get_traffic_matching_lists("s1")
        client.get_switching_lags("s1")
        client.get_switching_mc_lag_domains("s1")
        client.get_switching_switch_stacks("s1")
        client.get_wans("s1")
        client.get_vpn_servers("s1")
        client.get_vpn_tunnels("s1")

        urls = [c[0][1] for c in client._client.request.call_args_list]
        assert any(u.endswith("/v1/sites/s1/firewall/policies") for u in urls)
        assert any(u.endswith("/v1/sites/s1/switching/mc-lag-domains") for u in urls)
        assert any(u.endswith("/v1/sites/s1/traffic-matching-lists") for u in urls)
