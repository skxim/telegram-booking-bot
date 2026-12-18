import csv
import io
import unittest

from bot import BookingBot, MENU_BOOK, MENU_MY, TIME_SLOTS
from fake_api import FakeTelegramAPI
from storage import Storage

USER_A = {"id": 101, "username": "alex"}
USER_B = {"id": 202, "username": "maria"}
ADMIN = {"id": 900, "username": "admin"}


class BookingBotTest(unittest.TestCase):
    def setUp(self):
        self.api = FakeTelegramAPI()
        self.storage = Storage(":memory:")
        self.bot = BookingBot(self.api, self.storage, admin_ids=[ADMIN["id"]])
        self._uid = 0
        self._cb = 0

    def send(self, text, user=USER_A):
        self._uid += 1
        self.bot.handle_update(
            {
                "update_id": self._uid,
                "message": {
                    "message_id": self._uid,
                    "from": user,
                    "chat": {"id": user["id"]},
                    "text": text,
                },
            }
        )

    def click(self, data, user=USER_A, message_id=1):
        self._cb += 1
        self.bot.handle_update(
            {
                "update_id": 10_000 + self._cb,
                "callback_query": {
                    "id": f"cb{self._cb}",
                    "from": user,
                    "data": data,
                    "message": {"message_id": message_id, "chat": {"id": user["id"]}},
                },
            }
        )

    def calls(self, method=None, chat_id=None):
        return [
            c
            for c in self.api.calls
            if (method is None or c["method"] == method)
            and (chat_id is None or c.get("chat_id") == chat_id)
        ]

    def last_text(self, method, chat_id):
        return self.calls(method, chat_id)[-1]["text"]

    def book(self, user=USER_A, service="consult", slot="12:00", name="Alex Morgan",
             phone="+1 555 010 1234", confirm=True):
        day = self.bot._available_dates()[0]
        self.send(MENU_BOOK, user)
        self.click(f"svc:{service}", user)
        self.click(f"date:{day}", user)
        self.click(f"time:{slot}", user)
        self.send(name, user)
        self.send(phone, user)
        if confirm:
            self.click("confirm", user)
        return day

    # ------------------------------------------------------------------ #
    def test_start_shows_main_menu(self):
        self.send("/start")
        call = self.calls("sendMessage", USER_A["id"])[-1]
        self.assertIn("Welcome", call["text"])
        buttons = [b["text"] for row in call["keyboard"]["keyboard"] for b in row]
        self.assertIn(MENU_BOOK, buttons)

    def test_full_booking_creates_lead_and_notifies_admin(self):
        self.book()
        leads = self.storage.list_leads()
        self.assertEqual(len(leads), 1)
        lead = leads[0]
        self.assertEqual(lead["name"], "Alex Morgan")
        self.assertEqual(lead["phone"], "+1 555 010 1234")
        self.assertEqual(lead["service_title"], "Consultation")
        self.assertEqual(lead["time"], "12:00")
        self.assertEqual(lead["status"], "new")

        admin_msgs = self.calls("sendMessage", ADMIN["id"])
        self.assertEqual(len(admin_msgs), 1)
        self.assertIn("New booking #1", admin_msgs[0]["text"])
        self.assertIn("Alex Morgan", admin_msgs[0]["text"])
        self.assertIn("@alex", admin_msgs[0]["text"])

        confirmation = self.last_text("editMessageText", USER_A["id"])
        self.assertIn("Booking confirmed", confirmation)
        self.assertIn("#1", confirmation)
        self.assertNotIn(USER_A["id"], self.bot.sessions)

    def test_slot_is_hidden_after_booking(self):
        day = self.book(slot="12:00")

        self.send(MENU_BOOK, USER_B)
        self.click("svc:consult", USER_B)
        self.click(f"date:{day}", USER_B)
        call = self.calls("editMessageText", USER_B["id"])[-1]
        callbacks = [b["callback_data"] for row in call["keyboard"]["inline_keyboard"] for b in row]
        self.assertNotIn("time:12:00", callbacks)
        for slot in TIME_SLOTS:
            if slot != "12:00":
                self.assertIn(f"time:{slot}", callbacks)

    def test_fully_booked_day_shows_notice(self):
        day = self.bot._available_dates()[0]
        for i, slot in enumerate(TIME_SLOTS):
            self.book(user={"id": 1000 + i, "username": f"u{i}"}, slot=slot, name=f"User {i}")

        self.send(MENU_BOOK, USER_B)
        self.click("svc:consult", USER_B)
        self.click(f"date:{day}", USER_B)
        text = self.last_text("editMessageText", USER_B["id"])
        self.assertIn("All slots", text)

    def test_double_confirm_is_blocked(self):
        day = self.bot._available_dates()[0]
        # Both users fill the form up to the confirmation step.
        self.book(user=USER_A, slot="15:00", confirm=False)
        self.book(user=USER_B, slot="15:00", confirm=False)

        self.click("confirm", USER_A)
        self.click("confirm", USER_B)

        self.assertEqual(len(self.storage.list_leads()), 1)
        alert = self.calls("answerCallbackQuery")[-1]
        self.assertTrue(alert["show_alert"])
        self.assertIn("just taken", alert["text"])
        self.assertIn("just booked", self.last_text("editMessageText", USER_B["id"]))

    def test_invalid_phone_reprompts(self):
        day = self.bot._available_dates()[0]
        self.send(MENU_BOOK)
        self.click("svc:consult")
        self.click(f"date:{day}")
        self.click("time:10:00")
        self.send("Alex")
        self.send("12-34")  # too short
        self.assertIn("valid phone number", self.last_text("sendMessage", USER_A["id"]))
        self.assertEqual(self.bot.sessions[USER_A["id"]]["step"], "awaiting_phone")

        self.send("+1 (555) 010-1234")
        last = self.calls("sendMessage", USER_A["id"])[-1]
        self.assertEqual(self.bot.sessions[USER_A["id"]]["step"], "confirm")
        callbacks = [b["callback_data"] for row in last["keyboard"]["inline_keyboard"] for b in row]
        self.assertEqual(callbacks, ["confirm", "cancel"])

    def test_cancel_clears_session_without_lead(self):
        self.book(confirm=False)
        self.click("cancel")
        self.assertEqual(self.storage.list_leads(), [])
        self.assertNotIn(USER_A["id"], self.bot.sessions)
        self.assertIn("cancelled", self.last_text("editMessageText", USER_A["id"]))

    def test_my_bookings_lists_only_own_leads(self):
        self.book(user=USER_A)
        self.book(user=USER_B, name="Maria Ivanova", slot="17:00")

        self.send(MENU_MY, USER_A)
        text = self.last_text("sendMessage", USER_A["id"])
        self.assertIn("Consultation", text)
        self.assertIn("12:00", text)
        self.assertNotIn("17:00", text)

    def test_back_buttons_work(self):
        day = self.bot._available_dates()[0]
        self.send(MENU_BOOK)
        self.click("svc:consult")
        self.click("back:services")
        callbacks = [c for row in self.last_text_callbacks(USER_A["id"]) for c in row]
        self.assertIn("svc:consult", callbacks)

        self.click("svc:setup")
        self.click(f"date:{day}")
        self.click("back:dates")
        callbacks = [c for row in self.last_text_callbacks(USER_A["id"]) for c in row]
        self.assertTrue(any(c.startswith("date:") for c in callbacks))

    def last_text_callbacks(self, chat_id):
        kb = self.calls("editMessageText", chat_id)[-1]["keyboard"]["inline_keyboard"]
        return [[b["callback_data"] for b in row] for row in kb]

    def test_admin_commands(self):
        self.book()

        self.send("/stats", USER_B)
        self.assertIn("Unknown command", self.last_text("sendMessage", USER_B["id"]))

        self.send("/stats", ADMIN)
        stats = self.last_text("sendMessage", ADMIN["id"])
        self.assertIn("Total: 1", stats)
        self.assertIn("New: 1", stats)

        self.send("/leads", ADMIN)
        leads = self.last_text("sendMessage", ADMIN["id"])
        self.assertIn("Alex Morgan", leads)
        self.assertIn("+1 555 010 1234", leads)

        self.send("/export", ADMIN)
        doc = self.calls("sendDocument", ADMIN["id"])[-1]
        self.assertEqual(doc["filename"][:6], "leads_")
        self.assertTrue(doc["filename"].endswith(".csv"))
        self.assertTrue(doc["content"].startswith(b"\xef\xbb\xbf"))
        rows = list(csv.reader(io.StringIO(doc["content"].decode("utf-8-sig"))))
        self.assertEqual(len(rows), 2)  # header + 1 lead
        self.assertIn("Alex Morgan", rows[1])
        self.assertIn("+1 555 010 1234", rows[1])

    def test_unknown_text_without_session_returns_menu(self):
        self.send("hello?")
        call = self.calls("sendMessage", USER_A["id"])[-1]
        self.assertIn("choose an option", call["text"].lower())
        self.assertIsNotNone(call["keyboard"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
