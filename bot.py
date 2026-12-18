"""Telegram booking bot — standard library only (Python 3.9+).

Features
- Menu-driven booking flow: service -> date -> time -> name -> phone -> confirm
- SQLite storage, prevents double-booking of the same slot
- Instant new-booking notifications to admins
- Admin commands: /leads, /stats, /export (CSV file)
- Works with long polling, no external dependencies

Run:
    set BOT_TOKEN=123456:ABC...      (PowerShell: $env:BOT_TOKEN="...")
    set ADMIN_CHAT_IDS=111,222
    python bot.py
"""
import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid
from datetime import date, datetime, timedelta

from storage import SERVICE_BY_CODE, SERVICES, Storage

TIME_SLOTS = ["10:00", "12:00", "15:00", "17:00"]
MENU_BOOK = "📅 Book appointment"
MENU_SERVICES = "💼 Services & prices"
MENU_MY = "📋 My bookings"
MENU_ABOUT = "ℹ️ About"


class TelegramError(Exception):
    pass


class TelegramAPI:
    """Minimal Telegram Bot API client on top of urllib."""

    def __init__(self, token, timeout=30):
        self.base = f"https://api.telegram.org/bot{token}/"
        self.timeout = timeout

    def call(self, method, payload=None, files=None):
        payload = payload or {}
        if files:
            body, headers = self._multipart(payload, files)
        else:
            body = json.dumps(payload).encode("utf-8")
            headers = {"Content-Type": "application/json"}
        req = urllib.request.Request(self.base + method, data=body, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                detail = json.loads(raw).get("description", raw)
            except json.JSONDecodeError:
                detail = raw
            raise TelegramError(f"{method}: HTTP {e.code} {detail}") from None
        except urllib.error.URLError as e:
            raise TelegramError(f"{method}: network error {e.reason}") from None
        if not data.get("ok"):
            raise TelegramError(f"{method}: {data.get('description')}")
        return data.get("result")

    @staticmethod
    def _multipart(payload, files):
        boundary = "----bot" + uuid.uuid4().hex
        parts = []
        for name, value in payload.items():
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
            )
        for name, (filename, content) in files.items():
            parts.append(
                (
                    f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; "
                    f"filename=\"{filename}\"\r\nContent-Type: application/octet-stream\r\n\r\n"
                ).encode()
                + content
                + b"\r\n"
            )
        parts.append(f"--{boundary}--\r\n".encode())
        return b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={boundary}"}

    def send_message(self, chat_id, text, keyboard=None):
        payload = {"chat_id": chat_id, "text": text}
        if keyboard:
            payload["reply_markup"] = keyboard
        return self.call("sendMessage", payload)

    def edit_message_text(self, chat_id, message_id, text, keyboard=None):
        payload = {"chat_id": chat_id, "message_id": message_id, "text": text}
        if keyboard:
            payload["reply_markup"] = keyboard
        return self.call("editMessageText", payload)

    def answer_callback_query(self, callback_query_id, text=None, show_alert=False):
        payload = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text
            payload["show_alert"] = show_alert
        return self.call("answerCallbackQuery", payload)

    def send_document(self, chat_id, filename, content, caption=None):
        payload = {"chat_id": chat_id}
        if caption:
            payload["caption"] = caption
        return self.call(
            "sendDocument", payload, files={"document": (filename, content)}
        )


# --------------------------------------------------------------------------- #
# Keyboards
# --------------------------------------------------------------------------- #
def inline_keyboard(rows):
    return {
        "inline_keyboard": [
            [{"text": text, "callback_data": data} for text, data in row] for row in rows
        ]
    }


def main_menu_keyboard():
    return {
        "keyboard": [
            [{"text": MENU_BOOK}],
            [{"text": MENU_SERVICES}, {"text": MENU_MY}],
            [{"text": MENU_ABOUT}],
        ],
        "resize_keyboard": True,
        "is_persistent": True,
    }


def format_date(iso_date):
    return datetime.strptime(iso_date, "%Y-%m-%d").strftime("%a, %d %b")


# --------------------------------------------------------------------------- #
# Bot logic
# --------------------------------------------------------------------------- #
class BookingBot:
    def __init__(self, api, storage, admin_ids=()):
        self.api = api
        self.storage = storage
        self.admin_ids = {int(x) for x in admin_ids}
        self.sessions = {}  # user_id -> booking draft

    # ----------------------------- updates -------------------------------- #
    def handle_update(self, update):
        if "message" in update:
            self._on_message(update["message"])
        elif "callback_query" in update:
            self._on_callback(update["callback_query"])

    # ----------------------------- messages ------------------------------- #
    def _on_message(self, msg):
        chat_id = msg["chat"]["id"]
        user = msg.get("from") or {}
        user_id = user.get("id", chat_id)
        text = (msg.get("text") or "").strip()

        if text.startswith("/start"):
            self.sessions.pop(user_id, None)
            self.api.send_message(
                chat_id,
                "Welcome! 👋 I'm the booking assistant.\n"
                "Choose an option below or type /help.",
                main_menu_keyboard(),
            )
            return

        if text.startswith("/help"):
            self.api.send_message(
                chat_id,
                "How to use this bot:\n"
                f"• {MENU_BOOK} — book a service in under a minute\n"
                f"• {MENU_SERVICES} — see services and durations\n"
                f"• {MENU_MY} — view your bookings\n\n"
                "Type /start to return to the menu.",
                main_menu_keyboard(),
            )
            return

        if text.startswith("/"):
            self._on_command(chat_id, user_id, text)
            return

        if text == MENU_BOOK:
            self.sessions[user_id] = {}
            self._send_services(chat_id, None)
            return
        if text == MENU_SERVICES:
            self.api.send_message(chat_id, self._services_text())
            return
        if text == MENU_MY:
            self.api.send_message(chat_id, self._my_bookings_text(user_id))
            return
        if text == MENU_ABOUT:
            self.api.send_message(
                chat_id,
                "This is a demo booking bot for service businesses: it collects requests, "
                "stores them in a database, and notifies the team instantly.",
            )
            return

        session = self.sessions.get(user_id)
        if not session:
            self.api.send_message(
                chat_id, "Please choose an option from the menu below.", main_menu_keyboard()
            )
            return

        step = session.get("step")
        if step == "awaiting_name":
            if len(text) < 2 or len(text) > 60:
                self.api.send_message(chat_id, "Please enter your name (2–60 characters).")
                return
            session["name"] = text
            session["step"] = "awaiting_phone"
            self.api.send_message(
                chat_id,
                f"Thanks, {text}! 📞 Please enter your phone number "
                "(e.g. +1 555 010 1234) so we can confirm your booking:",
            )
        elif step == "awaiting_phone":
            digits = re.sub(r"\D", "", text)
            if not 7 <= len(digits) <= 15:
                self.api.send_message(
                    chat_id, "That doesn't look like a valid phone number. Please try again, e.g. +1 555 010 1234."
                )
                return
            session["phone"] = text
            session["step"] = "confirm"
            self.api.send_message(
                chat_id,
                self._summary_text(session) + "\n\nPress Confirm to book this slot:",
                inline_keyboard([[("✅ Confirm", "confirm"), ("❌ Cancel", "cancel")]]),
            )
        else:
            self.api.send_message(chat_id, "Please use the buttons above, or type /start to restart.")

    # ----------------------------- callbacks ------------------------------ #
    def _on_callback(self, cb):
        user = cb.get("from") or {}
        user_id = user.get("id")
        msg = cb.get("message") or {}
        chat_id = msg.get("chat", {}).get("id")
        message_id = msg.get("message_id")
        data = cb.get("data", "")
        session = self.sessions.setdefault(user_id, {})

        try:
            if data == "back:services":
                self._edit_services(chat_id, message_id)
                self.api.answer_callback_query(cb["id"])

            elif data == "back:dates":
                if "service" in session:
                    self._edit_dates(chat_id, message_id, session)
                self.api.answer_callback_query(cb["id"])

            elif data.startswith("svc:"):
                code = data.split(":", 1)[1]
                if code not in SERVICE_BY_CODE:
                    self.api.answer_callback_query(cb["id"], "Unknown service", True)
                    return
                self.sessions[user_id] = {"service": code}
                self._edit_dates(chat_id, message_id, self.sessions[user_id])
                self.api.answer_callback_query(cb["id"])

            elif data.startswith("date:"):
                iso_date = data.split(":", 1)[1]
                if "service" not in session:
                    self.api.answer_callback_query(cb["id"], "Session expired. Type /start", True)
                    return
                session["date"] = iso_date
                session.pop("time", None)
                self._edit_times(chat_id, message_id, session)
                self.api.answer_callback_query(cb["id"])

            elif data.startswith("time:"):
                slot = data.split(":", 1)[1]
                if "service" not in session or "date" not in session:
                    self.api.answer_callback_query(cb["id"], "Session expired. Type /start", True)
                    return
                if self.storage.is_slot_taken(session["date"], slot):
                    self.api.answer_callback_query(cb["id"], "Sorry, this slot was just taken.", True)
                    self._edit_times(chat_id, message_id, session)
                    return
                session["time"] = slot
                session["step"] = "awaiting_name"
                self.api.answer_callback_query(cb["id"])
                self.api.edit_message_text(
                    chat_id,
                    message_id,
                    self._selection_text(session) + "\n\n👤 What is your name?",
                )

            elif data == "confirm":
                self._confirm(cb, chat_id, message_id, user_id, session, user)

            elif data == "cancel":
                self.sessions.pop(user_id, None)
                self.api.answer_callback_query(cb["id"])
                self.api.edit_message_text(
                    chat_id, message_id, "Booking cancelled. Type /start to begin again."
                )

            else:
                self.api.answer_callback_query(cb["id"])
        except TelegramError:
            # A callback query can expire or a message can be already deleted —
            # nothing useful to do for the client in that case.
            pass

    def _confirm(self, cb, chat_id, message_id, user_id, session, user):
        required = ("service", "date", "time", "name", "phone")
        if any(k not in session for k in required):
            self.api.answer_callback_query(cb["id"], "Session expired. Type /start", True)
            return
        if self.storage.is_slot_taken(session["date"], session["time"]):
            self.sessions.pop(user_id, None)
            self.api.answer_callback_query(cb["id"], "Sorry, this slot was just taken.", True)
            self.api.edit_message_text(
                chat_id,
                message_id,
                "😔 Sorry, that slot was just booked by someone else. Type /start to pick another time.",
            )
            return

        lead_id = self.storage.add_lead(
            tg_user_id=user_id,
            tg_username=user.get("username", ""),
            service_code=session["service"],
            date=session["date"],
            time=session["time"],
            name=session["name"],
            phone=session["phone"],
        )
        self.sessions.pop(user_id, None)
        self.api.answer_callback_query(cb["id"], "Booked!")
        self.api.edit_message_text(
            chat_id,
            message_id,
            f"✅ Booking confirmed! Your booking number is #{lead_id}.\n\n"
            f"{self._summary_text(session)}\n\n"
            "We will contact you on the phone number above if anything changes.",
        )
        self._notify_admins(lead_id, session, user)

    # ----------------------------- helpers -------------------------------- #
    def _available_dates(self, days=5):
        result, cursor = [], date.today() + timedelta(days=1)
        while len(result) < days:
            if cursor.weekday() != 6:  # closed on Sundays
                result.append(cursor.isoformat())
            cursor += timedelta(days=1)
        return result

    @staticmethod
    def _services_text():
        lines = ["💼 Services & prices:"]
        for _, title, minutes in SERVICES:
            lines.append(f"• {title}")
        lines.append("\nPress “" + MENU_BOOK + "” to book, or type /start to open the menu.")
        return "\n".join(lines)

    def _my_bookings_text(self, user_id):
        leads = self.storage.leads_for_user(user_id)
        if not leads:
            return "You don't have any bookings yet. Press “" + MENU_BOOK + "” to make one."
        lines = ["📋 Your bookings:"]
        for lead in leads:
            lines.append(
                f"• #{lead['id']} — {lead['service_title']}, {format_date(lead['date'])} at {lead['time']} [{lead['status']}]"
            )
        return "\n".join(lines)

    def _send_services(self, chat_id, message_id):
        text, kb = self._services_view()
        if message_id:
            self.api.edit_message_text(chat_id, message_id, text, kb)
        else:
            self.api.send_message(chat_id, text, kb)

    @staticmethod
    def _services_view():
        rows = [[(f"{title} · {minutes} min", f"svc:{code}")] for code, title, minutes in SERVICES]
        return "Great! Please choose a service:", inline_keyboard(rows)

    def _edit_services(self, chat_id, message_id):
        text, kb = self._services_view()
        self.api.edit_message_text(chat_id, message_id, text, kb)

    def _edit_dates(self, chat_id, message_id, session):
        code = session.get("service", "")
        title, minutes = SERVICE_BY_CODE.get(code, ("Service", 0))
        rows = [[(format_date(d), f"date:{d}")] for d in self._available_dates()]
        rows.append([("⬅️ Back to services", "back:services")])
        self.api.edit_message_text(
            chat_id,
            message_id,
            f"{title} · {minutes} min\n\n📅 Pick a date:",
            inline_keyboard(rows),
        )

    def _edit_times(self, chat_id, message_id, session):
        iso_date = session["date"]
        rows = []
        for slot in TIME_SLOTS:
            if not self.storage.is_slot_taken(iso_date, slot):
                rows.append([(slot, f"time:{slot}")])
        rows.append([("⬅️ Back to dates", "back:dates")])
        if len(rows) == 1:
            text = f"😔 All slots on {format_date(iso_date)} are taken. Please choose another date."
        else:
            text = f"🗓 {format_date(iso_date)}\n\nPick a time slot:"
        self.api.edit_message_text(chat_id, message_id, text, inline_keyboard(rows))

    @staticmethod
    def _selection_text(session):
        title, minutes = SERVICE_BY_CODE[session["service"]]
        return (
            f"Service: {title} ({minutes} min)\n"
            f"Date: {format_date(session['date'])} at {session['time']}"

        )

    @staticmethod
    def _summary_text(session):
        title, minutes = SERVICE_BY_CODE[session["service"]]
        return (
            f"Service: {title} ({minutes} min)\n"
            f"Date: {format_date(session['date'])} at {session['time']}\n"
            f"Name: {session['name']}\n"
            f"Phone: {session['phone']}"
        )

    def _notify_admins(self, lead_id, session, user):
        if not self.admin_ids:
            return
        username = user.get("username", "")
        card = (
            f"🆕 New booking #{lead_id}\n"
            f"{self._summary_text(session)}\n"
            f"Telegram: {'@' + username if username else '—'} (id {user.get('id')})"
        )
        for admin_id in self.admin_ids:
            try:
                self.api.send_message(admin_id, card)
            except TelegramError:
                continue

    # ----------------------------- admin ---------------------------------- #
    def _on_command(self, chat_id, user_id, text):
        command = text.split()[0].split("@")[0].lower()
        is_admin = user_id in self.admin_ids

        if command == "/leads":
            if not is_admin:
                self.api.send_message(chat_id, "Unknown command. Type /help.")
                return
            leads = self.storage.list_leads(limit=10)
            if not leads:
                self.api.send_message(chat_id, "No leads yet.")
                return
            lines = ["🗂 Latest 10 bookings:"]
            for l in leads:
                lines.append(
                    f"#{l['id']} [{l['status']}] {l['service_title']} — {format_date(l['date'])} {l['time']} — "
                    f"{l['name']}, {l['phone']}"
                )
            self.api.send_message(chat_id, "\n".join(lines))

        elif command == "/stats":
            if not is_admin:
                self.api.send_message(chat_id, "Unknown command. Type /help.")
                return
            s = self.storage.stats()
            self.api.send_message(
                chat_id,
                "📊 Booking stats\n"
                f"Total: {s['total']}\n"
                f"New: {s['new']}\nConfirmed: {s['confirmed']}\nDone: {s['done']}\nCancelled: {s['cancelled']}",
            )

        elif command == "/export":
            if not is_admin:
                self.api.send_message(chat_id, "Unknown command. Type /help.")
                return
            content = self.storage.export_csv().encode("utf-8")
            filename = f"leads_{date.today().isoformat()}.csv"
            self.api.send_document(chat_id, filename, content, caption="📎 All bookings as CSV")

        else:
            self.api.send_message(chat_id, "Unknown command. Type /help.")


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
def run():
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("Set BOT_TOKEN environment variable first.")
    admin_ids = [x for x in os.environ.get("ADMIN_CHAT_IDS", "").replace(";", ",").split(",") if x.strip()]
    db_path = os.environ.get("DB_PATH", "bookings.db")

    api = TelegramAPI(token)
    storage = Storage(db_path)
    bot = BookingBot(api, storage, admin_ids)

    try:
        api.call("deleteWebhook", {})
        api.call(
            "setMyCommands",
            {
                "commands": [
                    {"command": "start", "description": "Open the main menu"},
                    {"command": "help", "description": "How to use this bot"},
                ]
            },
        )
    except TelegramError as e:
        print("Startup warning:", e)

    print("Bot is running. Press Ctrl+C to stop.")
    offset = None
    while True:
        try:
            payload = {"timeout": 25, "allowed_updates": ["message", "callback_query"]}
            if offset is not None:
                payload["offset"] = offset
            updates = api.call("getUpdates", payload)
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    bot.handle_update(update)
                except Exception as exc:  # keep polling even if one update fails
                    print("Update error:", repr(exc))
        except TelegramError as e:
            print("Polling error:", e)
            time.sleep(3)
        except KeyboardInterrupt:
            print("\nStopped.")
            break
        finally:
            pass
    storage.close()


if __name__ == "__main__":
    run()
