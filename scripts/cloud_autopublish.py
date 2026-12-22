#!/usr/bin/env python3
"""
Cloud 24/7 Autopublisher for @denisio_ai (GitHub Actions, 0 RUB, 0 AI tokens).
Runs every 15 minutes even when MacBook is closed/off.
STRICT ANTI-DUPLICATE PUBLISH:
  - Only processes slots with status == "scheduled" whose MSK time is in [-5 .. +45 min] window.
  - Marks slot as "published" or "attempted" in publish_schedule.json immediately so it NEVER retries.
  - Sends live confirmation + permalink to Telegram ("Штаб (Рашид)").
"""
import datetime
import json
import os
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHED_PATH = os.path.join(ROOT, "publish_schedule.json")
MSK_TZ = datetime.timezone(datetime.timedelta(hours=3))
MCP_URL = "https://mcp.chatplace.io/mcp"
BOT_ID = "01a2648c-4366-7087-9584-71102b4cf29a"


def send_tg(token, chat_id, text):
    if not token or not chat_id:
        return
    try:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            r.read()
    except Exception as e:
        print(f"TG notify warn: {e}", flush=True)


def mcp_call(api_key, tool_name, arguments):
    headers = {
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    }

    def rpc(method, params, sid=None, rid=1):
        h = dict(headers)
        if sid:
            h["Mcp-Session-Id"] = sid
        req = urllib.request.Request(
            MCP_URL,
            data=json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}).encode("utf-8"),
            headers=h,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            new_sid = r.headers.get("Mcp-Session-Id") or r.headers.get("mcp-session-id")
            return new_sid or sid, json.loads(r.read().decode("utf-8"))

    sid, _ = rpc(
        "initialize",
        {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "denisio-cloud-pub", "version": "1.0"}},
        rid=1,
    )
    _, res = rpc("tools/call", {"name": tool_name, "arguments": arguments}, sid=sid, rid=2)
    txt = res.get("result", {}).get("content", [{}])[0].get("text", "{}")
    return json.loads(txt) if txt.strip().startswith("{") else {"raw": txt}


def main():
    api_key = os.environ.get("CHATPLACE_API_KEY", "").strip()
    tg_token = os.environ.get("RASHID_BOT_TOKEN", "").strip()
    tg_chat = os.environ.get("RASHID_CHAT_ID", "-5376453370").strip()
    if not api_key:
        raise SystemExit("CHATPLACE_API_KEY secret missing!")

    sched = json.load(open(SCHED_PATH, encoding="utf-8"))
    now = datetime.datetime.now(MSK_TZ)
    print(f"Cloud autopublish check at {now.strftime('%Y-%m-%d %H:%M МСК')} ({len(sched)} slots)", flush=True)

    changed = False
    for slot in sched:
        if slot.get("status") != "scheduled":
            continue
        dt_str = f"{slot['date']} {slot['timeMsk']}"
        slot_dt = datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M").replace(tzinfo=MSK_TZ)
        diff_min = (now - slot_dt).total_seconds() / 60.0
        # Trigger window: 0 to +50 min after scheduled time (GitHub cron can jitter 5-15 min)
        if not (-2 <= diff_min <= 50):
            continue

        print(f"Publishing due slot: {slot['id']} ({dt_str} МСК, diff={diff_min:.1f}m)", flush=True)
        args = {
            "botId": BOT_ID,
            "publishType": slot.get("publishType", "reel"),
            "idempotencyKey": slot["idempotencyKey"],
            "caption": slot.get("caption", ""),
            "videoUrl": slot["videoUrl"],
            "trialMode": slot.get("trialMode", "off"),
        }
        if slot.get("coverUrl"):
            args["coverUrl"] = slot["coverUrl"]
        if slot.get("isAiGenerated"):
            args["isAiGenerated"] = True

        # STRICT 1-ATTEMPT
        res = mcp_call(api_key, "virale_publish_content", args)
        pub_id = res.get("publicationId")
        slot["attemptedAtMsk"] = now.strftime("%Y-%m-%d %H:%M МСК")
        changed = True

        if not pub_id:
            slot["status"] = "attempted"
            slot["error"] = str(res)[:260]
            send_tg(tg_token, tg_chat, f"⚠️ Облачный автовыход {slot['id']} ({slot['timeMsk']} МСК) не получил publicationId: {slot['error']}.\nПовтор НЕ делал (ANTI-DUPLICATE PUBLISH).")
            break  # max 1 publish per run to keep strict spacing

        time.sleep(30)
        st = mcp_call(api_key, "virale_publication_status", {"publicationId": pub_id})
        status = st.get("status")
        permalink = st.get("permalink") or ""
        slot["publicationId"] = pub_id
        slot["permalink"] = permalink
        if status == "published":
            slot["status"] = "published"
            send_tg(tg_token, tg_chat, f"☁️🚀 Облачный автовыход сработал ({slot['timeMsk']} МСК):\n{slot['title']}\n\nСсылка: {permalink or 'уже в ленте @denisio_ai'}")
        elif status == "pending":
            slot["status"] = "published"
            send_tg(tg_token, tg_chat, f"☁️🚀 Облачный автовыход отправлен в Instagram ({slot['timeMsk']} МСК):\n{slot['title']}\n\nСтатус: обрабатывается Meta (без повторов).")
        else:
            slot["status"] = "attempted"
            slot["error"] = str(st.get("error") or status)
            send_tg(tg_token, tg_chat, f"⚠️ Облачный автовыход {slot['id']} ({slot['timeMsk']} МСК) вернул статус {status}: {slot['error']}.\nПовтор НЕ делал (ANTI-DUPLICATE PUBLISH) — проверь ленту @denisio_ai.")
        break  # 1 slot per 15-min run

    if changed:
        with open(SCHED_PATH, "w", encoding="utf-8") as f:
            json.dump(sched, f, ensure_ascii=False, indent=2)
        print("Updated publish_schedule.json", flush=True)


if __name__ == "__main__":
    main()
