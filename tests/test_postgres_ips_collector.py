"""Tests for UniFi Network 11+ PostgreSQL IPS collector and IPSEvent factory."""

import json
import socket
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from unifi_scanner.analysis.ips.models import IPSEvent
from unifi_scanner.logs.postgres_ips_collector import PostgresIPSCollector
from unifi_scanner.logs.ssh_collector import SSHCollectionError


class TestPostgresOutputParsing:
    """Tests for single-line row_to_json parsing."""

    def test_parses_valid_json_lines_with_embedded_braces(self):
        collector = PostgresIPSCollector(host="192.168.1.1", username="root")
        row1 = json.dumps(
            {
                "id": "1",
                "key": "THREAT_BLOCKED_V3",
                "timestamp": 1705084800000,
                "parameters": {"DEVICE": {"name": "Office {2F}"}, "SRC_IP": {"target_id": "1.2.3.4"}},
            }
        )
        row2 = json.dumps({"id": "2", "key": "THREAT_DETECTED", "timestamp": 1705084900000})
        output = f"{row1}\nnot-json-warning\n{row2}\n"

        rows = collector._parse_postgres_output(output)
        assert len(rows) == 2
        assert rows[0]["parameters"]["DEVICE"]["name"] == "Office {2F}"
        assert rows[1]["id"] == "2"

    def test_empty_output_returns_empty_list(self):
        collector = PostgresIPSCollector(host="192.168.1.1", username="root")
        assert collector._parse_postgres_output("   \n\n") == []


class TestPostgresNormalization:
    """Tests for _normalize_alert and IPSEvent.from_postgres_alert."""

    def test_normalizes_src_dst_client_and_json_string_parameters(self):
        collector = PostgresIPSCollector(host="192.168.1.1", username="root")
        row = {
            "id": "pg-row-1",
            "key": "THREAT_BLOCKED_V3",
            "timestamp": 1705084800000,
            "severity": "HIGH",
            "parameters": json.dumps(
                {
                    "SRC_IP": {"target_id": "45.33.32.156"},
                    "DST_CLIENT": {"ip": "192.168.1.50", "name": "NAS"},
                    "DEVICE": {"name": "UDM-Pro", "model": "UDMPRO"},
                    "SRC_PORT": 54321,
                    "DST_PORT": 443,
                    "PROTO": "TCP",
                }
            ),
        }

        alert = collector._normalize_alert(row)
        assert alert["src_ip"] == "45.33.32.156"
        assert alert["dest_ip"] == "192.168.1.50"
        assert alert["severity"] == 1
        assert alert["action"] == "blocked"
        assert alert["src_port"] == 54321
        assert alert["dest_port"] == 443
        assert alert["proto"] == "TCP"

        event = IPSEvent.from_postgres_alert(alert)
        assert event.is_blocked is True
        assert event.signature == "Blocked Threat from 45.33.32.156"
        assert event.category_friendly == "Blocked: 45.33.32.156 → 192.168.1.50"

    def test_normalizes_enriched_etpro_signature_and_detected_action(self):
        collector = PostgresIPSCollector(host="192.168.1.1", username="root")
        row = {
            "id": "pg-row-2",
            "key": "THREAT_DETECTED_V3",
            "timestamp": "2026-12-12T20:00:00Z",
            "parameters": {
                "SRC_IP": {"name": "185.220.101.1"},
                "DST_IP": {"name": "192.168.1.10"},
                "inner_alert": {
                    "signature": "ETPRO MALWARE Cobalt Strike Beacon",
                    "signature_id": 2850001,
                    "category": "A Network Trojan was detected",
                    "action": "allowed",
                    "severity": 1,
                },
            },
        }

        alert = collector._normalize_alert(row)
        event = IPSEvent.from_postgres_alert(alert)
        assert event.is_blocked is False
        assert event.is_cybersecure is True
        assert event.category_friendly == "Malware Activity"


class TestPostgresSQLAndSSH:
    """Tests for SQL generation, limit validation, fallback, and error handling."""

    def test_invalid_limit_raises_value_error(self):
        collector = PostgresIPSCollector(host="192.168.1.1", username="root")
        with pytest.raises(ValueError, match="limit must be >= 1"):
            collector.collect(limit=0)

    def test_build_sql_normalizes_naive_since_timestamp_to_utc(self):
        collector = PostgresIPSCollector(host="192.168.1.1", username="root")
        naive_dt = datetime(2026, 1, 15, 12, 0, 0)
        aware_dt = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
        assert collector._build_sql(naive_dt, 100) == collector._build_sql(aware_dt, 100)
        assert "timestamp >= 1768478400000" in collector._build_sql(aware_dt, 100)

    def test_missing_psql_returns_empty_list(self):
        collector = PostgresIPSCollector(host="192.168.1.1", username="root")
        mock_ssh = MagicMock()
        mock_stdout = MagicMock()
        mock_stderr = MagicMock()
        mock_stdout.read.return_value = b""
        mock_stderr.read.return_value = b"PSQL_NOT_FOUND\n"
        mock_stdout.channel.recv_exit_status.return_value = 127
        mock_ssh.exec_command.return_value = (MagicMock(), mock_stdout, mock_stderr)

        with patch.object(collector, "_connect", return_value=mock_ssh):
            assert collector.collect() == []
        mock_ssh.close.assert_called_once()

    def test_role_failure_falls_back_to_postgres_user(self):
        collector = PostgresIPSCollector(host="192.168.1.1", username="root")
        mock_ssh = MagicMock()

        stdout1, stderr1 = MagicMock(), MagicMock()
        stdout1.read.return_value = b""
        stderr1.read.return_value = b'psql: error: FATAL: role "unifi_network_admin" does not exist\n'
        stdout1.channel.recv_exit_status.return_value = 2

        row_json = json.dumps(
            {"id": "1", "key": "THREAT_BLOCKED_V3", "timestamp": 1705084800000, "parameters": {"SRC_IP": {"target_id": "9.9.9.9"}}}
        ).encode("utf-8")
        stdout2, stderr2 = MagicMock(), MagicMock()
        stdout2.read.return_value = row_json + b"\n"
        stderr2.read.return_value = b""
        stdout2.channel.recv_exit_status.return_value = 0

        mock_ssh.exec_command.side_effect = [
            (MagicMock(), stdout1, stderr1),
            (MagicMock(), stdout2, stderr2),
        ]

        with patch.object(collector, "_connect", return_value=mock_ssh):
            alerts = collector.collect()
        assert len(alerts) == 1
        assert alerts[0]["src_ip"] == "9.9.9.9"
        assert "-U postgres" in mock_ssh.exec_command.call_args_list[1][0][0]

    def test_timeout_raises_ssh_collection_error(self):
        collector = PostgresIPSCollector(host="192.168.1.1", username="root", timeout=5.0)
        mock_ssh = MagicMock()
        mock_stdout = MagicMock()
        mock_stdout.read.side_effect = socket.timeout("timed out")
        mock_ssh.exec_command.return_value = (MagicMock(), mock_stdout, MagicMock())

        with patch.object(collector, "_connect", return_value=mock_ssh), pytest.raises(
            SSHCollectionError, match="timed out"
        ):
            collector.collect()
