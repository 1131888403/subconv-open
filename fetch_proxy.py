#!/usr/bin/env python3
"""Personal subscription fetch and relay service.

The browser calls /fetch or /create with its server-side token injected by Nginx.
/create stores an allowlisted upstream URL + selected UA, returns an opaque relay ID.
/sub/<id> is a client-facing subscription link; its ID is a bearer secret.
"""
import argparse
import json
import os
import secrets
import ipaddress
import socket
import ssl
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import http.client
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USER_AGENTS = {'clash-verge/v1.3.6','NekoBox/Android/1.2.9','v2rayNG/1.8.0','v2rayN/6.0','sing-box/1.8.0','ClashMeta/1.18.0','Qv2ray/2.7.0'}
MAX_BYTES = 8 * 1024 * 1024
_NON_PUBLIC_V6 = tuple(ipaddress.ip_network(c) for c in ('64:ff9b::/96','64:ff9b:1::/48','2001::/32','2002::/16','fec0::/10'))


def is_global_ip(value):
    try:
        text=str(value).strip().strip('[]')
        if '%' in text: return False
        ip=ipaddress.ip_address(text)
        if isinstance(ip,ipaddress.IPv6Address):
            if ip.ipv4_mapped is not None: ip=ip.ipv4_mapped
            elif any(ip in net for net in _NON_PUBLIC_V6): return False
        return bool(ip.is_global and not ip.is_multicast and not ip.is_reserved)
    except ValueError:
        return False


def resolve_public_ips(host):
    host=str(host or '').strip().strip('[]')
    if not host: return []
    try:
        ipaddress.ip_address(host)
        return [host] if is_global_ip(host) else []
    except ValueError:
        pass
    try: infos=socket.getaddrinfo(host,None,type=socket.SOCK_STREAM)
    except socket.gaierror: return []
    out=[]
    for info in infos:
        addr=info[4][0]
        if not is_global_ip(addr): return []
        if addr not in out: out.append(addr)
    return out


def parse_public_url(raw):
    if not isinstance(raw,str) or not raw or len(raw)>8192 or re.search(r'[\x00-\x20\x7f\\]',raw): return None
    try:
        u=urllib.parse.urlsplit(raw)
        if u.scheme not in ('http','https') or not u.hostname or u.username is not None or u.password is not None: return None
        if u.port not in (None,80,443) or not resolve_public_ips(u.hostname): return None
        return u
    except (ValueError,UnicodeError,OSError): return None


class SafeHTTPConnection(http.client.HTTPConnection):
    def connect(self):
        ips=resolve_public_ips(self.host)
        if not ips: raise ValueError('blocked non-public upstream')
        last=None
        for ip in ips:
            try:
                self.sock=socket.create_connection((ip,self.port),self.timeout,self.source_address); return
            except OSError as exc: last=exc
        raise last or OSError('upstream connection failed')


class SafeHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        ips=resolve_public_ips(self.host)
        if not ips: raise ValueError('blocked non-public upstream')
        last=None
        for ip in ips:
            sock=None
            try:
                sock=socket.create_connection((ip,self.port),self.timeout,self.source_address)
                self.sock=self._context.wrap_socket(sock,server_hostname=self.host); return
            except OSError as exc:
                last=exc
                if sock:
                    try: sock.close()
                    except OSError: pass
        raise last or OSError('upstream TLS connection failed')


class SafeHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self,req): return self.do_open(SafeHTTPConnection,req)


class SafeHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self,req): return self.do_open(SafeHTTPSConnection,req,context=self._context)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, 'redirects disabled', headers, fp)


_SAFE_OPENER=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect,SafeHTTPHandler(),SafeHTTPSHandler(context=ssl.create_default_context()))


def safe_header(value):
    if not isinstance(value,str) or len(value)>1024 or any(ord(c)<32 or ord(c)>255 for c in value): return None
    return value.strip() or None


def safe_content_type(value):
    base=str(value or '').split(';',1)[0].strip().lower()
    allowed={'text/plain':'text/plain','text/yaml':'text/yaml','application/yaml':'application/yaml','application/json':'application/json','application/octet-stream':'application/octet-stream'}
    return (allowed.get(base) or 'text/plain')+'; charset=utf-8' if allowed.get(base)!='application/octet-stream' else 'application/octet-stream'


class App(BaseHTTPRequestHandler):
    token=''; store_path='/var/lib/subconv-fetch/relays.json'
    def public_url(self, raw):
        return parse_public_url(raw) is not None
    def log_message(self, fmt, *args): print('%s - %s' % (self.address_string(), fmt % args))
    def send_cors(self):
        self.send_header('Access-Control-Allow-Origin','*'); self.send_header('Access-Control-Allow-Methods','GET, OPTIONS')
    def error_json(self, code, message):
        self.send_response(code); self.send_cors(); self.send_header('Content-Type','application/json; charset=utf-8'); self.end_headers()
        self.wfile.write(json.dumps({'error':message},ensure_ascii=False).encode())
    def valid_url(self, raw):
        return self.public_url(raw)
    @classmethod
    def load_store(cls):
        try:
            with open(cls.store_path,encoding='utf8') as f: return json.load(f)
        except (FileNotFoundError,json.JSONDecodeError): return {}
    @classmethod
    def save_store(cls, data):
        parent=os.path.dirname(cls.store_path); os.makedirs(parent,mode=0o700,exist_ok=True)
        fd,tmp=tempfile.mkstemp(dir=parent,prefix='.relays-',text=True)
        with os.fdopen(fd,'w',encoding='utf8') as f: json.dump(data,f,separators=(',',':')); f.flush(); os.fsync(f.fileno())
        os.chmod(tmp,0o600); os.replace(tmp,cls.store_path)
    def upstream(self, raw, ua):
        parse_public_url(raw) or (_ for _ in ()).throw(ValueError('blocked invalid upstream URL'))
        req=urllib.request.Request(raw,headers={'User-Agent':ua,'Accept':'*/*'})
        with _SAFE_OPENER.open(req,timeout=25) as res:
            data=res.read(MAX_BYTES+1)
            if len(data)>MAX_BYTES: raise ValueError('response exceeds 8MB')
            return data,res.headers.get('Content-Type','text/plain; charset=utf-8'),res.headers.get('Subscription-Userinfo'),res.headers.get('Profile-Title')
    def serve_upstream(self, raw, ua, relay=False):
        try:
            data,ctype,userinfo,title=self.upstream(raw,ua)
            self.send_response(200)
            if not relay: self.send_cors()
            self.send_header('Content-Type',safe_content_type(ctype)); self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Content-Security-Policy',"sandbox; default-src 'none'")
            if safe_header(userinfo): self.send_header('Subscription-Userinfo',safe_header(userinfo))
            if safe_header(title): self.send_header('Profile-Title',safe_header(title))
            self.end_headers(); self.wfile.write(data)
        except urllib.error.HTTPError as e: self.error_json(e.code,'upstream HTTP %s'%e.code)
        except ValueError as e: self.error_json(413,str(e))
        except Exception as e: self.error_json(502,'upstream request failed: '+type(e).__name__)
    def do_OPTIONS(self): self.send_response(204); self.send_cors(); self.end_headers()
    def do_GET(self):
        p=urllib.parse.urlsplit(self.path); q=urllib.parse.parse_qs(p.query)
        if p.path=='/health':
            self.send_response(200); self.send_cors(); self.send_header('Content-Type','application/json'); self.end_headers(); self.wfile.write(b'{"ok":true}'); return
        if p.path.startswith('/sub/'):
            rid=p.path[5:]
            if not rid or '/' in rid: self.error_json(404,'relay not found'); return
            rec=self.load_store().get(rid)
            if not rec: self.error_json(404,'relay not found'); return
            self.serve_upstream(rec['url'],rec['ua'],relay=True); return
        if p.path not in ('/fetch','/create'): self.error_json(404,'use /fetch, /create, or /sub/<id>'); return
        if not self.token or q.get('token',[''])[0]!=self.token: self.error_json(401,'invalid token'); return
        raw=q.get('url',[''])[0]; ua=q.get('ua',['clash-verge/v1.3.6'])[0]
        if not self.valid_url(raw): self.error_json(403,'invalid or non-allowlisted subscription URL'); return
        if ua not in USER_AGENTS: ua='clash-verge/v1.3.6'
        if p.path=='/fetch': self.serve_upstream(raw,ua); return
        store=self.load_store(); rid=secrets.token_urlsafe(32); store[rid]={'url':raw,'ua':ua,'created':int(time.time())}; self.save_store(store)
        self.send_response(201); self.send_cors(); self.send_header('Content-Type','application/json'); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(json.dumps({'id':rid}).encode())

def main():
    a=argparse.ArgumentParser(); a.add_argument('--host',default='127.0.0.1'); a.add_argument('--port',type=int,default=8787); x=a.parse_args()
    token=os.environ.get('SUBCONV_PROXY_TOKEN','')
    if not token: a.error('set SUBCONV_PROXY_TOKEN')
    App.token=token
    print('Listening on http://%s:%s; public HTTP(S) upstreams enabled with SSRF protection'%(x.host,x.port))
    ThreadingHTTPServer((x.host,x.port),App).serve_forever()
if __name__=='__main__': main()
