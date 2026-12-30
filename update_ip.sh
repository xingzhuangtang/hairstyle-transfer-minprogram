#!/bin/bash
# 自动检测当前 IP 并更新小程序配置

CURRENT_IP=$(ifconfig | grep "inet " | grep -v 127.0.0.1 | head -1 | awk '{print $2}')
CONFIG_FILE="miniprogram/utils/constants.js"

if [ -z "$CURRENT_IP" ]; then
    echo "❌ 无法获取当前 IP 地址"
    exit 1
fi

echo "📍 当前 IP: $CURRENT_IP"

# 更新配置文件
sed -i '' "s|http://[0-9.]*:5003|http://$CURRENT_IP:5003|" "$CONFIG_FILE"

echo "✅ 已更新 $CONFIG_FILE"
echo "📱 请在微信开发者工具中重新编译小程序"
