# SubConv 2.0.0 · 订阅转换与自建中转

[![Release](https://img.shields.io/github/v/release/1131888403/subconv-open?color=0e7490)](https://github.com/1131888403/subconv-open/releases/latest) [![Tests](https://github.com/1131888403/subconv-open/actions/workflows/test.yml/badge.svg)](https://github.com/1131888403/subconv-open/actions/workflows/test.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

把订阅转换成 **Clash / Mihomo、sing-box、V2Ray、Surge 或 Quantumult X** 配置。可在浏览器里离线筛选和导出，也可合并多条 URL，或用自己的服务器提供持续更新的订阅链接。

**[下载 v2.0.0 单文件网页](https://github.com/1131888403/subconv-open/releases/download/v2.0.0/SubConv-v2.0.0.html)** · [完整发行包与校验文件](https://github.com/1131888403/subconv-open/releases/tag/v2.0.0) · [快速上手](QUICKSTART.md) · [更新记录](CHANGELOG.md) · [自建指南](docs/SELF_HOST.md)

> 公开版不提供托管中转或账户云同步。下载的 HTML 没有预设服务器；粘贴文本、打开文件、筛选及生成配置可离线完成。URL 抓取、DNS 解析、导入客户端等是单独的联网或对外传递操作。

## 选哪个版本？

| 需求 | 入口 | 依赖 |
|---|---|---|
| 本地转换、筛选、多格式导出 | `SubConv-v2.0.0.html` 或仓库的 `index.html` | 现代浏览器，无需安装软件包 |
| 批量转文件或查看用量 | `python3 subconv` | Python 3.9+、PyYAML 6.x |
| 多来源持续订阅、链接编辑、缓存管理 | 自建 `fetch_proxy_v2.py` 和同源网页 | 推荐 Python 3.11+、PyYAML、HTTPS、Nginx；构建网页使用 Node.js 20+ |

### 1. 浏览器本地转换

1. 用浏览器打开 HTML，选择文件或粘贴内容；没有订阅也可点「载入演示」。支持常见的 Base64 / 明文 URI、Clash YAML、sing-box JSON 和部分 Surge 配置。
2. 点「解析订阅」，回到第②步按名称、协议、端口或本地正则筛选。`type:hysteria2` 删除对应协议，`port:443` 删除指定端口，`!香港` 可豁免匹配名称。可手动移除和恢复单个节点。
3. 在第④步选择输出格式，生成后预览、复制或下载。已生成的文件是**静态快照**，不会随源订阅更新。

URL 方式支持最多 10 个来源，可逐条添加，或每行粘贴 `来源名 | https://…`。可设置来源前缀；某些来源失败时，保留成功结果并提示失败数。浏览器直连不能自行伪装客户端 UA，且需要源站允许 CORS；失败时建议改用文件或自建中转。

**连接参数不同的节点不应误删。** 例如同一地址和端口下，SNI、Reality 密钥、指纹、传输路径或凭据不同的配置仍需保留。网页也可按地址/端口查看复用情况；同一入口不等于同一配置。

### 2. Python CLI

在源码包根目录执行：

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install 'PyYAML>=6,<7'
python3 subconv --version
python3 subconv -i test-subscription.yaml --check --json
python3 subconv -i test-subscription.yaml -o output-clash.yaml -t clash
python3 subconv -i test-subscription.yaml -o output-singbox.json -t singbox
python3 subconv -i test-subscription.yaml -o output-v2ray.txt -t v2ray
```

`-i` 支持文件路径或 HTTP(S) URL，`-l` 仅列出节点；`--check` 查看解析结果和可用的用量信息，`--metadata-output` 可另存元数据。导出时指定 `-o`；`-t` 默认为 `clash`。不要把真实订阅地址放进共享日志、命令行历史或截图，`--check --json` 结果也可能含输入地址。

### 3. 自建持续订阅（可选）

先按 [自建指南](docs/SELF_HOST.md) 配置独立服务和 Nginx。使用自有 HTTPS 域名构建并把生成的 `index.html` 部署到完全相同的站点：

```sh
SUBCONV_RELAY_ORIGIN=https://subconv.example.com node build.js
```

这里的域名只是示例，**不要在前端填服务密钥**。单文件发布版不会因放在任意网站或打开本地文件而自动启用中转。

- **全量、筛选和转换链接**：可在同一链接下更新来源和设置。持续筛选支持关键词、协议、端口、精确去重及最多 300 项手动删除，不支持正则或单点强制保留。转换模式仅支持 Clash、sing-box 或 URI 三选一。
- **本机历史**：浏览器保存最近 30 条记录。用有管理权限的记录可原地更新、手动刷新缓存或吊销链接；只粘贴 `/sub/<id>` 不会获得管理权限。「移除本机记录」不会吊销服务器链接。
- **查状态与刷新**：「查状态」只读取缓存状态，不回源。默认成功缓存 15 分钟，按请求触发，并非定时拉取。手动刷新提交后台任务，稍后查状态确认结果；同一链接有 60 秒冷却。上游暂时失败时可能使用近期成功内容。
- **导入客户端**：可复制中转链接、在本机生成二维码，或尝试打开已安装的 Bettbox、Clash Verge Rev（Clash）及 v2rayNG（URI）。仅接受本站 `/sub/<id>`；系统或浏览器未注册对应协议时，请手动添加订阅。

## 格式与隐私边界

网页支持 VMess、VLESS / Reality、Trojan、Shadowsocks、SSR、Hysteria2、TUIC、WireGuard、AnyTLS、SOCKS5 / HTTP 等常见输入。各输出格式和客户端支持的字段并不相同，**不保证任意格式无损互转**；Surge / Quantumult X 输出属于网页功能，CLI 和 relay 的重建转换器覆盖范围更小。转换后请用目标客户端复核。

- **第三方代理**：默认直连。选择公共代理（含自动兜底）或自定义代理时需确认；这些服务可能看到完整订阅 URL 和内容。主动解析域名会将节点主机名发送给公共 DNS 服务。
- **存储**：筛选状态和自建中转历史可能保存在当前浏览器。订阅地址、管理凭据、二维码、导出文件及服务器缓存均须保密。清空浏览器存储或超过历史上限可能失去管理凭据；管理操作只发送给自己的同源站点。
- **升级注意**：生成配置默认不开放未认证控制 API，也不默认启用 Surge MITM。依赖这些接口的用户需自行配置认证及监听范围。旧版 `webui.py` 只供本机使用，已关闭服务端 URL 抓取，不应对公网开放。

## 开发与文档

`VERSION` 是网页和 CLI 的版本来源。编辑 `template.html`、`js/` 后，使用 `node build.js` 重建 `app.js` 和 `index.html`。通用公开构建请勿设置 `SUBCONV_RELAY_ORIGIN`。

[贡献与完整测试](CONTRIBUTING.md) · [部署入口](DEPLOY.md) · [中转原理](RELAY.md) · [架构](docs/ARCHITECTURE.md) · [安全报告](SECURITY.md) · [MIT 许可](LICENSE)
