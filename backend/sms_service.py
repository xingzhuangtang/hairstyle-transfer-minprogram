#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
短信服务模块
使用阿里云短信服务发送验证码
"""

import hmac
import secrets
import threading
import time
from datetime import datetime, timedelta
from alibabacloud_dysmsapi20170525.client import Client as DysmsClient
from alibabacloud_tea_openapi import models as open_api_models
from alibabacloud_tea_util import models as util_models
from alibabacloud_dysmsapi20170525 import models as dysms_models
from config import get_config


def _mask_phone(phone):
    """ENTRY_FIX_V1 日志脱敏：手机号只留前 3 后 4。"""
    s = str(phone or "")
    return f"{s[:3]}****{s[-4:]}" if len(s) >= 7 else "***"


class SMSService:
    """短信服务"""

    # ENTRY_FIX_V1: 验错上限，达到即作废当前验证码（须重新发送）
    MAX_VERIFY_ATTEMPTS = 5
    # ENTRY_FIX_V1: 同手机号发送间隔（秒），Redis/内存双查
    SEND_INTERVAL_SECONDS = 60
    _shared_code_cache = {}
    _shared_lock = threading.Lock()

    def __init__(self):
        self.config = get_config()
        self.access_key_id = self.config.SMS_ACCESS_KEY_ID
        self.access_key_secret = self.config.SMS_ACCESS_KEY_SECRET
        self.sign_name = self.config.SMS_SIGN_NAME
        self.template_code = self.config.SMS_TEMPLATE_CODE

        # 验证码有效期（分钟）
        self.code_expire_minutes = 5

        # 验证码缓存（开发环境也使用Redis）
        import redis

        try:
            redis_host = (
                self.config.REDIS_HOST
                if hasattr(self.config, "REDIS_HOST")
                else "localhost"
            )
            redis_port = (
                self.config.REDIS_PORT if hasattr(self.config, "REDIS_PORT") else 6379
            )
            redis_password = (
                self.config.REDIS_PASSWORD
                if hasattr(self.config, "REDIS_PASSWORD")
                else ""
            )
            redis_db = self.config.REDIS_DB if hasattr(self.config, "REDIS_DB") else 0

            if redis_password:
                self.redis_client = redis.Redis(
                    host=redis_host,
                    port=redis_port,
                    password=redis_password,
                    db=redis_db,
                    decode_responses=True,
                )
            else:
                self.redis_client = redis.Redis(
                    host=redis_host, port=redis_port, db=redis_db, decode_responses=True
                )
            print(f"✅ SMS服务使用Redis存储验证码 - {redis_host}:{redis_port}")
        except Exception as e:
            print(f"⚠️ Redis连接失败，使用内存缓存: {e}")
            self.redis_client = None

        # ENTRY_FIX_V1: 内存缓存必须跨实例共享（每请求新建 SMSService，
        # 实例级 dict 会让发送间隔/内存校验永远查不到）。Redis 为主存，
        # 内存为单进程备用；多 worker 时以 Redis 为准。
        self.code_cache = SMSService._shared_code_cache

        # 缓存短信客户端（避免每次发送都创建新连接）
        self._sms_client = None

    def _create_client(self):
        """创建或获取缓存的阿里云短信客户端"""
        if self._sms_client is None:
            config = open_api_models.Config(
                access_key_id=self.access_key_id, access_key_secret=self.access_key_secret
            )
            config.endpoint = "dysmsapi.aliyuncs.com"
            self._sms_client = DysmsClient(config)
        return self._sms_client

    def generate_code(self):
        """生成6位验证码"""
        # ENTRY_FIX_V1: 密码学安全随机，不用 random 猜种子
        return str(secrets.randbelow(900000) + 100000)

    # ---------- ENTRY_FIX_V1 存储层（Redis 主存 + 内存备用双写双删） ----------

    def _store_code(self, cache_key, code, send_time, expire_time):
        """双写验证码并重置验错计数；新码覆盖旧码，旧码立即失效。"""
        stored = False
        if self.redis_client:
            try:
                self.redis_client.hset(cache_key, mapping={
                    "code": code,
                    "send_time": str(send_time),
                    "expire_time": expire_time.isoformat(),
                    "attempts": "0",
                })
                self.redis_client.expire(
                    cache_key, int(self.code_expire_minutes * 60))
                stored = True
            except Exception as e:
                print(f"ENTRY_FIX_V1 sms_redis_store_failed "
                      f"error_type={type(e).__name__}", flush=True)
        with SMSService._shared_lock:
            self.code_cache[cache_key] = {
                "code": code,
                "send_time": send_time,
                "expire_time": expire_time,
                "attempts": 0,
            }
        return stored

    def _delete_code(self, cache_key):
        """双删：消费/锁定/过期后 Redis 与内存都不留可重放副本。"""
        if self.redis_client:
            try:
                self.redis_client.delete(cache_key)
            except Exception:
                pass
        with SMSService._shared_lock:
            self.code_cache.pop(cache_key, None)

    def _last_send_time(self, cache_key):
        """最近一次发送时间戳（Redis 优先，异常/无记录时查内存）。"""
        if self.redis_client:
            try:
                value = self.redis_client.hget(cache_key, "send_time")
                if value:
                    return float(value)
            except Exception:
                pass
        with SMSService._shared_lock:
            item = self.code_cache.get(cache_key)
            return item["send_time"] if item else None

    def send_code(self, phone):
        """
        发送短信验证码（ENTRY_FIX_V1：同号 60 秒间隔双查、日志脱敏，
        验证码/手机号原文永不进日志，含开发测试模式）。

        Returns:
            dict: {success, error, expire_time}
        """
        phone = str(phone or "").strip()
        try:
            cache_key = f"sms:{phone}"
            last_send_time = self._last_send_time(cache_key)
            if (last_send_time is not None
                    and time.time() - last_send_time
                    < self.SEND_INTERVAL_SECONDS):
                print(f"ENTRY_FIX_V1 sms_send_too_frequent "
                      f"phone={_mask_phone(phone)}", flush=True)
                return {"success": False, "error": "发送过于频繁，请稍后再试"}

            code = self.generate_code()
            expire_time = datetime.now() + timedelta(
                minutes=self.code_expire_minutes)

            # 开发环境测试模式：未配置短信时不真发，只缓存验证码。
            # ENTRY_FIX_V1: 不再把验证码打印到日志（日志泄漏即账号接管）。
            if (not self.access_key_id
                    or not self.access_key_secret
                    or self.access_key_id == "your-access-key-id"):
                self._store_code(cache_key, code, time.time(), expire_time)
                print(f"ENTRY_FIX_V1 sms_test_mode_stored "
                      f"phone={_mask_phone(phone)} "
                      f"expire_minutes={self.code_expire_minutes}",
                      flush=True)
                return {
                    "success": True,
                    "expire_time": expire_time.isoformat(),
                    "test_mode": True,
                }

            # 生产环境：发送真实短信，成功后才缓存（失败不留可用码）
            client = self._create_client()
            send_sms_request = dysms_models.SendSmsRequest(
                sign_name=self.sign_name,
                template_code=self.template_code,
                phone_numbers=phone,
                template_param=f'{{"code":"{code}"}}',
            )
            runtime = util_models.RuntimeOptions()
            response = client.send_sms_with_options(send_sms_request, runtime)

            if response.body.code == "OK":
                self._store_code(cache_key, code, time.time(), expire_time)
                print(f"ENTRY_FIX_V1 sms_sent phone={_mask_phone(phone)}",
                      flush=True)
                return {"success": True, "expire_time": expire_time.isoformat()}
            print(f"ENTRY_FIX_V1 sms_send_failed "
                  f"phone={_mask_phone(phone)} "
                  f"provider_code={response.body.code}", flush=True)
            return {"success": False, "error": response.body.message}

        except Exception as e:
            print(f"ENTRY_FIX_V1 sms_send_error phone={_mask_phone(phone)} "
                  f"error_type={type(e).__name__}", flush=True)
            return {"success": False, "error": "验证码发送失败，请稍后再试"}

    def verify_code(self, phone, code, consume=True):
        """
        验证验证码（ENTRY_FIX_V1 防爆破）：
        - 过期先判并作废，不计验错；
        - 验错计数（Redis HINCRBY 原子递增 / 内存锁内递增），
          达到 MAX_VERIFY_ATTEMPTS 立即作废当前码，须重新发送；
        - consume=False 仅预检：验对不消费（绑手机被占用拒绝时
          不浪费验证码的现行逻辑不变），验错照样计数；
        - 验对且 consume=True 双删，一次性使用不可重放；
        - 日志只记脱敏手机号与计数，不记输入/缓存的验证码原文。
        """
        phone = str(phone or "").strip()
        code = str(code or "").strip()
        cache_key = f"sms:{phone}"
        try:
            # Redis 主存；Redis 异常时回退内存（双删保证无重放副本）
            redis_data = None
            redis_failed = False
            if self.redis_client:
                try:
                    redis_data = self.redis_client.hgetall(cache_key) or None
                except Exception as e:
                    redis_failed = True
                    print(f"ENTRY_FIX_V1 sms_redis_verify_failed "
                          f"phone={_mask_phone(phone)} "
                          f"error_type={type(e).__name__}", flush=True)

            if redis_data:
                expire_time_str = redis_data.get("expire_time", "")
                if expire_time_str:
                    try:
                        expired = datetime.now() > datetime.fromisoformat(
                            expire_time_str)
                    except ValueError:
                        expired = True
                    if expired:
                        self._delete_code(cache_key)
                        print(f"ENTRY_FIX_V1 sms_code_expired "
                              f"phone={_mask_phone(phone)}", flush=True)
                        return False
                attempts = int(redis_data.get("attempts") or 0)
                if attempts >= self.MAX_VERIFY_ATTEMPTS:
                    self._delete_code(cache_key)
                    print(f"ENTRY_FIX_V1 sms_code_locked "
                          f"phone={_mask_phone(phone)} attempts={attempts}",
                          flush=True)
                    return False
                cached_code = redis_data.get("code", "")
                if not hmac.compare_digest(cached_code, code):
                    try:
                        attempts = int(self.redis_client.hincrby(
                            cache_key, "attempts", 1))
                    except Exception:
                        attempts += 1
                    if attempts >= self.MAX_VERIFY_ATTEMPTS:
                        self._delete_code(cache_key)
                        print(f"ENTRY_FIX_V1 sms_code_locked "
                              f"phone={_mask_phone(phone)} "
                              f"attempts={attempts}", flush=True)
                    else:
                        print(f"ENTRY_FIX_V1 sms_code_mismatch "
                              f"phone={_mask_phone(phone)} "
                              f"attempts={attempts}/"
                              f"{self.MAX_VERIFY_ATTEMPTS}", flush=True)
                    return False
                if consume:
                    self._delete_code(cache_key)
                print(f"ENTRY_FIX_V1 sms_code_verified "
                      f"phone={_mask_phone(phone)} consume={consume}",
                      flush=True)
                return True

            if self.redis_client and not redis_failed:
                # Redis 正常但无记录：码不存在/已消费/已锁定，不查内存
                # 旧副本（防已消费码借内存重放）。
                print(f"ENTRY_FIX_V1 sms_code_not_found "
                      f"phone={_mask_phone(phone)}", flush=True)
                return False

            # 内存备用路径（无 Redis 或 Redis 异常）
            with SMSService._shared_lock:
                item = self.code_cache.get(cache_key)
                if not item:
                    print(f"ENTRY_FIX_V1 sms_code_not_found "
                          f"phone={_mask_phone(phone)} store=memory",
                          flush=True)
                    return False
                if datetime.now() > item["expire_time"]:
                    self.code_cache.pop(cache_key, None)
                    print(f"ENTRY_FIX_V1 sms_code_expired "
                          f"phone={_mask_phone(phone)} store=memory",
                          flush=True)
                    return False
                attempts = int(item.get("attempts") or 0)
                if attempts >= self.MAX_VERIFY_ATTEMPTS:
                    self.code_cache.pop(cache_key, None)
                    print(f"ENTRY_FIX_V1 sms_code_locked "
                          f"phone={_mask_phone(phone)} attempts={attempts} "
                          f"store=memory", flush=True)
                    return False
                if not hmac.compare_digest(str(item["code"]), code):
                    attempts += 1
                    item["attempts"] = attempts
                    if attempts >= self.MAX_VERIFY_ATTEMPTS:
                        self.code_cache.pop(cache_key, None)
                        print(f"ENTRY_FIX_V1 sms_code_locked "
                              f"phone={_mask_phone(phone)} "
                              f"attempts={attempts} store=memory",
                              flush=True)
                    else:
                        print(f"ENTRY_FIX_V1 sms_code_mismatch "
                              f"phone={_mask_phone(phone)} "
                              f"attempts={attempts}/"
                              f"{self.MAX_VERIFY_ATTEMPTS} store=memory",
                              flush=True)
                    return False
                if consume:
                    self.code_cache.pop(cache_key, None)
                print(f"ENTRY_FIX_V1 sms_code_verified "
                      f"phone={_mask_phone(phone)} consume={consume} "
                      f"store=memory", flush=True)
                return True

        except Exception as e:
            print(f"ENTRY_FIX_V1 sms_verify_error phone={_mask_phone(phone)} "
                  f"error_type={type(e).__name__}", flush=True)
            return False

    def clean_expired_codes(self):
        """清理过期验证码（内存备用缓存）"""
        try:
            current_time = datetime.now()
            with SMSService._shared_lock:
                expired_keys = [key for key, data in self.code_cache.items()
                                if current_time > data["expire_time"]]
                for key in expired_keys:
                    del self.code_cache[key]
            if expired_keys:
                print(f"ENTRY_FIX_V1 sms_clean_expired count={len(expired_keys)}",
                      flush=True)
        except Exception as e:
            print(f"ENTRY_FIX_V1 sms_clean_error "
                  f"error_type={type(e).__name__}", flush=True)

# 测试代码
if __name__ == "__main__":
    sms_service = SMSService()

    # 发送验证码
    phone = input("请输入手机号: ")
    result = sms_service.send_code(phone)

    if result["success"]:
        print(f"✅ 验证码发送成功，有效期: {result['expire_time']}")

        # 验证验证码
        code = input("请输入验证码: ")
        if sms_service.verify_code(phone, code):
            print("✅ 验证码验证成功")
        else:
            print("❌ 验证码验证失败")
    else:
        print(f"❌ 验证码发送失败: {result['error']}")
