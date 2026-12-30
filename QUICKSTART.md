# SubConv v2.0.0 快速上手

## 不装依赖，先试一个例子

1. 从 [v2.0.0 发行页](https://github.com/1131888403/subconv-open/releases/tag/v2.0.0) 下载 `SubConv-v2.0.0.html`。用现代浏览器直接打开，或打开源码目录里的 `index.html`。
2. 点第③步「载入演示」。页面应解析出两个合成节点；这些地址只供演示，不能用于连接。
3. 在第②步关键词中输入 `HK`，确认列表只剩 US 示例；点「清空全部删减」可恢复。
4. 在第④步选择 Clash Meta 和 sing-box，点「生成所选配置」，再预览或下载。

真实使用时，粘贴内容或选择文件后点「解析订阅」。直连 URL 要求上游允许 CORS；多个来源可用「批量粘贴」一次添加，最多 10 条。公共代理会收到完整订阅 URL，不信任时请勿确认。

## 需要自动更新的订阅？

普通导出只是静态快照。公开版没有默认中转服务器。按 [自建指南](docs/SELF_HOST.md) 部署 HTTPS 同源中转后，网页第⑤步会显示持续订阅、历史、二维码和一键导入。可在第①步「高级抓取选项」中选择自己的服务器。

- 生成筛选订阅前先解析 URL 并设置关键词、协议、端口、精确去重或手动删除规则；正则与逐个强制保留只支持本地。
- 在本机历史中点「查状态」只读缓存；点击「刷新缓存」会提交后台任务，稍后再查。要改上游而不换订阅地址，选择「载入编辑」→ 修改 →「原地更新」。
- 链接和管理凭据都要保密；清空浏览器历史不等于吊销。仅持有普通链接时无法找回管理权限。

## 批量转换

在源码包根目录、已装 Python 3.9+ 的虚拟环境中执行：

```sh
python3 -m pip install 'PyYAML>=6,<7'
python3 subconv --version
python3 subconv -i test-subscription.yaml -l
python3 subconv -i test-subscription.yaml -o output.yaml -t clash
python3 subconv -i test-subscription.yaml -o output.json -t singbox
python3 subconv -i test-subscription.yaml -o output.txt -t v2ray
```

CLI 不生成 Surge / Quantumult X；这些格式请用单文件页面。完整选项见 `python3 subconv --help`。旧版 Flask 页面与单文件版不同，需额外安装 Flask，仅用于本机，不对外部署。

[功能与限制](README.md) · [更新说明](CHANGELOG.md) · [测试及贡献](CONTRIBUTING.md) · [安全说明](SECURITY.md)
