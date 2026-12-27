import asyncio
import fcntl
import logging
import os
from pathlib import Path
import sys
from dataclasses import replace
from getpass import getpass
from time import monotonic

from dotenv import dotenv_values
from telegram import Bot
from telegram.error import BadRequest, Conflict, Forbidden, InvalidToken, RetryAfter, TelegramError

from show import ROOT, State, display, listing, panel

# HTTP request URLs contain the token. Report only fixed messages and error types.
logging.disable(logging.CRITICAL)
ENV = ROOT / ".env"
DATA_DIR = Path(os.getenv("BAND_BOT_DATA_DIR", ROOT))


def credentials():
    interactive = os.getenv("BAND_BOT_NONINTERACTIVE") != "1" and sys.stdin.isatty()
    config = {**dotenv_values(ENV, interpolate=False), **os.environ}
    token = (config.get("BOT_TOKEN") or "").strip()
    director = (config.get("DIRECTOR_ID") or "").strip()
    if not token:
        if not interactive:
            raise SystemExit("Set BOT_TOKEN in the runtime environment and redeploy.")
        token = getpass("Paste BotFather token (hidden), then press Return: ").strip()
    if not token or any(c.isspace() for c in token) or ":" not in token:
        raise SystemExit("Check BOT_TOKEN in .env")
    if not director and interactive:
        director = input("Director numeric ID (press Return for /myid only): ").strip()
    if director and (not director.isdecimal() or int(director) <= 0):
        raise SystemExit("Check DIRECTOR_ID in .env")
    if interactive and "BOT_TOKEN" not in os.environ and (
            not config.get("BOT_TOKEN") or not config.get("DIRECTOR_ID")):
        ENV.write_text(f"BOT_TOKEN={token}\nDIRECTOR_ID={director}\n")
        ENV.chmod(0o600)
    return token, int(director or 0)


def delay(error):
    if isinstance(error, RetryAfter):
        wait = error.retry_after
        return (wait.total_seconds() if hasattr(wait, "total_seconds") else wait) + 1
    return 3


async def edit(bot, chat, message, text, markup=None):
    try:
        await bot.edit_message_text(chat_id=chat, message_id=message, text=text,
                                    reply_markup=markup)
    except BadRequest as error:
        if "message is not modified" not in str(error).lower():
            raise


class Director:
    def __init__(self, bot, uid, path=DATA_DIR / "state.json"):
        self.bot, self.uid, self.path = bot, uid, path
        self.state = State.read(path)
        self.panel_id = None
        self.menu = "main"
        self.sent = None
        self.status = ""
        self.changed = asyncio.Event()
        self.lock = asyncio.Lock()
        self.create_requested = False
        self.panel_dirty = False
        self.retry_at = 0

    def commit(self, state):
        state.save(self.path)
        self.state = state
        self.changed.set()

    async def draw(self, fresh=False):
        if not self.panel_id and not fresh:
            return
        text, keys = panel(self.state, self.menu, self.status)
        if fresh:
            msg = await self.bot.send_message(self.uid, text, reply_markup=keys)
            self.panel_id = msg.message_id
        else:
            await edit(self.bot, self.uid, self.panel_id, text, keys)
        self.panel_dirty = False

    async def publish(self):
        s = self.state
        if not self.uid or not s.group:
            self.status = "⚠️ Run /setup in the band group."
            return
        text = display(s)
        if not s.post:
            if not self.create_requested:
                self.status = "⚠️ Run /setup again to create the display."
                return
            # A lost response could mean the message was delivered. Never loop sends.
            self.create_requested = False
            msg = await self.bot.send_message(s.group, text, disable_notification=True)
            s = replace(s, post=msg.message_id)
            self.commit(s)
            self.sent = text
        if self.sent != text:
            try:
                await edit(self.bot, s.group, s.post, text)
            except BadRequest as error:
                if "message to edit not found" not in str(error).lower():
                    raise
                self.commit(replace(s, post=0, pinned=False))
                self.create_requested = True
                self.status = "⚠️ Replacing deleted display…"
                return
            self.sent = text
        if not s.pinned:
            await self.bot.pin_chat_message(s.group, s.post, disable_notification=True)
            self.commit(replace(s, pinned=True))
        self.status = "✅ Live"

    async def sync(self):
        previous = self.status
        if monotonic() >= self.retry_at:
            try:
                await self.publish()
            except TelegramError as error:
                self.retry_at = monotonic() + delay(error)
                self.status = ("⚠️ Check send/pin rights and /setup." if
                               isinstance(error, (BadRequest, Forbidden))
                               else "⚠️ Telegram offline · retrying")
                print("Display update failed:", type(error).__name__)
        if self.panel_dirty or self.status != previous:
            try:
                await self.draw()
            except TelegramError as error:
                self.panel_dirty = True
                print("Panel update failed:", type(error).__name__, "Use /panel to reopen.")
                if isinstance(error, RetryAfter):
                    self.retry_at = monotonic() + delay(error)

    async def worker(self):
        self.changed.set()
        while True:
            await self.changed.wait()
            if self.retry_at > monotonic():
                await asyncio.sleep(self.retry_at - monotonic())
            async with self.lock:
                self.changed.clear()
                await self.sync()
                if self.panel_dirty or self.retry_at > monotonic():
                    self.retry_at = max(self.retry_at, monotonic()+2)
                    self.changed.set()

    async def callback(self, q):
        if (not self.uid or q.from_user.id != self.uid or not q.message
                or q.message.chat.id != self.uid or q.message.message_id != self.panel_id):
            return "Unavailable. Open /panel in private."
        _, keyboard = panel(self.state, self.menu)
        allowed = {b.callback_data for row in keyboard.inline_keyboard for b in row}
        if q.data not in allowed:
            return "Old button ignored"
        action = q.data.split(":", 1)[1]
        if action in ("main", "jump", "sessions", "custom"):
            self.menu = action
        else:
            try:
                state = self.state.change(action)
            except ValueError as error:
                return str(error)
            self.commit(state)
            self.menu = "main"
        self.panel_dirty = True
        self.changed.set()
        return None

    async def handle(self, update):
        if update.callback_query:
            q = update.callback_query
            async with self.lock:
                answer = await self.callback(q)
            await q.answer(text=answer)
            return
        msg = update.message
        if not msg or not msg.text or not msg.from_user:
            return
        chat, uid = msg.chat, msg.from_user.id
        private = chat.type == "private"
        cmd, _, mention = msg.text.split()[0].partition("@") if msg.text.strip() else ("","","")
        if cmd.startswith("/") and mention and mention.lower() != self.bot.username.lower():
            return
        if private and cmd == "/myid":
            await self.bot.send_message(uid, f"Telegram ID: {uid}")
            return
        if private and cmd == "/start" and uid != self.uid:
            await self.bot.send_message(uid, "Send /myid for your Telegram ID.")
            return
        if not self.uid or uid != self.uid:
            return
        async with self.lock:
            if not private:
                if cmd != "/setup" or chat.type not in ("group", "supergroup"):
                    return
                if self.state.group not in (0, chat.id):
                    await self.bot.send_message(uid, "Already linked to a different group.")
                    return
                self.create_requested = True
                self.commit(replace(self.state, group=chat.id, pinned=False))
                return
            if cmd in ("/start", "/panel", "/reset"):
                self.menu = "confirm" if cmd == "/reset" else "main"
                await self.draw(fresh=True)
            elif cmd == "/setlist":
                await self.bot.send_message(uid, listing())
            elif cmd == "/setup":
                await self.bot.send_message(uid, "Send /setup inside the band group.")
            elif self.menu == "custom" and not cmd.startswith("/"):
                cue = " ".join(msg.text.split())
                if not 1 <= len(cue) <= 100:
                    await self.bot.send_message(uid, "Use 1–100 characters.")
                    return
                self.commit(replace(self.state, cue=cue))
                self.menu = "main"
                self.panel_dirty = True


async def poll(bot, director):
    offset = None
    while True:
        try:
            updates = await bot.get_updates(offset=offset, timeout=25,
                                            allowed_updates=["message", "callback_query"])
        except (Conflict, InvalidToken):
            raise
        except TelegramError as error:
            print("Polling interrupted. Retrying.", type(error).__name__)
            await asyncio.sleep(delay(error))
            continue
        for update in updates:
            try:
                await director.handle(update)
            except TelegramError as error:
                print("Telegram request failed:", type(error).__name__, "Reopen /panel if needed.")
                if isinstance(error, RetryAfter):
                    await asyncio.sleep(delay(error))
            offset = update.update_id + 1


async def main():
    token, uid = credentials()
    bot = Bot(token)
    while True:
        try:
            await bot.initialize()
            break
        except InvalidToken:
            raise
        except TelegramError as error:
            print("Connecting to Telegram. Retrying.", type(error).__name__)
            await asyncio.sleep(delay(error))
    print(f"@{bot.username} online.", "DM /panel" if uid else
          "DM /myid, then set DIRECTOR_ID and restart.")
    director = Director(bot, uid)
    try:
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(director.worker())
            tasks.create_task(poll(bot, director))
    finally:
        await bot.shutdown()


if __name__ == "__main__":
    os.umask(0o077)
    lock = (DATA_DIR / ".bot.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("Already running. Only one bot may use the same state directory.")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Stopped.")
    except InvalidToken:
        raise SystemExit("Invalid token. Correct BOT_TOKEN in .env.")
    except ExceptionGroup as errors:
        raise SystemExit("Stopped: " + ", ".join(type(e).__name__ for e in errors.exceptions)
                         + ". Check connection, other polling processes and state.json.")
    except Exception as error:
        raise SystemExit(f"Startup failed ({type(error).__name__}). Check .env and JSON files.")
