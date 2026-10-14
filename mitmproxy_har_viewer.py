from __future__ import annotations

import asyncio
import base64
import json
import mimetypes
import pathlib
import time
from typing import Any

import mitmproxy.ctx as ctx
from mitmproxy import http, version
from mitmproxy.addons.savehar import SaveHar
from mitmproxy.connection import Server
from mitmproxy.websocket import WebSocketMessage
import tornado.httpserver
import tornado.ioloop
import tornado.web
import tornado.websocket

mimetypes.add_type("text/javascript", ".js")

CSP_HEADER = (
    "default-src 'self'; "
    "connect-src 'self' ws: wss:; "
    "img-src 'self' data:; "
    "style-src 'self' 'unsafe-inline'; "
    "script-src 'self' 'unsafe-inline'; "
    "worker-src 'self'; "
    "font-src 'self'"
)


def _set_security_headers(handler: tornado.web.RequestHandler) -> None:
    handler.set_header("Content-Security-Policy", CSP_HEADER)
    handler.set_header("X-Content-Type-Options", "nosniff")
    handler.set_header("X-Frame-Options", "DENY")


class BaseRequestHandler(tornado.web.RequestHandler):
    def set_default_headers(self) -> None:
        _set_security_headers(self)


class IndexHandler(BaseRequestHandler):
    def initialize(self, assets_dir: pathlib.Path) -> None:
        self.assets_dir = assets_dir

    def get(self) -> None:
        index_path = self.assets_dir / "index.html"
        if not index_path.is_file():
            self.set_status(500)
            self.set_header("Content-Type", "text/plain; charset=utf-8")
            self.write("HAR Viewer assets missing. Run `npm run build:addon`.\n")
            return
        html = index_path.read_text(encoding="utf-8")
        tag = '<script src="/live-config.js"></script>'
        if "</head>" in html:
            html = html.replace("</head>", f"{tag}</head>", 1)
        else:
            html = tag + html
        self.set_header("Content-Type", "text/html; charset=utf-8")
        self.write(html)


class LiveConfigHandler(BaseRequestHandler):
    def get(self) -> None:
        self.set_header("Content-Type", "text/javascript")
        self.write('window.HAR_VIEWER_LIVE = {"url":"/live"};\n')


class StaticAssetHandler(tornado.web.StaticFileHandler):
    def set_default_headers(self) -> None:
        _set_security_headers(self)


class LiveConnection(tornado.websocket.WebSocketHandler):
    addon: HarViewerAddon
    queue: asyncio.Queue[str]
    task: asyncio.Task[None]

    def set_default_headers(self) -> None:
        _set_security_headers(self)

    def initialize(self, addon: HarViewerAddon) -> None:
        self.addon = addon

    def open(self, *args: str, **kwargs: str) -> None:
        self.queue = asyncio.Queue()  # ponytail: unbounded queue, same trade-off as mitmweb
        self.task = asyncio.create_task(self._send_task())
        self.addon.register(self)
        self.send(
            {
                "type": "hello",
                "creator": {"name": "mitmproxy", "version": version.VERSION},
                "label": "mitmproxy live",
            }
        )
        self.send(
            {
                "type": "snapshot",
                "entries": [
                    {"id": eid, "entry": entry}
                    for eid, entry in self.addon.entries.items()
                ],
            }
        )

    def on_close(self) -> None:
        self.addon.unregister(self)
        if hasattr(self, "task"):
            self.task.cancel()

    def send(self, obj: dict[str, Any]) -> None:
        self.queue.put_nowait(json.dumps(obj, ensure_ascii=False))

    async def _send_task(self) -> None:
        try:
            while True:
                msg = await self.queue.get()
                await self.write_message(msg)
        except (asyncio.CancelledError, tornado.websocket.WebSocketClosedError):
            pass

    def on_message(self, raw: str | bytes) -> None:
        try:
            data = json.loads(raw)
        except Exception as exc:
            ctx.log.warn(f"harviewer: invalid WS JSON: {exc}")
            return
        if not isinstance(data, dict):
            return
        self.addon.command(self, data)


class _PendingReplay:
    def __init__(
        self,
        request_id: str,
        client: LiveConnection,
        started: float,
        timer: asyncio.TimerHandle | None = None,
    ) -> None:
        self.request_id = request_id
        self.client = client
        self.started = started
        self.timer = timer


def _websocket_message_json(message: WebSocketMessage) -> dict[str, Any]:
    if message.is_text:
        data = message.text
    else:
        data = base64.b64encode(message.content).decode()
    return {
        "type": "send" if message.from_client else "receive",
        "time": message.timestamp,
        "opcode": message.type.value,
        "data": data,
    }


class HarViewerAddon:
    def __init__(self) -> None:
        self.savehar = SaveHar()
        self.entries: dict[int, dict[str, Any]] = {}
        self.entry_ids: dict[str, int] = {}
        self.flows: dict[int, http.HTTPFlow] = {}
        self.conn_times: dict[str, tuple[float, float]] = {}
        self.servers_seen: set[Server] = set()
        self.clients: set[LiveConnection] = set()
        self.pending: dict[int, _PendingReplay] = {}
        self.next_id = 1
        self.http_server: tornado.httpserver.HTTPServer | None = None

    def load(self, loader: Any) -> None:
        loader.add_option(
            "harviewer_host",
            str,
            "127.0.0.1",
            "HAR Viewer UI bind address",
        )
        loader.add_option(
            "harviewer_port",
            int,
            8090,
            "HAR Viewer UI port",
        )
        loader.add_option(
            "harviewer_assets",
            str,
            "",
            "Path to the built SPA; empty = bundled addons/har_viewer_static",
        )
        loader.add_option(
            "harviewer_max_entries",
            int,
            2000,
            "Live entries retained (oldest evicted); 0 = unlimited",
        )

    def running(self) -> None:
        raw_assets = ctx.options.harviewer_assets
        assets_dir = (
            pathlib.Path(raw_assets)
            if raw_assets
            else pathlib.Path(__file__).parent / "har_viewer_static"
        ).resolve()
        if not (assets_dir / "index.html").is_file():
            ctx.log.error(
                f"HAR Viewer assets not found at {assets_dir / 'index.html'} — run `npm run build:addon`"
            )
            return

        tornado.ioloop.IOLoop.current()
        app = tornado.web.Application(
            [
                (r"/", IndexHandler, {"assets_dir": assets_dir}),
                (r"/live-config.js", LiveConfigHandler),
                (r"/live", LiveConnection, {"addon": self}),
                (r"/(.*)", StaticAssetHandler, {"path": str(assets_dir)}),
            ],
             websocket_max_message_size=100 * 1024 * 1024,
        )
        host = ctx.options.harviewer_host
        port = ctx.options.harviewer_port
        server = tornado.httpserver.HTTPServer(app)
        try:
            server.listen(port, host)
        except OSError as exc:
            ctx.log.error(
                f"HAR Viewer could not listen on {host}:{port} ({exc}) — try `--set harviewer_port=...`"
            )
            return
        self.http_server = server
        ctx.log.info(f"HAR Viewer live at http://{host}:{port}/")

    def done(self) -> None:
        if self.http_server is not None:
            self.http_server.stop()
            self.http_server = None
        for client in list(self.clients):
            try:
                client.close()
            except Exception:
                pass
        self.clients.clear()
        for flow_id, pend in list(self.pending.items()):
            if pend.timer is not None:
                pend.timer.cancel()
        self.pending.clear()

    def register(self, client: LiveConnection) -> None:
        self.clients.add(client)

    def unregister(self, client: LiveConnection) -> None:
        self.clients.discard(client)

    def _broadcast(self, obj: dict[str, Any]) -> None:
        if not self.clients:
            return
        for client in list(self.clients):
            client.send(obj)

    def _ensure_id(self, flow: http.HTTPFlow) -> int:
        existing = self.entry_ids.get(flow.id)
        if existing is not None:
            return existing
        eid = self.next_id
        self.entry_ids[flow.id] = eid
        self.next_id += 1
        return eid

    def _entry_json(self, flow: http.HTTPFlow) -> dict[str, Any]:
        entry = self.savehar.flow_entry(flow, self.servers_seen)
        key = flow.id
        if key in self.conn_times:
            entry["timings"]["connect"], entry["timings"]["ssl"] = self.conn_times[key]
        else:
            self.conn_times[key] = (
                entry["timings"]["connect"],
                entry["timings"]["ssl"],
            )
        if flow.response is None and flow.error is None:
            entry["response"]["_pending"] = True
        return entry

    def _evict_entry(self, eid: int) -> None:
        self.entries.pop(eid, None)
        flow = self.flows.pop(eid, None)
        if flow is not None:
            self.entry_ids.pop(flow.id, None)
            self.conn_times.pop(flow.id, None)
        pend = self.pending.pop(eid, None)
        if pend is not None:
            if pend.timer is not None:
                pend.timer.cancel()
            if pend.client in self.clients:
                pend.client.send(
                    {
                        "type": "replay/error",
                        "requestId": pend.request_id,
                        "message": "Request was evicted before replay completed",
                    }
                )

    def _store(self, eid: int, flow: http.HTTPFlow, entry: dict[str, Any]) -> None:
        self.entries[eid] = entry
        self.flows[eid] = flow
        max_entries = ctx.options.harviewer_max_entries
        if max_entries > 0:
            evicted: list[int] = []
            while len(self.entries) > max_entries:
                oldest_id = next(iter(self.entries))
                if oldest_id == eid and len(self.entries) == 1:
                    break
                self._evict_entry(oldest_id)
                evicted.append(oldest_id)
            if evicted:
                self._broadcast({"type": "entries/remove", "ids": evicted})

    def request(self, flow: http.HTTPFlow) -> None:
        if not isinstance(flow, http.HTTPFlow):
            return
        is_new = flow.id not in self.entry_ids
        eid = self._ensure_id(flow)
        entry = self._entry_json(flow)
        self._store(eid, flow, entry)
        msg_type = "entries/add" if is_new else "entries/update"
        self._broadcast({"type": msg_type, "entries": [{"id": eid, "entry": entry}]})

    def _finish_flow(self, flow: http.HTTPFlow) -> None:
        if not isinstance(flow, http.HTTPFlow):
            return
        is_new = flow.id not in self.entry_ids
        eid = self._ensure_id(flow)
        entry = self._entry_json(flow)
        self._store(eid, flow, entry)
        msg_type = "entries/add" if is_new else "entries/update"
        self._broadcast({"type": msg_type, "entries": [{"id": eid, "entry": entry}]})

        pend = self.pending.pop(eid, None)
        if pend is not None:
            if pend.timer is not None:
                pend.timer.cancel()
            if pend.client in self.clients:
                if flow.response is not None:
                    full_text = flow.response.get_text(strict=False) or ""
                    body = full_text[:200_000]
                    pend.client.send(
                        {
                            "type": "replay/result",
                            "requestId": pend.request_id,
                            "status": flow.response.status_code,
                            "statusText": flow.response.reason,
                            "headers": [
                                [k, v]
                                for k, v in flow.response.headers.items(multi=True)
                            ],
                            "body": body,
                            "bodyTruncated": len(full_text) > 200_000,
                            "durationMs": round(
                                (time.monotonic() - pend.started) * 1000
                            ),
                        }
                    )
                else:
                    err_msg = flow.error.msg if flow.error else "Replay failed"
                    pend.client.send(
                        {
                            "type": "replay/error",
                            "requestId": pend.request_id,
                            "message": err_msg,
                        }
                    )

    def response(self, flow: http.HTTPFlow) -> None:
        self._finish_flow(flow)

    def error(self, flow: http.HTTPFlow) -> None:
        self._finish_flow(flow)

    def websocket_message(self, flow: http.HTTPFlow) -> None:
        if not isinstance(flow, http.HTTPFlow) or not flow.websocket:
            return
        if not flow.websocket.messages:
            return
        eid = self._ensure_id(flow)
        msg = _websocket_message_json(flow.websocket.messages[-1])
        if eid in self.entries:
            ws_list = self.entries[eid].setdefault("_webSocketMessages", [])
            ws_list.append(msg)
        self._broadcast({"type": "ws/messages", "id": eid, "messages": [msg]})

    def command(self, client: LiveConnection, data: dict[str, Any]) -> None:
        cmd_type = data.get("type")
        if cmd_type == "replay":
            self._handle_replay(client, data)
        elif cmd_type == "delete":
            self._handle_delete(data)
        else:
            ctx.log.warn(f"harviewer: unknown command type: {cmd_type!r}")

    def _handle_replay(self, client: LiveConnection, data: dict[str, Any]) -> None:
        request_id = str(data.get("requestId", ""))
        raw_id = data.get("id")
        if not isinstance(raw_id, int):
            client.send(
                {
                    "type": "replay/error",
                    "requestId": request_id,
                    "message": "Unknown request",
                }
            )
            return
        flow = self.flows.get(raw_id)
        if flow is None:
            client.send(
                {
                    "type": "replay/error",
                    "requestId": request_id,
                    "message": "Unknown request",
                }
            )
            return

        cp = ctx.master.addons.get("clientplayback")
        if cp is not None:
            verdict = cp.check(flow)
            if verdict is not None:
                client.send(
                    {
                        "type": "replay/error",
                        "requestId": request_id,
                        "message": verdict,
                    }
                )
                return

        prev = self.pending.pop(raw_id, None)
        if prev is not None and prev.timer is not None:
            prev.timer.cancel()

        loop = asyncio.get_running_loop()

        def _on_timeout() -> None:
            pend = self.pending.pop(raw_id, None)
            if pend is not None and pend.client in self.clients:
                pend.client.send(
                    {
                        "type": "replay/error",
                        "requestId": pend.request_id,
                        "message": "Replay timed out after 60s",
                    }
                )

        timer = loop.call_later(60.0, _on_timeout)
        self.pending[raw_id] = _PendingReplay(
            request_id=request_id,
            client=client,
            started=time.monotonic(),
            timer=timer,
        )
        try:
            ctx.master.commands.call("replay.client", [flow])
        except Exception as exc:
            pend = self.pending.pop(raw_id, None)
            if pend is not None and pend.timer is not None:
                pend.timer.cancel()
            client.send(
                {
                    "type": "replay/error",
                    "requestId": request_id,
                    "message": str(exc),
                }
            )

    def _handle_delete(self, data: dict[str, Any]) -> None:
        raw_id = data.get("id")
        if not isinstance(raw_id, int):
            return
        flow = self.flows.pop(raw_id, None)
        self.entries.pop(raw_id, None)
        if flow is not None:
            self.entry_ids.pop(flow.id, None)
            self.conn_times.pop(flow.id, None)
        pend = self.pending.pop(raw_id, None)
        if pend is not None and pend.timer is not None:
            pend.timer.cancel()
        if flow is not None:
            view = ctx.master.addons.get("view")
            if view is not None:
                try:
                    view.remove([flow])
                except Exception:
                    pass
        self._broadcast({"type": "entries/remove", "ids": [raw_id]})


addons = [HarViewerAddon()]
