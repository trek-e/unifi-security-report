"""Tests for Post-Quantum Cryptography (PQC) TLS and SSH helpers."""

from __future__ import annotations

import ssl
from unittest.mock import MagicMock

import paramiko

from unifi_scanner.logs.ssh_collector import WarningHostKeyPolicy, _FingerprintVerifyPolicy
from unifi_scanner.utils.crypto import (
    PQC_SSH_DISABLED_ALGORITHMS,
    PQC_TLS_GROUPS,
    create_pqc_ssl_context,
    format_sha256_fingerprint,
    get_pqc_capabilities,
)


class TestPQCCrypto:
    """Tests for PQC TLS contexts, SSH policies, and SHA-256 fingerprints."""

    def test_create_pqc_ssl_context_verified_and_unverified(self) -> None:
        ctx_verified = create_pqc_ssl_context(verify=True)
        assert ctx_verified.minimum_version == ssl.TLSVersion.TLSv1_2
        assert ctx_verified.verify_mode == ssl.CERT_REQUIRED
        assert ctx_verified.check_hostname is True

        ctx_unverified = create_pqc_ssl_context(verify=False)
        assert ctx_unverified.minimum_version == ssl.TLSVersion.TLSv1_2
        assert ctx_unverified.verify_mode == ssl.CERT_NONE
        assert ctx_unverified.check_hostname is False
        assert "X25519MLKEM768" in PQC_TLS_GROUPS

    def test_ssh_disabled_algorithms_blocks_legacy_weak_crypto(self) -> None:
        assert "diffie-hellman-group1-sha1" in PQC_SSH_DISABLED_ALGORITHMS["kex"]
        assert "diffie-hellman-group14-sha1" in PQC_SSH_DISABLED_ALGORITHMS["kex"]
        assert "3des-cbc" in PQC_SSH_DISABLED_ALGORITHMS["ciphers"]
        assert "aes128-cbc" in PQC_SSH_DISABLED_ALGORITHMS["ciphers"]
        assert "ssh-dss" in PQC_SSH_DISABLED_ALGORITHMS["keys"]

    def test_format_sha256_fingerprint_and_policies(self) -> None:
        key = paramiko.ECDSAKey.generate()
        fp = format_sha256_fingerprint(key)
        assert fp.startswith("SHA256:")
        assert not fp.endswith("=")

        # Strict SHA256 policy accepts matching key
        policy = _FingerprintVerifyPolicy(fp)
        policy.missing_host_key(MagicMock(), "192.168.0.1", key)

        # WarningHostKeyPolicy logs without raising
        warn_policy = WarningHostKeyPolicy()
        warn_policy.missing_host_key(MagicMock(), "192.168.0.1", key)

    def test_get_pqc_capabilities_structure(self) -> None:
        caps = get_pqc_capabilities()
        assert "openssl_version" in caps
        assert isinstance(caps["tls_pqc_mlkem_supported"], bool)
        assert "paramiko_version" in caps
        assert isinstance(caps["ssh_pqc_kex_algorithms"], list)
        assert isinstance(caps["ssh_pqc_supported"], bool)
