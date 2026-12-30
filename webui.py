#!/usr/bin/env python3
"""
SubConv Web UI - 基于 Flask 的网页界面
"""

import sys
import os
import json
import tempfile
import time
import re
from flask import Flask, request, jsonify, send_file, render_template_string, abort
from werkzeug.exceptions import RequestEntityTooLarge

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from converter import SubConv

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 2 * 1024 * 1024
OUTPUT_DIR = os.path.join(tempfile.gettempdir(), 'subconv-webui')
OUTPUT_TTL = 60 * 60
os.makedirs(OUTPUT_DIR, mode=0o700, exist_ok=True)

@app.errorhandler(413)
def request_too_large(_error):
    return jsonify({'success': False, 'error': '输入超过 2 MiB 限制'}), 413

def cleanup_outputs(now=None):
    now = time.time() if now is None else now
    try:
        names = os.listdir(OUTPUT_DIR)
    except OSError:
        return
    for name in names:
        if not name.startswith('subconv-'):
            continue
        path = os.path.join(OUTPUT_DIR, name)
        try:
            if os.path.isfile(path) and now - os.path.getmtime(path) > OUTPUT_TTL:
                os.unlink(path)
        except OSError:
            pass

HTML_TEMPLATE = '''
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>SubConv - 订阅转换工具</title>
    <style>
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
            min-height: 100vh;
            padding: 20px;
            color: #fff;
        }
        .container {
            max-width: 900px;
            margin: 0 auto;
        }
        h1 {
            text-align: center;
            margin-bottom: 10px;
            font-size: 2.5em;
            background: linear-gradient(90deg, #00d9ff, #00ff88);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        .subtitle {
            text-align: center;
            color: #888;
            margin-bottom: 14px;
        }
        .legacy-notice {
            margin: 0 auto 22px;
            max-width: 760px;
            padding: 11px 14px;
            border: 1px solid rgba(255,190,60,.35);
            border-radius: 8px;
            background: rgba(255,190,60,.07);
            color: #e8d7aa;
            font-size: 13px;
            line-height: 1.6;
        }
        .legacy-notice a { color: #8eeaff; }
        .card {
            background: rgba(255,255,255,0.05);
            border-radius: 16px;
            padding: 25px;
            margin-bottom: 20px;
            border: 1px solid rgba(255,255,255,0.1);
        }
        label {
            display: block;
            margin-bottom: 8px;
            font-weight: 500;
            color: #00d9ff;
        }
        input[type="text"], input[type="url"], textarea, select {
            width: 100%;
            padding: 12px 15px;
            border: 1px solid rgba(255,255,255,0.2);
            border-radius: 8px;
            background: rgba(0,0,0,0.3);
            color: #fff;
            font-size: 14px;
            margin-bottom: 15px;
        }
        input:focus, textarea:focus, select:focus {
            outline: none;
            border-color: #00d9ff;
        }
        textarea {
            min-height: 150px;
            resize: vertical;
            font-family: monospace;
        }
        select {
            cursor: pointer;
        }
        .radio-group {
            display: flex;
            gap: 15px;
            margin-bottom: 15px;
        }
        .radio-group label {
            display: flex;
            align-items: center;
            gap: 8px;
            cursor: pointer;
            padding: 10px 15px;
            background: rgba(0,0,0,0.2);
            border-radius: 8px;
            border: 1px solid rgba(255,255,255,0.1);
            transition: all 0.3s;
        }
        .radio-group label:hover {
            border-color: #00d9ff;
        }
        .radio-group input[type="radio"] {
            accent-color: #00d9ff;
        }
        .btn {
            width: 100%;
            padding: 15px;
            border: none;
            border-radius: 8px;
            font-size: 16px;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.3s;
        }
        .btn-primary {
            background: linear-gradient(90deg, #00d9ff, #00ff88);
            color: #000;
        }
        .btn-primary:hover {
            transform: translateY(-2px);
            box-shadow: 0 5px 20px rgba(0,217,255,0.4);
        }
        .btn:disabled {
            opacity: 0.5;
            cursor: not-allowed;
        }
        .result {
            margin-top: 20px;
            padding: 20px;
            background: rgba(0,255,136,0.1);
            border: 1px solid #00ff88;
            border-radius: 8px;
            display: none;
        }
        .result.error {
            background: rgba(255,0,0,0.1);
            border-color: #ff4444;
        }
        .result h3 {
            margin-bottom: 10px;
        }
        .node-list {
            max-height: 300px;
            overflow-y: auto;
            background: rgba(0,0,0,0.3);
            border-radius: 8px;
            padding: 10px;
            margin-top: 10px;
        }
        .node-item {
            padding: 8px;
            border-bottom: 1px solid rgba(255,255,255,0.1);
            font-family: monospace;
            font-size: 13px;
        }
        .node-item:last-child {
            border-bottom: none;
        }
        .loading {
            text-align: center;
            padding: 20px;
            display: none;
        }
        .spinner {
            width: 40px;
            height: 40px;
            border: 4px solid rgba(255,255,255,0.1);
            border-top-color: #00d9ff;
            border-radius: 50%;
            animation: spin 1s linear infinite;
            margin: 0 auto 10px;
        }
        @keyframes spin {
            to { transform: rotate(360deg); }
        }
        .tabs {
            display: flex;
            gap: 10px;
            margin-bottom: 20px;
        }
        .tab {
            padding: 10px 20px;
            background: rgba(0,0,0,0.2);
            border: 1px solid rgba(255,255,255,0.1);
            border-radius: 8px;
            cursor: pointer;
            transition: all 0.3s;
        }
        .tab.active {
            background: rgba(0,217,255,0.2);
            border-color: #00d9ff;
        }
        .tab-content {
            display: none;
        }
        .tab-content.active {
            display: block;
        }
        .download-link {
            display: inline-block;
            margin-top: 10px;
            padding: 10px 20px;
            background: #00d9ff;
            color: #000;
            text-decoration: none;
            border-radius: 8px;
            font-weight: 600;
        }
        .download-link:hover {
            background: #00ff88;
        }
    </style>
</head>
<body>
    <div class="container">
        <h1>🔄 SubConv</h1>
        <p class="subtitle">通用订阅转换工具 - Clash / SingBox / V2Ray</p>
        <p class="legacy-notice"><b>旧版本地界面</b>：此 Flask 页面仅建议在本机使用，不要直接暴露到公网。新功能与安全修复优先维护于 <a href="https://github.com/1131888403/subconv-open/releases/latest" rel="noopener noreferrer">独立网页构建版</a>。</p>

        <div class="tabs">
            <div class="tab" data-tab="url">URL 抓取已停用</div>
            <div class="tab" data-tab="file">文件上传</div>
            <div class="tab active" data-tab="text">文本输入</div>
        </div>

        <div class="card">
            <div id="tab-url" class="tab-content">
                <label>旧 Flask UI 已停用服务器端 URL 抓取</label>
                <p>URL 抓取会让本机服务代替浏览器访问任意地址。请改用上方静态网页，或先在其他客户端复制订阅内容后粘贴/上传。</p>
            </div>

            <div id="tab-file" class="tab-content">
                <label>上传订阅文件</label>
                <input type="file" id="input-file" accept=".yaml,.yml,.json,.txt">
            </div>

            <div id="tab-text" class="tab-content active">
                <label>粘贴订阅内容</label>
                <textarea id="input-text" placeholder="粘贴 Base64 订阅、Clash YAML 或 SingBox JSON..."></textarea>
            </div>

            <label>目标格式</label>
            <div class="radio-group">
                <label>
                    <input type="radio" name="target" value="clash" checked>
                    📋 Clash
                </label>
                <label>
                    <input type="radio" name="target" value="singbox">
                    🦊 SingBox
                </label>
                <label>
                    <input type="radio" name="target" value="v2ray">
                    ✈️ V2Ray
                </label>
            </div>

            <button class="btn btn-primary" onclick="convert()">🚀 开始转换</button>

            <div class="loading" id="loading">
                <div class="spinner"></div>
                <p>转换中...</p>
            </div>

            <div class="result" id="result"></div>
        </div>
    </div>

    <script>
        // Tab switching
        document.querySelectorAll('.tab').forEach(tab => {
            tab.addEventListener('click', () => {
                document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
                document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));
                tab.classList.add('active');
                document.getElementById('tab-' + tab.dataset.tab).classList.add('active');
            });
        });

        async function convert() {
            const loading = document.getElementById('loading');
            const result = document.getElementById('result');
            const target = document.querySelector('input[name="target"]:checked').value;

            loading.style.display = 'block';
            result.style.display = 'none';
            result.className = 'result';

            let formData = new FormData();
            formData.append('target', target);

            const activeTab = document.querySelector('.tab.active').dataset.tab;
            if (activeTab === 'url') {
                const url = document.getElementById('input-url').value;
                if (!url) {
                    showError('请输入订阅 URL');
                    return;
                }
                formData.append('input_type', 'url');
                formData.append('input', url);
            } else if (activeTab === 'file') {
                const file = document.getElementById('input-file').files[0];
                if (!file) {
                    showError('请选择文件');
                    return;
                }
                formData.append('input_type', 'file');
                formData.append('file', file);
            } else {
                const text = document.getElementById('input-text').value;
                if (!text) {
                    showError('请输入订阅内容');
                    return;
                }
                formData.append('input_type', 'text');
                formData.append('input', text);
            }

            try {
                const response = await fetch('/api/convert', {
                    method: 'POST',
                    body: formData
                });
                const data = await response.json();

                loading.style.display = 'none';

                if (data.success) {
                    showResult(data);
                } else {
                    showError(data.error || '转换失败');
                }
            } catch (e) {
                loading.style.display = 'none';
                showError('网络错误：' + e.message);
            }
        }

        function escapeHTML(value) {
            return String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
        }

        function showResult(data) {
            const result = document.getElementById('result');
            let html = '<h3>✅ 转换成功</h3>';
            html += '<p>节点数量：<strong>' + escapeHTML(data.node_count) + '</strong></p>';

            if (Array.isArray(data.nodes) && data.nodes.length > 0) {
                html += '<div class="node-list">';
                data.nodes.slice(0, 20).forEach(node => {
                    html += '<div class="node-item">' + escapeHTML(node) + '</div>';
                });
                if (data.nodes.length > 20) {
                    html += '<div class="node-item">... 还有 ' + (data.nodes.length - 20) + ' 个节点</div>';
                }
                html += '</div>';
            }

            if (typeof data.download_url === 'string' && /^\\/download\\/subconv-[A-Za-z0-9_-]+\\.(?:yaml|json|txt)$/.test(data.download_url)) {
                html += '<a href="' + escapeHTML(data.download_url) + '" class="download-link" download>📥 下载配置文件</a>';
            }

            result.innerHTML = html;
            result.className = 'result';
            result.style.display = 'block';
        }

        function showError(msg) {
            const result = document.getElementById('result');
            result.innerHTML = '<h3>❌ 错误</h3><p>' + escapeHTML(msg) + '</p>';
            result.className = 'result error';
            result.style.display = 'block';
        }
    </script>
</body>
</html>
'''

@app.route('/')
def index():
    return render_template_string(HTML_TEMPLATE)

@app.route('/api/convert', methods=['POST'])
def api_convert():
    try:
        target = request.form.get('target', 'clash')
        if target not in {'clash', 'singbox', 'v2ray'}:
            return jsonify({'success': False, 'error': '不支持的输出格式'}), 400
        input_type = request.form.get('input_type', 'text')
        if input_type not in {'url', 'file', 'text'}:
            return jsonify({'success': False, 'error': '不支持的输入类型'}), 400
        input_data = request.form.get('input', '')

        converter = SubConv()

        # Loading arbitrary URLs here would turn a local Flask UI into an SSRF proxy.
        if input_type == 'url':
            return jsonify({'success': False, 'error': '旧 Flask UI 已停用 URL 抓取；请使用独立网页或 CLI'}), 410

        # Load subscription
        if input_type == 'file':
            file = request.files.get('file')
            if not file:
                return jsonify({'success': False, 'error': '没有文件'})
            content = file.read().decode('utf-8')
            if not converter.load_from_content(content):
                return jsonify({'success': False, 'error': '无法解析文件内容'})
        else:
            if not input_data:
                return jsonify({'success': False, 'error': '没有输入内容'})
            if not converter.load_from_content(input_data):
                return jsonify({'success': False, 'error': '无法解析订阅内容'})

        # Get node list
        nodes = [f"[{n.protocol.value}] {n.name} - {n.server}:{n.port}" for n in converter.nodes]

        # Create a private, short-lived output file.
        cleanup_outputs()
        ext = {'clash': 'yaml', 'singbox': 'json', 'v2ray': 'txt'}[target]
        temp_file = tempfile.NamedTemporaryFile(mode='w', suffix=f'.{ext}', prefix='subconv-', dir=OUTPUT_DIR, delete=False)
        temp_path = temp_file.name
        temp_file.close()
        os.chmod(temp_path, 0o600)

        # Export and do not report success if the converter rejected the output.
        if target == 'clash':
            exported = converter.export_clash(temp_path)
        elif target == 'singbox':
            exported = converter.export_singbox(temp_path)
        else:
            exported = converter.export_v2ray(temp_path)
        if exported is False or not os.path.isfile(temp_path) or os.path.getsize(temp_path) == 0:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
            return jsonify({'success': False, 'error': '生成配置失败'}), 500

        return jsonify({
            'success': True,
            'node_count': len(converter.nodes),
            'nodes': nodes,
            'download_url': f'/download/{os.path.basename(temp_path)}'
        })

    except RequestEntityTooLarge:
        raise
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 400

@app.route('/download/<filename>')
def download(filename):
    if not re.fullmatch(r'subconv-[A-Za-z0-9_-]+\.(?:yaml|json|txt)', filename):
        abort(404)
    path = os.path.join(OUTPUT_DIR, filename)
    if not os.path.isfile(path):
        abort(404)
    response = send_file(path, as_attachment=True, download_name=filename)
    response.call_on_close(lambda: os.path.exists(path) and os.unlink(path))
    return response

if __name__ == '__main__':
    print("Starting SubConv Web UI on http://127.0.0.1:5000")
    app.run(host='127.0.0.1', port=5000, debug=False)
