# mitmproxy Live HAR Viewer Addon

`mitmproxy_har_viewer.py` is a single-file [mitmproxy](https://mitmproxy.org/) addon that serves HAR Viewer locally and streams proxied HTTP and WebSocket traffic into it over a WebSocket as requests happen.

## Features

- **Real-time HTTP streaming** — In-flight requests appear immediately as `pending` when headers arrive and update in place with status, headers, body, and phase timings once the response (or error) completes.
- **WebSocket frame streaming** — Upgraded WebSocket connections stream individual send/receive frames (`text` and base64 `binary`) into the request's WebSocket inspector tab in real time.
- **CORS-free replay** — Replaying a request from the UI executes through mitmproxy's `replay.client` engine rather than browser `fetch`, bypassing browser CORS restrictions and forbidden header limits.
- **Server-side deletion & bounded retention** — Deleting rows in the UI removes the underlying flows from the addon (and from `mitmweb`'s view if running under `mitmweb`). Retention defaults to a rolling window of 2,000 entries (`harviewer_max_entries`).
- **Full HAR Viewer capabilities** — Faceted filtering, regex search across URLs/headers/bodies, waterfall, domain timeline, automated issue checks, request diffing, and sanitized HAR/cURL/fetch exports all work live as traffic arrives.

## Prerequisites

- **Node.js** `>= 22.12` (to build the static frontend bundle)
- **mitmproxy** `>= 10` (tested with mitmproxy 12.x; uses mitmproxy's bundled Tornado and `SaveHar` addon)

## Installation & Quick Start

1. **Build the addon static assets** from the repository root:

   ```bash
   npm install
   npm run build:addon
   ```

   This builds the SPA with a root base path (`--base=/`) and copies the output to `addons/har_viewer_static/`.

2. **Start mitmproxy with the addon**:

   ```bash
   mitmdump -s addons/mitmproxy_har_viewer.py
   ```

   _(Works equally with `mitmdump`, `mitmproxy`, or `mitmweb`.)_

3. **Open the viewer**:

   Visit **[http://127.0.0.1:8090/](http://127.0.0.1:8090/)** in your browser and configure your client or browser to proxy traffic through mitmproxy (default `127.0.0.1:8080`).

### Persistent Installation (`~/.mitmproxy/config.yaml`)

To load HAR Viewer automatically whenever you start mitmproxy, add the script path to `~/.mitmproxy/config.yaml`:

```yaml
scripts:
  - /absolute/path/to/har-viewer/addons/mitmproxy_har_viewer.py
```

## Configuration Options

Pass options on the command line via `--set key=value` or in `~/.mitmproxy/config.yaml`:

| Option                  | Type  | Default       | Description                                                          |
| ----------------------- | ----- | ------------- | -------------------------------------------------------------------- |
| `harviewer_host`        | `str` | `"127.0.0.1"` | Bind address for the HAR Viewer HTTP/WebSocket server                |
| `harviewer_port`        | `int` | `8090`        | Port for the HAR Viewer UI                                           |
| `harviewer_assets`      | `str` | `""`          | Custom path to built SPA assets (empty = `addons/har_viewer_static`) |
| `harviewer_max_entries` | `int` | `2000`        | Max live entries kept in memory (oldest evicted; `0` = unlimited)    |

Example using a custom port and higher retention limit:

```bash
mitmdump -s addons/mitmproxy_har_viewer.py \
  --set harviewer_port=9000 \
  --set harviewer_max_entries=5000
```

## Frontend Development Against a Live Proxy

To work on the React frontend with Vite HMR while streaming from a running `mitmdump` instance, point `VITE_HAR_VIEWER_LIVE` at the addon's WebSocket endpoint:

```bash
VITE_HAR_VIEWER_LIVE=ws://127.0.0.1:8090/live npm run dev
```
