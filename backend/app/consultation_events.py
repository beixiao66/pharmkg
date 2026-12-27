"""Single-worker WebSocket notifications. Clients re-fetch data via authenticated HTTP."""

import asyncio
import time
from threading import Lock

from fastapi import WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from app.db import SessionLocal
from app.models import AppUser
from app.security import decode_access_token

_lock = Lock()
_listeners = {}


def _identify(token: str):
    payload = decode_access_token(token)
    if not payload or not payload.get('exp') or not str(payload.get('sub', '')).isdigit():
        return None
    with SessionLocal() as database:
        user = database.get(AppUser, int(payload['sub']))
        if (user and user.is_active and user.role in ('doctor', 'user')
                and user.auth_version == payload.get('version', 0)):
            return user.id, user.role, payload['exp']


def notify(*user_ids: int | None, queue_changed: bool = False) -> None:
    with _lock:
        for event, (loop, user_id, role) in _listeners.items():
            if user_id in user_ids or (queue_changed and role == 'doctor'):
                if not loop.is_closed():
                    loop.call_soon_threadsafe(event.set)


async def stream_updates(socket: WebSocket):
    await socket.accept()
    try:
        token = await asyncio.wait_for(socket.receive_text(), timeout=8)
        identity = await run_in_threadpool(_identify, token)
    except (asyncio.TimeoutError, ValueError, KeyError):
        identity = None
    except WebSocketDisconnect:
        return
    if not identity:
        await socket.close(code=4401)
        return
    user_id, role, expires = identity
    changed = asyncio.Event()
    with _lock:
        _listeners[changed] = (asyncio.get_running_loop(), user_id, role)
    incoming = asyncio.create_task(socket.receive())
    pending = asyncio.create_task(changed.wait())
    try:
        await socket.send_text('ready')
        while True:
            remaining = expires - time.time()
            if remaining <= 0:
                await socket.close(code=4401)
                return
            done, _ = await asyncio.wait((incoming, pending), timeout=min(25, remaining),
                                         return_when=asyncio.FIRST_COMPLETED)
            if incoming in done:
                if incoming.result()['type'] != 'websocket.disconnect':
                    await socket.close(code=1008)
                return
            if await run_in_threadpool(_identify, token) != identity:
                await socket.close(code=4401)
                return
            if pending in done:
                changed.clear()
                pending = asyncio.create_task(changed.wait())
                await socket.send_text('changed')
            else:
                await socket.send_text('heartbeat')
    except WebSocketDisconnect:
        pass
    finally:
        with _lock:
            _listeners.pop(changed, None)
        incoming.cancel()
        pending.cancel()
        await asyncio.gather(incoming, pending, return_exceptions=True)
