"""届いた要求の記録。目印（key）ごとに分けて、メモリに持つ。"""
from collections import OrderedDict

LIMIT = 2000
_seen = OrderedDict()


async def record(key, request):
    body = (await request.body())[:4000].decode("utf-8", "replace")
    _seen.setdefault(key, []).append({"method": request.method, "host": request.headers.get("host", ""), "body": body})
    while len(_seen) > LIMIT:
        _seen.popitem(last=False)


def of(key):
    return {"arrivals": _seen.get(key, [])}
