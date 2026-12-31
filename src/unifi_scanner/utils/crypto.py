"""Post-Quantum Cryptography (PQC) utilities for TLS and SSH connections.

Configures OpenSSL 3.5+ hybrid ML-KEM key exchange groups (X25519MLKEM768)
for TLS 1.3/1.2 connections and enforces modern SSH key exchange / cipher
policies (supporting Paramiko 5+ mlkem768x25519-sha256).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import ssl
from typing import Any

import paramiko  # type: ignore[import-untyped]

# Preferred TLS key exchange groups: NIST FIPS 203 ML-KEM hybrids first,
# with classical ECDHE fallbacks for older servers.
PQC_TLS_GROUPS = (
    "X25519MLKEM768:SecP256r1MLKEM768:SecP384r1MLKEM1024:X25519:secp256r1:secp384r1"
)

# Hybrid post-quantum SSH key exchange algorithms recognized in OpenSSH/Paramiko.
PQC_SSH_KEX_NAMES: tuple[str, ...] = (
    "mlkem768x25519-sha256",
    "sntrup761x25519-sha512",
    "sntrup761x25519-sha512@openssh.com",
)

# Legacy/weak SSH algorithms disabled on all outbound SSH connections.
PQC_SSH_DISABLED_ALGORITHMS: dict[str, list[str]] = {
    "kex": [
        "diffie-hellman-group1-sha1",
        "diffie-hellman-group14-sha1",
        "diffie-hellman-group-exchange-sha1",
    ],
    "ciphers": [
        "3des-cbc",
        "aes128-cbc",
        "aes192-cbc",
        "aes256-cbc",
    ],
    "keys": ["ssh-dss"],
    "pubkeys": ["ssh-dss"],
}


def create_pqc_ssl_context(verify: bool = True) -> ssl.SSLContext:
    """Create an SSLContext configured for TLS 1.2+ and hybrid ML-KEM PQC groups.

    Args:
        verify: Whether to verify peer certificates and hostnames.

    Returns:
        Configured ssl.SSLContext.
    """
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2

    if hasattr(ctx, "set_groups"):
        with contextlib.suppress(ssl.SSLError, ValueError, OSError):
            # Older OpenSSL builds (< 3.5) may not recognize ML-KEM group names.
            ctx.set_groups(PQC_TLS_GROUPS)

    if not verify:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

    return ctx


def format_sha256_fingerprint(key: Any) -> str:
    """Return OpenSSH-style SHA256:<base64> fingerprint for a Paramiko PKey."""
    digest = hashlib.sha256(key.asbytes()).digest()
    encoded = base64.b64encode(digest).decode("ascii").rstrip("=")
    return f"SHA256:{encoded}"


def get_pqc_capabilities() -> dict[str, Any]:
    """Inspect runtime OpenSSL and Paramiko post-quantum cryptography support."""
    openssl_info = getattr(ssl, "OPENSSL_VERSION_INFO", (0, 0, 0, 0, 0))
    tls_pqc_mlkem_supported = tuple(openssl_info[:2]) >= (3, 5)

    preferred_kex = tuple(getattr(paramiko.Transport, "_preferred_kex", ()))
    ssh_pqc_kex = [k for k in PQC_SSH_KEX_NAMES if k in preferred_kex]

    return {
        "openssl_version": ssl.OPENSSL_VERSION,
        "tls_pqc_mlkem_supported": tls_pqc_mlkem_supported,
        "paramiko_version": getattr(paramiko, "__version__", "unknown"),
        "ssh_pqc_kex_algorithms": ssh_pqc_kex,
        "ssh_pqc_supported": len(ssh_pqc_kex) > 0,
    }
