# Architecture — SubConv v2

## Browser UI

`template.html` and numbered `js/` modules are bundled by `build.js` into a standalone `index.html`. The default `SUBCONV_RELAY_ORIGIN` is empty, so the generic release is offline-capable and online URL mode defaults to direct browser fetch (subject to source CORS); third-party proxies require an explicit choice and confirmation; it does not call a maintainer-hosted relay. A deployment-specific build may set an owned HTTPS origin, e.g. `SUBCONV_RELAY_ORIGIN=https://subconv.example.com node build.js`, and must be served from that same origin. Do not distribute that personalized output as the generic public single-file release.

## Optional self-hosted relay

`fetch_proxy_v2.py` is optional and should bind only to loopback behind Nginx. `converter.py` uses PyYAML; install it for conversion, persistent filter and merge/rebuild features. The backend accepts `X-Subconv-Token` for protected internal operations. Nginx maps same-origin `POST` JSON `/my-fetch`, `/my-create` and `/my-update` to `/fetch`, `/create`, `/update`, injects the backend token in that header, and requires HTTPS plus Basic Auth. Do not pass tokens or subscription URLs in query parameters. Do not expose backend `/fetch`, `/create`, `/update`, `/refresh`, or port 8787 publicly.

Read-only routes are `GET /health`, `GET /substat/<id>` and client-facing `GET /sub/<id>`. Basic Auth applies to owner browser operations; it cannot protect `/sub/<id>` from compatible clients, so its opaque ID is a bearer credential. Nginx must disable proxy cache and access logging for API routes, suppress backend CORS headers, and avoid logging request bodies/credentials at any upstream CDN/WAF.

The default `--ttl 900` is a 15-minute application cache, filled on demand by requests—not a periodic background fetch. Relay records persist upstream URL/UA/settings; cache files persist upstream payload. Operators can read them, so filesystem permissions, backups and logs are inside the privacy boundary. Response headers remain `Cache-Control: no-store`.

## Data flow

```text
unbound public single-file ──► offline/local processing or direct URL (CORS permitting)

same-origin personalized UI ── POST JSON + Basic Auth ──► Nginx
                                                        │ inject X-Subconv-Token
                                                        ▼
                                               loopback fetch_proxy_v2
                                                        │ SSRF-checked fetch
                                                        ▼
                                               user-selected upstream

subscription client ── GET /sub/<opaque-id> ──► Nginx ──► loopback relay ──► upstream/cache
```
