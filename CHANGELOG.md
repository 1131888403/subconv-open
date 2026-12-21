# Changelog

## Unreleased

- Add continuously updated filtered relay links with keyword/protocol/port rules, exact connection-config deduplication, and manual removals.
- Preserve Mihomo client-fingerprint and Reality public-key/short-id fields when parsing and rebuilding upstream Clash subscriptions; do not inject ALPN when absent upstream.
- Add visible creation progress/success/error feedback and focused Reality relay regression coverage.

- Add continuously updated relay links that persist keyword/protocol/port filtering, exact connection-config deduplication, and manual node removals; validated against a real VLESS/Reality subscription.
- Preserve Mihomo `client-fingerprint`, Reality `public-key`, and `short-id` when parsing upstream Clash nodes and rebuilding filtered relays; add focused round-trip regression tests.
- Retire the legacy Flask UI as a local-only interface, disable server-side URL fetching to avoid an SSRF entry point, and add a visible maintenance/security notice.
- Escape untrusted node and error text, enforce a 2 MiB request cap, restrict output formats and download paths, and store generated configs with private permissions and a one-hour stale-file cleanup.
- Add Flask UI and backend regression tests for input limits, path traversal, private file permissions, and cleanup.

## 1.1.0 — 2026-09-07

- Add the refreshed hero, sticky five-step workflow navigation, and service-health display.
- Add a privacy-preserving online visitor count with a 30-second heartbeat and 90-second expiry.
- Hide server-only status indicators when the standalone HTML file is opened offline.
- Link the public GitHub repository from the website header.
- Add local node filtering and export of the filtered subscription.
- Add reuse-based deduplication with protocol and address/port grouping.
- Fix stale URL results, GeoSite rules, and invalid fake-IP filter entries.
- Keep the private build connected to the maintainer relay and production subscription-link service.
- Add regression coverage for the updated frontend and online visitor tracker.
