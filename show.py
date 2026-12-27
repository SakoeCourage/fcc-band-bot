import json
import os
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from time import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

ROOT = Path(__file__).resolve().parent
SHOW = json.loads((ROOT / "setlist.json").read_text())
SESSIONS = SHOW["sessions"]
SONGS = [(title, key, session["style"], session["time"], n)
         for n, session in enumerate(SESSIONS, 1) for title, key in session["songs"]]
CUES = [
    "🎷 Sax Solo", "🎸 Guitar Solo", "🎹 Piano Solo", "🥁 Drum Solo",
    "🎸 Bass Solo", "🎶 Full Band", "🔉 Bring It Down", "🔊 Build Up",
    "🎵 Verse", "🎤 Chorus", "🌉 Bridge", "🔚 Outro", "✊ Hold", "🛑 End Song"
]


@dataclass(frozen=True)
class State:
    group: int = 0
    post: int = 0
    pinned: bool = False
    index: int = 0
    cue: str = ""
    revision: int = 0
    moved: float = 0

    @classmethod
    def read(cls, path):
        if not path.exists():
            return cls()
        state = cls(**json.loads(path.read_text()))
        if not 0 <= state.index < len(SONGS) or state.group > 0:
            raise ValueError("Check state.json and setlist.json")
        return state

    def save(self, path):
        temp = path.with_suffix(".json.tmp")
        with temp.open("w") as f:
            json.dump(asdict(self), f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        temp.replace(path)

    def change(self, action):
        target = self.index
        cue = self.cue
        if action in ("next", "prev", "skip", "reset") or action.startswith("go"):
            if action.startswith("go"):
                target = int(action[2:])
            else:
                target = {"prev": self.index-1, "next": self.index+1,
                          "skip": self.index+2, "reset": 0}[action]
            if not 0 <= target < len(SONGS):
                raise ValueError("No song there")
            if time() - self.moved < 1.2:
                raise ValueError("Wait a moment before moving again")
            return replace(self, index=target, cue="", moved=time(), revision=self.revision+1)
        if action == "repeat":
            cue = "Repeat"
        elif action == "clear":
            cue = ""
        elif action.startswith("cue"):
            cue = CUES[int(action[3:])].split(" ", 1)[1]
        else:
            raise ValueError("Unknown control")
        return replace(self, cue=cue)


def display(s):
    now, nxt, after = (SONGS[s.index:s.index+3] + [None, None])[:3]
    def block(song):
        title, key, style, meter, _ = song
        return (f"━━━━━━━━━━━━━━━━━━\n{title.upper()}\n\n🎼 KEY: {key}"
                f"\n🥁 GROOVE: {style.upper()}\n⏱ TIME SIGNATURE: {meter}")
    parts = [SHOW["event"], "🟢 NOW PLAYING\n" + block(now)]
    if s.cue:
        parts.append("📢 MD CUE: " + s.cue.upper())
    if nxt:
        parts.append("🟡 UP NEXT\n" + block(nxt))
        for i, name in enumerate(("KEY", "GROOVE", "METER"), 1):
            if now[i] != nxt[i]:
                parts.append(f"⚠️ {name} CHANGE: {now[i]} → {nxt[i]}")
    else:
        parts.append("🏁 FINAL SONG")
    if after:
        parts.append(f"⏭ FOLLOWING\n{after[0]} — {after[1]}")
    parts.append(f"Session {now[4]} of {len(SESSIONS)} | Song {s.index+1} of {len(SONGS)}")
    return "\n\n".join(parts)


def listing():
    lines = [SHOW["event"], f'~{SHOW["minutes_per_song"]} min each · ~{len(SONGS)*SHOW["minutes_per_song"]} min total']
    for i, (name, key, style, meter, session) in enumerate(SONGS):
        if not i or session != SONGS[i-1][4]:
            lines.append(f"\n{session} · {style} ({meter})")
        lines.append(f"{i+1}. {name} — {key}")
    return "\n".join(lines)


def panel(s, menu="main", status=""):
    def song(i):
        return f"{i+1}. {SONGS[i][0]} · {SONGS[i][1]}" if i < len(SONGS) else "End of set"
    text = f"🟢 {song(s.index)}\n🟡 {song(s.index+1)}\n📢 {s.cue or '—'}"
    if status:
        text += "\n" + status
    rows = []
    def row(*pairs):
        rows.append([InlineKeyboardButton(label, callback_data=f"{s.revision}:{action}")
                     for label, action in pairs])
    if menu == "main":
        row(("⏮ Previous", "prev"), ("▶ Next Song", "next"))
        row(("🔁 Repeat", "repeat"), ("⏭ Skip", "skip"))
        row(("📋 Jump to Song", "jump"), ("📂 Sessions", "sessions"))
        for i in range(0, len(CUES), 2):
            row((CUES[i], f"cue{i}"), (CUES[i+1], f"cue{i+1}"))
        row(("✍️ Custom Cue", "custom"), ("❌ Clear Cue", "clear"))
    else:
        if menu == "jump":
            for i in range(len(SONGS)):
                row((song(i), f"go{i}"))
        elif menu == "sessions":
            for n, session in enumerate(SESSIONS, 1):
                start = next(i for i, track in enumerate(SONGS) if track[4] == n)
                row((f'{n}. {session["style"]}', f"go{start}"))
        elif menu == "confirm":
            text += "\nReturn to song 1 and clear the cue?"
            row(("Yes, reset", "reset"))
        elif menu == "custom":
            text += "\nSend one text cue (up to 100 characters)."
        row(("↩ Back", "main"))
    return text, InlineKeyboardMarkup(rows)
