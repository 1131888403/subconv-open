# SubConv v2：自建 relay 部署入口

这是用户自建服务，不是公开托管 API。公开发行单文件默认没有 relay origin：离线解析/生成照常可用；在线 URL 默认直连（源站须允许 CORS），不会联系维护者托管 relay。要启用自建 relay，使用自己的 HTTPS origin，且把绑定该 origin 的页面部署到完全相同的 origin。

## 推荐部署步骤

完整的安全部署、systemd、依赖、权限和更新流程见 [`docs/SELF_HOST.md`](docs/SELF_HOST.md)。关键点如下：

1. 安装 `fetch_proxy_v2.py` 和 `converter.py` 到 `/opt/subconv-fetch/`；Debian/Ubuntu 需要 `python3-yaml`（PyYAML），否则 `/health` 会显示 `converter: false`，转换/持续筛选不可用。
2. 让 `fetch_proxy_v2.py` 只监听 `127.0.0.1:8787`，通过 root-only EnvironmentFile 设置 `SUBCONV_PROXY_TOKEN`，systemd 以受限用户运行。持久 relay 数据及缓存保存在 `/var/lib/subconv-fetch/`，保持权限受限且不要覆盖已有数据。
3. 按 `deploy/nginx-site.conf.example` 配置自己的同源 TLS 站点。Nginx 对 `/my-fetch`、`/my-create`、`/my-update` 要求 htpasswd Basic Auth、POST、JSON；后端服务 token 通过 `X-Subconv-Token` 内部头注入，不允许在 query 传 token 或订阅 URL。只代理公开只读 `/health`、`/sub/<id>`、`/substat/<id>` 和三个受保护 `/my-*` 路径；不要代理暴露后端 `/fetch`、`/create`、`/update`、`/refresh`，不要让 8787 监听公网。
4. 在前端构建时显式设置你拥有的 HTTPS origin，并将产物部署到同源：

   ```sh
   SUBCONV_RELAY_ORIGIN=https://subconv.example.com node build.js
   node --check app.js
   ```

   该变量只接受无路径/凭据/query 的 HTTPS origin。未绑定的发行单文件不调用 relay；不要把绑定你个人 origin 的文件当成通用公开发行版。

## 实际端点

| 前端/客户端路径 | 方法 | 说明 |
|---|---|---|
| `/health` | GET | 只读健康状态 |
| `/my-fetch` | POST JSON | Nginx Basic Auth；同源网页按需抓取 |
| `/my-create` | POST JSON | Nginx Basic Auth；创建持久 relay，响应含 `id` 和一次性管理凭据 |
| `/my-update` | POST JSON | Nginx Basic Auth + relay 管理凭据；支持更新及 `action=refresh` / `action=delete` |
| `/sub/<id>` | GET | 客户端订阅 bearer 链接；不得加 Basic Auth，否则客户端无法刷新 |
| `/substat/<id>` | GET | 只读缓存状态，不含上游 URL |

服务端还保留 `/fetch`、`/create`、`/update`、`/refresh` 内部路由，但公网 Nginx 不应发布这些路径。后端支持 `X-Subconv-Token` 头；Nginx 应覆盖来访同名头，以自己的服务 token 转发。所有订阅请求、relay 请求使用 HTTPS。

`--ttl 900` 是默认 15 分钟应用层缓存，只有请求到达时按需回源，不是定时任务。成功内容、上游 URL、筛选快照等对 relay 运营者可见，必须保护 relay 数据、缓存、环境文件、日志与备份；`/sub/<id>` 的 ID 本身就是 bearer secret。Nginx 示例关闭代理缓存、隐藏后端 CORS 头并关闭访问日志；仍需避免 CDN/WAF、反向代理和备份记录请求 URL、body 或凭据。公共/自定义第三方代理可能收到完整订阅 URL，包含账号凭据；不信任时勿用。

建议仅做不含真实订阅 URL 的本机 `/health` 检查；具体操作与安全注意事项见 [`docs/SELF_HOST.md`](docs/SELF_HOST.md)。本仓库不记录任何维护者生产域名、账号、真实 token、证书或运维配置。
