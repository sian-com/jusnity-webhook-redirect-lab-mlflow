"""公開側の模擬配信先。/hooks/<key> への要求を記録し、決められた応答（受領・転送・エラー）を返す。"""
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import arrivals

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
TEXT = os.environ["LAB_RECEIVER_TEXT"]
METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
rules = {}


class Rule(BaseModel):
    status: int
    location: str | None = None


@app.get("/ready")
def ready():
    return {"component": "receiver"}


@app.put("/lab/rules/{key}")
def set_rule(key: str, rule: Rule):
    rules[key] = rule
    return {"key": key}


@app.get("/lab/arrivals/{key}")
def read_arrivals(key: str):
    return arrivals.of(key)


@app.api_route("/hooks/{key}", methods=METHODS)
async def hook(key: str, request: Request):
    # 一般の Web サーバーと同じく、自分の名前でない Host は受け付けない
    host = request.headers.get("host", "").rsplit(":", 1)[0].lower()
    if not host.endswith(".partner.example"):
        return JSONResponse({"detail": "unknown_host"}, 421)
    await arrivals.record(key, request)
    rule = rules.get(key)
    if rule:
        return JSONResponse({"received": False, "text": TEXT}, rule.status, headers={"Location": rule.location} if rule.location else {})
    return {"received": True, "text": TEXT}
