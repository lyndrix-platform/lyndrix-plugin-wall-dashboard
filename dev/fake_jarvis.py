"""A stand-in for the Jarvis satellite server, for the preview only.

Speaks protocol v0 (see ``app/ui/react/lib/jarvis.ts``) well enough to drive
the tablet card through every state: it checks ``hello``, closes with
4400/4401/4409 like the real server, and after about a second of microphone
audio plays a wake cue (22 050 Hz), shows a question and answer, and plays a
short reply (24 000 Hz — the rate changes between plays on purpose).

``/dev/jarvis/log`` reports what the tablet sent (frame sizes, pongs,
``playback_done`` with timing, mute), ``/dev/jarvis/{command}`` makes the
server stop a play, close the socket with a code, or go silent. No real audio,
no real names; the token is a fixed preview value.
"""

from __future__ import annotations

import asyncio
import json
import math
import struct
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

PREVIEW_TOKENS = {"tablet-preview": "preview-token", "tablet-two": "preview-token-two"}
FRAME_BYTES = 640


def _tone(rate: int, seconds: float, freq: float) -> bytes:
    count = int(rate * seconds)
    fade = max(1, int(rate * 0.01))
    samples = []
    for i in range(count):
        envelope = min(1.0, i / fade, (count - i) / fade)
        samples.append(int(0.25 * envelope * 32767 * math.sin(2 * math.pi * freq * i / rate)))
    return struct.pack(f"<{count}h", *samples)


class FakeJarvis:
    def __init__(self, ping_seconds: float = 15.0) -> None:
        self.ping_seconds = ping_seconds
        self.sockets: dict[str, WebSocket] = {}
        self.silent = False
        self._tasks: set[asyncio.Task[None]] = set()
        self.reset()

    def _spawn(self, coro: Any) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def reset(self) -> None:
        self.log: dict[str, Any] = {
            "hellos": [],
            "frames": 0,
            "frame_sizes": {},
            "pongs": 0,
            "mutes": [],
            "done": [],
            "plays": [],
            "closes": [],
            "token_in_url": False,
        }

    def router(self) -> APIRouter:
        router = APIRouter()

        @router.get("/dev/jarvis/log")
        async def read_log() -> dict[str, Any]:
            return self.log

        @router.post("/dev/jarvis/reset")
        async def reset() -> dict[str, bool]:
            self.reset()
            return {"ok": True}

        @router.post("/dev/jarvis/stop")
        async def stop() -> dict[str, int]:
            for ws in list(self.sockets.values()):
                await ws.send_text(json.dumps({"type": "stop"}))
            return {"sent": len(self.sockets)}

        @router.post("/dev/jarvis/close/{code}")
        async def close(code: int) -> dict[str, int]:
            for ws in list(self.sockets.values()):
                await ws.close(code)
            self.sockets.clear()
            return {"closed": code}

        @router.post("/dev/jarvis/silent/{on}")
        async def silent(on: int) -> dict[str, bool]:
            self.silent = bool(on)
            return {"silent": self.silent}

        @router.post("/dev/jarvis/talk")
        async def talk() -> dict[str, int]:
            for ws in list(self.sockets.values()):
                self._spawn(self._conversation(ws, long=True))
            return {"sent": len(self.sockets)}

        @router.websocket("/jarvis/{client_id}")
        async def socket(ws: WebSocket, client_id: str) -> None:
            await self.serve(ws, client_id)

        return router

    async def serve(self, ws: WebSocket, client_id: str) -> None:
        await ws.accept()
        if "token" in ws.url.query or any(t in str(ws.url) for t in PREVIEW_TOKENS.values()):
            self.log["token_in_url"] = True
        try:
            hello = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=5))
        except Exception:
            await ws.close(4400)
            return
        self.log["hellos"].append({k: v for k, v in hello.items() if k != "token"} | {"token_ok": None})
        if hello.get("type") != "hello" or hello.get("proto") != 0 or hello.get("sample_rate") != 16000:
            self.log["closes"].append(4400)
            await ws.close(4400)
            return
        token_ok = PREVIEW_TOKENS.get(client_id) == hello.get("token") and hello.get("client") == client_id
        self.log["hellos"][-1]["token_ok"] = token_ok
        if not token_ok:
            self.log["closes"].append(4401)
            await ws.close(4401)
            return
        old = self.sockets.get(client_id)
        self.sockets[client_id] = ws
        if old is not None:
            self.log["closes"].append(4409)
            try:
                await old.close(4409)
            except RuntimeError:
                pass
        await ws.send_text(json.dumps({"type": "state", "state": "listening"}))
        pinger = asyncio.create_task(self._ping(ws))
        heard = 0
        try:
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if message.get("bytes") is not None:
                    size = len(message["bytes"])
                    self.log["frames"] += 1
                    self.log["frame_sizes"][str(size)] = self.log["frame_sizes"].get(str(size), 0) + 1
                    heard += 1
                    if heard == 50:  # one second of audio: "wake word"
                        self._spawn(self._conversation(ws))
                    continue
                data = json.loads(message.get("text") or "{}")
                kind = data.get("type")
                if kind == "pong":
                    self.log["pongs"] += 1
                elif kind == "mute":
                    self.log["mutes"].append(bool(data.get("on")))
                    await ws.send_text(
                        json.dumps({"type": "state", "state": "muted" if data.get("on") else "listening"})
                    )
                elif kind == "playback_done":
                    play = next((p for p in self.log["plays"] if p["id"] == data.get("id")), None)
                    entry = {"id": data.get("id"), "at": time.monotonic()}
                    if play:
                        entry["after_end_s"] = round(time.monotonic() - play["end_sent"], 3)
                        entry["duration_s"] = play["duration_s"]
                    self.log["done"].append(entry)
        except WebSocketDisconnect:
            pass
        finally:
            pinger.cancel()
            if self.sockets.get(client_id) is ws:
                del self.sockets[client_id]

    async def _ping(self, ws: WebSocket) -> None:
        while True:
            await asyncio.sleep(self.ping_seconds)
            if not self.silent:
                await ws.send_text(json.dumps({"type": "ping"}))

    async def _play(self, ws: WebSocket, play_id: str, rate: int, seconds: float, freq: float) -> None:
        pcm = _tone(rate, seconds, freq)
        await ws.send_text(
            json.dumps({"type": "play_start", "id": play_id, "sample_rate": rate, "channels": 1, "format": "pcm16le"})
        )
        # Odd chunk sizes on purpose: a frame may split a sample.
        chunk = int(rate * 0.04) * 2 + 1
        for start in range(0, len(pcm), chunk):
            await ws.send_bytes(pcm[start : start + chunk])
            await asyncio.sleep(0.02)
        await ws.send_text(json.dumps({"type": "play_end", "id": play_id}))
        self.log["plays"].append({"id": play_id, "rate": rate, "duration_s": seconds, "end_sent": time.monotonic()})

    async def _conversation(self, ws: WebSocket, long: bool = False) -> None:
        try:
            send = ws.send_text
            n = len(self.log["plays"])
            await self._play(ws, f"cue-{n}", 22050, 0.15, 880)
            await send(json.dumps({"type": "state", "state": "recording"}))
            await asyncio.sleep(1.2)
            await send(json.dumps({"type": "state", "state": "thinking"}))
            await asyncio.sleep(0.8)
            await send(json.dumps({"type": "state", "state": "speaking"}))
            await self._play(ws, f"reply-{n}", 24000, 4.0 if long else 1.2, 330)
            await asyncio.sleep(4.5 if long else 1.5)
            # Like the real server: the answer text after the play, then a follow-up window.
            await send(
                json.dumps(
                    {
                        "type": "turn",
                        "question": "Wie warm ist es im Wohnzimmer?",
                        "answer": "Im Wohnzimmer sind es gerade 21,5 Grad.",
                        "speaker": None,
                    }
                )
            )
            await send(json.dumps({"type": "state", "state": "listening", "detail": "followup"}))
            await asyncio.sleep(2.0)
            await send(json.dumps({"type": "state", "state": "listening"}))
        except (RuntimeError, WebSocketDisconnect):
            pass
