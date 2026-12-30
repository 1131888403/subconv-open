# 订阅 relay：用途、边界与隐私

relay 是可选的用户自建服务，解决机场按 User-Agent 返回不同内容以及浏览器 CORS 限制。它不是换 IP 工具，也不是 SubConv 维护者提供的公共 API。

## 自建模式

公开发行的单文件没有预设 relay 地址：离线解析、筛选、生成配置可独立使用；在线 URL 默认直连（源站允许 CORS 时），不会自动请求维护者托管服务。部署者须以 `SUBCONV_RELAY_ORIGIN=https://subconv.example.com node build.js` 显式构建，并把该产物部署到**相同 origin**。不要将个人绑定的构建产物作为通用公开发行文件。

浏览器调用同源 `POST /my-fetch`、`POST /my-create`、`POST /my-update`（JSON）；管理更新可带 `action=refresh` 或 `action=delete`。页面读取 `GET /health` 与 `GET /substat/<id>`。订阅客户端只需 `GET /sub/<id>`。Nginx 应只将前三个 `/my-*` 映射到相应后端内部路由，要求 HTTPS、htpasswd Basic Auth、POST 和 `application/json`，并以内部 `X-Subconv-Token` 头注入服务 token；不把 token 或上游订阅 URL 放进 query。不公开 `/fetch`、`/create`、`/update`、`/refresh` 内部路由，也不将后端端口暴露到公网。

`/sub/<id>` 为兼容订阅客户端而不需要 Basic Auth，链接 ID 本身就是 bearer 凭证。任何拿到链接的人都能读取订阅内容；请仅发给可信客户端，泄漏后通过管理操作删除/吊销。`/substat/<id>` 只公开缓存状态，不返回上游 URL，但 ID 仍应谨慎处理。

## 数据由谁看见

- 直连时，上游机场收到请求；浏览器不能修改 UA，且 CORS 由源站决定。
- 自建 relay 时，relay 运营者可读取完整订阅 URL（常含账号凭据）、UA、订阅响应及缓存。创建带筛选 relay 还会持久化关键词/协议/端口规则、去重开关和最多 300 个手动删除项；不支持正则。缓存、`relays.json`、环境 token、日志和备份都应限制权限。
- 公共/自定义代理可能收到并记录完整订阅 URL（包括凭据）。每次确认不代表对该服务的安全背书；不信任时不要发送。
- 生成的 bearer relay URL 与管理凭据只保存在可信位置。服务端只持久保存管理凭据哈希；前端本机历史会保存管理凭据以便管理。

## 缓存与降级

默认 `--ttl 900` 是应用层 15 分钟缓存，按请求触发，不是定时任务。缓存成功响应可减少同一 relay/UA 的上游请求；失败后使用短期负缓存，并可在最长 24 小时窗口内返回旧成功内容。上游 HTTP 响应和缓存对服务运营者可读。HTTP 响应向浏览器/客户端应始终 `no-store`，Nginx `proxy_cache off`，不要把 bearer URL 放到 CDN 或共享缓存中。

UA 降级只在有限配置下尝试其他白名单 UA；转换/重建取决于后端 converter 与 PyYAML，不承诺可保留所有协议。机场原样返回可用内容时通常透传；需要重建时可能丢弃后端不支持的协议。持续筛选及格式转换应在部署后用非敏感自有测试数据确认。

## 运行与撤销

完整部署和权限细节见 [`docs/SELF_HOST.md`](docs/SELF_HOST.md)。服务仅监听 loopback；Nginx 对网页管理入口实施 Basic Auth、JSON MIME/POST 约束、敏感日志关闭及 cache 关闭。Basic Auth 不是 `/sub/<id>` 的保护层；不要把该 bearer URL 发到公开 issue、截图或群聊。若 token/relay ID/订阅凭据泄漏，立即轮换服务 token 或吊销相应 relay，并检查访问日志、systemd journal、备份、CDN/WAF 和浏览器本机记录。
