"""Verify the documented loopback-only destination for backup drills."""
from __future__ import annotations

from pymongo.uri_parser import parse_uri


_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def validate_test_uri(test_uri: str, production_uri: str = "") -> None:
    if not test_uri:
        raise ValueError("JOBINTEL_TEST_MONGODB_URI is required")
    if production_uri and test_uri.strip() == production_uri.strip():
        raise ValueError("test and production MongoDB URIs must differ")
    if not test_uri.startswith("mongodb://"):
        raise ValueError("JOBINTEL_TEST_MONGODB_URI must use a direct loopback MongoDB address")
    try:
        nodes = parse_uri(test_uri).get("nodelist", [])
    except Exception as exc:
        raise ValueError("JOBINTEL_TEST_MONGODB_URI is invalid") from exc
    if len(nodes) != 1 or str(nodes[0][0]).casefold() not in _LOOPBACK_HOSTS:
        raise ValueError("JOBINTEL_TEST_MONGODB_URI must contain one loopback host")


def require_test_replica_set(store) -> None:
    if store.client.admin.command("hello").get("setName") != "rs0":
        raise ValueError("test MongoDB must report replica set rs0")
