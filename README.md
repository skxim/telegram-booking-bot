# Telegram Booking Bot (Python, zero dependencies)

A production-style booking bot for service businesses: salons, tutors, repair services, clinics, consultants. Customers pick a service, date, and time right inside Telegram; the owner gets an instant notification and a CSV export of all leads.

Built with the Python standard library only — no `pip install` needed. Storage is SQLite.

![Python](https://img.shields.io/badge/Python-3.9%2B-blue) ![Dependencies](https://img.shields.io/badge/dependencies-none-success) ![Tests](https://img.shields.io/badge/tests-11%20passing-success)

---

## What it does

- **Guided booking flow** — service → date → time → name → phone → confirmation, all with inline buttons.
- **No double bookings** — taken slots disappear from the list, and a race-condition check blocks two customers confirming the same slot at the same moment.
- **Instant admin notifications** — every new booking is sent to one or more admin chats.
- **Admin commands** — `/leads` (latest 10), `/stats` (counts by status), `/export` (CSV file, opens correctly in Excel).
- **"My bookings"** — each customer sees their own requests.
- **Robust polling loop** — one bad update or a network blip never stops the bot.
- **Input validation** — names and phone numbers are validated with friendly retries.
- **Fully tested offline** — 11 unit tests with a fake Telegram API, plus a scripted offline demo.

---

## Demo (offline transcript)

Run `python demo.py` to execute a scripted conversation without a bot token. It saves the full transcript and a real CSV export to `sample_output/`.

```
👤 Customer A (Alex): 📅 Book appointment
🤖 Bot → Customer A (Alex):
    Great! Please choose a service:
    [ Consultation · 30 min ]
    [ Setup & onboarding · 60 min ]
    [ Follow-up session · 45 min ]

👆 Customer A (Alex) taps: Setup & onboarding · 60 min
✏️ Bot edits message:
    Setup & onboarding · 60 min

    📅 Pick a date:
    [ Sat, 19 Dec ]
    [ Mon, 21 Dec ]
    [ Tue, 22 Dec ]
    ...

👆 Customer A (Alex) taps: 12:00
👤 Customer A (Alex): Alex Morgan
👤 Customer A (Alex): +1 555 010 1234
👆 Customer A (Alex) taps: ✅ Confirm
✏️ Bot edits message:
    ✅ Booking confirmed! Your booking number is #1.

    Service: Setup & onboarding (60 min)
    Date: Sat, 19 Dec at 12:00
    Name: Alex Morgan
    Phone: +1 555 010 1234

🤖 Bot → Admin:
    🆕 New booking #1
    Service: Setup & onboarding (60 min)
    Date: Sat, 19 Dec at 12:00
    Name: Alex Morgan
    Phone: +1 555 010 1234
    Telegram: @alex (id 101)
```

Second customer tries the same date — `12:00` is no longer offered because it is already booked. The full run is in [`sample_output/demo_transcript.txt`](sample_output/demo_transcript.txt).

---

## Preview

![Telegram Booking Bot cover](docs/cover.png)

The cover is generated from the real offline demo output (`sample_output/demo_transcript.txt`). To get live screenshots from Telegram itself, run `python bot.py` with your BotFather token and capture the chat (see the root `portfolio/README.md`).

---

## Architecture

```
Telegram Bot API  ──►  bot.py (long polling, handlers, keyboards)
                          │
                          ├──► storage.py (SQLite: leads, slot checks, CSV export)
                          └──► admin notifications (/leads, /stats, /export)
```

- `bot.py` — Telegram API client (`TelegramAPI`), keyboards, booking state machine (`BookingBot`), polling entry point.
- `storage.py` — SQLite layer: create lead, status updates, slot availability, statistics, CSV export.
- `fake_api.py` — in-memory fake of the Telegram API used by tests and the demo.
- `test_bot.py` — 11 unit tests covering the full flow, double-booking, validation, admin commands and back navigation.
- `demo.py` — scripted offline conversation that generates `sample_output/`.

---

## Quick start

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy the token.
2. Find your numeric Telegram user ID (e.g. via [@userinfobot](https://t.me/userinfobot)) and use it as `ADMIN_CHAT_IDS`.
3. Set environment variables and run:

**PowerShell**

```powershell
$env:BOT_TOKEN = "123456789:AA..."
$env:ADMIN_CHAT_IDS = "123456789"
python bot.py
```

**Linux / macOS**

```bash
export BOT_TOKEN="123456789:AA..."
export ADMIN_CHAT_IDS="123456789"
python3 bot.py
```

4. Open your bot in Telegram and press **Start**.

### Environment variables

| Variable | Required | Description |
|---|---|---|
| `BOT_TOKEN` | yes | Token from @BotFather |
| `ADMIN_CHAT_IDS` | no | Comma-separated chat IDs that receive new-booking notifications and can use admin commands |
| `DB_PATH` | no | SQLite file path (default: `bookings.db`) |

---

## Tests

```bash
python -m unittest test_bot -v
```

```
Ran 11 tests in 0.01s
OK
```

Covered scenarios: main menu, full booking + admin notification, slot hidden after booking, fully booked day notice, simultaneous double-confirm blocked, invalid phone retry, cancel flow, "My bookings" isolation, back navigation, admin commands + CSV export, unknown text fallback.

---

## Customization

- **Services and durations** — edit `SERVICES` in `storage.py`.
- **Time slots** — edit `TIME_SLOTS` in `bot.py`.
- **Working days** — edit `_available_dates()` in `bot.py` (Sundays are skipped by default).
- **Booking horizon** — change the `days=5` argument of `_available_dates()`.

## Notes

- Sessions live in memory; restarting the bot mid-booking resets unfinished forms (saved leads are kept in SQLite).
- For high-load deployments, long polling can be replaced with a webhook (e.g. a small Flask/FastAPI endpoint calling `bot.handle_update`).
