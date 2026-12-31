"""Tests for UniFi Network 11+ PostgreSQL system log collector and rules."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from unifi_scanner.analysis.engine import AnalysisEngine
from unifi_scanner.analysis.rules import get_default_registry
from unifi_scanner.logs.postgres_system_collector import PostgresSystemLogCollector
from unifi_scanner.models.enums import Category, LogSource, Severity


class TestPostgresSystemLogCollector:
    """Tests for PostgresSystemLogCollector SQL, parsing, and rule integration."""

    def test_invalid_limit_raises_value_error(self) -> None:
        collector = PostgresSystemLogCollector(host="192.168.0.1", username="root")
        with pytest.raises(ValueError, match="limit must be >= 1"):
            collector.collect_entries(limit=0)

    def test_build_system_sql_filters_operational_keys_and_since(self) -> None:
        collector = PostgresSystemLogCollector(host="192.168.0.1", username="root")
        since = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)
        sql = collector._build_system_sql(since, 500)
        assert "DEVICE_UNREACHABLE" in sql
        assert "NEGOTIATED_LOW_UPLINK_PORT_SPEED" in sql
        assert "THREAT%" not in sql
        assert f"timestamp >= {int(since.timestamp() * 1000)}" in sql
        assert "LIMIT 500" in sql

    def test_collect_entries_and_analyze_real_unifi11_events(self) -> None:
        collector = PostgresSystemLogCollector(host="192.168.0.1", username="root")

        rows = [
            {
                "id": "1",
                "key": "DEVICE_UNREACHABLE",
                "timestamp": 1797376221891,
                "severity": None,
                "parameters": {
                    "DEVICE": {"name": "Living Room", "target_id": "e4:38:83:45:a8:8d"},
                    "UPLINK": {"name": "End of the Line Club", "port": "4"},
                },
            },
            {
                "id": "2",
                "key": "NEGOTIATED_LOW_UPLINK_PORT_SPEED",
                "timestamp": 1796287674118,
                "severity": None,
                "parameters": {
                    "DEVICE": {"name": "End of the Line Club", "target_id": "80:2a:a8:9c:74:58"},
                    "CONNECTED_DEVICE": {"name": "Living Room", "target_id": "e4:38:83:45:a8:8d"},
                    "DEVICE_WITH_PORT": {"name": "End of the Line Club Port 4"},
                },
            },
            {
                "id": "3",
                "key": "POWER_SUPERVISOR_POWER_CYCLE_TRIGGERED_DEVICE",
                "timestamp": 1797467070191,
                "severity": None,
                "parameters": {
                    "DEVICE": {"name": "Living Room", "target_id": "e4:38:83:45:a8:8d"},
                    "DEVICE_POWER": {"name": "End of the Line Club"},
                    "PORT": {"name": "Port 4"},
                },
            },
            {
                "id": "4",
                "key": "DEVICE_RECONNECTED",
                "timestamp": 1797548126975,
                "severity": None,
                "parameters": {
                    "DEVICE": {"name": "Living Room", "target_id": "e4:38:83:45:a8:8d"},
                    "DURATION": {"name": "1d 23h", "target_id": "172147"},
                },
            },
            {
                "id": "5",
                "key": "AP_DETECTED_RADAR_V2",
                "timestamp": 1797548200000,
                "severity": None,
                "parameters": {"DEVICE": {"name": "Office-IW-4P", "target_id": "aa:bb:cc:dd:ee:ff"}},
            },
            {
                "id": "6",
                "key": "ISP_HIGH_LATENCY_2",
                "timestamp": 1797548300000,
                "severity": None,
                "parameters": {"DEVICE": {"name": "Dream Machine Pro", "target_id": "d8:b3:70:37:80:59"}},
            },
        ]

        mock_ssh = MagicMock()
        mock_stdout = MagicMock()
        mock_stderr = MagicMock()
        mock_stdout.read.return_value = (
            "\n".join(json.dumps(r) for r in rows) + "\n"
        ).encode("utf-8")
        mock_stderr.read.return_value = b""
        mock_stdout.channel.recv_exit_status.return_value = 0
        mock_ssh.exec_command.return_value = (MagicMock(), mock_stdout, mock_stderr)

        with patch.object(collector, "_connect", return_value=mock_ssh):
            entries = collector.collect_entries()

        assert len(entries) == 6
        assert all(e.source == LogSource.SSH for e in entries)
        assert entries[1].device_name == "Living Room"
        assert entries[1].device_mac == "e4:38:83:45:a8:8d"
        assert "End of the Line Club Port 4" in entries[1].message

        engine = AnalysisEngine(registry=get_default_registry())
        findings = engine.analyze(entries)
        assert len(engine.unknown_event_types) == 0
        assert len(findings) == 6

        by_rule = {f.metadata.get("rule_name"): f for f in findings}
        assert by_rule["device_unreachable"].severity == Severity.SEVERE
        assert by_rule["device_unreachable"].category == Category.CONNECTIVITY
        assert by_rule["uplink_low_speed"].severity == Severity.MEDIUM
        assert by_rule["poe_auto_power_cycle"].severity == Severity.MEDIUM
        assert by_rule["device_reconnected"].severity == Severity.LOW
        assert "1d 23h" in by_rule["device_reconnected"].description
        assert by_rule["dfs_radar_detected"].severity == Severity.MEDIUM
        assert by_rule["isp_degradation"].severity == Severity.MEDIUM
        assert by_rule["isp_degradation"].category == Category.PERFORMANCE

    def test_normalizes_rich_v11_events_without_unknown_placeholders(self) -> None:
        collector = PostgresSystemLogCollector(host="192.168.0.1", username="root")
        rows = [
            {
                "id": "ch-1",
                "key": "AP_CHANGED_CHANNELS",
                "timestamp": 1798704250162,
                "severity": "LOW",
                "parameters": {
                    "DEVICE": {"name": "ToyLoft-IW-4P", "target_id": "f4:e2:c6:bb:59:c9"},
                    "PREVIOUS_CHANNEL": {"name": "1", "target_id": "1", "radio_band": "ng"},
                    "CHANNEL": {"name": "6", "target_id": "6", "radio_band": "ng"},
                },
            },
            {
                "id": "rad-1",
                "key": "AP_DETECTED_RADAR_V2",
                "timestamp": 1798704300000,
                "severity": "MEDIUM",
                "parameters": {
                    "DEVICE": {"name": "Office-IW-4P", "target_id": "f4:e2:c6:bb:37:ed"},
                    "CHANNEL": {"name": "128"},
                    "FREQUENCY": {"name": "5 GHz"},
                },
            },
            {
                "id": "isp-1",
                "key": "ISP_HIGH_LATENCY_2",
                "timestamp": 1798704400000,
                "severity": "MEDIUM",
                "parameters": {
                    "CONSOLE_NAME": {"name": "Dream Machine Pro"},
                    "WAN_ID": {"name": "WAN1"},
                    "ISP_NAME": {"name": "Ting Fiber"},
                    "LATENCY": {"name": "31"},
                    "PORT": {"name": "10"},
                },
            },
            {
                "id": "wan-1",
                "key": "NETWORK_WAN_RESTORED_2",
                "timestamp": 1798704500000,
                "severity": "LOW",
                "parameters": {
                    "CONSOLE_NAME": {"name": "Dream Machine Pro"},
                    "WAN_ID": {"name": "WAN1"},
                    "ISP_NAME": {"name": "Ting Fiber"},
                    "DURATION": {"name": "1m 21s"},
                },
            },
            {
                "id": "fw-1",
                "key": "FIRMWARE_UPDATED_V2",
                "timestamp": 1798704600000,
                "severity": "LOW",
                "parameters": {
                    "DEVICE": {"name": "Dream Machine Pro", "target_id": "d8:b3:70:37:80:59"},
                    "PREVIOUS_VERSION": {"name": "6.0.19"},
                    "VERSION": {"name": "6.1.13"},
                },
            },
            {
                "id": "net-1",
                "key": "NETWORK_UPDATED",
                "timestamp": 1798704700000,
                "severity": "MEDIUM",
                "parameters": {
                    "APPLICATION": {"name": "UniFi Network"},
                    "CONSOLE_NAME": {"name": "Dream Machine Pro"},
                    "PREVIOUS_VERSION": {"name": "11.1.65"},
                    "VERSION": {"name": "11.1.69"},
                },
            },
            {
                "id": "dl-1",
                "key": "DEVICE_UNREACHABLE_WITH_DOWNLINKS_V2",
                "timestamp": 1798704800000,
                "severity": "VERY_HIGH",
                "parameters": {
                    "DEVICE": {"name": "End of the Line Club", "target_id": "80:2a:a8:9c:74:58"},
                    "DEVICES": {"devices": [{"name": "Living Room"}, {"name": "Garage"}]},
                },
            },
        ]

        mock_ssh = MagicMock()
        mock_stdout = MagicMock()
        mock_stderr = MagicMock()
        mock_stdout.read.return_value = (
            "\n".join(json.dumps(r) for r in rows) + "\n"
        ).encode("utf-8")
        mock_stderr.read.return_value = b""
        mock_stdout.channel.recv_exit_status.return_value = 0
        mock_ssh.exec_command.return_value = (MagicMock(), mock_stdout, mock_stderr)

        with patch.object(collector, "_connect", return_value=mock_ssh):
            entries = collector.collect_entries()

        engine = AnalysisEngine(registry=get_default_registry())
        findings = engine.analyze(entries)
        assert len(engine.unknown_event_types) == 0
        assert len(findings) == 7

        by_rule = {f.metadata.get("rule_name"): f for f in findings}
        ch = by_rule["ap_channel_change_v11"]
        assert ch.severity == Severity.LOW
        assert ch.title == "[Wireless] AP ToyLoft-IW-4P changed channel from 1 to 6"
        assert "2.4 GHz" in ch.description
        assert "Unknown" not in ch.title
        assert "EVT_AP_ChannelChange" not in ch.description

        assert "Channel 128" in by_rule["dfs_radar_detected"].description
        assert "31 ms" in by_rule["isp_degradation"].description
        assert "Ting Fiber" in by_rule["isp_degradation"].description
        assert by_rule["gateway_wan_restored"].severity == Severity.LOW
        assert "1m 21s" in by_rule["gateway_wan_restored"].description
        assert "6.0.19 to 6.1.13" in by_rule["firmware_upgraded"].description
        assert "11.1.65 to 11.1.69" in by_rule["network_updated"].description
        assert "Living Room, Garage" in by_rule["device_unreachable"].description
