# mitmproxy Live HAR Viewer Addon

`mitmproxy_har_viewer.py` is a single-file [mitmproxy](https://mitmproxy.org/) addon that serves [HAR Viewer](https://github.com/0xpanadol/har-viewer) locally and streams proxied HTTP and WebSocket traffic into it over a WebSocket as requests happen. This repository packages the standalone mitmproxy addon with upstream `har-viewer` included as a git submodule.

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

1. **Clone with submodules**:

   ```bash
   git clone --recurse-submodules <repo-url>
   cd mitmproxy-har-viewer
   ```

   If you already cloned without `--recurse-submodules`, initialize the submodule:

   ```bash
   git submodule update --init
   ```

2. **Build the static assets**:

   ```bash
   node build-assets.mjs
   ```

   This installs dependencies in `har-viewer/` (if needed), builds the SPA with a root base path (`--base=/`), and copies `har-viewer/dist/` to `har_viewer_static/`.

3. **Start mitmproxy with the addon**:

   ```bash
   mitmdump -s mitmproxy_har_viewer.py
   ```

   _(Works equally with `mitmdump`, `mitmproxy`, or `mitmweb`.)_

4. **Open the viewer**:

   Visit **[http://127.0.0.1:8090/](http://127.0.0.1:8090/)** in your browser and configure your client or browser to proxy traffic through mitmproxy (default `127.0.0.1:8080`).

### Persistent Installation (`~/.mitmproxy/config.yaml`)

To load HAR Viewer automatically whenever you start mitmproxy, add the script path to `~/.mitmproxy/config.yaml` (see [`config.yml`](config.yml) for a full sample):

```yaml
scripts:
  - /absolute/path/to/mitmproxy-har-viewer/mitmproxy_har_viewer.py
```

## Configuration Options

Pass options on the command line via `--set key=value` or in `~/.mitmproxy/config.yaml`:

| Option                  | Type  | Default       | Description                                                   |
| ----------------------- | ----- | ------------- | ------------------------------------------------------------- |
| `harviewer_host`        | `str` | `"127.0.0.1"` | Bind address for the HAR Viewer HTTP/WebSocket server         |
| `harviewer_port`        | `int` | `8090`        | Port for the HAR Viewer UI                                    |
| `harviewer_assets`      | `str` | `""`          | Custom path to built SPA assets (empty = `har_viewer_static`) |
| `harviewer_max_entries` | `int` | `2000`        | Max live entries kept in memory (oldest evicted; `0` = unlimited) |

Example using a custom port and higher retention limit:

```bash
mitmdump -s mitmproxy_har_viewer.py \
  --set harviewer_port=9000 \
  --set harviewer_max_entries=5000
```

## Updating Upstream HAR Viewer

To pull the latest upstream `har-viewer` changes and rebuild `har_viewer_static/`:

```bash
git submodule update --remote har-viewer && node build-assets.mjs
```

## Frontend Development Against a Live Proxy

To work on the React frontend with Vite HMR while streaming from a running `mitmdump` instance, run from `har-viewer/` and point `VITE_HAR_VIEWER_STREAM` at the addon's WebSocket endpoint:

```bash
cd har-viewer
VITE_HAR_VIEWER_STREAM=ws://127.0.0.1:8090/live npm run dev
```
