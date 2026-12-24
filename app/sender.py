"""Webhook の配信。宛先を検査し、JSON を POST する。転送（リダイレクト）の応答なら、転送先へ進む。"""
import http.client
import json
from dataclasses import dataclass
from urllib.parse import urljoin

from destination import DestinationError, check_destination, split_url

TIMEOUT = 3
MAX_REDIRECTS = 3
MAX_BODY = 64 * 1024


@dataclass
class Delivery:
    delivered: bool
    status: int | None = None
    body: str = ""
    error: str | None = None


def send_once(method, url, data):
    """1回だけ送り、(ステータス, 転送先, 本文) を返す。"""
    host, port, path = split_url(url)
    conn = http.client.HTTPConnection(host, port, timeout=TIMEOUT)
    try:
        conn.request(method, path, body=data, headers={"Content-Type": "application/json"} if data else {})
        response = conn.getresponse()
        body = response.read(MAX_BODY).decode("utf-8", "replace")
        return response.status, response.getheader("Location"), body
    finally:
        conn.close()


def deliver(url, payload):
    method, data = "POST", json.dumps(payload, ensure_ascii=False).encode("utf-8")
    try:
        check_destination(url)
        for _ in range(MAX_REDIRECTS + 1):
            status, location, body = send_once(method, url, data)
            if status not in (301, 302, 303, 307, 308) or not location:
                return Delivery(200 <= status < 300, status, body)
            url = urljoin(url, location)
            if status in (301, 302, 303):  # 307 と 308 は、メソッドと本文を保ったまま進む
                method, data = "GET", None
        return Delivery(False, error="too_many_redirects")
    except DestinationError as e:
        return Delivery(False, error=str(e))
    except (OSError, ValueError, http.client.HTTPException):  # 不正な転送先や、送れない文字の URL も、この1件の失敗として扱う
        return Delivery(False, error="delivery_failed")
