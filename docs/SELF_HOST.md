# SubConv v2：自建 relay（仅限自有服务器）

本指南部署一套由你自己管理的 relay；公开版单文件默认不绑定任何托管 relay。只有把前端构建时显式设置的 `SUBCONV_RELAY_ORIGIN` 指向你拥有的 HTTPS origin，并把该构建产物部署到这个同源站点，才会启用自建端点。未绑定的公开单文件仍可离线解析/生成，在线 URL 默认尝试直连（源站须允许 CORS）；它不会自动访问维护者或其他托管 relay。

## 端点与信任边界

| 同源路径 | 方法 | 认证/用途 |
|---|---|---|
| `/health` | GET | 公开只读健康检查 |
| `/my-fetch` | POST JSON | Nginx Basic Auth；Nginx 注入服务端 `X-Subconv-Token`，服务端抓取上游 |
| `/my-create` | POST JSON | Nginx Basic Auth；返回 opaque relay ID 与管理凭据 |
| `/my-update` | POST JSON | Nginx Basic Auth + relay 管理凭据；更新、`action=refresh` 或 `action=delete` |
| `/substat/<id>` | GET | 只读缓存状态；不返回上游 URL |
| `/sub/<id>` | GET | 客户端使用的 bearer 链接；不设 Basic Auth，知道 ID 即可读取订阅 |

后台只监听 `127.0.0.1:8787`。浏览器只使用 `/my-*` 映射，不公开 `/fetch`、`/create`、`/update`、`/refresh` 等后端路由。`fetch_proxy_v2.py` 接受 `X-Subconv-Token`，不要把 token 或订阅 URL 放进 query；Nginx 对来访 token 头进行覆盖，绝不信任客户端传入值。

## 1. 安装文件、用户与依赖

在你的服务器执行；以下不会覆盖已有 relay 数据。需 Python 3.9+、systemd、Nginx、OpenSSL、`apache2-utils` 的 `htpasswd` 工具。`converter.py` 需要 PyYAML，务必安装，否则 health 会报告 converter 不可用，持续筛选/转换/聚合无法工作。

Debian/Ubuntu 示例：

```sh
sudo apt-get update
sudo apt-get install -y python3 python3-yaml nginx apache2-utils openssl
sudo useradd --system --no-create-home --shell /usr/sbin/nologin subconvfetch 2>/dev/null || true
sudo install -d -o root -g root -m 755 /opt/subconv-fetch
sudo install -d -o subconvfetch -g subconvfetch -m 700 /var/lib/subconv-fetch
sudo install -d -o subconvfetch -g subconvfetch -m 700 /var/lib/subconv-fetch/cache
# Run from the checkout containing these two files (or use their absolute paths).
sudo install -o root -g root -m 644 fetch_proxy_v2.py converter.py /opt/subconv-fetch/
```

如果先创建目录时系统用户还不存在，先创建系统用户再执行 `install -d -o ...`。若数据目录已含 `relays.json` 或缓存，不要删除、截断或覆盖；首次运行才初始化：

```sh
sudo sh -c 'test -e /var/lib/subconv-fetch/relays.json || install -o subconvfetch -g subconvfetch -m 600 /dev/null /var/lib/subconv-fetch/relays.json'
sudo chown -R subconvfetch:subconvfetch /var/lib/subconv-fetch
sudo chmod 700 /var/lib/subconv-fetch /var/lib/subconv-fetch/cache
sudo chmod 600 /var/lib/subconv-fetch/relays.json 2>/dev/null || true
```

创建服务 token 到 root-only 环境文件（此文件是秘密，不能贴入 Nginx 公共仓库、终端截图或聊天）：

```sh
sudo sh -c 'umask 077; test -e /etc/subconv-fetch.env || printf "SUBCONV_PROXY_TOKEN=%s\\n" "$(openssl rand -hex 32)" > /etc/subconv-fetch.env'
sudo chown root:root /etc/subconv-fetch.env
sudo chmod 600 /etc/subconv-fetch.env
```

## 2. systemd 服务

创建 `/etc/systemd/system/subconv-fetch.service`：

```ini
[Unit]
Description=SubConv self-hosted subscription relay
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
EnvironmentFile=/etc/subconv-fetch.env
Environment=PYTHONUNBUFFERED=1
Environment=PYTHONPYCACHEPREFIX=/run/subconv-fetch/pycache
ExecStart=/usr/bin/python3 /opt/subconv-fetch/fetch_proxy_v2.py --host 127.0.0.1 --port 8787 --cache-dir /var/lib/subconv-fetch/cache --ttl 900
User=subconvfetch
Group=subconvfetch
Restart=on-failure
RestartSec=3
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ReadWritePaths=/var/lib/subconv-fetch
RuntimeDirectory=subconv-fetch
RuntimeDirectoryMode=0750

[Install]
WantedBy=multi-user.target
```

启用并检查：

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now subconv-fetch.service
sudo systemctl status --no-pager subconv-fetch.service
curl -fsS http://127.0.0.1:8787/health
```

`--ttl 900` 与服务默认值相同，意为成功上游内容在应用层可复用 15 分钟；缓存按客户端请求触发，不是 cron、循环或后台定时任务。数据落盘在 `/var/lib/subconv-fetch/cache`，目录和记录由服务用户持有、权限 700/600。失败时有短暂负缓存和最多 24 小时的成功旧副本回退。不要把缓存目录放进网站静态根目录或备份到公开位置。

## 3. Nginx、TLS、认证

示例 `deploy/nginx-site.conf.example` 把静态 UI 与 relay API 放在同一 HTTPS origin。先复制到你自己的 Nginx 配置目录，再替换示例域名、证书路径、htpasswd 路径和 `__SUBCONV_TOKEN__`；不要在本仓库写入真实值。Nginx 内的 token 必须与 `/etc/subconv-fetch.env` 完全相同。不要在 `proxy_pass` URL/query 中插入 token 或订阅 URL。

创建网页 API Basic Auth 账号（会提示输入密码；使用独立强密码）：

```sh
if sudo test -e /etc/nginx/subconv.htpasswd; then
  sudo htpasswd /etc/nginx/subconv.htpasswd subconv-owner
else
  sudo htpasswd -c /etc/nginx/subconv.htpasswd subconv-owner
fi
sudo chown root:www-data /etc/nginx/subconv.htpasswd
sudo chmod 640 /etc/nginx/subconv.htpasswd
```

若 Nginx worker 组不是 `www-data`，将上面组名改为实际 worker 组。示例仅给 `/my-fetch`、`/my-create`、`/my-update` 加 Basic Auth，并仅接受 POST + `application/json`；其他来源的 CORS 响应头会在 Nginx 被隐藏。`/sub/<id>` 为客户端兼容而保持无 Basic Auth，因此 ID 是 bearer secret；请勿分享，必要时通过网页的管理操作删除/吊销。`/substat/<id>` 只返回不含上游 URL 的状态。不要开放后端 `/fetch`、`/create`、`/update`、`/refresh` 或 8787 公网端口。

配置 DNS 与 TLS 证书后：

```sh
sudo nginx -t
sudo systemctl reload nginx
```

## 4. 构建并部署同源前端

在装有 Node.js 20+ 的项目构建目录使用环境变量（命令行不含秘密；它只包含你自己的公开 origin）：

```sh
SUBCONV_RELAY_ORIGIN=https://subconv.example.com node build.js
node --check app.js
```

把生成的 `index.html` 部署到 `https://subconv.example.com/`，也就是 relay 的同一 origin；不要把绑定了私有 origin 的构建产物当作通用公开发行单文件。变量只接受 HTTPS origin，不带路径、query 或凭据。前端实际调用同源 `/my-fetch`、`/my-create`、`/my-update`，并读取 `/health`、`/substat/<id>`；客户端订阅软件直接 GET `/sub/<id>`。

## 5. 冒烟检查（不使用真实订阅）

```sh
curl -fsS https://subconv.example.com/health
# 浏览器打开同源页面并登录 Basic Auth 后，以页面 UI 使用你拥有的测试订阅。
# 不要把真实订阅 URL 放进 curl 命令行历史、公共日志或 issue。
```

`/health` 只证明服务进程可达；真实创建会把传入的上游 URL（可能含账号凭据）保存到私有 `relays.json`，因此不要用真实用户链接做公开演示。查缓存状态用生成的 relay ID：`GET /substat/<id>`。

## 隐私与安全

- relay 运营者可访问 `relays.json` 内的完整上游订阅 URL、UA、筛选快照；缓存内容包含订阅返回内容，均属于敏感数据。持久筛选会额外保存关键词/协议/端口规则、去重开关和最多 300 个手动删除项；不支持正则。
- 公共/自定义第三方代理会收到完整 URL（可能含凭据）且可能记录请求；不信任时勿使用。优先同源自建 relay 或直连。
- `X-Subconv-Token` 是服务端密钥，只应在 Nginx 到 loopback 后端的请求头中出现。relay ID 与管理 token 也都要保密；服务端只保存管理 token 的哈希，浏览器本机历史保存管理凭据。
- Nginx 示例关闭 API access log 与 proxy cache；后端日志也仅记录脱敏路径/请求结果。仍应检查托管商、systemd journal、备份和上层 CDN/WAF 不记录 query/body/Authorization，不在 CDN 缓存 API。
- 保持 SSRF 检查、限制 80/443 上游端口，禁止重定向；仅在 HTTPS 下运行。不要把 relay 变成开放代理。

## 版本维护

更新前备份私有数据目录到受限位置，再替换 `/opt/subconv-fetch/fetch_proxy_v2.py` 与 `converter.py`。不要以 `install /dev/null` 或清理命令重置已存在的 `relays.json`、cache。升级后检查 `systemctl status` 与 `/health`。本示例不描述维护者生产域名、账号或运维。
