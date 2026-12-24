"""Address parsing and allowlist checks for inbound requests."""

from __future__ import annotations

import ipaddress
import re
from functools import lru_cache

_ADDRESS_WITH_PORT = re.compile(
    r"\[(?P<v6>[0-9A-Fa-f:.]+)\](?::[0-9]{1,5})?|(?P<v4>[0-9.]+):[0-9]{1,5}"
)


def parse_ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Read one address in the forms that proxies and dual-stack sockets report.

    ``::ffff:10.0.0.5`` is the IPv4 address ``10.0.0.5``, and a port after the address
    (``10.0.0.5:51234`` or ``[2001:db8::1]:51234``) is dropped.
    """
    with_port = _ADDRESS_WITH_PORT.fullmatch(value.strip())
    text = (with_port["v6"] or with_port["v4"]) if with_port else value.strip()
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


@lru_cache(maxsize=32)
def _parse_allowlist(allowlist: str) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """Expand host or CIDR entries into networks once per configured allowlist string."""
    # ip_network also accepts a single address and turns it into a /32 or /128 network.
    return [
        ipaddress.ip_network(s.strip(), strict=False) for s in allowlist.split(",") if s.strip()
    ]


def ip_allowed(ip: str, allowlist: str) -> bool:
    """Return whether an IP is allowed by a comma-separated IP/CIDR list.

    An empty allowlist is intentionally permissive so local development can
    run without network-specific configuration; outside simulation mode,
    startup rejects an empty list, and in every mode it rejects invalid entries.
    """
    if not allowlist.strip():
        return True
    address = parse_ip(ip)
    if address is None:
        return False
    try:
        return any(address in network for network in _parse_allowlist(allowlist))
    except ValueError:
        return False
