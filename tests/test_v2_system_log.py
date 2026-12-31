"""Tests for UniFi Network v2 system-log/all API client and collector."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from unifi_scanner.api.client import UnifiClient
from unifi_scanner.api.exceptions import UnifiAPIError
from unifi_scanner.config import UnifiSettings
from unifi_scanner.logs.api_collector import APILogCollector
from unifi_scanner.logs.collector import LogCollector
from unifi_scanner.models import DeviceType, LogSource


def _make_response(payload: dict) -> MagicMock:
    resp = MagicMock()
    resp.json.return_value = payload
    resp.text = "{}"
    return resp


class TestV2SystemLogClientAndCollector:
    """Tests for UnifiClient.get_system_logs and APILogCollector v2 fallback."""

    def test_get_system_logs_paginates_across_pages(self) -> None:
        settings = UnifiSettings(host="192.168.0.1", username="admin", password="secret")
        client = UnifiClient(settings)
        client._client = MagicMock()
        client._authenticated = True
        client.device_type = DeviceType.UDM_PRO

        page0 = _make_response(
            {
                "data": [{"id": "1", "key": "AP_CHANGED_CHANNELS"}],
                "page_number": 0,
                "total_page_count": 2,
            }
        )
        page1 = _make_response(
            {
                "data": [{"id": "2", "key": "ISP_HIGH_LATENCY_2"}],
                "page_number": 1,
                "total_page_count": 2,
            }
        )
        client._request = MagicMock(side_effect=[page0, page1])  # type: ignore[method-assign]

        rows = client.get_system_logs(
            site="default",
            start=1000,
            end=2000,
            categories=["UNIFI_DEVICES"],
            page_size=1,
        )
        assert len(rows) == 2
        assert [r["id"] for r in rows] == ["1", "2"]
        assert client._request.call_count == 2

    def test_api_collector_uses_v2_system_log_on_legacy_404_400_and_skips_ssh(self) -> None:
        mock_client = MagicMock()
        mock_client.device_type = DeviceType.UDM_PRO
        mock_client.get_events.side_effect = UnifiAPIError(
            "Endpoint not found: /proxy/network/api/s/default/stat/event"
        )
        mock_client.get_alarms.side_effect = UnifiAPIError("API error: 400 - api.err.InvalidObject")
        mock_client.get_ips_events.side_effect = UnifiAPIError(
            "Endpoint not found: /proxy/network/api/s/default/stat/ips/event"
        )

        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

        def _fake_v2(site, start=None, end=None, categories=None, **kwargs):
            if categories == ["SECURITY"]:
                return [
                    {
                        "id": "sec-1",
                        "key": "THREAT_BLOCKED_V3",
                        "timestamp": now_ms,
                        "severity": "HIGH",
                        "parameters": {
                            "SRC_IP": {"id": "185.12.59.118", "name": "185.12.59.118"},
                            "DST_IP": {"id": "192.168.0.26", "name": "192.168.0.26"},
                            "DEVICE": {"name": "Dream Machine Pro", "model": "UDM-Pro"},
                        },
                    }
                ]
            return [
                {
                    "id": "ch-1",
                    "key": "AP_CHANGED_CHANNELS",
                    "timestamp": now_ms,
                    "severity": "LOW",
                    "category": "UNIFI_DEVICES",
                    "parameters": {
                        "DEVICE": {"id": "f4:e2:c6:bb:59:c9", "name": "ToyLoft-IW-4P"},
                        "PREVIOUS_CHANNEL": {"id": "1", "name": "1", "radio_band": "ng"},
                        "CHANNEL": {"id": "6", "name": "6", "radio_band": "ng"},
                    },
                }
            ]

        mock_client.get_system_logs.side_effect = _fake_v2

        api_collector = APILogCollector(client=mock_client, site="default")
        entries = api_collector.collect()

        assert api_collector.v2_system_log_succeeded is True
        assert len(entries) == 1
        assert entries[0].source == LogSource.API
        assert entries[0].event_type == "AP_CHANGED_CHANNELS"
        assert entries[0].raw_data["channel_from"] == "1"
        assert entries[0].raw_data["channel_to"] == "6"

        assert len(api_collector.raw_ips_events) == 1
        assert api_collector.raw_ips_events[0]["_source"] == "v2_system_log"
        assert api_collector.raw_ips_events[0]["src_ip"] == "185.12.59.118"

        settings = UnifiSettings(
            host="192.168.0.1",
            username="admin",
            password="secret",
            ssh_enabled=True,
        )
        log_collector = LogCollector(client=mock_client, settings=settings, site="default")
        log_collector._collect_via_ssh = MagicMock()  # type: ignore[method-assign]
        merged = log_collector.collect()
        assert len(merged) == 1
        assert log_collector.v2_system_log_succeeded is True
        log_collector._collect_via_ssh.assert_not_called()
