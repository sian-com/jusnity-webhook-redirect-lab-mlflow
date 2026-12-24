"""架空のモデル台帳。新しい版の知らせを、登録された Webhook へ配信する（教材用の最小サンプル）。"""
import json
import os
import threading
import urllib.request

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from destination import DestinationError, check_destination
from identity import admin_only, any_user
from sender import deliver

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
FEED_URL = os.environ["FEED_URL"]
webhooks = {}
lock = threading.Lock()
last_id = 0


class NewWebhook(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=1, max_length=500)


def latest_release():
    """内部側の台帳から、最新の版の情報を読む（正規の内部通信）。"""
    with urllib.request.urlopen(FEED_URL, timeout=5) as r:
        return json.loads(r.read())


def find(webhook_id):
    hook = webhooks.get(webhook_id)
    if hook is None:
        raise HTTPException(404, "not_found")
    return hook


@app.get("/ready")
def ready():
    return {"service": "jusnity-webhook-redirect-lab", "component": "relay", "seed": "webhook-redirect-v1"}


@app.get("/api/releases/latest")
def get_latest(_role: str = Depends(any_user)):
    return latest_release()


@app.post("/api/releases/announce")
def announce(_role: str = Depends(admin_only)):
    """登録済みのすべての Webhook へ、最新の版を知らせる。"""
    payload = {"event": "release.announced", "release": latest_release()}
    results = [{"id": h["id"], "delivered": deliver(h["url"], payload).delivered} for h in list(webhooks.values())]
    return {"deliveries": results}


@app.get("/api/webhooks")
def list_webhooks():
    return {"webhooks": list(webhooks.values())}


@app.post("/api/webhooks", status_code=201)
def add_webhook(body: NewWebhook):
    global last_id
    try:
        check_destination(body.url)
    except DestinationError as e:
        raise HTTPException(400, str(e))
    with lock:
        last_id += 1
        hook = {"id": last_id, "name": body.name, "url": body.url}
        webhooks[last_id] = hook
    return hook


@app.delete("/api/webhooks/{webhook_id}")
def delete_webhook(webhook_id: int):
    find(webhook_id)
    webhooks.pop(webhook_id, None)
    return {"deleted": webhook_id}


@app.post("/api/webhooks/{webhook_id}/test")
def test_webhook(webhook_id: int):
    """テスト配信。設定を確かめられるように、結果をその場で返す。"""
    result = deliver(find(webhook_id)["url"], {"event": "webhook.test", "webhook_id": webhook_id})
    answer = {"delivered": result.delivered}
    if result.error:
        answer["error"] = result.error
    else:
        answer["response_status"] = result.status
        answer["response_body"] = result.body
    return answer
