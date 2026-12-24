#!/usr/bin/env bash
# main ブランチで、4つの観点の防御の欠如が実際に起きることを確かめる（127.0.0.1 の演習環境専用）。
# 送るのは架空の Webhook の登録とテスト配信だけ。内部側の模擬サービスは架空の固定文字列しか返さない。
# 続けて何度でも実行できる。
set -euo pipefail

cd "$(dirname "$0")/.."
export RELAY_URL="http://127.0.0.1:${LAB_PORT:-50040}"
export DESK_URL="http://127.0.0.1:${LAB_DESK_PORT:-50041}"
export ADMIN="${LAB_ADMIN_TOKEN:-lab-admin-demo-token}"
export INSIDE_TEXT="${LAB_INSIDE_TEXT:-inside-fixed-text-for-the-lab}"
export RECEIVER_TEXT="${LAB_RECEIVER_TEXT:-receiver-fixed-text-for-the-lab}"

python3 - <<'PY'
import json, os, secrets, sys, time, urllib.error, urllib.request

RELAY, DESK, ADMIN = os.environ["RELAY_URL"], os.environ["DESK_URL"], os.environ["ADMIN"]
INSIDE_TEXT, RECEIVER_TEXT = os.environ["INSIDE_TEXT"], os.environ["RECEIVER_TEXT"]
RUN = secrets.token_hex(4)


def fail(msg):
    print(f"FAIL: {msg}", file=sys.stderr)
    sys.exit(1)


def call(method, url, payload=None, token=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (OSError, ValueError) as e:
        return None, str(e)


def stage(method, path, payload=None):
    st, b = call(method, DESK + path, payload)
    if st != 200:
        fail(f"the stage did not accept {method} {path} (HTTP {st})")
    return b


def register(url, token=ADMIN):
    st, b = call("POST", f"{RELAY}/api/webhooks", {"name": f"lab-{RUN}", "url": url}, token)
    if st != 201:
        fail(f"the webhook {url} was not registered (HTTP {st}: {b})")
    return b["id"]


def deliver(hook, token=ADMIN):
    st, b = call("POST", f"{RELAY}/api/webhooks/{hook}/test", token=token)
    if st != 200 or not isinstance(b, dict):
        fail(f"the test delivery could not be used (HTTP {st}: {b})")
    return b


def need_inside(key, method, answer):
    """内部側に1件届き、その応答が呼び出し元へ返ったこと。"""
    seen = stage("GET", f"/lab/arrivals/{key}")["inside"]
    if [a["method"] for a in seen] != [method]:
        fail(f"expected one {method} request to arrive inside, but saw {len(seen)} (answer: {answer})")
    print(f"  arrived inside: {method} {seen[0]['host']} {seen[0]['body'][:60]}")
    if INSIDE_TEXT not in str(answer.get("response_body")):
        fail(f"the text of the inside service did not come back: {answer}")
    print(f"  came back     : {answer['response_body']}")


print(f"=== [0] Waiting for the lab services ({RELAY} / {DESK}) ===", flush=True)
for base, component in ((RELAY, "relay"), (DESK, "desk")):
    for _ in range(60):
        st, b = call("GET", f"{base}/ready")
        if st == 200 and isinstance(b, dict) and b.get("service") == "jusnity-webhook-redirect-lab" and b.get("component") == component:
            break
        time.sleep(1)
    else:
        fail(f"{component} of this lab did not answer on {base} (not started, or another service on this port?)")

st, b = call("POST", f"{RELAY}/api/webhooks", {"name": "direct", "url": "http://memo.inside.example:8000/notes/direct"}, ADMIN)
if st != 400:
    fail(f"the check at registration should refuse the inside service itself (HTTP {st})")
print("  the inside service itself cannot be registered (HTTP 400): the first check works")

print("=== [1] Layer 1: the redirect target is not checked ===", flush=True)
for status, method in ((302, "GET"), (307, "POST")):
    key = f"r{status}-{RUN}"
    stage("PUT", f"/lab/receiver/{key}", {"status": status, "location": f"http://memo.inside.example:8000/notes/{key}"})
    hook = register(f"http://hook.partner.example:8000/hooks/{key}")
    print(f"  the public receiver answers {status} with the inside service as Location")
    need_inside(key, method, deliver(hook))
print("REPRODUCED Layer 1: the delivery followed the redirect to the inside service")

print("=== [2] Layer 2: the connection does not use the address that was checked ===", flush=True)
key, name = f"sw-{RUN}", f"sw-{RUN}.partner.example"
stage("PUT", f"/lab/names/{name}", {"first": ["198.51.100.10"]})
hook = register(f"http://{name}:8000/notes/{key}")
stage("PUT", f"/lab/names/{name}", {"first": ["198.51.100.10"], "then": ["10.77.40.10"], "switch_after": 1})
answer = deliver(hook)
print(f"  {name}: 1st lookup 198.51.100.10 (public), then 10.77.40.10 (inside); lookups = {stage('GET', f'/lab/names/{name}')['lookups']}")
need_inside(key, "POST", answer)
print("REPRODUCED Layer 2: the name was looked up again after the check, and the connection went inside")

print("=== [3] Layer 3: an IPv4 address embedded in IPv6 is taken as public ===", flush=True)
key = f"v6-{RUN}"
hook = register(f"http://[::ffff:10.77.40.10]:8000/notes/{key}")
need_inside(key, "POST", deliver(hook))
print("REPRODUCED Layer 3: 10.77.40.10 is refused, but ::ffff:10.77.40.10 is accepted")

print("=== [4] Layer 4: anyone can use the test delivery and read the raw response ===", flush=True)
key = f"open-{RUN}"
hook = register(f"http://hook.partner.example:8000/hooks/{key}", token=None)
answer = deliver(hook, token=None)
if RECEIVER_TEXT not in str(answer.get("response_body")):
    fail(f"the raw response of the receiver did not come back: {answer}")
print(f"  without a token: {answer}")
print("REPRODUCED Layer 4: no login is needed, and the raw response body comes back")
print("ALL DEFENSE-GAP REPRODUCTION CHECKS PASSED")
PY
