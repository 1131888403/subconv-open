# Security policy and deployment security

Do not open public issues, pull requests, screenshots or logs containing subscription URLs (often credentials), relay IDs, management tokens, `SUBCONV_PROXY_TOKEN`, Basic Auth credentials, private keys, or server logs with secrets. Report vulnerabilities privately through GitHub Security Advisories or contact the repository owner through GitHub.

If any credential or bearer relay URL is exposed, revoke/delete the relay or rotate the relevant token immediately; removing a commit does not invalidate leaked credentials. Review service logs, Nginx/CDN/WAF logs, shell history, backups and local browser history as appropriate.

## Required self-hosting controls

- Use HTTPS end-to-end at the public edge; run `fetch_proxy_v2.py` as a restricted user bound only to `127.0.0.1`, not a public interface.
- Protect `/my-fetch`, `/my-create`, and `/my-update` with Nginx `auth_basic` backed by a private htpasswd file. Allow POST with `application/json` only. The browser UI uses same-origin JSON requests; do not enable permissive CORS for these owner endpoints. Backend `fetch_proxy_v2.py` accepts `X-Subconv-Token`: Nginx must overwrite any caller-provided header with its own server token. Never put the service token or upstream subscription URL in a query string.
- Publish only `/health`, `/sub/<id>`, `/substat/<id>`, and the authenticated `/my-*` aliases. Do not publish backend `/fetch`, `/create`, `/update`, `/refresh` or port 8787.
- `/sub/<id>` must remain usable by subscription clients without an interactive Basic Auth challenge. Its ID is a bearer secret; possession grants access. Keep it private and delete the relay on exposure. The separate management credential is also sensitive.
- Disable Nginx proxy caching (`proxy_cache off`) for relay/API routes and return `Cache-Control: no-store`. Disable access logs for paths that could contain IDs or query data, never log request bodies or Authorization, and hide backend CORS response headers at the reverse proxy. Ensure CDN/WAF, systemd journal, monitoring and backups do not retain sensitive request data.
- Protect `/etc/subconv-fetch.env`, `relays.json`, cache files, htpasswd and backups with restrictive ownership/modes. Relay storage and cache contain upstream URLs or returned subscription content and must never be placed under a public web root.
- Keep SSRF protections enabled; do not use this service as an open proxy. Do not commit real domains, credentials, production Nginx configs, certificate paths, relay records or operations details to the public tree.

The generic release single-file has no configured relay and does not call a maintainer-hosted service. A deployment-specific build must explicitly use an owned HTTPS origin and be served from that same origin; treat the output as private deployment configuration, not as the generic public download. See [`docs/SELF_HOST.md`](docs/SELF_HOST.md) for the deployable example.
