"""Log parsing modules for UniFi Scanner."""

from .api_collector import APICollectionError, APILogCollector
from .collector import LogCollectionError, LogCollector
from .mongo_ips_collector import MongoIPSCollector
from .parser import LogParser
from .postgres_ips_collector import PostgresIPSCollector
from .ssh_collector import SSHCollectionError, SSHLogCollector
from .ws_collector import WSCollectionError, WSLogCollector

__all__ = [
    # Main orchestrator
    "LogCollector",
    "LogCollectionError",
    # API collector
    "APILogCollector",
    "APICollectionError",
    # SSH collector
    "SSHLogCollector",
    "SSHCollectionError",
    # MongoDB / PostgreSQL IPS collectors
    "MongoIPSCollector",
    "PostgresIPSCollector",
    # WebSocket collector
    "WSLogCollector",
    "WSCollectionError",
    # Parser
    "LogParser",
]
