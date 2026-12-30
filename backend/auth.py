#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
用户认证模块
支持微信登录、手机号登录、JWT Token
"""

import jwt
import requests
import time
import uuid
from datetime import datetime, timedelta
from functools import wraps
from flask import request, jsonify, g
from models import db, User, Device
from config import get_config


# DEACTIVATE_FIX_V1: 注销即时拦截（is_deactivated 每次查库校验，旧 token 立即失效）
def _deactivated_result(user):
    print(f"DEACTIVATE_FIX_V1 已注销账号拦截: user_id={getattr(user, 'id', None)}")
    return {"success": False, "code": "ACCOUNT_DEACTIVATED", "error": "该账号已注销，原余额和历史记录无法恢复。如需帮助请联系客服。"}


# LOGIN_IDENTITY_V1: 登录落号标记（不打印 openid/phone 原文）
def _login_log(reason, user_id=None):
    print(f"LOGIN_IDENTITY_V1 login_reason={reason} user_id={user_id}")


def _phone_duplicate_result(count):
    _login_log("phone_duplicate")
    print(f"PHONE_UNIQUE_V1 phone_duplicate count={count}")
    return {"success": False, "code": "PHONE_DUPLICATE",
            "error": "该手机号对应多个账号，为避免落错账号已停止手机号登录，请使用微信登录；如需处理请联系客服。"}


# PHONE_UNIQUE_V1: 一个手机号一个账号。已被占用直接拒绝，不给合并入口
# （不打印手机号原文，只记 user_id）。
def _phone_already_bound_result(user_id, target_user_id):
    print(f"PHONE_UNIQUE_V1 phone_already_bound user_id={user_id} "
          f"target_user_id={target_user_id}")
    return {"success": False, "code": "PHONE_ALREADY_BOUND",
            "need_merge_confirm": False,
            "error": "该手机号已绑定其他账号，请使用原微信登录；如需处理请联系客服。"}


def _deactivated_response(user=None):
    user_id = getattr(user, 'id', None)
    if user_id is None:
        try:
            user_id = g.get("deactivated_user_id")
        except Exception:
            user_id = None
    print(f"DEACTIVATE_FIX_V1 已注销账号拦截(decorator): user_id={user_id}")
    return jsonify({"error": "账号已注销", "code": "ACCOUNT_DEACTIVATED"}), 403


# ACCOUNT_ISOLATION_V1: 注销收口标记。get_current_user() 对已注销账号
# 返回 None（直接调用方自动按未登录拦截、不会再拿到注销用户对象），
# 同时在 flask g 上留标记，装饰器/调用方凭标记区分 403 注销 vs 401 未登录。
def _mark_deactivated(user_id):
    try:
        g.account_deactivated = True
        g.deactivated_user_id = user_id
    except Exception:
        pass


def _clear_deactivated_mark():
    try:
        g.account_deactivated = False
        g.deactivated_user_id = None
    except Exception:
        pass


def current_account_deactivated():
    """ACCOUNT_ISOLATION_V1: 本次请求 token 对应账号是否已注销。

    get_current_user() 返回 None 后调用此函数：True 应回 403
    ACCOUNT_DEACTIVATED，False 才是普通未登录 401。无请求上下文时 False。
    """
    try:
        return bool(g.get("account_deactivated"))
    except Exception:
        return False


def account_deactivated_response():
    """ACCOUNT_ISOLATION_V1: 注销 403 响应（与 login_required 口径一致）。"""
    return _deactivated_response(None)


class AuthService:
    """认证服务"""

    def __init__(self):
        self.config = get_config()
        self.jwt_secret_key = self.config.JWT_SECRET_KEY
        self.jwt_access_token_expires = self.config.JWT_ACCESS_TOKEN_EXPIRES

    def generate_token(self, user_id):
        """
        生成 JWT Token

        Args:
            user_id: 用户 ID

        Returns:
            token: JWT Token
        """
        payload = {
            "user_id": user_id,
            "exp": datetime.utcnow() + timedelta(seconds=self.jwt_access_token_expires),
            "iat": datetime.utcnow(),
        }
        token = jwt.encode(payload, self.jwt_secret_key, algorithm="HS256")
        return token

    def decode_token(self, token):
        """
        解码 JWT Token

        Args:
            token: JWT Token

        Returns:
            payload: Token payload
        """
        try:
            payload = jwt.decode(token, self.jwt_secret_key, algorithms=["HS256"])
            return payload
        except jwt.ExpiredSignatureError:
            return None
        except jwt.InvalidTokenError:
            return None

    def wechat_login(self, code, device_info=None, nickname=None, avatar_url=None):
        """
        微信登录（支持游客模式、普通用户模式、会员模式）

        用户模式判断逻辑：
        1. 游客模式：user_type='guest'（未绑定微信且未绑定手机号）
        2. 普通用户模式：user_type='registered'（已绑定微信或手机号）
        3. 会员模式：user_type='registered' 且 member_level='vip'

        Args:
            code: 微信登录 code
            device_info: 设备信息（可选）{device_id, device_name, device_type}
            nickname: 微信昵称（可选）
            avatar_url: 微信头像URL（可选）

        Returns:
            dict: {success, user_id, token, is_new_user, user_type, member_level}
        """
        try:
            # 获取微信 access_token 和 openid
            url = f"https://api.weixin.qq.com/sns/jscode2session"
            params = {
                "appid": self.config.WECHAT_APP_ID,
                "secret": self.config.WECHAT_APP_SECRET,
                "js_code": code,
                "grant_type": "authorization_code",
            }

            response = requests.get(url, params=params, timeout=10)
            response.raise_for_status()
            data = response.json()

            if "errcode" in data:
                return {"success": False, "error": data["errmsg"]}

            openid = data.get("openid")
            unionid = data.get("unionid")
            session_key = data.get("session_key")

            if not openid:
                return {"success": False, "error": "获取 openid 失败"}

            # LOGIN_IDENTITY_V1: 查找顺序 openid -> unionid，查不到才新建游客。
            # 同一标识多行属存量重复数据，明确报错不 first() 碰运气。
            openid_users = User.query.filter_by(openid=openid).all()
            if len(openid_users) > 1:
                _login_log("openid_duplicate")
                return {"success": False, "code": "OPENID_DUPLICATE",
                        "error": "该微信对应多个账号，为避免落错账号已停止登录，请联系客服处理。"}
            user = openid_users[0] if openid_users else None
            login_reason = "openid_hit" if user else None
            if not user and unionid:
                unionid_users = User.query.filter_by(unionid=unionid).all()
                if len(unionid_users) > 1:
                    _login_log("unionid_duplicate")
                    return {"success": False, "code": "UNIONID_DUPLICATE",
                            "error": "该微信对应多个账号，为避免落错账号已停止登录，请联系客服处理。"}
                if unionid_users:
                    user = unionid_users[0]
                    login_reason = "unionid_hit"
            is_new_user = False

            # DEACTIVATE_FIX_V1: 已注销拦截重登，不更新资料、不发 token
            # （注销时保留 openid 正是为了在此识别并拦截）
            if user and user.is_deactivated:
                return _deactivated_result(user)

            if not user:
                # 首次微信登录，创建待绑定手机号的账户
                # guest = 有 openid 但未绑定手机号
                # registered = 已绑定手机号
                user = User(
                    openid=openid,
                    unionid=unionid,
                    user_type='guest',  # 未绑定手机号前是 guest
                    member_level="normal",
                    scissor_hairs=0,
                    comb_hairs=0,
                    nickname=nickname,
                    avatar_url=avatar_url,
                    device_id=device_info.get('device_id') if device_info else None,
                )
                db.session.add(user)
                db.session.commit()
                is_new_user = True
                login_reason = "new_guest"
                print(f"✅ 新用户注册（游客模式）: user_id={user.id}, device_id={user.device_id}")

                # 游客首次赠送（176 根梳子发丝，约 2 次 AI 生成）
                from account_service import AccountService

                account_service = AccountService()
                bonus_result = account_service.grant_guest_initial_bonus(user)
                if bonus_result.get('success'):
                    print(f"✅ 游客体验金已发放：{bonus_result.get('hairs')}根梳子发丝")
                else:
                    print(f"⚠️ 游客体验金发放失败：{bonus_result.get('error')}")
            else:
                # 老用户登录，更新 openid/unionid 为当前微信会话的值
                # 这样当用户换微信登录时，支付时使用的 openid 会是当前微信的
                if user.openid != openid:
                    # unionid 命中时回填当前 openid，后续微信登录走 openid_hit
                    user.openid = openid
                    print(f"LOGIN_IDENTITY_V1 回填 openid: user_id={user.id} reason={login_reason}")
                if unionid:
                    user.unionid = unionid
                # 更新昵称和头像（如果用户还没设置过）
                if nickname and not user.nickname:
                    user.nickname = nickname
                if avatar_url and not user.avatar_url:
                    user.avatar_url = avatar_url
                # 如果老用户还没有 device_id，从当前设备信息补填
                if not user.device_id and device_info and device_info.get('device_id'):
                    user.device_id = device_info['device_id']
                    print(f"✅ 补填老用户 device_id: user_id={user.id}, device_id={user.device_id}")
                db.session.commit()

                # 根据用户类型和会员等级判断模式
                # 游客模式：user_type='guest'
                # 普通用户模式：user_type='registered' 且 member_level='normal'
                # 会员模式：user_type='registered' 且 member_level='vip'

            _login_log(login_reason, user.id)
            # ENTRY_FIX_V1: session_key 只进服务端缓存（按 user_id+openid，
            # 带过期），不下发客户端；虚拟支付签名服务端取。
            try:
                from session_key_cache import store_session_key
                store_session_key(user.id, openid, session_key)
            except Exception as cache_error:
                print(f"ENTRY_FIX_V1 session_key_cache_failed "
                      f"user_id={user.id} "
                      f"error_type={type(cache_error).__name__}", flush=True)
            # 生成 token
            token = self.generate_token(user.id)

            # 自动绑定设备（如果提供了设备信息）
            device_bound = False
            if device_info and device_info.get('device_id'):
                try:
                    device_id = device_info['device_id']
                    device_name = device_info.get('device_name', '未知设备')
                    device_type = device_info.get('device_type', 'unknown')

                    # 检查设备是否已被当前用户绑定
                    existing_device = Device.query.filter_by(user_id=user.id, device_id=device_id).first()
                    if not existing_device:
                        # 检查是否已达到最大设备数
                        device_count = Device.query.filter_by(user_id=user.id).count()
                        if device_count < 2:
                            # 创建新设备记录
                            new_device = Device(
                                user_id=user.id,
                                device_id=device_id,
                                device_name=device_name,
                                device_type=device_type,
                                is_primary=(device_count == 0)
                            )
                            db.session.add(new_device)
                            db.session.commit()
                            device_bound = True
                            print(f"✅ 设备自动绑定成功: user_id={user.id}, device_id={device_id}")
                        else:
                            print(f"⚠️ 用户已达到最大设备数: user_id={user.id}")
                    else:
                        # 更新最后活跃时间
                        existing_device.last_active_at = datetime.now()
                        db.session.commit()
                        device_bound = True
                except Exception as e:
                    print(f"⚠️ 设备绑定失败: {e}")
                    db.session.rollback()

            return {
                "success": True,
                "user_id": user.id,
                "token": token,
                "is_new_user": is_new_user,
                "user_type": user.user_type,  # guest, registered
                "member_level": user.member_level,  # normal, vip
                "user": user.to_dict(),
                "device_bound": device_bound,
                "login_reason": login_reason,
                "needs_phone_bind": not user.phone  # 如果用户没有绑定手机号，需要绑定
            }

        except Exception as e:
            print(f"❌ 微信登录失败：{e}")
            return {"success": False, "error": str(e)}

    def phone_login(self, phone, code, device_info=None):
        """
        手机号登录

        Args:
            phone: 手机号
            code: 验证码（兼容'verification_code'参数名）
            device_info: 设备信息（可选）{device_id, device_name, device_type}

        Returns:
            dict: {success, user_id, token, is_new_user}
        """
        try:
            # 兼容两种参数名：'code' 和 'verification_code'
            verification_code = code

            # ACCOUNT_ISOLATION_V1: 手机号登录一律走短信验证码，
            # 管理员/开发者/实验账号无例外通道（微信登录为其主入口）。
            # LOGIN_IDENTITY_V1: 先验验证码，再查手机号行数；
            # 同手机号多行明确报错要求微信登录，不 first() 碰运气。
            from sms_service import SMSService
            sms_service = SMSService()
            if not sms_service.verify_code(phone, verification_code):
                return {"success": False, "error": "验证码错误或已过期"}
            phone_users = User.query.filter_by(phone=phone).all()
            if len(phone_users) > 1:
                return _phone_duplicate_result(len(phone_users))
            user = phone_users[0] if phone_users else None
            is_new_user = False

            if not user:
                # 手机号未注册，不再支持纯手机号注册
                # 新用户必须先通过微信登录获取 openid
                return {
                    "success": False,
                    "error": "该手机号未注册，请先使用微信一键登录注册并绑定微信"
                }

            else:
                # 手机号已绑定，检查用户状态（DEACTIVATE_FIX_V1）
                if user.is_deactivated:
                    return _deactivated_result(user)

            # 发放新用户福利（264 根梳子发丝，PROMISE_FIX_V1）
            if is_new_user:
                from account_service import AccountService

                account_service = AccountService()
                bonus_result = account_service.register_user(user)

                if bonus_result["success"]:
                    print(
                        f"✅ 新用户福利已发放：{bonus_result['bonus_hairs']}根梳子发丝"
                    )
                else:
                    print(f"⚠️  新用户福利发放失败：{bonus_result.get('error')}")

            _login_log("phone_hit", user.id)
            # 生成 token
            token = self.generate_token(user.id)

            return {
                "success": True,
                "user_id": user.id,
                "token": token,
                "is_new_user": is_new_user,
                "login_reason": "phone_hit",
                "user": user.to_dict(),
            }

        except Exception as e:
            print(f"❌ 手机号登录失败：{e}")
            return {"success": False, "error": str(e)}

    def bind_phone(self, user_id, phone, code):
        """绑定手机号（PHONE_UNIQUE_V1：一个手机号一个账号）。"""
        return self._bind_phone_unique(user_id, phone, code)

    def bind_phone_with_merge(self, user_id, phone, code, confirm_merge=False):
        """PHONE_UNIQUE_V1: 合并已全面禁用（含开发者/管理员，不留后门）。

        保留方法名兼容旧调用方；confirm_merge 一律忽略，手机号已被
        其他账号占用时直接拒绝 PHONE_ALREADY_BOUND，永不合并、永不
        返回 need_merge_confirm=True。存量重复靠特权解绑后换号处理。
        """
        return self._bind_phone_unique(user_id, phone, code)

    def _bind_phone_unique(self, user_id, phone, code):
        """PHONE_UNIQUE_V1 绑手机唯一入口。

        - 手机号已被其他账号占用：明确拒绝，请用原微信登录，不给合并入口；
          存量同号多行：PHONE_DUPLICATE 拦截。
        - 并发：事务内按 id 顺序对当前行+同号行 FOR UPDATE 行锁，
          再条件 UPDATE（旧手机号未被并发改动才写入），唯一键冲突
          IntegrityError 兜底转 PHONE_ALREADY_BOUND。注意：行锁挡不住
          “同号尚无行”时的双写幻影，库里必须真有 uk_users_phone
          唯一键作最后防线（见 models.py SQL 注释），否则并发双绑
          仍可能落库。
        - 注册赠送 264 与绑手机同一事务，register_user 条件 UPDATE
          原子发放（registered_bonus_used_count 0/NULL 才发），
          解绑重绑/换号/重试都不重复发。
        - 验证码先预检不消费，确认可绑后才消费；被占用拒绝时不浪费验证码。
        """
        from sqlalchemy import or_
        from sqlalchemy.exc import IntegrityError
        from sms_service import SMSService

        sms_service = SMSService()
        try:
            if not sms_service.verify_code(phone, code, consume=False):
                return {"success": False, "error": "验证码错误或已过期"}

            # 行锁：当前账号行 + 所有同号行，按 id 排序防死锁
            locked_q = (User.query
                        .filter(or_(User.id == user_id, User.phone == phone))
                        .order_by(User.id.asc()))
            if db.engine.dialect.name != 'sqlite':  # SQLite 不支持 FOR UPDATE
                locked_q = locked_q.with_for_update()
            locked = locked_q.all()
            current_user = next((u for u in locked if u.id == user_id), None)
            if not current_user:
                db.session.rollback()
                return {"success": False, "error": "用户不存在"}
            # DEACTIVATE_FIX_V1: 当前账号已注销不得绑手机恢复
            if current_user.is_deactivated:
                db.session.rollback()
                return _deactivated_result(current_user)

            phone_users = [u for u in locked if u.phone == phone]
            if len(phone_users) > 1:
                db.session.rollback()
                return _phone_duplicate_result(len(phone_users))
            existing_user = phone_users[0] if phone_users else None
            if existing_user and existing_user.id != user_id:
                db.session.rollback()
                return _phone_already_bound_result(user_id, existing_user.id)
            if existing_user and existing_user.is_deactivated:
                db.session.rollback()
                return _deactivated_result(existing_user)

            # 确认能绑才消费验证码
            if not sms_service.verify_code(phone, code, consume=True):
                db.session.rollback()
                return {"success": False, "error": "验证码错误或已过期"}

            old_phone = current_user.phone
            already_bound = (old_phone == phone)
            if not already_bound:
                # 条件更新：旧手机号与锁定读一致才写入，并发改号则行数 0
                old_phone_cond = (User.phone.is_(None) if old_phone is None
                                  else User.phone == old_phone)
                updated = (User.query
                           .filter(User.id == user_id, old_phone_cond)
                           .update({'phone': phone, 'user_type': 'registered'},
                                   synchronize_session=False))
                if not updated:
                    db.session.rollback()
                    print(f"PHONE_UNIQUE_V1 phone_bind_conflict user_id={user_id}")
                    return {"success": False, "code": "PHONE_BIND_CONFLICT",
                            "error": "绑定状态已变化，请刷新后重试。"}
                db.session.expire(current_user)
            elif current_user.user_type == 'guest':
                current_user.user_type = 'registered'

            # 游客注册完成：取消未完成的游客续赠记录（同事务）
            from models import GuestBonusRecord
            GuestBonusRecord.query.filter_by(
                user_id=user_id,
                bonus_type='auto_renew',
                is_completed=False
            ).update({'is_completed': True})

            # PROMISE_FIX_V1 + PHONE_UNIQUE_V1: 注册赠送 264 同事务原子发放。
            # 不只首次绑号才试：已领过原子更新自动跳过（解绑重绑不重发），
            # 从未领过（如解绑前未领、老账号）绑号时补发且只发一次。
            register_bonus = 0
            db.session.flush()
            from account_service import AccountService
            bonus_result = AccountService().register_user(
                current_user, commit=False)
            if bonus_result.get('success'):
                register_bonus = bonus_result.get('bonus_hairs', 0)

            # PROMO_V3 拉新：绑手机号注册同事务双方各得176发丝
            # （额外叠加新客440发丝；资格/防刷/只发一次见 referral_service）
            referral_reward = {'granted': False, 'hairs': 0}
            try:
                from referral_service import ReferralService
                referral_reward = ReferralService().grant_acquisition_reward(user_id)
            except Exception as promo_error:
                # 拉新奖励失败不阻断绑手机注册，但必须留痕可补查
                print(f"PROMO_V3 acquisition error user_id={user_id}: {promo_error}")

            db.session.commit()
            print(f"PHONE_UNIQUE_V1 phone_bound user_id={user_id} "
                  f"already_bound={already_bound} register_bonus={register_bonus} "
                  f"referral_reward={referral_reward.get('hairs', 0)}")
            return {"success": True, "user": current_user.to_dict(),
                    "token": self.generate_token(user_id),
                    "merged": False, "already_bound": already_bound,
                    "register_bonus": register_bonus,
                    "referral_reward_hairs": referral_reward.get('hairs', 0),
                    "referral_reward_granted": bool(referral_reward.get('granted'))}

        except IntegrityError:
            # 唯一键兜底：并发下另一账号先绑走该手机号
            db.session.rollback()
            holder = User.query.filter_by(phone=phone).first()
            if holder and holder.id != user_id:
                return _phone_already_bound_result(user_id, holder.id)
            print(f"PHONE_UNIQUE_V1 phone_bind_integrity_conflict user_id={user_id}")
            return {"success": False, "code": "PHONE_BIND_CONFLICT",
                    "error": "绑定冲突，请刷新后重试。"}
        except Exception as e:
            db.session.rollback()
            print(f"PHONE_UNIQUE_V1 绑定手机号失败 user_id={user_id}: {e}")
            return {"success": False, "error": str(e)}

    def unbind_phone(self, actor_id, target_user_id=None):
        """PHONE_UNIQUE_V1 特权解绑手机号（普通客户不开放，防刷赠送）。

        - 实验账号：只能解绑自己；
        - 开发者/管理员账号：可解绑自己或指定 target_user_id；
        - 其余一律 PHONE_UNBIND_FORBIDDEN。
        解绑只清 phone：user_type 不降级、registered_bonus_used_count
        等已领标记原样保留，之后重绑/换号 register_user 原子判断，
        已领 264 不会重复发。推广关系、余额、历史一律不动。
        """
        try:
            target_id = target_user_id if target_user_id is not None else actor_id
            # ACCOUNT_ISOLATION_V1: 管理员不受开发者开关影响，生产关特权后
            # 仍可解绑；开发者（开关开时）同权；实验账号仍只能解自己。
            actor_is_admin = is_admin(actor_id)
            actor_is_developer = is_developer(actor_id)
            actor_can_manage = actor_is_admin or actor_is_developer
            actor_is_experiment = is_experiment_user(actor_id)
            if not actor_can_manage and not actor_is_experiment:
                print(f"PHONE_UNIQUE_V1 phone_unbind_forbidden actor_id={actor_id} "
                      f"target_user_id={target_id} reason=not_privileged")
                return {"success": False, "code": "PHONE_UNBIND_FORBIDDEN",
                        "error": "普通账号不支持自助解绑手机号，如需处理请联系客服。"}
            if target_id != actor_id and not actor_can_manage:
                print(f"PHONE_UNIQUE_V1 phone_unbind_forbidden actor_id={actor_id} "
                      f"target_user_id={target_id} reason=experiment_self_only")
                return {"success": False, "code": "PHONE_UNBIND_FORBIDDEN",
                        "error": "实验账号只能解绑自己的手机号。"}

            target_q = User.query.filter_by(id=target_id)
            if db.engine.dialect.name != 'sqlite':
                target_q = target_q.with_for_update()
            target = target_q.first()
            if not target:
                db.session.rollback()
                return {"success": False, "code": "USER_NOT_FOUND",
                        "error": "目标用户不存在"}
            if target.is_deactivated:
                db.session.rollback()
                return _deactivated_result(target)
            if not target.phone:
                db.session.rollback()
                print(f"PHONE_UNIQUE_V1 phone_unbind_noop actor_id={actor_id} "
                      f"target_user_id={target_id} reason=no_phone")
                return {"success": True, "already_unbound": True,
                        "user": target.to_dict()}

            target.phone = None
            # PHONE_UNIQUE_V1: 不改 user_type、不清赠送计数，防重复领 264
            db.session.commit()
            print(f"PHONE_UNIQUE_V1 phone_unbound actor_id={actor_id} "
                  f"target_user_id={target_id} "
                  f"registered_bonus_used_count={target.registered_bonus_used_count} "
                  f"user_type={target.user_type}")
            return {"success": True, "already_unbound": False,
                    "user": target.to_dict()}
        except Exception as e:
            db.session.rollback()
            print(f"PHONE_UNIQUE_V1 解绑手机号失败 actor_id={actor_id}: {e}")
            return {"success": False, "error": str(e)}

    def get_current_user(self):
        """
        获取当前登录用户

        ACCOUNT_ISOLATION_V1 注销收口：已注销账号一律返回 None，
        不再把注销用户对象交给调用方；同时置 g.account_deactivated /
        g.deactivated_user_id 标记。装饰器凭标记回 403
        ACCOUNT_DEACTIVATED（与原 login_required 口径一致），
        optional_login 带注销 token 仍 403、无 token 仍放行 None；
        直接调用方 get_current_user() 为 None 时可用
        current_account_deactivated() 区分 403 注销与 401 未登录，
        不查则按未登录拦截（fail-closed，不会放行注销账号）。

        Returns:
            User 或 None（未登录/过期/用户不存在/已注销）
        """
        _clear_deactivated_mark()
        token = request.headers.get("Authorization")

        if not token:
            return None

        # 移除 Bearer 前缀
        if token.startswith("Bearer "):
            token = token[7:]

        # 解码 token
        payload = self.decode_token(token)
        if not payload:
            return None

        # 获取用户
        user_id = payload.get("user_id")
        if not user_id:
            return None
        user = User.query.get(user_id)
        if user is not None and getattr(user, "is_deactivated", False):
            _mark_deactivated(user.id)
            print(f"ACCOUNT_ISOLATION_V1 get_current_user 注销收口: user_id={user.id}")
            return None

        return user


# 装饰器：需要登录
def login_required(f):
    """登录验证装饰器"""

    @wraps(f)
    def decorated_function(*args, **kwargs):
        auth_service = AuthService()
        user = auth_service.get_current_user()

        if not user:
            # ACCOUNT_ISOLATION_V1: 注销 token 403，普通未登录 401
            if current_account_deactivated():
                return _deactivated_response(None)
            return jsonify({"error": "未登录或登录已过期", "code": 401}), 401

        # 将用户存入 g 对象
        g.current_user = user

        return f(*args, **kwargs)

    return decorated_function


# 装饰器：需要 vip 会员
def vip_required(f):
    """vip 会员验证装饰器"""

    @wraps(f)
    def decorated_function(*args, **kwargs):
        auth_service = AuthService()
        user = auth_service.get_current_user()

        if not user:
            if current_account_deactivated():
                return _deactivated_response(None)
            return jsonify({"error": "未登录或登录已过期", "code": 401}), 401

        if not user.is_vip():
            return jsonify({"error": "此功能仅限 vip 会员使用", "code": 403}), 403

        # 将用户存入 g 对象
        g.current_user = user

        return f(*args, **kwargs)

    return decorated_function


# 装饰器：可选登录
def optional_login(f):
    """可选登录装饰器"""

    @wraps(f)
    def decorated_function(*args, **kwargs):
        auth_service = AuthService()
        user = auth_service.get_current_user()

        # ACCOUNT_ISOLATION_V1: 带 token 且已注销仍 403（不降级为游客）；
        # 无 token / 过期 token 照常 None 放行，语义不变。
        if not user and current_account_deactivated():
            return _deactivated_response(None)

        # 将用户存入 g 对象（可能为 None）
        g.current_user = user

        return f(*args, **kwargs)

    return decorated_function

# 开发者模式判断函数
def is_developer_mode_enabled():
    """
    判断开发者模式是否已启用
    从 config.py 读取 DEVELOPER_MODE_ENABLED 配置

    Returns:
        bool: 开发者模式是否启用
    """
    from config import DEVELOPER_MODE_ENABLED
    return DEVELOPER_MODE_ENABLED


def _resolve_user_id(user_or_id):
    """ACCOUNT_ISOLATION_V1: 统一解析 user 对象 / user_id / None(当前请求)。

    返回 (user_id, deactivated)。传 user 对象且已注销 -> (id, True)；
    传纯 id 无法判断注销（不查库），deactivated=False，注销拦截靠
    get_current_user 收口与各装饰器。None 时取当前用户，已注销者
    get_current_user 返回 None，故结果为 (None, True/False)。
    """
    if user_or_id is None:
        user = AuthService().get_current_user()
        if not user:
            return None, current_account_deactivated()
        return user.id, False
    if hasattr(user_or_id, "id"):
        return user_or_id.id, bool(getattr(user_or_id, "is_deactivated", False))
    try:
        return int(user_or_id), False
    except (TypeError, ValueError):
        return None, False


def is_admin(user_or_id=None):
    """ACCOUNT_ISOLATION_V1: 是否管理员。

    只看 config.ADMIN_ACCOUNTS 白名单（未设 ADMIN_ACCOUNTS 时回退
    DEVELOPER_ACCOUNTS 名单），不受 DEVELOPER_MODE_ENABLED 开关、
    也不受 APP_ENV 影响——生产关特权后管理员大盘/退款审批不被锁死。
    接受 user 对象 / user_id / None(当前请求用户)；传 user 对象且
    已注销返回 False。
    """
    from config import ADMIN_ACCOUNTS

    if not ADMIN_ACCOUNTS:
        return False
    user_id, deactivated = _resolve_user_id(user_or_id)
    if user_id is None or deactivated:
        return False
    return user_id in ADMIN_ACCOUNTS


def admin_required(f):
    """ACCOUNT_ISOLATION_V1: 管理员装饰器。

    非管理员（含未登录）一律 404，不暴露管理入口存在；已注销 token
    仍按统一口径 403 ACCOUNT_DEACTIVATED。注意：未登录回 404 而非
    401，前端静默重登不会被此装饰器触发，管理页入口应靠
    user.is_admin 下发字段控制显隐。
    """

    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = AuthService().get_current_user()

        if not user:
            if current_account_deactivated():
                return _deactivated_response(None)
            return jsonify({"error": "Not Found", "code": 404}), 404

        if not is_admin(user):
            return jsonify({"error": "Not Found", "code": 404}), 404

        g.current_user = user
        return f(*args, **kwargs)

    return decorated_function


def is_developer(user_id=None):
    """
    判断是否为开发者测试账号

    注意：开发者模式必须先通过 DEVELOPER_MODE_ENABLED 启用
    （有效开关，ACCOUNT_ISOLATION_V1 下还要求 APP_ENV 为
    development/local），然后用户 ID 必须在 DEVELOPER_ACCOUNTS 中。
    管理员身份请用 is_admin()，两者已拆开、互不蕴含。

    Args:
        user_id: 用户 ID 或 user 对象，如果不传则从当前请求中获取

    Returns:
        bool: 是否为开发者账号
    """
    from config import DEVELOPER_ACCOUNTS

    # 首先检查开发者模式是否启用
    if not is_developer_mode_enabled():
        return False

    # 如果未配置开发者账号，直接返回 False
    if not DEVELOPER_ACCOUNTS:
        return False

    resolved_id, deactivated = _resolve_user_id(user_id)
    if resolved_id is None or deactivated:
        return False
    return resolved_id in DEVELOPER_ACCOUNTS


# 装饰器：开发者权限
def developer_required(f):
    """开发者权限装饰器"""

    @wraps(f)
    def decorated_function(*args, **kwargs):
        auth_service = AuthService()
        user = auth_service.get_current_user()

        if not user:
            if current_account_deactivated():
                return _deactivated_response(None)
            return jsonify({"error": "未登录或登录已过期", "code": 401}), 401

        if not is_developer(user.id):
            return jsonify({"error": "此功能仅限开发者账号使用", "code": 403}), 403

        # 将用户存入 g 对象
        g.current_user = user

        return f(*args, **kwargs)

    return decorated_function


# 实验账号判断（EXPERIMENT_V1）：开关开且 ID 在名单内才算实验账号
def is_experiment_mode_enabled():
    from config import EXPERIMENT_MODE_ENABLED
    return EXPERIMENT_MODE_ENABLED


def is_experiment_user(user_id=None):
    """实验账号：有效开关（ACCOUNT_ISOLATION_V1 含 APP_ENV 兜底）+ 名单。

    接受 user 对象 / user_id / None(当前请求用户)。
    """
    from config import EXPERIMENT_USER_IDS
    if not is_experiment_mode_enabled() or not EXPERIMENT_USER_IDS:
        return False
    resolved_id, deactivated = _resolve_user_id(user_id)
    if resolved_id is None or deactivated:
        return False
    return resolved_id in EXPERIMENT_USER_IDS
