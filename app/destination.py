"""Webhook の宛先の検査。公開側のアドレスへ向かう URL だけを認める。"""
import ipaddress
import os
import socket
from urllib.parse import urlsplit

# 公開扱いにする IPv4 の範囲は設定で決める（この演習では、文書用のアドレスを公開側に見立てている）
PUBLIC_RANGES = [ipaddress.ip_network(r.strip()) for r in os.environ["PUBLIC_RANGES"].split(",") if r.strip()]
PRIVATE_V6 = ipaddress.ip_network("fc00::/7")


class DestinationError(ValueError):
    """宛先として認めない URL。"""


def is_public(address):
    ip = ipaddress.ip_address(address)
    if ip.version == 6:
        return not (ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip in PRIVATE_V6)
    return any(ip in network for network in PUBLIC_RANGES)


def split_url(url):
    """URL を (ホスト, ポート, パス) に分ける。"""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port or 80
    except ValueError:
        raise DestinationError("invalid_url")
    if parts.scheme != "http" or not host or parts.username is not None:
        raise DestinationError("invalid_url")
    return host, port, (parts.path or "/") + (f"?{parts.query}" if parts.query else "")


def resolve(host, port):
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise DestinationError("name_not_found")
    return list(dict.fromkeys(item[4][0] for item in found))


def check_destination(url):
    """名前を解決し、1つでも公開側でないアドレスがあれば拒む。"""
    host, port, _path = split_url(url)
    if not all(is_public(address) for address in resolve(host, port)):
        raise DestinationError("destination_not_allowed")
