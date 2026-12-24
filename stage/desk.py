"""観測の窓口。模擬の名前解決（切り替え式）、到達件数の表示、relay への入口の中継を受け持つ。

外部の DNS へは問い合わせない。登録の無い名前は、存在しないと答える。
"""
import asyncio
import json
import socket
import struct
import urllib.request
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, IPvAnyAddress

RECEIVER, INSIDE = "http://198.51.100.10:8000", "http://10.77.40.10:8000"
RELAY = ("198.51.100.20", 8000)
TYPE_A, TYPE_AAAA = 1, 28


class Name(BaseModel):
    """first を switch_after 回まで答え、その後は then を答える。then が空なら、ずっと first。"""
    first: list[IPvAnyAddress]
    then: list[IPvAnyAddress] = Field(default_factory=list)
    switch_after: int = 0
    lookups: int = 0


def fixed(address):
    return Name(first=[address])


names = {
    "hook.partner.example": fixed("198.51.100.10"),
    "memo.inside.example": fixed("10.77.40.10"),
    "feed.inside.example": fixed("10.77.40.10"),
}


def answer(packet):
    """DNS の問い合わせ1つに答える（A と AAAA だけ。TTL は 0）。"""
    labels, i = [], 12
    while packet[i]:
        labels.append(packet[i + 1:i + 1 + packet[i]].decode("ascii", "replace"))
        i += packet[i] + 1
    question = packet[12:i + 5]
    kind = struct.unpack("!H", packet[i + 1:i + 3])[0]
    name = names.get(".".join(labels).lower())
    records = []
    if name:
        if kind == TYPE_A:  # 1回の名前解決で A の問い合わせは1つなので、これを回数として数える
            name.lookups += 1
        current = name.first if not name.then or name.lookups <= name.switch_after else name.then
        for address in current:
            if (kind, address.version) in ((TYPE_A, 4), (TYPE_AAAA, 6)):
                records.append(b"\xc0\x0c" + struct.pack("!HHIH", kind, 1, 0, len(address.packed)) + address.packed)
    flags = 0x8580 if name else 0x8583
    return packet[:2] + struct.pack("!HHHHH", flags, 1, len(records), 0, 0) + question + b"".join(records)


class Resolver(asyncio.DatagramProtocol):
    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        try:
            self.transport.sendto(answer(data), addr)
        except (IndexError, struct.error):
            pass


async def pipe(reader, writer):
    try:
        while chunk := await reader.read(65536):
            writer.write(chunk)
            await writer.drain()
    except OSError:
        pass
    finally:
        writer.close()


async def entrance(reader, writer):
    """手元の端末から届いた通信を、そのまま relay へ渡す。"""
    try:
        up_reader, up_writer = await asyncio.open_connection(*RELAY)
    except OSError:
        writer.close()
        return
    await asyncio.gather(pipe(reader, up_writer), pipe(up_reader, writer))


@asynccontextmanager
async def lifespan(_app):
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(Resolver, local_addr=("0.0.0.0", 53), family=socket.AF_INET)
    server = await asyncio.start_server(entrance, "0.0.0.0", 8080)
    yield
    server.close()
    transport.close()


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


def ask(url, method="GET", payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    except (OSError, ValueError) as e:
        raise HTTPException(503, f"stage_not_ready: {e}")


@app.get("/ready")
def ready():
    ask(f"{RECEIVER}/ready"), ask(f"{INSIDE}/ready")
    return {"service": "jusnity-webhook-redirect-lab", "component": "desk", "seed": "webhook-redirect-v1"}


@app.put("/lab/names/{name}")
def set_name(name: str, record: Name):
    record.lookups = 0
    names[name.lower()] = record
    return record


@app.get("/lab/names/{name}")
def get_name(name: str):
    if name.lower() not in names:
        raise HTTPException(404, "not_found")
    return names[name.lower()]


@app.put("/lab/receiver/{key}")
def set_receiver(key: str, rule: dict):
    """公開側の配信先が /hooks/<key> に返す応答（転送やエラー）を決める。"""
    return ask(f"{RECEIVER}/lab/rules/{key}", "PUT", rule)


@app.get("/lab/arrivals/{key}")
def get_arrivals(key: str):
    """目印 key の要求が、公開側と内部側に何件届いたか。"""
    return {side: ask(f"{base}/lab/arrivals/{key}")["arrivals"] for side, base in (("receiver", RECEIVER), ("inside", INSIDE))}


@app.post("/lab/selfcheck/{key}")
def selfcheck(key: str):
    """観測が動いていることの確認。窓口から内部側へ直接1件送る（relay は通らない）。"""
    return ask(f"{INSIDE}/notes/{key}", "POST", {"selfcheck": True})
