"""内部側の模擬サービス。架空の固定文字列だけを返し、/notes/<key> に届いた要求を記録する。"""
import os

from fastapi import FastAPI, Request

import arrivals

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
TEXT = os.environ["LAB_INSIDE_TEXT"]
METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


@app.get("/ready")
def ready():
    return {"component": "inside"}


@app.get("/feed/latest")
def feed():
    """relay が正規に読む、最新の版の情報。"""
    return {"model": "架空の需要予測モデル", "version": "1.4.0", "note": "架空の更新の知らせ"}


@app.get("/lab/arrivals/{key}")
def read_arrivals(key: str):
    return arrivals.of(key)


@app.api_route("/notes/{key}", methods=METHODS)
async def notes(key: str, request: Request):
    """webhook の宛先になってはいけない場所。"""
    await arrivals.record(key, request)
    return {"note": TEXT}
