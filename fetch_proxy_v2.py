#!/usr/bin/env python3
"""Personal subscription fetch and relay service.

v2 adds an upstream cache plus a UA fallback chain, so that a subscription
link which starts returning an empty shell (or disappears behind a UA policy
change) keeps serving usable content for the clients that already hold a
/sub/<id> link.

Pipeline for every upstream attempt:
  1. fetch with the caller-selected UA
  2. if that looks empty/unusable, retry the other client UAs in order
  3. if no UA gave the payload shape the client expects but some node data was
     recovered, rebuild that shape locally from the nodes we did get
  4. fall back to the last known good cached payload when TTL has expired

The browser still never sees the server-side token; Nginx injects it.
"""
import argparse
import base64
import concurrent.futures
import hashlib
import http.client
import json
import os
import re
import secrets
import ipaddress
import socket
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import converter as CV
    CV_OK = True
except Exception as _exc:  # pragma: no cover - only when the module is missing
    CV_OK = False
    CV_ERR = str(_exc)

DEFAULT_UA = 'clash-verge/v1.3.6'
USER_AGENTS = {
    # --- mainstream (Clash ecosystem) ---
    'clash-verge/v1.3.6',
    'clash-for-windows/1.0.0',
    'ClashMeta/1.18.0',
    'Clash.Meta/1.18.0',
    'ClashForAndroid/3.0',
    'ClashX/1.0',
    # --- Hiddify family ---
    'hiddify/1.1.0',
    'hiddifyr/1.1.0',
    'hiddifyN/1.1.0',
    # --- Android V2Ray ---
    'v2rayNG/1.8.0',
    'v2rayN/6.0',
    'NekoBox/Android/1.2.9',
    'neko-box/1.2.9',
    'SagerNet/1.0.0',
    'Matsuri/1.0',
    'FoxRay/1.0',
    'V2Box/1.0',
    'AnXray/1.0',
    # --- iOS ---
    'shadowrocket/1.0.0',
    'Streisand/1.0',
    'Loon/3.0',
    'Quantumult X/1.0',
    'Potatso/2.0',
    'Stash/2.0',
    'Pharos/1.0',
    'FairVPN/1.0',
    # --- macOS ---
    'V2RayU/1.0',
    # --- Clash GUI variants ---
    'Surfboard/1.0',
    'Choc/1.0',
    'FLClash/1.0',
    'ClashNyanpasu/1.0',
    'clash-nyanpasu/1.0',
    'Surge/5.0',
    'Mihomo/1.18.0',
    'mihomo/1.18.0',
    # --- other ---
    'sing-box/1.8.0',
    'karing/1.0',
    'Qv2ray/2.7.0',
    'v2rayA/1.0',
    'Kitsunebi/1.0',
    'Igniter/1.0',
    'NapsternetV/1.0',
    'HTTPCustom/1.0',
    'Netch/1.0',
}
# Order matters: richest Clash output first, URI lists last.
UA_CHAIN = [
    'hiddify/1.1.0',
    'hiddifyr/1.1.0',
    'hiddifyN/1.1.0',
    'clash-for-windows/1.0.0',
    'clash-verge/v1.3.6',
    'ClashMeta/1.18.0',
    'Clash.Meta/1.18.0',
    'Mihomo/1.18.0',
    'mihomo/1.18.0',
    'ClashForAndroid/3.0',
    'ClashX/1.0',
    'Surfboard/1.0',
    'Stash/2.0',
    'Choc/1.0',
    'FLClash/1.0',
    'ClashNyanpasu/1.0',
    'clash-nyanpasu/1.0',
    'Surge/5.0',
    'sing-box/1.8.0',
    'karing/1.0',
    'NekoBox/Android/1.2.9',
    'neko-box/1.2.9',
    'v2rayNG/1.8.0',
    'v2rayN/6.0',
    'SagerNet/1.0.0',
    'Matsuri/1.0',
    'FoxRay/1.0',
    'V2Box/1.0',
    'AnXray/1.0',
    'V2RayU/1.0',
    'Qv2ray/2.7.0',
    'v2rayA/1.0',
    'Kitsunebi/1.0',
    'Igniter/1.0',
    'shadowrocket/1.0.0',
    'Streisand/1.0',
    'Loon/3.0',
    'Quantumult X/1.0',
    'Potatso/2.0',
    'Pharos/1.0',
    'FairVPN/1.0',
    'NapsternetV/1.0',
    'HTTPCustom/1.0',
    'Netch/1.0',
]
MAX_BYTES = 8 * 1024 * 1024
CACHE_TTL = 900          # 15-minute public default; manual refresh can bypass it
NEG_TTL = 120            # do not hammer an upstream that just failed
AUTH_NEG_TTL = 300       # longer cooldown for 401/403/404/410 dead/reset links
NOTICE_NEG_TTL = 300     # cooldown for device-limit / reset placeholder pages
STALE_GRACE = 86400      # keep serving the last good copy for a day
CACHE_PRUNE_AGE = STALE_GRACE * 2
CACHE_MAX = 64
CACHE_DIR = '/var/lib/subconv-fetch/cache'
MAX_RELAYS = 2000
ONLINE_TTL = 90
ONLINE_MAX = 10000
VISITOR_ID_RE = re.compile(r'^[A-Za-z0-9_-]{16,64}$')
DNS_CACHE_TTL = 21600
DNS_NEG_TTL = 120
DNS_CACHE_MAX = 4096
DNS_PREFETCH_WORKERS = 8
DNS_PREFETCH_TIMEOUT = 4.0
RESOLVE_BUDGET = 24.0
PRIMARY_HTTP_TIMEOUT = 12.0
FALLBACK_HTTP_TIMEOUT = 8.0
MAX_UA_FALLBACKS = 1
MAX_MERGE_SOURCES = 10
MAX_SOURCE_NAME_LEN = 32
MERGE_FETCH_WORKERS = 5
MERGE_PER_SOURCE_BUDGET = 18.0
MERGE_TOTAL_BUDGET = 26.0
UA_FALLBACK_PRIORITY = [
    'clash-verge/v1.3.6',
    'clash-for-windows/1.0.0',
    'hiddify/1.1.0',
    'ClashMeta/1.18.0',
    'mihomo/1.18.0',
    'sing-box/1.8.0',
    'v2rayNG/1.8.0',
    'v2rayN/6.0',
    'shadowrocket/1.0.0',
    'Surge/5.0',
    'Quantumult X/1.0',
    'NekoBox/Android/1.2.9',
]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, 'redirects disabled for safety', headers, fp)


# Allow only ordinary globally routed Internet addresses. Explicitly exclude
# IPv6 transition/local scopes that can resolve through an embedded IPv4
# route even when ipaddress classifies the outer address as global.
_NON_PUBLIC_V6 = tuple(ipaddress.ip_network(cidr) for cidr in (
    '64:ff9b::/96', '64:ff9b:1::/48', '2001::/32', '2002::/16', 'fec0::/10',
))


def is_global_ip(ip_str):
    try:
        text = str(ip_str).strip().strip('[]')
        if '%' in text:
            return False
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif any(ip in net for net in _NON_PUBLIC_V6):
            return False
    return bool(ip.is_global and not ip.is_multicast and not ip.is_reserved)


def resolve_public_ips(host):
    host = str(host or '').strip().strip('[]')
    if not host:
        return []
    try:
        ip = ipaddress.ip_address(host)
        return [str(ip)] if is_global_ip(ip) else []
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return []
    ips = []
    seen = set()
    for info in infos:
        addr = info[4][0]
        if not is_global_ip(addr):
            return []
        if addr not in seen:
            seen.add(addr)
            ips.append(addr)
    return ips


def upstream_url(raw):
    if not isinstance(raw, str) or not raw or len(raw) > 8192 or re.search(r'[\x00-\x20\x7f\\]', raw):
        raise ValueError('blocked invalid upstream URL')
    u = urllib.parse.urlsplit(raw)
    if u.scheme not in ('http', 'https') or not u.hostname or u.username is not None or u.password is not None:
        raise ValueError('blocked invalid upstream URL')
    if u.port not in (None, 80, 443):
        raise ValueError('blocked non-standard upstream port')
    return u


def validate_public_url(raw):
    try:
        return bool(resolve_public_ips(upstream_url(raw).hostname))
    except (ValueError, UnicodeError, OSError):
        return False


def _connect_pinned(host, port, timeout, source_address=None):
    ips = resolve_public_ips(host)
    if not ips:
        raise ValueError('blocked non-public or unresolvable host')
    last_exc = None
    for ip in ips:
        try:
            return socket.create_connection((ip, port), timeout, source_address)
        except OSError as exc:
            last_exc = exc
    raise last_exc or OSError('failed to connect to upstream host')


class SafeHTTPConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = _connect_pinned(self.host, self.port, self.timeout, self.source_address)


class SafeHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        sock = _connect_pinned(self.host, self.port, self.timeout, self.source_address)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except Exception:
            try:
                sock.close()
            except OSError:
                pass
            raise


class SafeHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(SafeHTTPConnection, req)


class SafeHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(SafeHTTPSConnection, req, context=self._context)


_SSL_CTX = ssl.create_default_context()
_HTTP_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),  # Never route around pinned DNS via ambient proxies.
    NoRedirect,
    SafeHTTPHandler(),
    SafeHTTPSHandler(context=_SSL_CTX),
)


# --------------------------------------------------------------------------
# payload classification
# --------------------------------------------------------------------------
PROXY_INLINE = re.compile(
    r'-\s*\{\s*name\s*:|^\s*-\s+name\s*:|^\s*-\s+server\s*:|"type"\s*:\s*"(?:vless|vmess|trojan|shadowsocks|hysteria|tuic)"',
    re.M)


def payload_score(text):
    """Rough proxy count; 0 means the upstream returned an empty shell."""
    if not text:
        return 0
    if re.search(r'proxies\s*:\s*\[\s*\]', text):
        return 0
    n = len(PROXY_INLINE.findall(text))
    if n:
        return n
    low = text.lower()
    if low.lstrip().startswith('{"proxies"') or '"outbounds"' in low:
        m = re.search(r'"proxies"\s*:\s*\[\s*\]', low)
        return 0 if m else low.count('"server"')
    return 0


def uri_count(text):
    return len(re.findall(r'^\s*(?:ss|ssr|vmess|vless|trojan|hysteria2?|tuic|anytls)://', text or '', re.M))


def is_base64_blob(text):
    body = re.sub(r'\s+', '', (text or '').strip())
    if len(body) < 24 or len(body) % 4:
        return False
    if not re.fullmatch(r'[A-Za-z0-9+/=]+', body):
        return False
    try:
        import base64 as _b64
        raw = _b64.b64decode(body + '=' * (-len(body) % 4))
    except Exception:
        return False
    return uri_count(raw.decode('utf8', 'replace')) >= 1


def looks_like_clash(text):
    return bool(text and re.search(r'^\s*(mixed-port|port|proxies|proxy-groups|dns):', text, re.M))


def looks_like_singbox(text):
    t = (text or '').lstrip()
    return t.startswith('{') and '"outbounds"' in t


# --------------------------------------------------------------------------
# rebuild a usable Clash config from a node list
# --------------------------------------------------------------------------
def rebuild_payload(text, want):
    """Parse whatever node representation we got and emit the client's format.

    Returns (bytes, node_count, content_type) or None when nothing usable.
    """
    if not CV_OK:
        return None
    try:
        sub = CV.SubConv()
        if not sub.load_from_content(text, quiet=True) or not sub.nodes:
            return None
        nodes = sub.nodes
        if want == 'uri':
            body = CV.V2RayConverter.convert(nodes).encode('utf-8')
            return body, len(nodes), 'text/plain; charset=utf-8'
        if want == 'singbox':
            cfg = CV.clean_nulls(CV.SingBoxConverter.convert(nodes))
            body = json.dumps(cfg, ensure_ascii=False, indent=2).encode('utf-8')
            return body, len(nodes), 'application/json; charset=utf-8'
        cfg = CV.clean_nulls(CV.ClashConverter.convert(nodes))
        body = dump_yaml(cfg).encode('utf-8')
        return body, len(nodes), 'text/yaml; charset=utf-8'
    except Exception:
        return None


# --------------------------------------------------------------------------
# converted relay payloads
# --------------------------------------------------------------------------
CONVERT_TARGETS = {'clash', 'singbox', 'uri'}
CONVERT_OPTIONS = {'region', 'test', 'rule', 'lan'}


def sanitize_filter_spec(spec):
    """Validate compact relay filters before they enter persistent storage."""
    if not isinstance(spec, dict):
        raise ValueError('filters must be an object')
    kw, hidden = spec.get('kw', ''), spec.get('hidden', [])
    if not isinstance(kw, str) or len(kw) > 512:
        raise ValueError('filter keyword rules exceed 512 characters')
    if any(re.match(r'^!?re/', token, re.I) for token in re.split(r'[\s,，、;；]+', kw)):
        raise ValueError('persistent relay filters do not support regular expressions')
    if not isinstance(hidden, list) or len(hidden) > 300:
        raise ValueError('at most 300 manually removed nodes can be attached')
    clean = {'kw': kw, 'drop_dup': bool(spec.get('drop_dup')), 'hidden': []}
    for row in hidden:
        if not isinstance(row, dict):
            raise ValueError('invalid manually removed node')
        vals = {key: str(row.get(key, '') or '') for key in ('protocol', 'server', 'port', 'name')}
        if any(len(val) > 256 for val in vals.values()) or not all(vals.values()):
            raise ValueError('invalid manually removed node')
        clean['hidden'].append(vals)
    return clean


def node_connection_key(node):
    """Stable identity for exact duplicate configs, excluding display-only names."""
    values = {k: v for k, v in getattr(node, '__dict__', {}).items()
              if k not in ('name', 'tags') and not k.startswith('_')}
    proto = values.get('protocol')
    if hasattr(proto, 'value'):
        values['protocol'] = proto.value
    encoded = json.dumps(values, sort_keys=True, separators=(',', ':'),
                         ensure_ascii=False, default=str).encode('utf-8')
    return hashlib.sha256(encoded).digest()


def filter_nodes(nodes, spec):
    """Apply a validated declarative filter to parsed nodes."""

    if not isinstance(spec, dict):
        return nodes
    kw = str(spec.get('kw', '') or '')[:512]
    drop_dup = bool(spec.get('drop_dup'))
    hidden = set()
    raw_hidden = spec.get('hidden', [])
    if isinstance(raw_hidden, list):
        for row in raw_hidden[:300]:
            if not isinstance(row, dict):
                continue
            hidden.add((str(row.get('protocol', '')).lower(), str(row.get('server', '')).lower(),
                        str(row.get('port', '')), str(row.get('name', ''))))

    aliases = {'hy2': 'hysteria2', 'hysteria': 'hysteria2', 'ssr': 'ssr',
               'shadowsocks': 'ss', 'v2ray': 'vmess'}
    include_names, exclude_names, include_types, exclude_types = [], [], [], []
    include_ports, exclude_ports = set(), set()
    for token in re.split(r'[\s,，、;；]+', kw):
        if not token:
            continue
        neg = token[:1] in ('!', '！')
        item = token[1:] if neg else token
        if not item:
            continue
        m = re.match(r'^(?:type|proto|协议)[:：](.*)$', item, re.I)
        if m:
            val = aliases.get(m.group(1).lower(), m.group(1).lower())
            (exclude_types if neg else include_types).append(val)
            continue
        m = re.match(r'^(?:port|端口)[:：](\d+)$', item)
        if m:
            (exclude_ports if neg else include_ports).add(int(m.group(1)))
            continue
        if item.lower().startswith('re/'):
            raise ValueError('持续中转筛选暂不支持正则规则；请移除 re/... 规则后重试')
        if item.isdigit():
            if not neg:
                include_ports.add(int(item))
        (exclude_names if neg else include_names).append(item.lower())

    def proto_name(node):
        val = getattr(getattr(node, 'protocol', None), 'value', None)
        return aliases.get(str(val or getattr(node, 'protocol', '') or '').lower(),
                           str(val or getattr(node, 'protocol', '') or '').lower())

    def matched(node):
        name = str(getattr(node, 'name', '') or '')
        low = name.lower()
        proto = proto_name(node)
        try:
            port = int(getattr(node, 'port', 0) or 0)
        except (TypeError, ValueError):
            port = 0
        hits = (any(x in low for x in include_names) or proto in include_types or
                port in include_ports)
        if not hits:
            return False
        return not (any(x in low for x in exclude_names) or proto in exclude_types or
                    port in exclude_ports)

    kept, seen = [], set()
    for node in nodes:
        identity = (proto_name(node), str(getattr(node, 'server', '') or '').lower(),
                    str(getattr(node, 'port', '') or ''), str(getattr(node, 'name', '') or ''))
        if identity in hidden or matched(node):
            continue
        if drop_dup:
            dup = node_connection_key(node)
            if dup in seen:
                continue
            seen.add(dup)
        kept.append(node)
    return kept


def sanitize_source_name(name):
    text = re.sub(r'[\r\n\t\x00-\x1f\x7f]+', ' ', str(name or '')).strip()
    return text[:MAX_SOURCE_NAME_LEN].strip()


def derive_source_label(source, idx=0):
    custom = sanitize_source_name(source.get('name') if isinstance(source, dict) else '')
    if custom:
        return custom
    raw_url = source.get('url', '') if isinstance(source, dict) else str(source or '')
    try:
        host = (urllib.parse.urlsplit(raw_url).hostname or '').strip().lower()
    except ValueError:
        host = ''
    if host:
        try:
            ipaddress.ip_address(host.strip('[]'))
            return host[:20]
        except ValueError:
            parts = [p for p in host.split('.') if p]
            while len(parts) > 2 and parts[0] in ('www', 'sub', 'api', 'cdn', 'dy', 'dl', 'link', 'subscribe'):
                parts.pop(0)
            short = parts[0] if len(parts) >= 2 else host
            if short:
                return short[:20]
    return '源%d' % (idx + 1)


def sanitize_sources(raw_sources, default_ua, valid_url_fn):
    """Validate and normalize a multi-subscription source list."""
    parsed = raw_sources
    if isinstance(raw_sources, str):
        if len(raw_sources) > 24576:
            raise ValueError('订阅源数据过大')
        try:
            parsed = json.loads(raw_sources)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError('invalid sources json') from exc
    if not isinstance(parsed, list):
        raise ValueError('sources must be a list')
    if len(parsed) > MAX_MERGE_SOURCES:
        raise ValueError('最多支持同时聚合 %d 个订阅源' % MAX_MERGE_SOURCES)

    clean = []
    seen_urls = set()
    fallback_ua = default_ua if default_ua in USER_AGENTS else DEFAULT_UA
    for idx, item in enumerate(parsed):
        if isinstance(item, str):
            raw_url, name, ua_val = item.strip(), '', ''
        elif isinstance(item, dict):
            raw_url = str(item.get('url') or '').strip()
            name = sanitize_source_name(item.get('name'))
            ua_val = str(item.get('ua') or '').strip()
        else:
            raise ValueError('invalid source entry')
        if not raw_url:
            continue
        if not valid_url_fn(raw_url):
            raise ValueError('第 %d 个订阅源 URL 无效或不在允许范围内' % (idx + 1))
        if raw_url in seen_urls:
            continue
        seen_urls.add(raw_url)
        rec = {'url': raw_url}
        if name:
            rec['name'] = name
        if ua_val and ua_val in USER_AGENTS and ua_val != fallback_ua:
            rec['ua'] = ua_val
        clean.append(rec)
    return clean


def parse_userinfo_header(raw):
    out = {}
    raw = safe_upstream_header(raw)
    for part in re.split(r'[;,&]', raw or ''):
        if '=' not in part:
            continue
        k, v = part.split('=', 1)
        key = k.strip().lower().replace('-', '_')
        if key not in ('upload', 'download', 'total', 'expire'):
            continue
        value = v.strip()
        if re.fullmatch(r'[0-9]{1,20}(?:\.[0-9]{1,10})?', value):
            out[key] = int(value.split('.', 1)[0])
    return out


def merge_userinfo_headers(raw_headers):
    upload = 0
    download = 0
    total = 0
    expires = []
    has_any = False
    for raw in raw_headers or []:
        if not raw:
            continue
        parsed = parse_userinfo_header(raw)
        if not parsed:
            continue
        has_any = True
        upload += parsed.get('upload', 0)
        download += parsed.get('download', 0)
        total += parsed.get('total', 0)
        if parsed.get('expire', 0) > 0:
            expires.append(parsed['expire'])
    if not has_any:
        return None
    parts = [
        'upload=%d' % upload,
        'download=%d' % download,
        'total=%d' % total,
    ]
    if expires:
        parts.append('expire=%d' % min(expires))
    return '; '.join(parts)


def apply_source_prefix(nodes, label):
    prefix = '[%s] ' % label
    lead = '[%s]' % label
    for node in nodes:
        orig = str(getattr(node, 'name', '') or '').strip()
        setattr(node, '_source_label', label)
        if not orig.startswith(lead):
            node.name = (prefix + orig) if orig else label


def dedupe_node_names(nodes):
    used = set()
    counts = {}
    for node in nodes:
        base = str(getattr(node, 'name', '') or '').strip() or str(
            getattr(getattr(node, 'protocol', None), 'value', '') or 'node'
        )
        candidate = base
        if candidate in used:
            n = counts.get(base, 1) + 1
            while ('%s #%d' % (base, n)) in used:
                n += 1
            counts[base] = n
            candidate = '%s #%d' % (base, n)
        else:
            counts.setdefault(base, 1)
        used.add(candidate)
        node.name = candidate
    return nodes


def _build_source_groups(nodes, valid_names, existing_names):
    """Build ordered per-source proxy groups when 2+ sources are present."""
    by_source = {}
    order = []
    for node in nodes:
        src = str(getattr(node, '_source_label', '') or '').strip()
        nm = str(getattr(node, 'name', '') or '')
        if not src or nm not in valid_names:
            continue
        if src not in by_source:
            by_source[src] = []
            order.append(src)
        by_source[src].append(nm)
    if len(order) < 2:
        return []
    taken = set(existing_names) | set(valid_names)
    groups = []
    for src in order:
        members = by_source[src]
        if not members:
            continue
        gname = '✈️ %s' % src
        if gname in taken:
            idx = 2
            while ('%s #%d' % (gname, idx)) in taken:
                idx += 1
            gname = '%s #%d' % (gname, idx)
        taken.add(gname)
        groups.append((gname, members))
    return groups


def convert_nodes_to_payload(nodes, target, options=None, tag_mode='off', filters=None):
    """Filter, optionally tag, dedupe names and emit one target format from parsed nodes."""
    if not CV_OK or target not in CONVERT_TARGETS or not nodes:
        return None
    try:
        work = list(nodes)
        original_nodes = list(work)
        baseline_counts = {}
        if tag_mode and tag_mode != 'off':
            prefetch_hosts(original_nodes, tag_mode)
            for node in original_nodes:
                key = tag_count_key(node, tag_mode)
                baseline_counts[key] = baseline_counts.get(key, 0) + 1
        if filters:
            work = filter_nodes(work, filters)
            if not work:
                return None
        if tag_mode and tag_mode != 'off':
            apply_node_tags(work, tag_mode, baseline_counts)
        dedupe_node_names(work)
        opts = options if isinstance(options, dict) else {}
        if target == 'uri':
            raw = CV.V2RayConverter.convert(work).encode('utf-8')
            return raw, 'text/plain; charset=utf-8', len(work)
        if target == 'singbox':
            cfg = CV.clean_nulls(CV.SingBoxConverter.convert(work))
            outbounds = cfg.get('outbounds') or []
            builtin_tags = {'proxy', 'auto', 'direct', 'block'}
            node_tags = [o.get('tag', '') for o in outbounds if isinstance(o, dict) and o.get('tag') and o.get('tag') not in builtin_tags]
            src_groups = _build_source_groups(work, set(node_tags), builtin_tags)
            src_group_tags = [g[0] for g in src_groups]
            want_test = opts.get('test', True) is not False
            new_outbounds = []
            for o in outbounds:
                if not isinstance(o, dict):
                    continue
                tag = o.get('tag')
                if tag == 'proxy':
                    head = (['auto'] if want_test else []) + src_group_tags + ['direct']
                    o['outbounds'] = head + node_tags
                    new_outbounds.append(o)
                elif tag == 'auto':
                    if want_test:
                        o['outbounds'] = list(node_tags)
                        new_outbounds.append(o)
                elif tag == 'block':
                    new_outbounds.append(o)
                    for gname, members in src_groups:
                        new_outbounds.append({'type': 'selector', 'tag': gname, 'outbounds': members})
                else:
                    new_outbounds.append(o)
            cfg['outbounds'] = new_outbounds
            return json.dumps(cfg, ensure_ascii=False, indent=2).encode('utf-8'), 'application/json; charset=utf-8', len(work)
        use_rule = opts.get('rule', True) is not False
        want_test = opts.get('test', True) is not False
        template = {
            'allow-lan': bool(opts.get('lan')),
            'mode': 'rule' if use_rule else 'global',
        }
        cfg = CV.clean_nulls(CV.ClashConverter.convert(work, template))
        proxies = cfg.get('proxies') or []
        all_names = [p.get('name', '') for p in proxies if isinstance(p, dict) and p.get('name')]
        existing_group_names = {g.get('name', '') for g in (cfg.get('proxy-groups') or []) if isinstance(g, dict)}
        src_groups = _build_source_groups(work, set(all_names), existing_group_names)
        src_group_names = [g[0] for g in src_groups]
        new_groups = []
        for grp in cfg.get('proxy-groups') or []:
            if not isinstance(grp, dict):
                continue
            gname = grp.get('name')
            if gname == '🚀 节点选择':
                head = (['AUTO'] if want_test else []) + src_group_names + ['DIRECT']
                grp['proxies'] = head + all_names
                new_groups.append(grp)
            elif gname == 'AUTO':
                if want_test:
                    grp['proxies'] = list(all_names)
                    new_groups.append(grp)
                for sg_name, sg_members in src_groups:
                    new_groups.append({'name': sg_name, 'type': 'select', 'proxies': sg_members})
            elif gname == '🌍 国外媒体':
                grp['proxies'] = ['🚀 节点选择'] + (['AUTO'] if want_test else []) + ['DIRECT']
                new_groups.append(grp)
            else:
                new_groups.append(grp)
        cfg['proxy-groups'] = new_groups
        if not use_rule:
            cfg['rules'] = ['MATCH,🚀 节点选择']
        return dump_yaml(cfg).encode('utf-8'), 'text/yaml; charset=utf-8', len(work)
    except Exception:
        return None


def convert_payload(body, target, options=None, tag_mode='off', filters=None):
    """Parse, filter, optionally tag and emit one continuously updated target format."""
    if not CV_OK or target not in CONVERT_TARGETS:
        return None
    try:
        text = body.decode('utf-8', errors='replace') if isinstance(body, (bytes, bytearray)) else str(body)
        sub = CV.SubConv()
        if not sub.load_from_content(text, quiet=True) or not sub.nodes:
            return None
        return convert_nodes_to_payload(sub.nodes, target, options, tag_mode, filters)
    except Exception:
        return None

# --------------------------------------------------------------------------
# optional node-name tagging for relay links
# --------------------------------------------------------------------------
TAG_MODES = {'off', 'host', 'ip', 'port'}
OWN_TAG_RE = re.compile(r'【[^】]*(?:复用\d+|独占)[^】]*】$')

_dns_lock = threading.Lock()
_dns_cache = {}  # host -> (ip_or_empty, timestamp, is_hit)

def clean_tag_name(name):
    return OWN_TAG_RE.sub('', str(name or '')).strip()

def _dns_cache_set(host, val, is_hit, now):
    with _dns_lock:
        _dns_cache[host] = (val, now, is_hit)
        if len(_dns_cache) > DNS_CACHE_MAX:
            expired = [k for k, (_, ts, ok) in _dns_cache.items()
                       if now - ts >= (DNS_CACHE_TTL if ok else DNS_NEG_TTL)]
            for k in expired:
                _dns_cache.pop(k, None)
            if len(_dns_cache) > DNS_CACHE_MAX:
                oldest = sorted(_dns_cache.items(), key=lambda kv: kv[1][1])
                for k, _ in oldest[:len(_dns_cache) - (DNS_CACHE_MAX * 3 // 4)]:
                    _dns_cache.pop(k, None)

def resolve_host(host):
    host = str(host or '').strip().strip('[]')
    if not host:
        return ''
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    now = time.time()
    with _dns_lock:
        hit = _dns_cache.get(host)
    if hit and now - hit[1] < (DNS_CACHE_TTL if hit[2] else DNS_NEG_TTL):
        return hit[0]
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        for info in infos:
            ip = info[4][0]
            if is_global_ip(ip):
                _dns_cache_set(host, ip, True, now)
                return ip
        if infos:
            ip = infos[0][4][0]
            _dns_cache_set(host, ip, True, now)
            return ip
    except socket.gaierror:
        _dns_cache_set(host, '', False, now)
        return ''
    _dns_cache_set(host, '', False, now)
    return ''

def prefetch_hosts(nodes, mode):
    if mode != 'ip' or not nodes:
        return
    now = time.time()
    hosts = []
    seen = set()
    with _dns_lock:
        for node in nodes:
            host = str(getattr(node, 'server', '') or '').strip().strip('[]')
            if not host or host in seen:
                continue
            try:
                ipaddress.ip_address(host)
                continue
            except ValueError:
                pass
            hit = _dns_cache.get(host)
            if hit and now - hit[1] < (DNS_CACHE_TTL if hit[2] else DNS_NEG_TTL):
                continue
            seen.add(host)
            hosts.append(host)
            if len(hosts) >= 256:
                break
    if len(hosts) < 2:
        return
    workers = min(DNS_PREFETCH_WORKERS, len(hosts))
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
    try:
        futs = [ex.submit(resolve_host, h) for h in hosts]
        concurrent.futures.wait(futs, timeout=DNS_PREFETCH_TIMEOUT)
    finally:
        ex.shutdown(wait=False, cancel_futures=True)

def tag_endpoint(node, mode):
    host = str(getattr(node, 'server', '') or '')
    port = str(getattr(node, 'port', '') or '')
    if mode == 'ip':
        host = resolve_host(host) or host
    if mode == 'port':
        return port
    return (host + ((':' + port) if port else '')).strip(':')

def tag_count_key(node, mode):
    # Same protocol + same endpoint = likely reused entrance. Cross-protocol same
    # port is not automatically a duplicate because providers may multiplex.
    proto = getattr(getattr(node, 'protocol', None), 'value', None) or str(getattr(node, 'protocol', '') or '?')
    endpoint = tag_endpoint(node, 'ip' if mode == 'ip' else 'host')
    return proto + '|' + endpoint

def apply_node_tags(nodes, mode, baseline_counts=None):
    mode = mode if mode in TAG_MODES else 'off'
    if mode == 'off' or not nodes:
        return nodes
    counts = baseline_counts if isinstance(baseline_counts, dict) else {}
    if not counts:
        for node in nodes:
            key = tag_count_key(node, mode)
            counts[key] = counts.get(key, 0) + 1
    for node in nodes:
        base = clean_tag_name(getattr(node, 'name', ''))
        endpoint = tag_endpoint(node, mode)
        cnt = counts.get(tag_count_key(node, mode), 1)
        reuse = ('复用%s' % cnt) if cnt > 1 else '独占'
        suffix = ('【%s %s】' % (endpoint, reuse)) if endpoint else ('【%s】' % reuse)
        node.name = base + suffix
    return nodes


def patch_clash_text(text, name_map):
    """Patch only names and numeric Reality short-id, preserving source YAML."""
    lines = text.splitlines(True)
    out = []
    in_groups = False
    for line in lines:
        raw = line.rstrip('\r\n')
        nl = line[len(raw):]
        m = re.match(r'^(\s*(?:-\s+)?name:\s*)(.*?)(\s*)$', raw)
        if m:
            val = m.group(2).strip()
            quote = val[:1] if len(val) >= 2 and val[0] in "\"'" and val[-1] == val[0] else ''
            key = val[1:-1] if quote else val
            if key in name_map:
                raw = m.group(1) + json.dumps(str(name_map[key]), ensure_ascii=False) + m.group(3)
        sm = re.match(r'^(\s*short[-_]id:\s*)(.*?)(\s*)$', raw)
        if sm:
            val = sm.group(2).strip()
            if len(val) >= 2 and val[:1] in "\"'" and val[-1:] == val[:1]:
                val = val[1:-1]
            # Reality short IDs are hexadecimal strings. Quote every valid
            # value, not only all-numeric ones, to defeat YAML 1.1 coercion.
            if re.fullmatch(r'[0-9a-fA-F]{2,16}', val) and len(val) % 2 == 0:
                raw = sm.group(1) + json.dumps(val) + sm.group(3)
        if re.match(r'^\s*proxy-groups\s*:', raw):
            in_groups = True
        elif in_groups and re.match(r'^\S', raw) and not re.match(r'^\s', raw):
            in_groups = False
        if in_groups:
            # A proxy-group's member list may be written either as block
            # entries (``- name``) or as a flow sequence on one line
            # (``proxies: [A, B]``). The old line patcher only handled the
            # block form, so flow-style memberships kept the *old* node names
            # after renaming every proxy -> dangling references -> mihomo
            # drops the group and the client falls back to the GLOBAL tab
            # (all traffic proxied). Rewrite the flow sequence too.
            am = re.match(r'^(\s*proxies:\s*)(\[.*\])(\s*)$', raw)
            if am:
                inner = am.group(2)[1:-1]
                parts = re.split(r',(?=(?:[^"\']*["\'][^"\']*["\'])*[^"\']*$)', inner) if inner.strip() else []
                new_parts = []
                for part in parts:
                    val = part.strip()
                    quote = val[:1] if len(val) >= 2 and val[0] in "\"'" and val[-1] == val[0] else ''
                    key = val[1:-1] if quote else val
                    if key in name_map:
                        new_parts.append(json.dumps(str(name_map[key]), ensure_ascii=False))
                    else:
                        new_parts.append(val)
                raw = am.group(1) + '[' + ', '.join(new_parts) + ']' + am.group(3)
            else:
                lm = re.match(r'^(\s*-\s+)(.*?)(\s*)$', raw)
                if lm:
                    val = lm.group(2).strip()
                    quote = val[:1] if len(val) >= 2 and val[0] in "\"'" and val[-1] == val[0] else ''
                    key = val[1:-1] if quote else val
                    if key in name_map:
                        raw = lm.group(1) + json.dumps(str(name_map[key]), ensure_ascii=False) + lm.group(3)
        out.append(raw + nl)
    return ''.join(out)

def tagged_payload(body, fmt, mode):
    """Return (body_bytes, ctype, node_count) with node names tagged."""
    mode = mode if mode in TAG_MODES else 'off'
    if mode == 'off':
        return body, None, None
    if not CV_OK:
        return body, None, None
    try:
        text = body.decode('utf-8', errors='replace') if isinstance(body, (bytes, bytearray)) else str(body)
        sub = CV.SubConv()
        if not sub.load_from_content(text, quiet=True) or not sub.nodes:
            return body, None, None
        prefetch_hosts(sub.nodes, mode)
        apply_node_tags(sub.nodes, mode)
        want = fmt if fmt in ('uri', 'singbox', 'clash') else expected_format(DEFAULT_UA)
        if want == 'uri':
            raw = CV.V2RayConverter.convert(sub.nodes).encode('utf-8')
            return raw, 'text/plain; charset=utf-8', len(sub.nodes)
        if want == 'singbox':
            cfg = CV.clean_nulls(CV.SingBoxConverter.convert(sub.nodes))
            return json.dumps(cfg, ensure_ascii=False, indent=2).encode('utf-8'), 'application/json; charset=utf-8', len(sub.nodes)
        # For Clash YAML, preserve the original template when possible by updating
        # proxy names and proxy-group references instead of rebuilding everything.
        data = None
        try:
            data = CV.safe_load_subscription_yaml(text)
        except Exception:
            data = None
        if isinstance(data, dict) and isinstance(data.get('proxies'), list):
            name_map = {}
            by_sig = {}
            for node in sub.nodes:
                sig = (getattr(getattr(node, 'protocol', None), 'value', None), node.server, int(node.port or 0), node.uuid or '', node.password or '')
                by_sig.setdefault(sig, []).append(node.name)
            for p in data.get('proxies', []):
                if not isinstance(p, dict):
                    continue
                sig = (p.get('type'), p.get('server'), int(p.get('port') or 0), p.get('uuid') or '', p.get('password') or '')
                vals = by_sig.get(sig) or []
                old = p.get('name')
                if vals and old:
                    new = vals.pop(0)
                    p['name'] = new
                    name_map[old] = new
            for proxy in data.get('proxies', []) or []:
                if not isinstance(proxy, dict):
                    continue
                reality = proxy.get('reality-opts')
                if isinstance(reality, dict) and reality.get('short-id') is not None:
                    # YAML 1.1 parses an all-numeric short-id as int; Clash
                    # requires Reality short IDs to remain hexadecimal strings.
                    reality['short-id'] = str(reality['short-id'])
            for group in data.get('proxy-groups', []) or []:
                if isinstance(group, dict) and isinstance(group.get('proxies'), list):
                    group['proxies'] = [name_map.get(x, x) for x in group['proxies']]
            # Flow-style YAML (`- { name: ..., reality-opts: {...} }`) has
            # names and short-id on the same line, so the line patcher cannot
            # safely replace individual scalars. Dump the parsed structure in
            # that case; scalar() quotes numeric strings such as short-id.
            flow_style = any(re.match(r'^\s*-\s*\{', line) for line in text.splitlines())
            if flow_style:
                return dump_yaml(CV.clean_nulls(data)).encode('utf-8'), 'text/yaml; charset=utf-8', len(sub.nodes)
            patched = patch_clash_text(text, name_map)
            return patched.encode('utf-8'), 'text/yaml; charset=utf-8', len(sub.nodes)
        cfg = CV.clean_nulls(CV.ClashConverter.convert(sub.nodes))
        return dump_yaml(cfg).encode('utf-8'), 'text/yaml; charset=utf-8', len(sub.nodes)
    except Exception as exc:
        print('name tag failed: %s' % type(exc).__name__)
        return body, None, None

def dump_yaml(obj, indent=0):
    """Small YAML emitter; keeps the service free of a PyYAML hard dependency."""
    pad = '  ' * indent
    if isinstance(obj, dict):
        if not obj:
            return pad + '{}\n'
        out = []
        for k, v in obj.items():
            key = str(k)
            safe_key = scalar(key, not bool(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*', key)))
            if isinstance(v, (dict, list)) and v:
                out.append(f"{pad}{safe_key}:\n" + dump_yaml(v, indent + 1))
            else:
                out.append(f"{pad}{safe_key}: {scalar(v, key in ('short-id', 'short_id', 'ports', 'mport', 'fingerprint'))}\n")
        return ''.join(out)
    if isinstance(obj, list):
        if not obj:
            return pad + '[]\n'
        out = []
        for item in obj:
            if isinstance(item, dict) and item:
                lines = dump_yaml(item, indent + 1)
                first, _, rest = lines.partition('\n')
                out.append(pad + '- ' + first.lstrip() + '\n')
                if rest.strip():
                    out.append(rest)
            elif isinstance(item, list) and item:
                out.append(pad + '-\n' + dump_yaml(item, indent + 1))
            else:
                out.append(pad + '- ' + scalar(item) + '\n')
        return ''.join(out)
    return pad + scalar(obj) + '\n'


def scalar(v, force_quote=False):
    if v is None:
        return 'null'
    if isinstance(v, bool) and not force_quote:
        return 'true' if v else 'false'
    if isinstance(v, (int, float)) and not force_quote:
        return repr(v)
    value = str(v)
    # JSON's double-quoted string syntax is also valid YAML. Only emit plain,
    # unambiguous ASCII keys/scalars; preserve Unicode without surrogate pairs.
    if not force_quote and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*', value) and value.lower() not in {
        'y', 'n', 'yes', 'no', 'true', 'false', 'on', 'off', 'null',
    }:
        return value
    quoted = json.dumps(value, ensure_ascii=False)
    return re.sub(r'[\x7f-\x9f\u2028\u2029\ud800-\udfff]', lambda m: '\\u%04x' % ord(m[0]), quoted)


# --------------------------------------------------------------------------
# cache
# --------------------------------------------------------------------------
class Cache:
    """Per-(url, ua) payload cache with a stale-grace window.

    Entries survive restarts so a client link keeps working across deploys.
    """

    def __init__(self, directory=CACHE_DIR, limit=CACHE_MAX):
        self.dir = directory
        self.limit = limit
        self.lock = threading.Lock()
        try:
            os.makedirs(self.dir, mode=0o700, exist_ok=True)
        except OSError:
            self.dir = os.path.join(tempfile.gettempdir(), 'subconv-cache')
            os.makedirs(self.dir, mode=0o700, exist_ok=True)
        with self.lock:
            self._evict_locked()

    def path(self, key):
        return os.path.join(self.dir, hashlib.sha256(key.encode()).hexdigest()[:32] + '.json')

    def get(self, key):
        with self.lock:
            try:
                with open(self.path(key), encoding='utf8') as f:
                    return json.load(f)
            except (FileNotFoundError, json.JSONDecodeError, OSError):
                return None

    def put(self, key, entry):
        payload = json.dumps(entry, separators=(',', ':'))
        if len(payload.encode()) > MAX_BYTES:
            return
        with self.lock:
            parent = os.path.dirname(self.path(key))
            fd, tmp = tempfile.mkstemp(dir=parent, prefix='.c-', text=True)
            try:
                with os.fdopen(fd, 'w', encoding='utf8') as f:
                    f.write(payload)
                os.chmod(tmp, 0o600)
                os.replace(tmp, self.path(key))
            except OSError:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                return
            self._evict_locked()

    def _evict_locked(self):
        try:
            names = [n for n in os.listdir(self.dir) if n.endswith('.json')]
        except OSError:
            return
        now = time.time()
        stats = []
        for n in names:
            p = os.path.join(self.dir, n)
            try:
                mtime = os.path.getmtime(p)
            except OSError:
                continue
            if now - mtime > CACHE_PRUNE_AGE:
                try:
                    os.unlink(p)
                except OSError:
                    pass
                continue
            stats.append((mtime, p))
        if len(stats) <= self.limit:
            return
        stats.sort()
        for _, p in stats[:len(stats) - self.limit]:
            try:
                os.unlink(p)
            except OSError:
                pass


class _KeyLockPool:
    """Reference-counted per-key locks for singleflight upstream refreshes."""

    def __init__(self):
        self._guard = threading.Lock()
        self._locks = {}  # key -> [lock, waiters]

    @contextmanager
    def acquire(self, key):
        with self._guard:
            slot = self._locks.get(key)
            if slot is None:
                slot = [threading.Lock(), 0]
                self._locks[key] = slot
            slot[1] += 1
        slot[0].acquire()
        try:
            yield
        finally:
            slot[0].release()
            with self._guard:
                slot[1] -= 1
                if slot[1] <= 0 and self._locks.get(key) is slot:
                    self._locks.pop(key, None)


_RESOLVE_LOCKS = _KeyLockPool()


# --------------------------------------------------------------------------
# upstream fetch with UA fallback
# --------------------------------------------------------------------------
def _decompress_limited(raw, encoding, max_bytes=MAX_BYTES):
    enc = (encoding or '').strip().lower()
    if not enc or enc == 'identity':
        return raw
    if 'gzip' in enc:
        wbits_list = [16 + zlib.MAX_WBITS]
    elif 'deflate' in enc:
        wbits_list = [zlib.MAX_WBITS, -zlib.MAX_WBITS]
    else:
        return raw
    last_err = None
    for wbits in wbits_list:
        try:
            dec = zlib.decompressobj(wbits)
            out = bytearray()
            mv = memoryview(raw)
            for off in range(0, len(mv), 65536):
                chunk = dec.decompress(mv[off:off + 65536], max_bytes - len(out) + 1)
                out.extend(chunk)
                if len(out) > max_bytes or dec.unconsumed_tail:
                    raise ValueError('response exceeds 8MB')
            tail = dec.flush(max_bytes - len(out) + 1)
            out.extend(tail)
            if len(out) > max_bytes:
                raise ValueError('response exceeds 8MB')
            return bytes(out)
        except zlib.error as exc:
            last_err = exc
    raise ValueError('failed to decompress upstream response: %s' % last_err)


def http_get(url, ua, timeout=PRIMARY_HTTP_TIMEOUT):
    upstream_url(url)
    req = urllib.request.Request(url, headers={
        'User-Agent': ua,
        'Accept': '*/*',
        'Accept-Encoding': 'gzip, deflate',
    })
    with _HTTP_OPENER.open(req, timeout=timeout) as res:
        data = res.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError('response exceeds 8MB')
        hdrs = res.headers
        data = _decompress_limited(data, hdrs.get('Content-Encoding', ''), MAX_BYTES)
        return data, hdrs.get('Content-Type', 'text/plain; charset=utf-8'), \
            hdrs.get('Subscription-Userinfo'), hdrs.get('Profile-Title')


_PAYLOAD_TYPES = {
    'text/plain': 'text/plain', 'text/yaml': 'text/yaml',
    'application/yaml': 'application/yaml', 'application/x-yaml': 'application/x-yaml',
    'text/x-yaml': 'text/x-yaml', 'application/json': 'application/json',
    'application/octet-stream': 'application/octet-stream',
}
_CHARSETS = {'utf-8', 'utf8', 'ascii', 'us-ascii', 'gb18030', 'gbk', 'gb2312', 'iso-8859-1', 'latin-1', 'big5'}


def payload_content_type(raw, fmt=None):
    """Never give arbitrary upstream bytes an active browser MIME type."""
    value = raw if isinstance(raw, str) else ''
    base, _, _ = value.partition(';')
    mime = _PAYLOAD_TYPES.get(base.strip().lower())
    if mime is None:
        mime = {'clash': 'text/yaml', 'singbox': 'application/json'}.get(fmt, 'text/plain')
    if mime == 'application/octet-stream':
        return mime
    match = re.search(r'(?i);\s*charset\s*=\s*["\']?([\w-]+)', value)
    charset = match.group(1).lower() if match else 'utf-8'
    return mime + '; charset=' + (charset if charset in _CHARSETS else 'utf-8')


def safe_upstream_header(value, limit=1024):
    # Reject folded fields and anything Python's HTTP serializer cannot encode.
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 or ord(c) > 255 for c in value):
        return None
    return value.strip() or None


def send_payload_headers(handler, ctype, fmt=None):
    handler.send_header('Content-Type', payload_content_type(ctype, fmt))
    handler.send_header('Content-Security-Policy', "sandbox; default-src 'none'; frame-ancestors 'none'")
    handler.send_header('X-Content-Type-Options', 'nosniff')
    handler.send_header('Referrer-Policy', 'no-referrer')
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('Expires', '0')
    handler.send_header('Pragma', 'no-cache')


def send_upstream_metadata(handler, userinfo=None, title=None):
    for key, value in (('Subscription-Userinfo', userinfo), ('Profile-Title', title)):
        safe = safe_upstream_header(value)
        if safe:
            handler.send_header(key, safe)

def decode_bytes(data, ctype):
    m = re.search(r'charset=([\w-]+)', ctype or '', re.I)
    for enc in ([m.group(1)] if m else []) + ['utf-8', 'gb18030', 'latin-1']:
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode('utf-8', 'replace')


class OnlineTracker:
    """Thread-safe, bounded presence tracker without persistent identifiers."""

    def __init__(self, ttl=ONLINE_TTL, limit=ONLINE_MAX):
        self.ttl = ttl
        self.limit = limit
        self.lock = threading.Lock()
        self.seen = {}

    def _purge_locked(self, now):
        expired = [visitor_id for visitor_id, seen_at in self.seen.items()
                   if now - seen_at >= self.ttl]
        for visitor_id in expired:
            self.seen.pop(visitor_id, None)

    def heartbeat(self, visitor_id, now=None):
        if not isinstance(visitor_id, str) or not VISITOR_ID_RE.fullmatch(visitor_id):
            raise ValueError('invalid visitor id')
        now = time.time() if now is None else float(now)
        with self.lock:
            self._purge_locked(now)
            if visitor_id not in self.seen and len(self.seen) >= self.limit:
                oldest = min(self.seen, key=self.seen.get)
                self.seen.pop(oldest, None)
            self.seen[visitor_id] = now
            return len(self.seen)

    def count(self, now=None):
        now = time.time() if now is None else float(now)
        with self.lock:
            self._purge_locked(now)
            return len(self.seen)


CACHE = Cache()
ONLINE = OnlineTracker()


def expected_format(ua):
    """Which payload shape the client behind this UA actually wants."""
    if ua in ('sing-box/1.8.0', 'karing/1.0'):
        return 'singbox'
    if ua in ('v2rayN/6.0', 'v2rayNG/1.8.0', 'Qv2ray/2.7.0',
              'v2rayA/1.0', 'Matsuri/1.0', 'FoxRay/1.0',
              'SagerNet/1.0.0', 'Kitsunebi/1.0', 'Igniter/1.0',
              'NekoBox/Android/1.2.9', 'neko-box/1.2.9',
              'V2RayU/1.0', 'V2Box/1.0', 'AnXray/1.0',
              'shadowrocket/1.0.0', 'Streisand/1.0', 'Loon/3.0',
              'Quantumult X/1.0', 'Potatso/2.0', 'Pharos/1.0',
              'FairVPN/1.0', 'NapsternetV/1.0', 'HTTPCustom/1.0',
              'Netch/1.0'):
        return 'uri'
    return 'clash'


def payload_usable(text, want):
    """True when the payload already satisfies the requesting client."""
    if not text:
        return False
    if want == 'singbox':
        return looks_like_singbox(text) and '"outbounds"' in text and text.strip() not in ('{}', '{"outbounds":[]}')
    if want == 'uri':
        return uri_count(text) > 0 or (is_base64_blob(text) and uri_count(decode_b64(text)) > 0)
    return payload_score(text) > 0


def decode_b64(text):
    import base64
    body = re.sub(r'\s+', '', (text or '').strip())
    try:
        return base64.b64decode(body + '=' * (-len(body) % 4)).decode('utf8', 'replace')
    except Exception:
        return ''


_AUDIT_CTX = threading.local()


@contextmanager
def audit_context(via='unknown', relay_id=None):
    prev = getattr(_AUDIT_CTX, 'meta', None)
    rid_h = hashlib.sha256(str(relay_id).encode('utf-8')).hexdigest()[:8] if relay_id else '-'
    _AUDIT_CTX.meta = {'via': str(via or 'unknown'), 'rid_h': rid_h}
    try:
        yield
    finally:
        _AUDIT_CTX.meta = prev


def _log_upstream_audit(url, req_ua, probe_ua, outcome, status=None, nodes=None, elapsed_ms=0):
    meta = getattr(_AUDIT_CTX, 'meta', None) or {}
    via = meta.get('via', 'direct')
    rid_h = meta.get('rid_h', '-')
    url_h = hashlib.sha256(str(url or '').encode('utf-8')).hexdigest()[:10]
    st = '-' if status is None else str(status)
    nd = '-' if nodes is None else str(nodes)
    print(
        'UPSTREAM_AUDIT via=%s rid_h=%s url_h=%s outcome=%s req_ua=%s probe_ua=%s status=%s nodes=%s ms=%d'
        % (via, rid_h, url_h, outcome, req_ua, probe_ua, st, nd, int(elapsed_ms or 0))
    )


NOTICE_STRONG_KEYWORDS = (
    '在线设备', '设备数量超过', '超出设备', '设备数超限', '同时在线',
    '获取新订阅', '新订阅链接', '重新导入', '订阅已重置', '链接已重置',
    '订阅已失效', '链接已失效', '订阅地址已变更', '已超过套餐',
    '超过套餐允许', '流量已用尽', '流量已耗尽', '套餐已过期',
    '账号已到期', '账号已被封', '账号被禁用',
)
NOTICE_SOFT_KEYWORDS = (
    '剩余', '流量', '到期', '重置', '官网', '订阅', '套餐', '设备',
    '客服', '续费', '购买', '过期', '失效', '导入', '群组', '公告',
    '提示', '注意', '警告', '封禁', '禁用', '更新',
)
_BUILTIN_SINGBOX_TYPES = {
    'direct', 'block', 'dns', 'selector', 'urltest', 'mixed', 'shadowsocks_relay',
}
_URI_LINE_RE = re.compile(
    r'^\s*(?:ss|ssr|vmess|vless|trojan|hysteria2?|tuic|anytls)://', re.I | re.M
)


def _is_loopback_or_unspecified(host):
    h = str(host or '').strip().strip('[]').lower()
    if not h or h == 'localhost':
        return True
    try:
        ip = ipaddress.ip_address(h)
        v4m = getattr(ip, 'ipv4_mapped', None)
        if v4m is not None:
            ip = v4m
        return bool(ip.is_loopback or ip.is_unspecified)
    except ValueError:
        return False


def _extract_proxy_name_server_pairs(text):
    pairs = []
    raw = (text or '').strip()
    if not raw:
        return pairs
    if looks_like_clash(raw) and CV_OK:
        try:
            data = CV.safe_load_subscription_yaml(raw)
            if isinstance(data, dict) and isinstance(data.get('proxies'), list):
                for item in data['proxies']:
                    if isinstance(item, dict):
                        pairs.append((str(item.get('name') or ''), str(item.get('server') or '')))
                return pairs
        except Exception:
            pass
    if looks_like_singbox(raw):
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and isinstance(data.get('outbounds'), list):
                for item in data['outbounds']:
                    if isinstance(item, dict) and item.get('type') not in _BUILTIN_SINGBOX_TYPES:
                        pairs.append((str(item.get('tag') or ''), str(item.get('server') or '')))
                return pairs
        except Exception:
            pass
    uri_text = raw
    if not _URI_LINE_RE.search(uri_text) and is_base64_blob(raw):
        uri_text = decode_b64(raw)
    if _URI_LINE_RE.search(uri_text):
        for line in uri_text.splitlines():
            s = line.strip()
            if not _URI_LINE_RE.match(s):
                continue
            if s.lower().startswith('vmess://'):
                try:
                    b64 = s[8:].split('#', 1)[0]
                    obj = json.loads(base64.urlsafe_b64decode(b64 + '=' * (-len(b64) % 4)).decode('utf-8', 'replace'))
                    pairs.append((str(obj.get('ps') or ''), str(obj.get('add') or '')))
                    continue
                except Exception:
                    pass
            try:
                u = urllib.parse.urlsplit(s)
                name = urllib.parse.unquote(u.fragment or '')
                host = u.hostname or ''
                if not host and '@' in u.netloc:
                    hp = u.netloc.rsplit('@', 1)[1]
                    host = hp.split(':', 1)[0]
                pairs.append((name, host))
            except ValueError:
                continue
    return pairs


def is_notice_only_payload(text):
    """Return (True, reason) when an upstream payload only holds notice/limit placeholders."""
    pairs = _extract_proxy_name_server_pairs(text)
    if not pairs:
        return False, None
    if all(_is_loopback_or_unspecified(server) for _, server in pairs):
        return True, 'local placeholder proxies'
    if 1 <= len(pairs) <= 5:
        names = [name for name, _ in pairs]
        has_strong = any(any(k in nm for k in NOTICE_STRONG_KEYWORDS) for nm in names)
        all_notice = all(
            any(k in nm for k in NOTICE_STRONG_KEYWORDS) or any(k in nm for k in NOTICE_SOFT_KEYWORDS)
            for nm in names
        )
        if has_strong and all_notice:
            return True, 'device-limit/reset alert proxies'
    return False, None


def _entry_is_notice(entry):
    if not entry or not entry.get('body'):
        return False
    if entry.get('notice_checked') is True:
        return False
    if (entry.get('nodes') or 0) > 10:
        return False
    try:
        text = decode_bytes(entry['body'].encode('latin-1'), entry.get('ctype', ''))
        hit, _ = is_notice_only_payload(text)
        return hit
    except Exception:
        return False


def resolve(url, ua, force=False, budget=None):
    """Return a dict describing the best payload to serve for (url, ua).

    Keys: body(bytes), ctype, userinfo, title, source, ua, nodes, fetched_at,
    note. Raises RuntimeError when nothing usable is available.
    """
    want = expected_format(ua)
    key = url + '\n' + ua
    now = int(time.time())
    entry = CACHE.get(key)

    if not force and entry and entry.get('status') == 'ok' and now - entry.get('fetched_at', 0) < CACHE_TTL:
        if not _entry_is_notice(entry):
            _log_upstream_audit(url, ua, entry.get('ua', ua), 'cache', None, entry.get('nodes'), 0)
            return decode_entry(entry, 'cache', ua)

    with _RESOLVE_LOCKS.acquire(key):
        now = int(time.time())
        entry = CACHE.get(key)

        if not force and entry and entry.get('status') == 'ok' and now - entry.get('fetched_at', 0) < CACHE_TTL:
            if not _entry_is_notice(entry):
                _log_upstream_audit(url, ua, entry.get('ua', ua), 'cache', None, entry.get('nodes'), 0)
                return decode_entry(entry, 'cache', ua)

        if not force and entry:
            fail_ttl = int(entry.get('fail_ttl') or NEG_TTL)
            fail_at = entry.get('fail_at')
            if fail_at and now - fail_at < fail_ttl and has_good_body(entry) and not _entry_is_notice(entry):
                if now - entry.get('fetched_at', 0) <= STALE_GRACE:
                    _log_upstream_audit(url, ua, entry.get('ua', ua), 'stale-after-fail', None, entry.get('nodes'), 0)
                    return decode_entry(entry, 'stale-after-fail', ua,
                                        note='upstream recently failed; served cached copy')
            if entry.get('status') == 'fail' and now - entry.get('fetched_at', 0) < fail_ttl:
                _log_upstream_audit(url, ua, entry.get('ua', ua), 'neg-cache', None, 0, 0)
                raise RuntimeError('upstream recently failed; retry in %ds'
                                   % max(1, fail_ttl - (now - entry['fetched_at'])))

        max_fb = max(0, int(MAX_UA_FALLBACKS))
        chain = [ua] + ([u for u in UA_FALLBACK_PRIORITY if u != ua][:max_fb] if max_fb else [])
        attempts = []
        best = None       # most nodes seen under any UA
        best_text = None
        deadline = time.monotonic() + (RESOLVE_BUDGET if budget is None else max(3.0, float(budget)))
        empty_digests = {}
        fail_ttl_override = NEG_TTL
        notice_reason = None

        for idx, probe in enumerate(chain):
            remaining = deadline - time.monotonic()
            if remaining <= 1.0:
                attempts.append('budget exhausted')
                break
            req_timeout = min(PRIMARY_HTTP_TIMEOUT if idx == 0 else FALLBACK_HTTP_TIMEOUT, remaining)
            t0 = time.monotonic()
            try:
                data, ctype, userinfo, title = http_get(url, probe, timeout=req_timeout)
            except urllib.error.HTTPError as exc:
                elapsed_ms = (time.monotonic() - t0) * 1000
                _log_upstream_audit(url, ua, probe, 'http-error' if idx == 0 else 'ua-fallback-http-error',
                                    exc.code, None, elapsed_ms)
                attempts.append('%s: HTTP %s' % (probe, exc.code))
                if exc.code in (401, 403, 404, 410):
                    fail_ttl_override = AUTH_NEG_TTL
                    break  # link/auth invalid; other UAs will not help
                if exc.code == 429 or exc.code >= 500:
                    fail_ttl_override = AUTH_NEG_TTL if exc.code == 429 else NEG_TTL
                    break  # upstream rate-limited, overloaded or down; do not probe extra UAs
                continue
            except ValueError as exc:
                elapsed_ms = (time.monotonic() - t0) * 1000
                _log_upstream_audit(url, ua, probe, 'value-error', None, None, elapsed_ms)
                attempts.append('%s: %s' % (probe, str(exc)[:80]))
                break  # SSRF block / oversized / invalid response
            except (urllib.error.URLError, TimeoutError, OSError, ssl.SSLError) as exc:
                elapsed_ms = (time.monotonic() - t0) * 1000
                _log_upstream_audit(url, ua, probe, 'net-error', type(exc).__name__, None, elapsed_ms)
                attempts.append('%s: %s' % (probe, type(exc).__name__))
                break  # network/DNS/TLS/timeout failure; switching UA won't help
            except Exception as exc:
                elapsed_ms = (time.monotonic() - t0) * 1000
                _log_upstream_audit(url, ua, probe, 'error', type(exc).__name__, None, elapsed_ms)
                attempts.append('%s: %s' % (probe, type(exc).__name__))
                continue

            elapsed_ms = (time.monotonic() - t0) * 1000
            text = decode_bytes(data, ctype)
            is_notice, n_reason = is_notice_only_payload(text)
            if is_notice:
                notice_reason = n_reason
                fail_ttl_override = NOTICE_NEG_TTL
                attempts.append('%s: notice-only (%s)' % (probe, n_reason))
                _log_upstream_audit(url, ua, probe, 'notice-blocked', 200, 0, elapsed_ms)
                break  # do not cache limit/reset page or probe more UAs

            score = payload_score(text)
            n_uri = uri_count(text) or uri_count(decode_b64(text))
            seen = max(score, n_uri)

            if payload_usable(text, want):
                record = make_record(data, ctype, userinfo, title, probe, now, url,
                                     detect_format(text), seen)
                record['notice_checked'] = True
                CACHE.put(key, record)
                outcome = 'live' if probe == ua else 'ua-fallback'
                _log_upstream_audit(url, ua, probe, outcome, 200, seen, elapsed_ms)
                note = 'ua=%s' % probe if probe == ua else 'ua-fallback=%s' % probe
                return decode_entry(record, 'live', ua, note=note)

            _log_upstream_audit(url, ua, probe, 'unusable' if idx == 0 else 'ua-fallback-unusable',
                                200, seen, elapsed_ms)
            if best is None or seen > best:
                best, best_text = seen, text
            attempts.append('%s: %s (nodes=%d)' % (probe, detect_format(text), seen))
            if best and best >= 3:
                break  # enough nodes to rebuild; stop probing the rest of the chain
            if seen == 0:
                digest = hashlib.sha256(data).digest()
                empty_digests[digest] = empty_digests.get(digest, 0) + 1
                if empty_digests[digest] >= 2:
                    break  # upstream returning identical unusable body regardless of UA

        # Nothing matched the client's expected shape directly: convert the richest
        # payload we did see into it.
        if best_text and best and best > 0 and not notice_reason:
            built = rebuild_payload(best_text, want)
            if built:
                body, nodes, ctype = built
                record = {
                    'status': 'ok', 'body': body.decode('latin-1'), 'body_len': len(body),
                    'ctype': ctype, 'userinfo': None, 'title': None,
                    'format': want + '-rebuilt', 'nodes': nodes, 'ua': ua,
                    'fetched_at': now, 'notice_checked': True,
                }
                CACHE.put(key, record)
                _log_upstream_audit(url, ua, ua, 'rebuilt', 200, nodes, 0)
                return decode_entry(record, 'rebuilt', ua,
                                    note='upstream gave no %s payload; rebuilt from %d nodes' % (want, nodes))

        if entry and has_good_body(entry) and not _entry_is_notice(entry):
            stale_age = now - entry.get('fetched_at', 0)
            if stale_age <= STALE_GRACE:
                stale_entry = dict(entry)
                stale_entry.pop('url', None)
                stale_entry['fail_at'] = now
                stale_entry['fail_ttl'] = fail_ttl_override
                if notice_reason:
                    stale_entry['fail_reason'] = 'notice-only'
                CACHE.put(key, stale_entry)
                _log_upstream_audit(url, ua, entry.get('ua', ua),
                                    'notice-stale' if notice_reason else 'stale',
                                    None, entry.get('nodes'), 0)
                msg = ('upstream returned device-limit/notice page; served cached copy (%ds old)' % stale_age
                       if notice_reason else 'upstream failed; served cached copy (%ds old)' % stale_age)
                return decode_entry(stale_entry, 'stale', ua, note=msg)
            attempts.append('cached copy too old (%ds)' % stale_age)

        fail_rec = {
            'status': 'fail', 'fetched_at': now, 'ua': ua,
            'fail_ttl': fail_ttl_override, 'attempts': attempts[-8:],
        }
        if notice_reason:
            fail_rec['reason'] = 'notice-only'
        CACHE.put(key, fail_rec)
        if notice_reason:
            raise RuntimeError(
                'upstream returned device-limit or link-reset notice page (%s; not cached; retry in %ds)'
                % (notice_reason, fail_ttl_override)
            )
        raise RuntimeError('all upstream attempts failed: ' + ('; '.join(attempts[-4:]) or 'no attempts'))


def make_record(data, ctype, userinfo, title, probe, now, url, fmt, nodes):
    return {
        'status': 'ok',
        'body': data.decode('latin-1'), 'body_len': len(data),
        'ctype': ctype, 'userinfo': safe_upstream_header(userinfo),
        'title': safe_upstream_header(title), 'format': fmt,
        'nodes': nodes, 'ua': probe, 'fetched_at': now,
    }


def detect_format(text):
    if not text:
        return 'empty'
    if looks_like_clash(text):
        return 'clash'
    if looks_like_singbox(text):
        return 'singbox'
    if is_base64_blob(text):
        return 'base64'
    if uri_count(text):
        return 'uri'
    return 'unknown'


def has_good_body(entry):
    return bool(entry and entry.get('body') and entry.get('body_len', 0) > 64)


def decode_entry(entry, source, requested_ua, note=None):
    body = entry['body'].encode('latin-1')
    return {
        'body': body,
        'ctype': entry.get('ctype', 'text/plain; charset=utf-8'),
        'userinfo': entry.get('userinfo'),
        'title': entry.get('title'),
        'source': source,
        'format': entry.get('format', 'unknown'),
        'nodes': entry.get('nodes', 0),
        'ua': entry.get('ua', requested_ua),
        'fetched_at': entry.get('fetched_at', 0),
        'note': note,
    }


_REFRESH_LOCK = threading.Lock()
_REFRESH_JOBS = {}
_REFRESH_LAST_STARTED = {}
_REFRESH_EXECUTOR = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix='subconv-refresh')
REFRESH_JOB_TTL = 3600
REFRESH_JOB_MAX = 256
REFRESH_MAX_ACTIVE = 8
REFRESH_COOLDOWN = 60


def cache_status_public(url, ua, now=None):
    now = int(time.time()) if now is None else int(now)
    entry = CACHE.get(str(url or '') + '\n' + str(ua or DEFAULT_UA)) or {}
    ttl = max(0, int(CACHE_TTL))
    fetched = int(entry.get('fetched_at') or 0)
    age = max(0, now - fetched) if fetched else None
    status = entry.get('status') or 'not_cached'
    if status == 'ok':
        state = 'stale' if entry.get('fail_at') else ('fresh' if age is not None and age < ttl else 'expired')
    else:
        state = 'error' if status == 'fail' else 'not_cached'
    return {
        'state': state, 'fetched_at': fetched or None, 'age_seconds': age,
        'ttl_seconds': ttl,
        'fresh_for_seconds': max(0, ttl - age) if status == 'ok' and age is not None and not entry.get('fail_at') else 0,
        'nodes': int(entry.get('nodes') or 0) if status == 'ok' else 0,
        'format': str(entry.get('format') or '')[:32] if status == 'ok' else '',
        'stale_fallback': bool(entry.get('fail_at') and status == 'ok'),
    }


def relay_cache_status(record, relay_id=None, now=None):
    now = int(time.time()) if now is None else int(now)
    sources = record.get('sources')
    if isinstance(sources, list) and len(sources) >= 2:
        items = []
        for idx, src in enumerate(sources):
            if not isinstance(src, dict) or not src.get('url'):
                continue
            ua = src.get('ua') if src.get('ua') in USER_AGENTS else record.get('ua', DEFAULT_UA)
            label = sanitize_source_name(src.get('name') or derive_source_label(src, idx)) or ('源%d' % (idx + 1))
            items.append({'label': label, **cache_status_public(src['url'], ua, now)})
        states = [item['state'] for item in items]
        state = 'fresh' if items and all(x == 'fresh' for x in states) else ('not_cached' if not items or all(x == 'not_cached' for x in states) else 'partial')
        data = {
            'merged': True, 'state': state, 'source_count': len(items), 'sources': items,
            'sources_cached': sum(1 for x in items if x['state'] != 'not_cached'),
            'sources_ok': sum(1 for x in items if x['state'] in ('fresh', 'expired', 'stale')),
            'ttl_seconds': max(0, int(CACHE_TTL)),
        }
    else:
        data = {'merged': False, **cache_status_public(record.get('url'), record.get('ua', DEFAULT_UA), now)}
    with _REFRESH_LOCK:
        job = _REFRESH_JOBS.get(str(relay_id or '')) if relay_id else None
        data['refresh'] = ({k: job.get(k) for k in ('state', 'started_at', 'finished_at', 'source_count', 'sources_done', 'error_count')}
                           if job else {'state': 'idle'})
    return data


def _run_relay_refresh(relay_id, record):
    with _REFRESH_LOCK:
        job = _REFRESH_JOBS.get(relay_id)
        if not job:
            return
        job.update({'state': 'running', 'started_at': int(time.time()), 'finished_at': None,
                    'source_count': 0, 'sources_done': 0, 'error_count': 0})
    raw = record.get('sources')
    work = ([(src, src.get('ua') if src.get('ua') in USER_AGENTS else record.get('ua', DEFAULT_UA))
             for src in raw if isinstance(src, dict) and src.get('url')]
            if isinstance(raw, list) and len(raw) >= 2 else
            [({'url': record.get('url', '')}, record.get('ua', DEFAULT_UA))])
    errors = 0
    done = 0
    if not work or not work[0][0].get('url'):
        errors = 1
        done = 1
    else:
        def fetch_one(src, ua):
            with audit_context('manual-refresh', relay_id=relay_id):
                resolve(src['url'], ua, force=True, budget=MERGE_PER_SOURCE_BUDGET)
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(MERGE_FETCH_WORKERS, len(work))) as pool:
            futures = [pool.submit(fetch_one, src, ua) for src, ua in work]
            for future in concurrent.futures.as_completed(futures):
                try:
                    future.result()
                except Exception:
                    errors += 1
                done += 1
                with _REFRESH_LOCK:
                    job = _REFRESH_JOBS.get(relay_id)
                    if not job:
                        return
                    job.update({'source_count': len(work), 'sources_done': done, 'error_count': errors})
    with _REFRESH_LOCK:
        job = _REFRESH_JOBS.get(relay_id)
        if job:
            state = 'partial' if 0 < errors < len(work) else ('error' if errors else 'done')
            job.update({'state': state, 'finished_at': int(time.time()), 'source_count': len(work),
                        'sources_done': done, 'error_count': errors})


def start_relay_refresh(relay_id, record):
    rid = str(relay_id or '')
    now = int(time.time())
    with _REFRESH_LOCK:
        for key, value in list(_REFRESH_JOBS.items()):
            if value.get('finished_at') and now - int(value['finished_at']) > REFRESH_JOB_TTL:
                _REFRESH_JOBS.pop(key, None)
        old = _REFRESH_JOBS.get(rid)
        if old and old.get('state') in ('queued', 'running'):
            return dict(old), False
        if now - int(_REFRESH_LAST_STARTED.get(rid, 0)) < REFRESH_COOLDOWN:
            raise RuntimeError('该订阅刚刚刷新过，请稍后再试')
        active = sum(1 for item in _REFRESH_JOBS.values() if item.get('state') in ('queued', 'running'))
        if active >= REFRESH_MAX_ACTIVE:
            raise RuntimeError('当前刷新任务较多，请稍后再试')
        if len(_REFRESH_JOBS) >= REFRESH_JOB_MAX:
            for key, value in list(_REFRESH_JOBS.items()):
                if value.get('state') not in ('queued', 'running'):
                    _REFRESH_JOBS.pop(key, None)
                    break
        if len(_REFRESH_JOBS) >= REFRESH_JOB_MAX:
            raise RuntimeError('刷新状态暂时不可用，请稍后再试')
        job = {'state': 'queued', 'started_at': None, 'finished_at': None,
               'source_count': 0, 'sources_done': 0, 'error_count': 0}
        _REFRESH_JOBS[rid] = job
        _REFRESH_LAST_STARTED[rid] = now
    try:
        _REFRESH_EXECUTOR.submit(_run_relay_refresh, rid, dict(record))
    except RuntimeError:
        with _REFRESH_LOCK:
            _REFRESH_JOBS.pop(rid, None)
        raise
    return dict(job), True


# --------------------------------------------------------------------------
# thread-safe relay store
# --------------------------------------------------------------------------
class RelayStoreFull(RuntimeError):
    pass


class RelayStore:
    """Thread-safe, mtime-aware cached JSON store for opaque /sub/<id> links."""

    def __init__(self, path='/var/lib/subconv-fetch/relays.json', limit=MAX_RELAYS):
        self.path = path
        self.limit = limit
        self.lock = threading.Lock()
        self._data = {}
        self._stat = None

    def _file_stat(self):
        try:
            st = os.stat(self.path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _reload_locked(self):
        cur = self._file_stat()
        if cur is None:
            self._data = {}
            self._stat = None
            return
        if cur == self._stat:
            return
        try:
            with open(self.path, encoding='utf8') as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                self._data = loaded
                self._stat = cur
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            pass

    def _write_locked(self, data):
        parent = os.path.dirname(self.path) or '.'
        os.makedirs(parent, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=parent, prefix='.relays-', text=True)
        try:
            with os.fdopen(fd, 'w', encoding='utf8') as f:
                json.dump(data, f, separators=(',', ':'))
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        self._data = data
        self._stat = self._file_stat()

    def get(self, rid):
        with self.lock:
            self._reload_locked()
            rec = self._data.get(rid)
            return dict(rec) if isinstance(rec, dict) else rec

    def load_all(self):
        with self.lock:
            self._reload_locked()
            return dict(self._data)

    def save_all(self, data):
        with self.lock:
            self._write_locked(dict(data))

    def put(self, rid, record):
        with self.lock:
            self._reload_locked()
            data = dict(self._data)
            if self.limit and rid not in data and len(data) >= self.limit:
                raise RelayStoreFull('relay store full; no existing subscriptions were evicted')
            data[rid] = record
            self._write_locked(data)


    def update(self, rid, updater):
        """Atomically update an existing relay record.
        updater(old_dict) should return (new_dict, result) or (None, result) to abort."""
        with self.lock:
            self._reload_locked()
            old = self._data.get(rid)
            if not isinstance(old, dict):
                return False, None
            new_rec, result = updater(dict(old))
            if new_rec is None:
                return True, result
            data = dict(self._data)
            data[rid] = new_rec
            self._write_locked(data)
            return True, result

    def delete(self, rid, predicate=None):
        """Atomically delete an existing relay record if predicate(rec) passes."""
        with self.lock:
            self._reload_locked()
            old = self._data.get(rid)
            if not isinstance(old, dict):
                return False, False
            if predicate is not None and not predicate(old):
                return True, False
            data = dict(self._data)
            data.pop(rid, None)
            self._write_locked(data)
            return True, True


def hash_manage_token(token):
    return hashlib.sha256(str(token or '').encode('utf-8')).hexdigest()


def verify_manage_token(record, token):
    stored_hash = record.get('manage_hash') if isinstance(record, dict) else None
    if not stored_hash or not isinstance(stored_hash, str):
        return False, 'missing_hash'
    if not token or not isinstance(token, str):
        return False, 'invalid'
    candidate = hash_manage_token(token.strip())
    if not secrets.compare_digest(candidate, stored_hash):
        return False, 'invalid'
    return True, 'ok'


STORE = RelayStore()


class SubconvHTTPServer(ThreadingHTTPServer):
    request_queue_size = 128
    daemon_threads = True
    allow_reuse_address = True


# --------------------------------------------------------------------------
# HTTP service
# --------------------------------------------------------------------------
class App(BaseHTTPRequestHandler):
    token = ''
    store_path = '/var/lib/subconv-fetch/relays.json'

    def setup(self):
        super().setup()
        try:
            self.request.settimeout(30)
        except OSError:
            pass

    def public_url(self, raw):
        return validate_public_url(raw)

    def log_request(self, code='-', size='-'):
        try:
            path = urllib.parse.urlsplit(self.path).path
        except ValueError:
            path = ''
        known = {'/health', '/fetch', '/create', '/update', '/refresh', '/online/count', '/online/heartbeat'}
        route = path if path in known else next((p + '[redacted]' for p in ('/sub/', '/substat/') if path.startswith(p)), '[other]')
        method = self.command if self.command in {'GET', 'HEAD', 'POST', 'OPTIONS'} else '[other]'
        print('%s %s %s' % (method, route, code))

    def log_message(self, fmt, *args):
        pass

    def send_cors(self):
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-Subconv-Token')

    def send_json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode()
        self.send_response(code)
        self.send_cors()
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def error_json(self, code, message, **extra):
        self.send_json(code, {'error': message, **extra})

    def valid_url(self, raw):
        return self.public_url(raw)

    @classmethod
    def _store(cls):
        if STORE.path != cls.store_path:
            STORE.path = cls.store_path
            with STORE.lock:
                STORE._stat = None
        return STORE

    @classmethod
    def load_store(cls):
        return cls._store().load_all()

    @classmethod
    def save_store(cls, data):
        cls._store().save_all(data)

    def serve_payload(self, raw, ua, relay=False, tag_mode='off', target=None, options=None, filters=None, relay_id=None):
        try:
            with audit_context('sub' if relay else 'fetch', relay_id=relay_id):
                result = resolve(raw, ua, force=False)
        except Exception as exc:
            code = 502
            msg = str(exc)
            if 'exceeds 8MB' in msg:
                code = 413
            # Never echo the upstream URL back: it carries the subscription token.
            msg = msg.replace(raw, '[upstream]')
            self.error_json(code, msg[:400])
            return

        body = result['body']
        ctype = result['ctype']
        tagged_nodes = None
        effective_target = target or (expected_format(ua) if filters else None)
        if effective_target in CONVERT_TARGETS:
            converted = convert_payload(body, effective_target, options, tag_mode, filters)
            if not converted:
                self.error_json(502, '无法转换订阅；可能是筛选后没有剩余节点')
                return
            body, ctype, tagged_nodes = converted
        elif tag_mode and tag_mode != 'off':
            body, tagged_ctype, tagged_nodes = tagged_payload(body, result.get('format'), tag_mode)
            if tagged_ctype:
                ctype = tagged_ctype
        age = int(time.time()) - result.get('fetched_at', 0)

        self.send_response(200)
        if not relay:
            self.send_cors()
        send_payload_headers(self, ctype, effective_target or result.get('format'))
        send_upstream_metadata(self, result.get('userinfo'), result.get('title'))
        self.send_header('X-Subconv-Source', result['source'])
        self.send_header('X-Subconv-Format', str(effective_target or result.get('format')))
        self.send_header('X-Subconv-Nodes', str(tagged_nodes or result.get('nodes')))
        if effective_target in CONVERT_TARGETS:
            self.send_header('X-Subconv-Converted', 'true')
        if tag_mode and tag_mode != 'off':
            self.send_header('X-Subconv-NameTag', tag_mode)
        self.send_header('X-Subconv-Upstream-UA', result.get('ua', ''))
        self.send_header('X-Subconv-Age', str(age))
        if result.get('note'):
            self.send_header('X-Subconv-Note',
                             urllib.parse.quote(str(result['note'])[:180]))
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def serve_merged_payload(self, sources, default_ua, prefix=True, relay=False,
                             tag_mode='off', target=None, options=None, filters=None, relay_id=None):
        if not CV_OK:
            self.error_json(502, '服务端转换模块不可用，无法合并多订阅源')
            return
        if not sources:
            self.error_json(400, '没有可用的订阅源')
            return

        total_sources = len(sources)
        labels = []
        seen_labels = {}
        for idx, src in enumerate(sources):
            base = derive_source_label(src, idx)
            if base in seen_labels:
                seen_labels[base] += 1
                lbl = '%s #%d' % (base, seen_labels[base])
            else:
                seen_labels[base] = 1
                lbl = base
            labels.append(lbl)

        def _fetch_one(idx, src, lbl):
            src_ua = src.get('ua') if src.get('ua') in USER_AGENTS else default_ua
            if src_ua not in USER_AGENTS:
                src_ua = DEFAULT_UA
            try:
                with audit_context('merged' if relay else 'fetch-merged', relay_id=relay_id):
                    res = resolve(src['url'], src_ua, force=False, budget=MERGE_PER_SOURCE_BUDGET)
                return {'idx': idx, 'ok': True, 'label': lbl, 'result': res}
            except Exception as exc:
                msg = str(exc).replace(src['url'], '[upstream]')[:160]
                return {'idx': idx, 'ok': False, 'label': lbl, 'error': msg}

        outcomes = [None] * total_sources
        workers = min(MERGE_FETCH_WORKERS, total_sources)
        ex = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
        try:
            futs = {
                ex.submit(_fetch_one, i, src, labels[i]): i
                for i, src in enumerate(sources)
            }
            done, not_done = concurrent.futures.wait(futs.keys(), timeout=MERGE_TOTAL_BUDGET)
            for fut in done:
                idx = futs[fut]
                try:
                    outcomes[idx] = fut.result()
                except Exception as exc:
                    outcomes[idx] = {'idx': idx, 'ok': False, 'label': labels[idx], 'error': type(exc).__name__}
            for fut in not_done:
                idx = futs[fut]
                outcomes[idx] = {'idx': idx, 'ok': False, 'label': labels[idx], 'error': 'upstream timeout'}
        finally:
            ex.shutdown(wait=False, cancel_futures=True)

        merged_nodes = []
        userinfos = []
        ok_sources = 0
        failed_notes = []
        oldest_fetched = None
        now = int(time.time())

        for item in outcomes:
            if not item or not item.get('ok'):
                lbl = (item or {}).get('label') or 'source'
                failed_notes.append('%s: %s' % (lbl, (item or {}).get('error', 'failed')[:60]))
                continue
            res = item['result']
            lbl = item['label']
            try:
                text = res['body'].decode('utf-8', errors='replace') if isinstance(res['body'], (bytes, bytearray)) else str(res['body'])
                sub = CV.SubConv()
                if not sub.load_from_content(text, quiet=True) or not sub.nodes:
                    failed_notes.append('%s: 无可用节点' % lbl)
                    continue
                ok_sources += 1
                if res.get('userinfo'):
                    userinfos.append(res['userinfo'])
                fa = int(res.get('fetched_at') or now)
                oldest_fetched = fa if oldest_fetched is None else min(oldest_fetched, fa)
                if prefix:
                    apply_source_prefix(sub.nodes, lbl)
                else:
                    for node in sub.nodes:
                        setattr(node, '_source_label', lbl)
                merged_nodes.extend(sub.nodes)
            except Exception:
                failed_notes.append('%s: 解析失败' % lbl)

        if not merged_nodes:
            summary = '; '.join(failed_notes[:4]) or '所有订阅源均抓取或解析失败'
            self.error_json(502, ('多订阅聚合失败（0/%d 可用）：' % total_sources) + summary[:300])
            return

        effective_target = target if target in CONVERT_TARGETS else expected_format(default_ua)
        converted = convert_nodes_to_payload(
            merged_nodes, effective_target, options=options, tag_mode=tag_mode, filters=filters
        )
        if not converted:
            self.error_json(502, '无法生成聚合订阅；可能是筛选后没有剩余节点')
            return
        body, ctype, final_count = converted
        merged_userinfo = merge_userinfo_headers(userinfos)
        age = max(0, now - (oldest_fetched or now))

        self.send_response(200)
        if not relay:
            self.send_cors()
        send_payload_headers(self, ctype, effective_target)
        send_upstream_metadata(self, merged_userinfo)
        self.send_header('X-Subconv-Source', 'merged')
        self.send_header('X-Subconv-Merged', 'true')
        self.send_header('X-Subconv-Merged-Sources', '%d/%d' % (ok_sources, total_sources))
        self.send_header('X-Subconv-Format', str(effective_target))
        self.send_header('X-Subconv-Nodes', str(final_count))
        self.send_header('X-Subconv-Converted', 'true')
        if tag_mode and tag_mode != 'off':
            self.send_header('X-Subconv-NameTag', tag_mode)
        self.send_header('X-Subconv-Age', str(age))
        if failed_notes:
            note = 'partial merge (%d/%d): %s' % (ok_sources, total_sources, '; '.join(failed_notes[:3]))
            self.send_header('X-Subconv-Note', urllib.parse.quote(note[:180]))
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_cors()
        self.end_headers()

    def do_HEAD(self):
        self.do_GET()

    def _check_service_token(self, q):
        provided_token = self.headers.get('X-Subconv-Token', '') or q.get('token', [''])[0]
        return bool(self.token and provided_token and secrets.compare_digest(provided_token, self.token))

    def _read_json_body(self, max_bytes=32768):
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            return None, (400, 'invalid content length')
        if length <= 0 or length > max_bytes:
            return None, (413 if length > max_bytes else 400, 'invalid request body')
        try:
            payload = json.loads(self.rfile.read(length).decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            return None, (400, 'invalid json body')
        if not isinstance(payload, dict):
            return None, (400, 'json body must be an object')
        return payload, None

    def _parse_relay_params(self, raw, ua, tag_mode, target, raw_options, raw_filters,
                            allow_empty_url=False, default_ua=DEFAULT_UA,
                            raw_sources=None, prefix=None):
        ua_val = str(ua or '')
        if ua_val not in USER_AGENTS:
            ua_val = default_ua if default_ua in USER_AGENTS else DEFAULT_UA

        sources = None
        if raw_sources not in (None, ''):
            try:
                parsed_sources = sanitize_sources(raw_sources, ua_val, self.valid_url)
            except ValueError as exc:
                msg = str(exc)
                code = 403 if 'URL 无效' in msg else 400
                return None, (code, msg[:200])
            if len(parsed_sources) >= 2:
                sources = parsed_sources
                raw_str = parsed_sources[0]['url']
            elif len(parsed_sources) == 1:
                raw_str = parsed_sources[0]['url']
                if parsed_sources[0].get('ua') in USER_AGENTS:
                    ua_val = parsed_sources[0]['ua']
            else:
                raw_str = str(raw or '').strip()
                if raw_str:
                    if not self.valid_url(raw_str):
                        return None, (403, 'invalid or non-allowlisted subscription URL')
                elif not allow_empty_url:
                    return None, (403, 'invalid or non-allowlisted subscription URL')
        else:
            raw_str = str(raw or '').strip()
            if raw_str:
                if not self.valid_url(raw_str):
                    return None, (403, 'invalid or non-allowlisted subscription URL')
            elif not allow_empty_url:
                return None, (403, 'invalid or non-allowlisted subscription URL')

        prefix_val = True
        if prefix is not None and prefix != '':
            if isinstance(prefix, str):
                prefix_val = prefix.strip().lower() not in ('0', 'false', 'no', 'off')
            else:
                prefix_val = bool(prefix)

        tag_val = str(tag_mode or 'off')
        if tag_val not in TAG_MODES:
            tag_val = 'off'

        target_val = str(target or '').strip().lower()
        if target_val == 'v2ray':
            target_val = 'uri'
        if target_val and target_val not in CONVERT_TARGETS:
            return None, (400, 'unsupported conversion target')

        options = {}
        if raw_options not in (None, ''):
            parsed_options = raw_options
            if isinstance(raw_options, str):
                try:
                    parsed_options = json.loads(raw_options)
                except (TypeError, ValueError):
                    return None, (400, 'invalid conversion options')
            if isinstance(parsed_options, dict):
                options = {str(k): bool(v) for k, v in parsed_options.items()
                           if str(k) in CONVERT_OPTIONS}
            elif parsed_options is not None:
                return None, (400, 'invalid conversion options')

        filters = None
        if raw_filters not in (None, ''):
            if isinstance(raw_filters, str):
                if len(raw_filters) > 16384:
                    return None, (413, 'filter data is too large')
                try:
                    parsed_filters = json.loads(raw_filters)
                except (TypeError, ValueError, json.JSONDecodeError) as exc:
                    return None, (400, str(exc)[:200] or 'invalid filters')
            elif isinstance(raw_filters, dict):
                try:
                    if len(json.dumps(raw_filters, ensure_ascii=False)) > 16384:
                        return None, (413, 'filter data is too large')
                except (TypeError, ValueError):
                    return None, (400, 'invalid filters')
                parsed_filters = raw_filters
            else:
                return None, (400, 'invalid filters')
            try:
                filters = sanitize_filter_spec(parsed_filters)
            except (TypeError, ValueError) as exc:
                return None, (400, str(exc)[:200] or 'invalid filters')

        return {
            'url': raw_str,
            'sources': sources,
            'prefix': prefix_val,
            'ua': ua_val,
            'tag': tag_val,
            'target': target_val,
            'options': options,
            'filters': filters,
        }, None

    def _create_relay_record(self, params):
        rid = secrets.token_urlsafe(32)
        manage_token = secrets.token_urlsafe(32)
        now = int(time.time())
        record = {
            'url': params['url'],
            'ua': params['ua'],
            'tag': params['tag'],
            'created': now,
            'updated': now,
            'manage_hash': hash_manage_token(manage_token),
        }
        if params.get('sources') and len(params['sources']) >= 2:
            record['sources'] = params['sources']
            record['prefix'] = bool(params.get('prefix', True))
        if params['target']:
            record['target'] = params['target']
            record['options'] = params['options']
        if params['filters']:
            record['filters'] = params['filters']
            record['target'] = params['target'] or expected_format(params['ua'])
            if params['target']:
                record['options'] = params['options']
        try:
            self._store().put(rid, record)
        except RelayStoreFull as exc:
            self.error_json(409, str(exc))
            return
        src_count = len(record['sources']) if record.get('sources') else 1
        try:
            self.send_json(201, {
                'id': rid,
                'manage_token': manage_token,
                'created': now,
                'updated': now,
                'source_count': src_count,
                'merged': src_count >= 2,
            })
        except Exception:
            # A disconnected client must not leave an undisclosed usable relay.
            self._store().delete(rid)
            raise

    def do_POST(self):
        p = urllib.parse.urlsplit(self.path)
        q = urllib.parse.parse_qs(p.query)
        if p.path == '/online/heartbeat':
            payload, err = self._read_json_body(max_bytes=1024)
            if err:
                self.error_json(err[0], err[1])
                return
            try:
                visitor_id = payload.get('visitor_id')
                online = ONLINE.heartbeat(visitor_id)
            except ValueError:
                self.error_json(400, 'invalid visitor id')
                return
            self.send_json(200, {
                'online': online,
                'ttl': ONLINE.ttl,
                'updated_at': int(time.time()),
            })
            return

        if p.path == '/fetch':
            if not self._check_service_token(q):
                self.error_json(401, 'invalid token')
                return
            payload, err = self._read_json_body()
            if err:
                self.error_json(*err)
                return
            params, err = self._parse_relay_params(payload.get('url'), payload.get('ua', DEFAULT_UA),
                                                   payload.get('tag', 'off'), '', None, None)
            if err:
                self.error_json(*err)
                return
            self.serve_payload(params['url'], params['ua'], tag_mode=params['tag'])
            return

        if p.path == '/create':
            if not self._check_service_token(q):
                self.error_json(401, 'invalid token')
                return
            payload, err = self._read_json_body(max_bytes=32768)
            if err:
                self.error_json(err[0], err[1])
                return
            params, perr = self._parse_relay_params(
                payload.get('url'),
                payload.get('ua', DEFAULT_UA),
                payload.get('tag') or payload.get('nametag') or 'off',
                payload.get('target', ''),
                payload.get('options'),
                payload.get('filters'),
                allow_empty_url=False,
                raw_sources=payload.get('sources'),
                prefix=payload.get('prefix'),
            )
            if perr:
                self.error_json(perr[0], perr[1])
                return
            self._create_relay_record(params)
            return

        if p.path == '/refresh':
            if not self._check_service_token(q):
                self.error_json(401, 'invalid token')
                return
            payload, err = self._read_json_body(max_bytes=4096)
            if err:
                self.error_json(err[0], err[1])
                return
            rid = str(payload.get('id') or '').strip()
            rec = self._store().get(rid) if rid and len(rid) <= 128 else None
            if not rec:
                self.error_json(404, 'relay not found')
                return
            try:
                job, started = start_relay_refresh(rid, rec)
            except RuntimeError as exc:
                self.error_json(429, str(exc))
                return
            self.send_json(202, {'id': rid, 'accepted': True, 'started': started, 'refresh': job})
            return

        if p.path == '/update':
            if not self._check_service_token(q):
                self.error_json(401, 'invalid token')
                return
            payload, err = self._read_json_body(max_bytes=32768)
            if err:
                self.error_json(err[0], err[1])
                return
            rid = str(payload.get('id') or '').strip()
            if not rid or '/' in rid or len(rid) > 128:
                self.error_json(400, 'invalid relay id')
                return
            manage_token = payload.get('manage_token')
            action = str(payload.get('action') or 'update').strip().lower()

            if action == 'refresh':
                rec = self._store().get(rid)
                ok, reason = verify_manage_token(rec or {}, manage_token)
                if not rec:
                    self.error_json(404, 'relay not found')
                    return
                if not ok:
                    self.error_json(403, '该链接不支持缓存刷新或管理凭据无效')
                    return
                try:
                    job, started = start_relay_refresh(rid, rec)
                except RuntimeError as exc:
                    self.error_json(429, str(exc))
                    return
                self.send_json(202, {'id': rid, 'accepted': True, 'started': started, 'refresh': job})
                return

            if action == 'delete':
                reason_holder = ['ok']

                def _can_delete(rec):
                    ok, reason = verify_manage_token(rec, manage_token)
                    reason_holder[0] = reason
                    return ok

                found, deleted = self._store().delete(rid, predicate=_can_delete)
                if not found:
                    self.error_json(404, 'relay not found')
                    return
                if not deleted:
                    msg = ('该旧链接不支持管理操作，请在客户端移除'
                           if reason_holder[0] == 'missing_hash'
                           else '管理凭据无效，无法删除该链接')
                    self.error_json(403, msg)
                    return
                self.send_json(200, {'id': rid, 'deleted': True})
                return

            if action != 'update':
                self.error_json(400, 'unsupported action')
                return

            params, perr = self._parse_relay_params(
                payload.get('url'),
                payload.get('ua', DEFAULT_UA),
                payload.get('tag') or payload.get('nametag') or 'off',
                payload.get('target', ''),
                payload.get('options'),
                payload.get('filters'),
                allow_empty_url=True,
                raw_sources=payload.get('sources'),
                prefix=payload.get('prefix'),
            )
            if perr:
                self.error_json(perr[0], perr[1])
                return

            def _apply_update(old):
                ok, reason = verify_manage_token(old, manage_token)
                if not ok:
                    msg = ('该旧链接创建于原地更新功能上线前，不支持原地更新，请新建链接'
                           if reason == 'missing_hash'
                           else '管理凭据无效，无法更新该链接')
                    return None, ('err', 403, msg)
                now = int(time.time())
                final_ua = params['ua'] if 'ua' in payload and payload.get('ua') in USER_AGENTS else old.get('ua', DEFAULT_UA)
                if final_ua not in USER_AGENTS:
                    final_ua = DEFAULT_UA
                final_tag = params['tag'] if ('tag' in payload or 'nametag' in payload) else old.get('tag', 'off')
                sources_provided = 'sources' in payload
                url_provided = bool(params['url'])
                if params.get('sources') and len(params['sources']) >= 2:
                    final_sources = params['sources']
                    final_url = final_sources[0]['url']
                    final_prefix = params['prefix'] if 'prefix' in payload else bool(old.get('prefix', True))
                elif sources_provided or url_provided:
                    final_sources = None
                    final_url = params['url'] or old['url']
                    final_prefix = None
                else:
                    final_sources = old.get('sources') if isinstance(old.get('sources'), list) and len(old.get('sources')) >= 2 else None
                    final_url = old['url']
                    final_prefix = (params['prefix'] if 'prefix' in payload else bool(old.get('prefix', True))) if final_sources else None

                new_rec = {
                    'url': final_url,
                    'ua': final_ua,
                    'tag': final_tag,
                    'created': old.get('created', now),
                    'updated': now,
                    'manage_hash': old['manage_hash'],
                }
                if final_sources:
                    new_rec['sources'] = final_sources
                    new_rec['prefix'] = bool(final_prefix)
                if params['target']:
                    new_rec['target'] = params['target']
                    new_rec['options'] = params['options']
                if params['filters']:
                    new_rec['filters'] = params['filters']
                    new_rec['target'] = params['target'] or expected_format(final_ua)
                    if params['target']:
                        new_rec['options'] = params['options']
                mode = ('filtered' if new_rec.get('filters')
                        else ('converted' if new_rec.get('target') else 'full'))
                src_count = len(new_rec['sources']) if new_rec.get('sources') else 1
                return new_rec, ('ok', {
                    'id': rid,
                    'updated': now,
                    'mode': mode,
                    'target': new_rec.get('target', ''),
                    'tag': new_rec.get('tag', 'off'),
                    'source_count': src_count,
                    'merged': src_count >= 2,
                })

            found, outcome = self._store().update(rid, _apply_update)
            if not found:
                self.error_json(404, 'relay not found')
                return
            if outcome[0] == 'err':
                self.error_json(outcome[1], outcome[2])
                return
            self.send_json(200, outcome[1])
            return

        self.error_json(404, 'use /online/heartbeat, /fetch, /create or /update')

    def do_GET(self):
        p = urllib.parse.urlsplit(self.path)
        q = urllib.parse.parse_qs(p.query)
        if p.path == '/health':
            self.send_json(200, {
                'ok': True,
                'converter': CV_OK,
            })
            return

        if p.path == '/online/count':
            self.send_json(200, {
                'online': ONLINE.count(),
                'ttl': ONLINE.ttl,
                'updated_at': int(time.time()),
            })
            return

        if p.path.startswith('/sub/'):
            rid = p.path[5:].split('?')[0]
            if not rid or '/' in rid:
                self.error_json(404, 'relay not found')
                return
            rec = self._store().get(rid)
            if not rec:
                self.error_json(404, 'relay not found')
                return
            ua = q.get('ua', [None])[0] or rec.get('ua', DEFAULT_UA)
            if ua not in USER_AGENTS:
                ua = rec.get('ua', DEFAULT_UA)
            tag_mode = q.get('tag', [None])[0] or q.get('nametag', [None])[0] or rec.get('tag', 'off')
            if tag_mode not in TAG_MODES:
                tag_mode = rec.get('tag', 'off')
            q_target = str(q.get('target', [''])[0] or '').strip().lower()
            if q_target == 'v2ray':
                q_target = 'uri'
            target = q_target if q_target in CONVERT_TARGETS else rec.get('target')
            options = rec.get('options', {})
            filters = rec.get('filters')
            sources = rec.get('sources')
            if isinstance(sources, list) and len(sources) >= 2:
                self.serve_merged_payload(
                    sources, ua, prefix=bool(rec.get('prefix', True)),
                    relay=True, tag_mode=tag_mode, target=target,
                    options=options, filters=filters, relay_id=rid,
                )
                return
            self.serve_payload(rec['url'], ua, relay=True, tag_mode=tag_mode,
                               target=target, options=options, filters=filters, relay_id=rid)
            return

        if p.path.startswith('/substat/'):
            rid = p.path[9:]
            if not rid or '/' in rid:
                self.error_json(404, 'relay not found')
                return
            rec = self._store().get(rid)
            if not rec:
                self.error_json(404, 'relay not found')
                return
            status = relay_cache_status(rec, rid)
            self.send_json(200, status)
            return

        if p.path not in ('/fetch', '/create'):
            self.error_json(404, 'use /fetch, /create, /update, /sub/<id>, /substat/<id>, /online/count or /health')
            return
        if not self._check_service_token(q):
            self.error_json(401, 'invalid token')
            return

        params, perr = self._parse_relay_params(
            q.get('url', [''])[0],
            q.get('ua', [DEFAULT_UA])[0],
            q.get('tag', [None])[0] or q.get('nametag', ['off'])[0],
            q.get('target', [''])[0],
            q.get('options', [''])[0],
            q.get('filters', [''])[0],
            allow_empty_url=False,
            raw_sources=q.get('sources', [''])[0] if p.path == '/create' else None,
            prefix=q.get('prefix', [None])[0] if p.path == '/create' else None,
        )
        if perr:
            self.error_json(perr[0], perr[1])
            return

        if p.path == '/fetch':
            self.serve_payload(params['url'], params['ua'], tag_mode=params['tag'])
            return

        self._create_relay_record(params)


def main():
    global CACHE, CACHE_TTL, MAX_UA_FALLBACKS
    a = argparse.ArgumentParser()
    a.add_argument('--host', default='127.0.0.1')
    a.add_argument('--port', type=int, default=8787)
    a.add_argument('--cache-dir', default=CACHE_DIR)
    a.add_argument('--ttl', type=int, default=None)
    a.add_argument('--max-ua-fallbacks', type=int, default=None)
    x = a.parse_args()

    if x.ttl:
        CACHE_TTL = x.ttl
    if x.max_ua_fallbacks is not None:
        MAX_UA_FALLBACKS = max(0, x.max_ua_fallbacks)
    CACHE = Cache(x.cache_dir)

    token = os.environ.get('SUBCONV_PROXY_TOKEN', '')
    if not token:
        a.error('set SUBCONV_PROXY_TOKEN')
    App.token = token
    print('Listening on http://%s:%s; ttl=%ss converter=%s' % (x.host, x.port, CACHE_TTL, CV_OK))
    SubconvHTTPServer((x.host, x.port), App).serve_forever()


if __name__ == '__main__':
    main()
