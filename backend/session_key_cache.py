#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ENTRY_FIX_V1 微信 session_key 服务端缓存。

session_key 是虚拟支付用户态签名的密钥，绝不下发客户端、绝不接受
客户端回传：微信登录 / 刷新登录态时由服务端用 wx.login code 向微信
换取后按 user_id 缓存在进程内存（带过期），虚拟支付签名时服务端取。
多 worker 部署时各进程独立缓存，刷新与下单落到不同进程会取不到，
此时下单接口回 SESSION_KEY_EXPIRED，前端重新 wx.login 刷新即可；
单进程（当前部署）无此问题。日志只记 user_id 与命中/过期，不记值。
"""

import threading
import time

# session_key 有效期与微信登录态绑定，取 2 小时；虚拟支付前前端会
# 先 wx.login 刷新一次，正常链路不依赖长缓存。
SESSION_KEY_TTL_SECONDS = 2 * 60 * 60

_lock = threading.Lock()
_cache = {}  # user_id -> {"session_key": str, "openid": str, "expires_at": float}


def store_session_key(user_id, openid, session_key, ttl_seconds=SESSION_KEY_TTL_SECONDS):
    """缓存某用户的 session_key（同用户覆盖旧值）。空值不缓存。"""
    if not user_id or not session_key:
        return False
    with _lock:
        # 防缓存无限累积：超量时清掉已过期条目
        if len(_cache) > 10000:
            now = time.time()
            for stale_id in [uid for uid, item in _cache.items()
                             if item["expires_at"] <= now]:
                del _cache[stale_id]
        _cache[user_id] = {
            "session_key": session_key,
            "openid": openid or "",
            "expires_at": time.time() + ttl_seconds,
        }
    print(f"ENTRY_FIX_V1 session_key_cached user_id={user_id} ttl={ttl_seconds}",
          flush=True)
    return True


def get_session_key(user_id, openid=None):
    """取缓存的 session_key；不存在/过期/openid 不匹配返回 None。

    openid 传入时必须与缓存时一致，防止账号 openid 变更后误用旧
    微信的 session_key 签名。
    """
    if not user_id:
        return None
    with _lock:
        item = _cache.get(user_id)
        if not item:
            return None
        if item["expires_at"] <= time.time():
            del _cache[user_id]
            print(f"ENTRY_FIX_V1 session_key_expired user_id={user_id}",
                  flush=True)
            return None
        if openid and item["openid"] and item["openid"] != openid:
            print(f"ENTRY_FIX_V1 session_key_openid_mismatch user_id={user_id}",
                  flush=True)
            return None
        return item["session_key"]


def clear_session_key(user_id):
    """清除某用户的缓存（注销/解绑等场景可调用）。"""
    with _lock:
        _cache.pop(user_id, None)
