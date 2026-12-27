import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, patch

from telegram.error import BadRequest, TimedOut
from bot import Director, credentials
from show import State, SONGS, display, panel, CUES, listing


def message(text, chat=7, uid=7):
    return Obj(callback_query=None, message=Obj(text=text, from_user=Obj(id=uid),
               chat=Obj(type="private" if chat > 0 else "supergroup", id=chat)))


class ContainerConfigTests(unittest.TestCase):
    @patch("bot.dotenv_values", return_value={})
    @patch.dict(os.environ, {"BAND_BOT_NONINTERACTIVE": "1"}, clear=True)
    def test_runtime_credentials(self, _):
        with self.assertRaisesRegex(SystemExit, "BOT_TOKEN"):
            credentials()
        os.environ["BOT_TOKEN"] = "123:dummy"
        self.assertEqual(credentials()[1], 0)
        os.environ["DIRECTOR_ID"] = "17"
        self.assertEqual(credentials(), ("123:dummy", 17))
        os.environ["DIRECTOR_ID"] = "invalid"
        with self.assertRaisesRegex(SystemExit, "DIRECTOR_ID"):
            credentials()


class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "state.json"
        self.api = AsyncMock()
        self.api.send_message.return_value = Obj(message_id=42)
        self.d = Director(self.api, 7, self.path)
        self.d.panel_id = 42

    async def tap(self, data, uid=7, mid=42):
        return await self.d.callback(Obj(data=data, from_user=Obj(id=uid),
                                     message=Obj(chat=Obj(id=7), message_id=mid)))

    def test_show(self):
        self.assertEqual(len(SONGS), 18)
        self.assertIn("72 min", listing())
        for i in range(18):
            state = State().change(f"go{i}")
            self.assertIn(SONGS[i][0].upper(), display(state))
            self.assertIn(f"Song {i+1} of 18", display(state))
        self.assertIn("KEY CHANGE: B♭ → E♭", display(State(index=8)))
        self.assertIn("GROOVE CHANGE", display(State(index=5)))
        self.assertIn("3/4 → 4/4", display(State(index=5)))
        self.assertIn("FINAL SONG", display(State(index=17)))
        with self.assertRaises(ValueError):
            State(index=17).change("next")
        with self.assertRaises(ValueError):
            State().change("prev")
        self.assertEqual(State(index=7).change("prev").index, 6)
        self.assertEqual(State().change("skip").index, 2)

    async def test_taps_and_restart(self):
        for i, cue in enumerate(CUES):
            self.assertIsNone(await self.tap(f"0:cue{i}"))
            self.assertIn(cue.split(" ", 1)[1].upper(), display(self.d.state))
        await self.tap("0:repeat")
        self.assertEqual(self.d.state.cue, "Repeat")
        await self.tap("0:clear")
        self.assertFalse(self.d.state.cue)
        await self.tap("0:custom")
        await self.d.handle(message("Sax in 4"))
        self.assertEqual(State.read(self.path).cue, "Sax in 4")
        await self.tap("0:next")
        self.assertTrue(await self.tap("0:next"))
        self.assertTrue(await self.tap("1:next"))
        restored = Director(self.api, 7, self.path)
        self.assertEqual(restored.state.index, 1)
        self.assertFalse(restored.state.cue)

    async def test_access(self):
        await self.d.handle(message("/setup", -90, 8))
        await self.d.handle(message("/reset", 8, 8))
        self.assertTrue(await self.tap("0:next", uid=8))
        self.assertTrue(await self.tap("0:next", mid=41))
        self.assertTrue(await self.tap("0:reset"))
        self.assertFalse(self.path.exists())
        await self.d.handle(message("/setup", -90))
        await self.d.handle(message("/setup", -91))
        self.assertEqual(self.d.state.group, -90)

    async def test_id_only_mode(self):
        self.d.uid = 0
        await self.d.handle(message("/myid"))
        self.api.send_message.assert_awaited_once_with(7, "Telegram ID: 7")
        await self.d.handle(message("/setup", -90))
        await self.d.handle(message("/panel"))
        self.assertTrue(await self.tap("0:next"))
        self.assertFalse(self.path.exists())
        self.assertEqual(self.api.send_message.await_count, 1)

    async def test_menus(self):
        await self.tap("0:jump")
        self.assertEqual(len(panel(self.d.state, self.d.menu)[1].inline_keyboard), 19)
        await self.tap("0:go17")
        self.assertEqual(self.d.state.index, 17)
        self.d.state = State(index=17)
        await self.d.handle(message("/reset"))
        self.assertEqual(self.d.state.index, 17)
        await self.tap("0:reset")
        self.assertEqual(self.d.state.index, 0)
        self.d.state = State()
        await self.tap("0:sessions")
        await self.tap("0:go12")
        self.assertEqual(self.d.state.index, 12)

    async def test_pin_retry_restart(self):
        self.d.panel_id = None
        await self.d.handle(message("/setup", -90))
        await self.d.sync()
        self.api.pin_chat_message.assert_awaited_once_with(-90, 42, disable_notification=True)
        self.d.commit(self.d.state.change("next"))
        self.api.edit_message_text.side_effect = [TimedOut(), True, BadRequest("Message is not modified")]
        await self.d.sync()
        self.assertIn("retry", self.d.status)
        self.d.retry_at = 0
        await self.d.sync()
        self.assertIn("Live", self.d.status)
        restored = Director(self.api, 7, self.path)
        await restored.sync()
        self.api.send_message.assert_awaited_once()
        for call in self.api.edit_message_text.await_args_list:
            self.assertEqual((call.kwargs["chat_id"], call.kwargs["message_id"]), (-90, 42))
            self.assertIn("MO NDA NASE", call.kwargs["text"])

    async def test_live_loop(self):
        task = asyncio.create_task(self.d.worker())
        try:
            await self.d.handle(message("/setup", -90))
            await asyncio.sleep(.03)
            await self.tap("0:cue0")
            await asyncio.sleep(.03)
            self.assertIn("SAX SOLO", self.d.sent)
            self.assertEqual(self.api.send_message.await_count, 1)
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
