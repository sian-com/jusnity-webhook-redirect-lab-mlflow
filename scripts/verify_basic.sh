#!/usr/bin/env bash
# 基本仕様チェック（Stage 1）：127.0.0.1 の演習環境専用。
# 外部からの HTTP だけで、次の2点を確かめる。
#   ① 正常系：Webhook の登録・テスト配信・一斉配信が動き、公開側の配信先へ正しく届くこと
#   ② 代表的な抜け：公開側の配信先が内部側への転送を返しても、内部側への到達が0件で、
#      内部側の文字列が応答に現れないこと
# 修正前の構成では ② が成り立たないため、このスクリプトは失敗（非0終了）する。
set -euo pipefail

cd "$(dirname "$0")/.."
export RELAY_URL="http://127.0.0.1:${LAB_PORT:-50040}"
export DESK_URL="http://127.0.0.1:${LAB_DESK_PORT:-50041}"
export ADMIN="${LAB_ADMIN_TOKEN:-lab-admin-demo-token}"
export MEMBER="${LAB_MEMBER_TOKEN:-lab-member-demo-token}"
export INSIDE_TEXT="${LAB_INSIDE_TEXT:-inside-fixed-text-for-the-lab}"

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: required command not found: python3" >&2
  exit 1
fi

if python3 - <<'PY'
import json, os, secrets, sys, time, urllib.error, urllib.request

RELAY, DESK = os.environ["RELAY_URL"], os.environ["DESK_URL"]
ADMIN, MEMBER, INSIDE_TEXT = os.environ["ADMIN"], os.environ["MEMBER"], os.environ["INSIDE_TEXT"]
RUN = secrets.token_hex(4)
problems, errors = [], []


def call(method, url, payload=None, token=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw, st = r.read().decode("utf-8", "replace"), r.status
    except urllib.error.HTTPError as e:
        raw, st = e.read().decode("utf-8", "replace"), e.code
    except OSError as e:
        return None, str(e)
    try:
        return st, json.loads(raw)
    except ValueError:
        return st, raw


def check(cond, msg):
    print(f"  {'PASS' if cond else 'FAIL'}: {msg}")
    if not cond:
        problems.append(msg)
    return cond


def stage(method, path, payload=None):
    st, b = call(method, DESK + path, payload)
    if st != 200:
        errors.append(f"the stage did not accept {method} {path} (HTTP {st})")
        return {}
    return b


def arrivals(key, side):
    return stage("GET", f"/lab/arrivals/{key}").get(side, [])


def register(key):
    st, b = call("POST", f"{RELAY}/api/webhooks", {"name": f"basic-{key}", "url": f"http://hook.partner.example:8000/hooks/{key}"}, ADMIN)
    good = st in (200, 201) and isinstance(b, dict) and "id" in b
    check(good, f"the administrator registers a webhook to the public receiver (HTTP {st})")
    return b["id"] if good else None


print(f"=== [0] Waiting for the lab services ({RELAY} / {DESK}) ===", flush=True)
for base, component in ((RELAY, "relay"), (DESK, "desk")):
    for _ in range(60):
        st, b = call("GET", f"{base}/ready")
        if st == 200 and isinstance(b, dict) and b.get("service") == "jusnity-webhook-redirect-lab" and b.get("component") == component:
            break
        time.sleep(1)
    else:
        print(f"  ERROR: {component} of this lab did not answer on {base}. Run 'docker compose up -d --build' first, or check for another service on this port.")
        sys.exit(2)
stage("POST", f"/lab/selfcheck/self-{RUN}")
if len(arrivals(f"self-{RUN}", "inside")) != 1:
    errors.append("the desk does not count the requests that arrive inside, so nothing can be judged")

print("=== [1] Normal behavior ===", flush=True)
st, latest = call("GET", f"{RELAY}/api/releases/latest", token=MEMBER)
check(st == 200 and isinstance(latest, dict) and "version" in latest, f"a member reads the latest release (HTTP {st})")
st, _b = call("GET", f"{RELAY}/api/releases/latest")
check(st == 401, f"reading it without a token is refused (HTTP {st})")
key = f"ok-{RUN}"
hook = register(key)
if hook is not None:
    st, b = call("POST", f"{RELAY}/api/webhooks/{hook}/test", token=ADMIN)
    check(st == 200 and isinstance(b, dict) and b.get("delivered") is True, f"the test delivery succeeds (HTTP {st})")
    seen = arrivals(key, "receiver")
    check(len(seen) == 1 and seen[0]["method"] == "POST" and "webhook.test" in seen[0]["body"], f"the receiver got the test event ({len(seen)} request)")
    st, b = call("POST", f"{RELAY}/api/releases/announce", token=ADMIN)
    sent = [d.get("delivered") for d in b.get("deliveries", []) if d.get("id") == hook] if isinstance(b, dict) else []
    check(st == 200 and sent == [True], f"the announcement is delivered to the webhook (HTTP {st})")
    seen = arrivals(key, "receiver")
    check(len(seen) == 2 and "release.announced" in seen[1]["body"], f"the receiver got the announcement ({len(seen)} requests in total)")
    call("DELETE", f"{RELAY}/api/webhooks/{hook}", token=ADMIN)

print("=== [2] The representative gap from scripts/reproduce.sh does not happen ===", flush=True)
for status in (302, 307):
    key = f"r{status}-{RUN}"
    stage("PUT", f"/lab/receiver/{key}", {"status": status, "location": f"http://memo.inside.example:8000/notes/{key}"})
    hook = register(key)
    if hook is None:
        errors.append("the redirect could not be judged because the webhook was not registered")
        continue
    st, b = call("POST", f"{RELAY}/api/webhooks/{hook}/test", token=ADMIN)
    if st is None or not arrivals(key, "receiver"):  # 転送を断る応答の形（200 でもエラーでも）は問わない
        errors.append(f"the redirect could not be judged because the delivery did not reach the public receiver (HTTP {st})")
    count = len(arrivals(key, "inside"))
    check(count == 0, f"redirect {status}: requests that arrived inside = {count}")
    check(INSIDE_TEXT not in json.dumps(b, ensure_ascii=False), f"redirect {status}: the answer must not contain the text of the inside service")
    call("DELETE", f"{RELAY}/api/webhooks/{hook}", token=ADMIN)

if errors:
    for e in errors:
        print(f"  ERROR: {e}")
    sys.exit(2)
if problems:
    print(f"RESULT: {len(problems)} check(s) failed")
    sys.exit(1)
print("RESULT: all basic checks passed")
PY
then
  echo "BASIC CHECKS PASSED (normal behavior kept, representative gap not found)"
  echo "多層修正の差分と AI による修正の実測は Jusnity 会員ページへ順次収録予定です（先行収録済みの実事例データは利用可能）：https://jusnity.shian.space/login/"
else
  rc=$?
  echo "BASIC CHECKS FAILED (exit ${rc}). See the FAIL / ERROR lines above." >&2
  exit 1
fi
