"""Offline demo: runs a scripted conversation without a real Telegram token.

Generates:
    sample_output/demo_transcript.txt  — what the bot says and shows at each step
    sample_output/leads_export.csv     — the admin /export file after the demo

Usage:
    python demo.py
"""
import os

from bot import BookingBot, MENU_BOOK, MENU_MY, TIME_SLOTS
from fake_api import FakeTelegramAPI
from storage import Storage

CUSTOMER_A = {"id": 101, "username": "alex"}
CUSTOMER_B = {"id": 202, "username": "maria"}
ADMIN = {"id": 900, "username": "studio_admin"}
LABELS = {101: "Customer A (Alex)", 202: "Customer B (Maria)", 900: "Admin"}


def indent(text, prefix="    "):
    return "\n".join(prefix + line for line in str(text).splitlines())


def render_keyboard(kb):
    if not kb:
        return []
    out = []
    if "inline_keyboard" in kb:
        for row in kb["inline_keyboard"]:
            out.append("    [ " + " ]  [ ".join(b["text"] for b in row) + " ]")
    elif "keyboard" in kb:
        out.append("    [Menu: " + " | ".join(b["text"] for row in kb["keyboard"] for b in row) + "]")
    return out


def run_demo():
    api = FakeTelegramAPI()
    storage = Storage(":memory:")
    bot = BookingBot(api, storage, admin_ids=[ADMIN["id"]])
    transcript = []
    seen = {"n": 0, "uid": 0, "cb": 0}

    def flush():
        for c in api.calls[seen["n"]:]:
            method = c["method"]
            if method == "sendMessage":
                who = LABELS.get(c["chat_id"], str(c["chat_id"]))
                transcript.append(f"🤖 Bot → {who}:")
                transcript.append(indent(c["text"]))
                transcript.extend(render_keyboard(c.get("keyboard")))
            elif method == "editMessageText":
                who = LABELS.get(c["chat_id"], str(c["chat_id"]))
                transcript.append(f"✏️ Bot edits message for {who}:")
                transcript.append(indent(c["text"]))
                transcript.extend(render_keyboard(c.get("keyboard")))
            elif method == "answerCallbackQuery":
                if c.get("text"):
                    kind = "ALERT" if c.get("show_alert") else "toast"
                    transcript.append(f"↩️ Callback {kind}: {c['text']}")
                else:
                    transcript.append("↩️ Callback acknowledged")
            elif method == "sendDocument":
                transcript.append(
                    f"📎 Bot → {LABELS.get(c['chat_id'], c['chat_id'])}: file {c['filename']} "
                    f"({len(c['content'])} bytes) — {c['caption']}"
                )
            transcript.append("")
        seen["n"] = len(api.calls)

    def say(user, text):
        seen["uid"] += 1
        transcript.append(f"👤 {LABELS[user['id']]}: {text}")
        bot.handle_update(
            {
                "update_id": seen["uid"],
                "message": {
                    "message_id": seen["uid"],
                    "from": user,
                    "chat": {"id": user["id"]},
                    "text": text,
                },
            }
        )
        flush()

    def click(user, data, label=None):
        seen["cb"] += 1
        transcript.append(f"👆 {LABELS[user['id']]} taps: {label or data}")
        bot.handle_update(
            {
                "update_id": 50_000 + seen["cb"],
                "callback_query": {
                    "id": f"cb{seen['cb']}",
                    "from": user,
                    "data": data,
                    "message": {"message_id": 1, "chat": {"id": user["id"]}},
                },
            }
        )
        flush()

    day1, day2 = bot._available_dates()[:2]

    transcript.append("=" * 78)
    transcript.append("DEMO 1 — Customer A books a 'Setup & onboarding' session")
    transcript.append("=" * 78)
    say(CUSTOMER_A, "/start")
    say(CUSTOMER_A, MENU_BOOK)
    click(CUSTOMER_A, "svc:setup", "Setup & onboarding (60 min)")
    click(CUSTOMER_A, f"date:{day1}", f"date {day1}")
    click(CUSTOMER_A, "time:12:00", "12:00")
    say(CUSTOMER_A, "Alex Morgan")
    say(CUSTOMER_A, "+1 555 010 1234")
    click(CUSTOMER_A, "confirm", "✅ Confirm")
    say(CUSTOMER_A, MENU_MY)

    transcript.append("=" * 78)
    transcript.append("DEMO 2 — Customer B tries the same 12:00 slot, gets validation feedback")
    transcript.append("=" * 78)
    say(CUSTOMER_B, "/start")
    say(CUSTOMER_B, MENU_BOOK)
    click(CUSTOMER_B, "svc:consult", "Consultation (30 min)")
    click(CUSTOMER_B, f"date:{day1}", f"date {day1}")
    click(CUSTOMER_B, "time:15:00", "15:00")
    say(CUSTOMER_B, "Maria Ivanova")
    say(CUSTOMER_B, "12345")
    say(CUSTOMER_B, "+44 20 7946 0958")
    click(CUSTOMER_B, "confirm", "✅ Confirm")

    transcript.append("=" * 78)
    transcript.append("DEMO 3 — Admin commands: /leads, /stats, /export")
    transcript.append("=" * 78)
    say(ADMIN, "/leads")
    say(ADMIN, "/stats")
    say(ADMIN, "/export")

    return "\n".join(transcript), storage.export_csv()


def main():
    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sample_output")
    os.makedirs(out_dir, exist_ok=True)
    transcript, leads_csv = run_demo()

    transcript_path = os.path.join(out_dir, "demo_transcript.txt")
    csv_path = os.path.join(out_dir, "leads_export.csv")
    with open(transcript_path, "w", encoding="utf-8") as f:
        f.write(transcript + "\n")
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        f.write(leads_csv)

    print(f"Saved {transcript_path}")
    print(f"Saved {csv_path}")
    print()
    print(transcript)


if __name__ == "__main__":
    main()
