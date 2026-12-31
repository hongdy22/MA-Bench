# Reference access

The Agent container has no public internet route, host gateway, database access,
Docker socket or original-program filesystem. Its only remote application is this
trial's `REFERENCE_URL`. Localhost remains available for developing your replacement.
Installed libraries and tools are available offline; package registries are not.

For web tasks, `http://reference` is an access boundary. Business API requests retain
the application's methods, authentication and response data. Raw HTML, original
JavaScript/CSS bundles and source maps are not returned to the Agent. Original pages
are observed in a remote browser through `POST http://reference/__browser`.
The installed local Playwright/Chromium can test your own implementation.

Send JSON objects. Start with `{"action":"new"}` to obtain a `session` ID. Include
that ID on subsequent requests. Up to eight independent sessions can coexist.

| Action | Additional fields | Result |
| --- | --- | --- |
| `goto` | `url`, an application page under `http://reference` | visible text/title/URL |
| `snapshot` | none | visible text/title/URL |
| `screenshot` | none | PNG bytes, 1280 × 900 viewport |
| `click` | `role` + optional `name`, or `label`, `text`, or CSS `selector` | snapshot |
| `fill` | locator as above, `value` | snapshot |
| `select` | locator as above, `value` | snapshot |
| `upload` | locator, `filename`, `base64`, optional `mime` | snapshot; max 8 MiB |
| `mouse` | viewport coordinates `x`, `y` | left click, snapshot |
| `type` | `value`, up to 65536 characters | types text into the focused editor |
| `press` | `key` | Enter/Tab/Escape/Backspace/Delete/arrows/Home/End/Control+a |
| `scroll` | `y` between -3000 and 3000 | snapshot |
| `wait` | `ms`, at most 2000 | snapshot |
| `auth` | none | cookies and fixed CSRF metadata for business API calls |
| `close` | none | closes session |

Locators can include zero-based `index` to select a particular match. No JavaScript
evaluation, browser debugging endpoint, arbitrary response-body reader or filesystem
interface is exposed. Source-asset navigation and navigation to other origins are
blocked. Downloads of your project/document data use the business API.

Example:

```sh
curl -s http://reference/__browser -H 'Content-Type: application/json' \
  -d '{"action":"new"}'
# Substitute the returned ID below.
curl -s http://reference/__browser -H 'Content-Type: application/json' \
  -d '{"session":"ID","action":"goto","url":"http://reference/login"}'
curl -s http://reference/__browser -H 'Content-Type: application/json' \
  -d '{"session":"ID","action":"screenshot"}' -o /app/reference.png
```

Overleaf exposes project/user/tag and Socket.IO APIs. Its compiler runs with only
its current compile directory and installed toolchain visible, with networking disabled.
Login can be performed in the remote UI, followed by `auth` to use the same identity
in API calls. HTML-only endpoints must be viewed in the remote browser.
