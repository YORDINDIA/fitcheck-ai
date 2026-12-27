"""A web address someone gives us never makes the server call its own network."""

import asyncio
import ipaddress
import socket
from unittest.mock import patch

import httpcore
import httpx
import pytest
from hypothesis import given, strategies as st

from app.core.exceptions import SocialImportError
from app.services import social_scraper_service as scraper
from app.services.gemini_provider import _is_safe_remote_url
from app.utils.net import is_public_address

INTERNAL = [
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16",
    "224.0.0.0/4", "240.0.0.0/4",
]
internal_v4 = st.sampled_from(INTERNAL).flatmap(lambda net: st.ip_addresses(network=net))
# 100::/8 and 4000::/3 are reserved, fec0::/10 is the old site-local range.
INTERNAL_V6 = ["fc00::/7", "fe80::/10", "fec0::/10", "::/128", "::1/128", "100::/8", "4000::/3", "ff00::/8"]
internal_v6 = st.sampled_from(INTERNAL_V6).flatmap(lambda net: st.ip_addresses(network=net))
public_v4 = st.ip_addresses(v=4).filter(lambda ip: not any(ip in ipaddress.ip_network(net) for net in INTERNAL) and ip.is_global)


def in_ipv6(address):
    """The IPv6 addresses that carry one IPv4 address: mapped, compatible, NAT64, 6to4."""
    low, high = int(address) & 0xFFFF, int(address) >> 16
    return [f"{prefix}{high:x}:{low:x}" for prefix in ("::ffff:", "::", "64:ff9b::")] + [f"2002:{high:x}:{low:x}::1"]


def spellings(address):
    """The ways a resolver, or httpx before it, accepts one IPv4 address."""
    number, last = int(address), int(address) & 0xFFFFFF
    first = number >> 24
    return [
        str(address),
        f"{address}.",
        str(number),
        hex(number),
        f"{first}.{last}",
        f"0{first:o}.{last}",
        *(str(address).replace(".", dot) for dot in "\u3002\uff0e\uff61"),
        f"[::ffff:{address}]",
        f"[::{address}]",
        f"[64:ff9b::{address}]",
        *(f"[{ip}]" for ip in in_ipv6(address)),
    ]


@given(address=internal_v4, port=st.sampled_from(["", ":80", ":8080"]))
def test_no_spelling_of_an_internal_address_is_fetched(address, port):
    fetched = [host for host in spellings(address) if _is_safe_remote_url(f"http://{host}{port}/latest/meta-data/")]
    assert fetched == []


@given(address=internal_v6)
def test_no_internal_ipv6_address_is_fetched(address):
    assert not _is_safe_remote_url(f"http://[{address}]/x.png")
    assert not is_public_address(str(address))


@given(address=public_v4)
def test_a_public_address_is_public_in_every_form(address):
    assert all(is_public_address(ip) for ip in [str(address), *in_ipv6(address)])
    assert all(_is_safe_remote_url(f"http://{host}/x.png") for host in spellings(address))


@pytest.mark.parametrize("url", ["http://[::1/x", "http://exa\x00mple.com/", "http://\uff11\uff12\uff17.0.0.1/", "http:///x.png", "//1.1.1.1/x"])
def test_a_url_that_httpx_cannot_fetch_is_refused(url):
    assert not _is_safe_remote_url(url)


@pytest.mark.parametrize("host", ["localhost", "localhost.", "LOCALHOST", "metadata.google.internal.", "printer.local."])
def test_an_internal_name_is_refused_with_and_without_the_root_dot(host):
    assert not _is_safe_remote_url(f"http://{host}/x.png")


public = st.sampled_from(["1.1.1.1", "8.8.8.8", "2606:4700::1111"])
answers = st.lists(st.one_of(public, internal_v4.map(str), internal_v6.map(str), internal_v4.flatmap(lambda ip: st.sampled_from(in_ipv6(ip)))), min_size=1, max_size=3)


@given(hops=st.lists(answers, min_size=1, max_size=3))
def test_an_import_only_ever_connects_to_an_address_it_checked(hops):
    # Each hop of a redirect chain is a host whose name resolves to `answers`.
    connected = []

    def resolve(host, port, type):
        return [(None, None, None, None, (address, port)) for address in hops[int(host[1])]]

    class Transport(httpx.AsyncBaseTransport):
        def __init__(self, hostname, address):
            self.hostname, self.address = hostname, address

        async def handle_async_request(self, request):
            assert request.url.host == self.hostname
            hop = int(self.hostname[1])
            connected.append((hop, self.address))
            if hop + 1 < len(hops):
                return httpx.Response(302, headers={"location": f"https://h{hop + 1}.example/x.png"})
            return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    with patch.object(socket, "getaddrinfo", resolve), patch.object(scraper, "_PinnedAddressHTTPTransport", Transport):
        try:
            asyncio.run(scraper.SocialScraperService.fetch_photo_as_base64("https://h0.example/x.png"))
        except SocialImportError:
            pass

    clean = [{"1.1.1.1", "8.8.8.8", "2606:4700::1111"}.issuperset(answers) for answers in hops]
    allowed = clean.index(False) if False in clean else len(hops)
    assert connected == [(hop, hops[hop][0]) for hop in range(allowed)]


@pytest.mark.parametrize("host", ["b\u00fccher.example", "a\u3002example", "EXAMPLE.com", "example.com"])
def test_the_checked_address_is_the_one_connected_to_for_every_host_spelling(host):
    # httpx sends the encoded name; a pin on any other spelling would not match and resolve again.
    dialled = []

    async def dial(self, target, port, **kwargs):
        dialled.append(target)
        raise httpcore.ConnectError("stop here")

    with (
        patch.object(socket, "getaddrinfo", lambda *a, **k: [(None, None, None, None, ("1.1.1.1", 443))]),
        patch.object(httpcore.AnyIOBackend, "connect_tcp", dial),
        pytest.raises(Exception),
    ):
        asyncio.run(scraper.SocialScraperService.fetch_photo_as_base64(f"https://{host}/x.png"))

    assert dialled and set(dialled) == {"1.1.1.1"}
