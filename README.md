# SubConv - 订阅转换工具

一个通用的代理订阅转换工具，支持多种客户端格式互转。项目包含命令行工具、单文件网页界面，以及可自建的订阅抓取中转服务。

## 功能特性

### 网页版
- ✅ 支持 URL、文件、粘贴文本三种输入方式
- ✅ 支持 Clash Meta、sing-box、v2ray、Surge、Quantumult X 输出
- ✅ 支持自动测速组和 Clash 局域网选项；所有节点直接放入主选择组，可手动逐一选择
- ✅ 支持节点删减：手动删除、关键词、协议、端口、正则，以及复用节点去重
- ✅ 删除状态按订阅来源保存，同一订阅重新导入后可恢复；母本节点不会被破坏
- ✅ 支持节点名标注，可显示入口地址、IP、端口及 `复用N` / `独占`
- ✅ 支持生成个人中转订阅链接和本地二维码，二维码内容不会上传第三方
- ✅ 生成结果可预览、复制或下载

网页入口是构建产物 `index.html`，不依赖前端框架或外部 CDN，适合直接部署到静态网站。

`webui.py` 是历史 Flask 界面，仅建议在本机使用，不是推荐的公网部署入口；新功能优先维护于单文件网页。旧界面已加入输入上限、节点名 HTML 转义和临时输出清理，并**停用了服务端 URL 抓取**，避免它成为本机 SSRF 入口。仍建议只在本机使用，**不要通过反向代理公开暴露**。

### 支持的输入格式
- ✅ Base64 编码的 URI 列表（V2Ray 订阅）
- ✅ Clash YAML / Clash Meta 配置
- ✅ SingBox JSON 配置
- ✅ Surge / Quantumult X 配置
- ✅ 原始 URI 列表

### 支持的输出格式
- ✅ **Clash** - 标准 Clash 配置
- ✅ **Clash Meta (Mihomo)** - 兼容所有新协议
- ✅ **SingBox** - JSON 配置
- ✅ **V2Ray** - Base64 编码的 URI 订阅
- ✅ **Surge** - Surge 配置
- ✅ **Quantumult X** - Quantumult X 配置

### 支持的协议
| 协议 | 输入 | 输出 |
|------|------|------|
| VMess | ✅ | ✅ |
| VLESS | ✅ | ✅ |
| Trojan | ✅ | ✅ |
| Shadowsocks | ✅ | ✅ |
| Hysteria2 | ✅ | ✅ |
| Tuic | ✅ | ✅ |
| WireGuard | ✅ | ✅ |
| AnyTLS | ✅ | ✅ |
| SOCKS5 | ✅ | ✅ |
| HTTP/HTTPS | ✅ | ✅ |

## 安装

```bash
cd subconv          # 进入仓库目录
chmod +x subconv

# 依赖：仅 PyYAML（Python 3.7+ 标准环境即可，无需编译扩展）
pip install pyyaml          # 通用
# Alpine 镜像下改用： apk add py3-yaml
```

## 使用方法

### 基本用法

```bash
# 从 URL 转换为 Clash 格式
python3 subconv -i "https://example.com/subscribe" -o output.yaml -t clash

# 从文件转换为 SingBox 格式
python3 subconv -i input.yaml -o output.json -t singbox

# 转换为 V2Ray 订阅
python3 subconv -i input.json -o output.txt -t v2ray

# 仅列出节点信息
python3 subconv -i input.yaml -l
```

### 参数说明

| 参数 | 说明 |
|------|------|
| `-i, --input` | 输入订阅 URL 或文件路径（必需） |
| `-o, --output` | 输出文件路径（必需） |
| `-t, --target` | 目标格式：clash, singbox, v2ray（默认：clash） |
| `-l, --list` | 仅列出节点，不执行转换 |
| `--check` | 检测 URL/文件、节点数量及流量/到期信息 |
| `--json` | 与 `--check` 一起输出机器可读 JSON |
| `--metadata-output` | 额外保存订阅元数据 JSON 文件 |

### 使用示例

#### 1. 转换在线订阅为 Clash 配置

```bash
python3 subconv \
  -i "https://api.example.com/sub?token=xxx" \
  -o clash-config.yaml \
  -t clash
```

#### 2. 转换 Clash 配置为 SingBox

```bash
python3 subconv \
  -i clash-config.yaml \
  -o singbox-config.json \
  -t singbox
```

#### 3. 批量转换

```bash
# 转换为所有格式
python3 subconv -i input.yaml -o clash.yaml -t clash
python3 subconv -i input.yaml -o singbox.json -t singbox
python3 subconv -i input.yaml -o v2ray.txt -t v2ray
```

#### 4. 查看节点列表

```bash
python3 subconv -i input.yaml -l
```

输出示例：
```
成功加载 15 个节点

共 15 个节点:
1. [vmess] 香港节点 1 - hk1.example.com:443
2. [vless] 美国节点 1 - us1.example.com:443
3. [trojan] 日本节点 1 - jp1.example.com:443
...
```

## 输出格式说明

### Clash 配置
生成的 YAML 文件包含：
- 代理节点列表（proxies）
- 代理组（proxy-groups）：一个 `🚀 节点选择` 主组（`select`，所有节点直接列入，可手动选择）+ 可选的 `♻️ 自动选择` 测速组（`url-test`）
- 路由规则（rules）
- DNS 配置

不再按国家拆分子组。早期版本曾生成多个国家分组，但部分移动端客户端会把子组渲染成无法展开的标签页，导致节点不可选；现在统一为扁平主组，兼容 Clash、Clash Meta、Clash for Windows 等客户端。

### SingBox 配置
生成的 JSON 文件包含：
- 入站配置（inbounds）- mixed + TUN
- 出站配置（outbounds）- selector + urltest + 节点
- 路由规则（route）
- DNS 配置
- Clash API（用于外部控制）

可直接导入 SingBox 客户端。

### V2Ray 订阅
生成的 Base64 编码文本，包含所有节点的 URI。
可直接导入 V2RayN、V2RayNG、Qv2ray 等客户端。

## 编程接口

```python
from converter import SubConv

# 创建转换器
converter = SubConv()

# 从 URL 加载
converter.load_from_url("https://example.com/subscribe")

# 或从文件加载
converter.load_from_file("input.yaml")

# 列出节点
converter.list_nodes()

# 导出为不同格式
converter.export_clash("output.yaml")
converter.export_singbox("output.json")
converter.export_v2ray("output.txt")
```

## 网页功能说明

### 节点删减
网页解析后可手动删除节点，也可按关键词、协议、端口或正则表达式筛选；“删除重复节点”只合并连接参数完全相同的配置。共用同一协议/地址/端口但 SNI、指纹、路径、凭据或 Reality 参数不同的节点会保留，避免误删合法变体。

- 删除只作用于当前解析结果，母本节点保留在内存中，重置后可恢复
- 同一 URL 或同一份粘贴文本重新导入时，会恢复对应删减状态
- 订阅内容变化后不会强行套用旧的删除记录，避免误删新节点
- 导出配置和“删减后订阅”只包含当前存活节点
- 可另行创建“带当前筛选的持续订阅”：服务器保存关键词/协议/端口规则、连接参数完全相同的重复项去重、最多 300 个手动删除项，并在每次上游更新后重新筛选；已有链接不会随网页规则变化
- 持续中转暂不支持正则规则；服务器按客户端 UA 将筛选后节点重建为 Clash、sing-box 或 URI 订阅
- 手动删除按协议、入口地址、端口和原节点名精确匹配；上游改名或变更入口后，旧删除项可能不再命中
- IP 解析结果不会传给服务器；服务器复用去重按协议 + 原始地址 + 端口判断

### 删减后的使用方式

- 需要持续更新且保留删减规则：解析订阅、设置删减条件后，点“生成带当前筛选的持续订阅”。后续每次客户端刷新，服务器都会对最新上游重新应用规则。
- 需要持续更新全量节点：创建普通全量中转链接。
- 需要固定节点集合：导出配置或“删减后订阅”文件并直接导入客户端。

持续筛选链接保存创建时的规则快照；更新规则需要重新创建链接。持续中转不接受正则表达式规则，且手动删除项在节点改名或入口变化后可能失效。

### Clash 分流规则
Clash 输出可选生成基础分流规则，包括常用服务、广告拦截、私有地址、中国域名和中国 IP 直连。规则使用 MetaCubeX GeoSite 数据源；其中非中国域名规则使用 `geolocation-!cn`，不要改回已不存在的 `proxy` 列表。

生成的 Clash 配置会显式设置 `geox-url.geosite`，避免客户端回退到 GitHub 默认地址。在中国网络环境中，如果客户端仍无法更新 GeoSite 数据，请先在客户端更新或清理本地 GeoSite 缓存。

## 注意事项

1. **Clash Meta 推荐**: 如果使用 Hysteria2、Tuic、VLESS Reality 等新协议，请使用 Clash Meta (Mihomo) 客户端

2. **TLS 配置**: 部分客户端对证书验证要求不同，如遇到连接问题可检查 `skip-cert-verify` 设置

3. **订阅信息**: URL 响应包含 `Subscription-Userinfo` 时，CLI 会读取 upload/download/total/expire，并可用 `--check` 检查；转换后的静态配置不能让客户端凭空恢复账户用量

4. **节点名兜底**: 当机场把“剩余流量/已用流量/到期时间”作为两个特殊节点名返回时，CLI 和网页会识别常见中文/英文格式，并从代理列表剔除这些信息节点；响应头数据优先

5. **自定义代理 UA**: 网页浏览器不能直接修改 User-Agent。选择“自定义代理”后，可选择 Clash Verge、NekoBox、v2rayNG、v2rayN、sing-box、Clash Meta 或 Qv2ray，并在代理模板中使用 `{ua}`；`{url}` 仍表示原订阅地址。代理服务需负责把 UA 转发给上游。

6. **网络要求**: 从 URL 加载订阅需要网络连接

## 自建中转服务

浏览器无法修改 User-Agent，且直接把订阅地址交给第三方转换会泄露 Token。仓库内置
`fetch_proxy.py`（零依赖，仅标准库）作为自建抓取中转，配合 Nginx 注入服务端 Token。

当前支持两类接口：

- `/my-fetch`：网页使用的实时抓取接口，服务器负责设置上游 User-Agent，并处理 CORS
- `/my-create` + `/sub/<id>`：创建一个客户端可长期订阅的中转链接。客户端刷新时由服务端重新抓取上游；链接还可保存节点名标注模式（`tag=host|ip|port|off`），显示入口地址/端口和 `复用N`
- `/online/heartbeat`：网页每 30 秒发送一次匿名浏览器 ID；后端将最近 90 秒内有心跳的 ID 计为在线
- `/online/count`：读取当前在线人数。统计仅保存在内存，不记录 IP，服务重启后会暂时归零

当前 `/sub/<id>` 默认会优先透传上游原始订阅格式；当上游按请求 User-Agent 返回了错误格式或空壳时，v2 会按客户端类型尝试降级抓取，必要时现场重建为 Clash、sing-box 或 URI 格式。普通中转不应用网页删减；通过网页专门创建的“带当前筛选的持续订阅”会保存筛选快照，并在每次更新时将节点重建为该客户端所需格式。

完整部署、接口、安全要点与验证步骤见 [DEPLOY.md](DEPLOY.md)，Nginx 站点配置模板见
`deploy/nginx-site.conf.example`（Token 用占位符，需自行替换）。生产部署应优先使用
`fetch_proxy_v2.py`；`fetch_proxy.py` 仅保留作为兼容和回滚版本。

`fetch_proxy_v2.py` 多了**上游缓存**（默认 15 分钟）、**UA 降级链**
（机场只回空壳配置时自动换身份重试、必要时用已取到的节点现场重建）、**失败回退到
陈旧副本**，以及**订阅 Token 全链路脱敏**（访问日志、错误消息、状态接口）。接口与
`fetch_proxy.py` 完全兼容，可平滑替换、可随时回滚。

想了解这些功能到底帮你解决什么问题（不讲技术细节），看
[RELAY.md](RELAY.md)；里面还记录了**宝塔面板的全局 `proxy_cache` 会让订阅延迟最多
14 分钟更新**这个坑及其修法——用宝塔部署的话务必先读。

## 文件结构

```
.
├── js/                 # 前端源码分块（1-util … 9-filter）
├── template.html       # 网页模板（含 /*__APP_JS__*/ 占位符）
├── build.js            # 构建：合并 js/*.js 内联进模板 → app.js + index.html
├── index.html          # 构建产物 / 单文件网页版（可直接部署）
├── app.js              # 构建产物（合并后的前端脚本）
├── converter.py        # 核心转换逻辑（Python）
├── subconv             # CLI 入口脚本
├── webui.py            # 本地网页版启动器
├── fetch_proxy.py      # 自建订阅抓取中转服务 v1（见 DEPLOY.md）
├── fetch_proxy_v2.py   # 中转服务 v2：上游缓存 + UA 降级链 + Token 脱敏
├── deploy/
│   └── nginx-site.conf.example  # Nginx 站点配置模板
├── test-js.js / test.sh         # 测试
└── README.md / QUICKSTART.md / DEPLOY.md / RELAY.md
```

构建：`node build.js`（生成 `app.js` 与 `index.html`）。

## 许可证

MIT License
