#!/bin/bash
# 自动检测 WiFi IP 并更新小程序 constants.js 的 DEV_API_BASE_URL
# 由 launchd 监听网络变化触发

PROJECT_DIR="/Users/tangxingzhuang/5.3_server"
CONSTANTS_FILE="$PROJECT_DIR/miniprogram/utils/constants.js"
LOG_FILE="$PROJECT_DIR/scripts/ip_update.log"

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1" >> "$LOG_FILE"
}

# 获取当前 IP（最多重试 10 次，每次间隔 1 秒）
get_current_ip() {
  for i in {1..10}; do
    IP=$(ipconfig getifaddr en0 2>/dev/null)
    if [ -n "$IP" ]; then
      echo "$IP"
      return 0
    fi
    sleep 1
  done
  return 1
}

# 从 constants.js 提取当前配置的 IP
get_configured_ip() {
  grep -oE 'http://[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' "$CONSTANTS_FILE" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+'
}

# 主逻辑
main() {
  CURRENT_IP=$(get_current_ip)
  if [ -z "$CURRENT_IP" ]; then
    log "ERROR: 无法获取 en0 IP 地址"
    exit 1
  fi

  CONFIGURED_IP=$(get_configured_ip)
  if [ -z "$CONFIGURED_IP" ]; then
    log "ERROR: 无法从 $CONSTANTS_FILE 提取 IP"
    exit 1
  fi

  if [ "$CURRENT_IP" = "$CONFIGURED_IP" ]; then
    log "OK: IP 未变化 ($CURRENT_IP)"
    exit 0
  fi

  # 更新 constants.js
  sed -i '' "s|http://$CONFIGURED_IP:5003|http://$CURRENT_IP:5003|g" "$CONSTANTS_FILE"
  if [ $? -eq 0 ]; then
    log "UPDATED: $CONFIGURED_IP -> $CURRENT_IP"
  else
    log "ERROR: sed 更新失败"
    exit 1
  fi
}

main
