#!/bin/sh
# 离线 CLI 冒烟测试：仅使用合成输入，不输出节点或配置内容。
set -eu
umask 077

cd -- "$(dirname -- "$0")"
case ${TMPDIR:-/tmp} in
    /*) tmp_root=${TMPDIR:-/tmp} ;;
    *) tmp_root=./$TMPDIR ;;
esac
tmp=$(mktemp -d "$tmp_root/subconv-test.XXXXXXXXXX")
trap 'rm -rf -- "$tmp"' 0
trap 'exit 1' HUP INT TERM

if ! python3 -IB -c 'import yaml' >/dev/null 2>&1; then
    printf '%s\n' '需要 Python 3 和 PyYAML（可在虚拟环境中安装）。' >&2
    exit 1
fi

cat > "$tmp/subscription.yaml" <<'YAML'
proxies:
  - name: Synthetic smoke node
    type: ss
    server: proxy.example.invalid
    port: 443
    cipher: aes-128-gcm
    password: synthetic-test-only
YAML
python3 -IB -c 'import base64; print(base64.b64encode(b"trojan://synthetic-test-only@proxy.example.invalid:443#smoke\n").decode())' > "$tmp/subscription.txt"

run_cli() {
    label=$1
    shift
    if ! python3 -IB ./subconv "$@" >/dev/null 2>&1; then
        printf '失败：%s\n' "$label" >&2
        exit 1
    fi
    printf '通过：%s\n' "$label"
}

run_cli '读取 Clash YAML' -i "$tmp/subscription.yaml" -l
run_cli '读取 Base64 订阅' -i "$tmp/subscription.txt" -l

for target in clash singbox v2ray; do
    output="$tmp/output-$target"
    run_cli "转换为 $target" -i "$tmp/subscription.yaml" -o "$output" -t "$target"
    if [ ! -s "$output" ]; then
        printf '失败：%s 未生成非空输出\n' "$target" >&2
        exit 1
    fi
done
