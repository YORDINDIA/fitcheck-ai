"""The one rule for which addresses the server may call for a user."""

import ipaddress

# An IPv6 address in these ranges stands for the IPv4 address in its last 32
# bits: NAT64, and the old IPv4-compatible form.
_IPV4_IN_LAST_BITS = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("::/96"))
_SITE_LOCAL = ipaddress.ip_network("fec0::/10")


def is_public_address(address: str) -> bool:
    """True for a literal address on the public internet.

    ``is_global`` alone is not enough: it accepts multicast, reserved and old
    site-local ranges, and does not look at an IPv4 address inside an IPv6 one.
    Raises ValueError for text that is not an address.
    """
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if any(ip in network for network in _IPV4_IN_LAST_BITS):
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        else:
            ip = ip.ipv4_mapped or ip.sixtofour or ip
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip in _SITE_LOCAL)
