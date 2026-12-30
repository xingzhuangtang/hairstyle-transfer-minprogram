#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
推广返佣服务
处理推广二维码生成、扫码追踪、佣金发放、存钱罐管理、本地消费、提现等功能
"""

import os
import string
import random
import requests
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from models import db, User, ReferralRelation, CommissionRecord, CashWithdrawalRecord, CashConsumptionRecord, ConsumptionRecord
from config import get_config


class ReferralService:
    """推广返佣服务"""

    # PROMO_V3 三层规则（tang 定版 2026-12-24）：
    # 1) 拉新：朋友绑手机号注册，双方各得176发丝（额外叠加新客440发丝）；
    # 2) 消费：朋友充值/会员实付，推广者得5%现金佣金，累计满10元可提，退款扣回；
    # 3) 理发师店家渠道：管理员开通标记，专属码同为个人推广码，
    #    客户充值/会员店家得5%，累计满100元可提，退款扣回。
    # 旧素描佣金（每2次0.03元封顶99次）已下线，存量记录保留可查。
    ACQUISITION_HAIRS = 176
    COMMISSION_RATE = Decimal('0.05')
    UNLOCK_THRESHOLD = Decimal('10.00')        # 普通推广者提现/抵扣门槛
    SHOP_UNLOCK_THRESHOLD = Decimal('100.00')  # 理发师店家提现/抵扣门槛
    EXCHANGE_RATE = 100  # 1元 = 100发丝
    QRCODE_WIDTH = 430
    SHARE_TEXT = ("分享二维码，朋友绑手机号注册，双方各得176发丝；"
                  "朋友充值或开通会员，你得实付5%现金佣金，累计满10元可提现，退款将扣回对应佣金")

    def __init__(self):
        self.config = get_config()

    def _get_access_token(self):
        """获取微信小程序 access_token"""
        try:
            app_id = self.config.WECHAT_APP_ID
            app_secret = self.config.WECHAT_APP_SECRET
            if not app_id or not app_secret:
                print("❌ WECHAT_APP_ID 或 WECHAT_APP_SECRET 未配置")
                return None
            url = f"https://api.weixin.qq.com/cgi-bin/token?grant_type=client_credential&appid={app_id}&secret={app_secret}"
            resp = requests.get(url, timeout=10)
            data = resp.json()
            if 'access_token' in data:
                return data['access_token']
            else:
                print(f"❌ 获取access_token失败: {data}")
                return None
        except Exception as e:
            print(f"❌ 获取access_token异常: {e}")
            return None

    def generate_referral_code(self, user_id):
        """为用户生成唯一的推广码（SHARE_ATTR_V1: 生成时查重防撞码）"""
        chars = string.ascii_letters + string.digits
        for _ in range(20):
            short_code = ''.join(random.choices(chars, k=8))
            code = f"ref_{short_code}"
            if not User.query.filter_by(referral_code=code).first():
                return code
        # 极端情况加长再试，仍由 users.referral_code 唯一约束兜底
        return "ref_" + ''.join(random.choices(chars, k=16))

    # SHARE_ATTR_V2: 小程序码版本标记。旧 URL Link 图（30天过期）无此标记，
    # 缓存命中时校验标记，不匹配一律重新生成小程序码。
    QRCODE_VERSION = "wxacode_v1"

    def _qrcode_env_version(self):
        env = str(getattr(self.config, "WECHAT_MINIPROGRAM_ENV_VERSION", "release") or "release").strip().lower()
        return env if env in ("release", "trial", "develop") else "release"

    def _qrcode_marker(self):
        return f"qr_version={self.QRCODE_VERSION}&qr_env={self._qrcode_env_version()}"

    def _cached_qrcode_url(self, user_id):
        """读缓存二维码 URL。users.qrcode_url 列不存在时返回 None（不依赖缓存，
        每次生成永久小程序码）；列存在但无版本标记（旧 URL Link 图）也返回 None 强制重生成。"""
        try:
            from sqlalchemy import text
            row = db.session.execute(
                text("SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS "
                     "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'users' "
                     "AND COLUMN_NAME = 'qrcode_url'")).scalar()
            if not row:
                return None
            url = db.session.execute(
                text("SELECT qrcode_url FROM users WHERE id = :uid"),
                {"uid": user_id}).scalar()
            if url and self._qrcode_marker() in str(url):
                return str(url)
            return None
        except Exception as e:
            db.session.rollback()
            print(f"SHARE_ATTR_V2 读二维码缓存失败，将重新生成: {type(e).__name__}")
            return None

    def _store_qrcode_url(self, user_id, url):
        """缓存二维码 URL（列不存在则跳过，可选 ALTER 见报告）。"""
        try:
            from sqlalchemy import text
            row = db.session.execute(
                text("SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS "
                     "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'users' "
                     "AND COLUMN_NAME = 'qrcode_url'")).scalar()
            if not row:
                print("SHARE_ATTR_V2 users.qrcode_url 列不存在，跳过缓存（小程序码永久有效，下次重新生成）")
                return
            db.session.execute(
                text("UPDATE users SET qrcode_url = :url WHERE id = :uid"),
                {"url": url, "uid": user_id})
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            print(f"SHARE_ATTR_V2 缓存二维码URL失败（不影响本次返回）: {type(e).__name__}")

    def get_or_create_qrcode(self, user_id):
        """
        SHARE_ATTR_V2: 获取或创建用户的推广小程序码。
        用 getwxacodeunlimit 生成永久有效小程序码：scene=推广码(ref_xxxxxxxx)，
        page=pages/index/index，env_version 按 WECHAT_MINIPROGRAM_ENV_VERSION 配置
        （release正式/trial体验/develop开发，默认 release）。
        不再用 30 天过期的 URL Link，也不再降级为普通网页二维码假装成功；
        access_token 或小程序码接口失败时明确报错。
        返回: {success, qrcode_url, referral_code, qrcode_version, env_version, error}
        """
        user = User.query.get(user_id)
        if not user:
            return {"success": False, "error": "用户不存在"}

        if not user.referral_code:
            user.referral_code = self.generate_referral_code(user_id)
            db.session.commit()
        scene = user.referral_code
        env_version = self._qrcode_env_version()

        cached = self._cached_qrcode_url(user_id)
        if cached:
            return {
                "success": True,
                "qrcode_url": cached,
                "referral_code": scene,
                "qrcode_version": self.QRCODE_VERSION,
                "env_version": env_version,
                "share_text": self.SHARE_TEXT,
            }

        access_token = self._get_access_token()
        if not access_token:
            return {"success": False,
                    "error": "微信 access_token 获取失败，请检查 WECHAT_APP_ID/WECHAT_APP_SECRET 配置后重试"}

        try:
            resp = requests.post(
                "https://api.weixin.qq.com/wxa/getwxacodeunlimit",
                params={"access_token": access_token},
                json={
                    "scene": scene,
                    "page": "pages/index/index",
                    "width": self.QRCODE_WIDTH,
                    "env_version": env_version,
                    "check_path": False,
                },
                timeout=30,
            )
        except Exception as e:
            print(f"SHARE_ATTR_V2 getwxacodeunlimit 请求异常: {type(e).__name__}: {e}")
            return {"success": False, "error": "小程序码生成失败：微信接口请求异常，请稍后重试"}

        content_type = (resp.headers.get("Content-Type") or "").lower()
        if resp.status_code != 200 or "image" not in content_type:
            # 微信失败时返回 JSON {errcode, errmsg}，明确透传，不降级假装
            detail = ""
            try:
                data = resp.json()
                detail = f"errcode={data.get('errcode')} {data.get('errmsg', '')}".strip()
            except Exception:
                detail = f"HTTP {resp.status_code}"
            print(f"SHARE_ATTR_V2 getwxacodeunlimit 失败 env={env_version}: {detail}")
            return {"success": False, "error": f"小程序码生成失败：{detail}"}
        if not resp.content:
            return {"success": False, "error": "小程序码生成失败：微信返回空图片"}

        try:
            from app import upload_to_oss
            upload_dir = "/tmp/qrcodes"
            os.makedirs(upload_dir, exist_ok=True)
            temp_path = os.path.join(
                upload_dir, f"wxacode_{user_id}_{scene}_{env_version}.png")
            with open(temp_path, "wb") as f:
                f.write(resp.content)
            oss_url = upload_to_oss(temp_path)
        except Exception as e:
            print(f"SHARE_ATTR_V2 小程序码上传OSS失败: {type(e).__name__}: {e}")
            return {"success": False, "error": "小程序码上传失败，请稍后重试"}
        if not oss_url:
            return {"success": False, "error": "小程序码上传OSS失败"}

        sep = "&" if "?" in oss_url else "?"
        marked_url = f"{oss_url}{sep}{self._qrcode_marker()}"
        self._store_qrcode_url(user_id, marked_url)
        print(f"SHARE_ATTR_V2 wxacode generated user_id={user_id} env={env_version}")
        return {
            "success": True,
            "qrcode_url": marked_url,
            "referral_code": scene,
            "qrcode_version": self.QRCODE_VERSION,
            "env_version": env_version,
            "share_text": self.SHARE_TEXT,
        }

    # ==================== SHARE_ATTR_V1 ====================
    # 分享归因：分享 path 的 ref 与扫码 scene 都是推广码，统一走 track_referral。
    # 终态 status: bound / already_bound / self_referral / invalid / device_blocked，
    # 全部 clear_pending=True，前端收到即可清 pending，不重试、不弹错；
    # 只有 unauthenticated / error 时 clear_pending=False，保留待登录后补报/稍后重试。
    # 老用户可上报：无上级则绑定（佣金 24h 冷却期自绑定时起算，见
    # check_and_grant_commission），已有上级永不覆盖。
    # 并发防双绑：锁被推广人 user 行串行化同一 referee 的上报，
    # referral_relations.referee_id 唯一约束（uk_referee_id）再兜底。

    @staticmethod
    def _normalize_referral_code(raw):
        """SHARE_ATTR_V2: 推广码归一化（去空白/URL 解码/剥 query 串/8位裸码补 ref_）。"""
        if raw is None:
            return ''
        code = str(raw).strip()
        try:
            from urllib.parse import unquote, parse_qs
            code = unquote(code).strip()
            if '=' in code:
                qs = parse_qs(code.lstrip('?'))
                for key in ('ref', 'scene', 'referral_code', 'code'):
                    if qs.get(key) and qs[key][0].strip():
                        code = qs[key][0].strip()
                        break
        except Exception:
            pass
        # SHARE_ATTR_V2: 救旧码——前端旧版曾把 ref_ 前缀剥掉只剩 8 位裸码，
        # 也兼容 scene_ 前缀；8 位字母数字裸码自动补 ref_ 再查。
        if code.lower().startswith("scene_") or code.lower().startswith("scene-"):
            code = code[6:]
        if len(code) == 8 and code.isalnum():
            code = f"ref_{code}"
        return code

    @staticmethod
    def _track_result(status, success, message, **extra):
        result = {
            'success': success,
            'status': status,
            'bound': status in ('bound', 'already_bound'),
            'clear_pending': True,
            'message': message,
        }
        result.update(extra)
        return result

    def track_referral(self, user_id, scene):
        """
        SHARE_ATTR_V1: 追踪分享/扫码来源，建立推广关系（幂等）。
        scene 入参即推广码（前端 body 的 ref/scene 任一，接口层已合并）。
        """
        from sqlalchemy.exc import IntegrityError

        code = self._normalize_referral_code(scene)
        if not user_id:
            return {'success': False, 'status': 'unauthenticated',
                    'bound': False, 'clear_pending': False,
                    'message': '请先登录'}
        if not code or len(code) > 32:
            print(f"SHARE_ATTR_V1 invalid(空/超长) user_id={user_id}")
            return self._track_result('invalid', False, '推广码无效')

        # 结束旧事务快照，再锁被推广人行：同一 referee 的并发上报串行执行，
        # 后到者必能看到先到者已提交的关系（MySQL InnoDB 行锁）。
        db.session.rollback()
        user_query = User.query.filter(User.id == user_id)
        if db.engine.dialect.name == 'mysql':
            user_query = user_query.with_for_update()
        user = user_query.first()
        if not user:
            db.session.rollback()
            return {'success': False, 'status': 'unauthenticated',
                    'bound': False, 'clear_pending': False,
                    'message': '请先登录'}
        if getattr(user, 'is_deactivated', False):
            db.session.rollback()
            print(f"SHARE_ATTR_V1 deactivated user_id={user_id}")
            return self._track_result('deactivated', False, '账号已注销')

        # 已有上级永不覆盖（老用户/重复上报/并发后到者都走这里，幂等）
        existing = (ReferralRelation.query.filter_by(referee_id=user_id)
                    .order_by(ReferralRelation.id.asc()).first())
        if existing:
            referrer_id = existing.referrer_id
            db.session.rollback()  # 释放行锁
            print(f"SHARE_ATTR_V1 already_bound user_id={user_id}, "
                  f"referrer_id={referrer_id}")
            return self._track_result(
                'already_bound', True, '推广关系已存在',
                referral_tracked=False, referrer_id=referrer_id)

        # 推广码不存在/重码/推广人已注销：一律 invalid，不报错刷屏
        referrers = User.query.filter_by(referral_code=code).limit(2).all()
        if len(referrers) != 1 or getattr(referrers[0], 'is_deactivated', False):
            reason = ('not_found' if not referrers else
                      'duplicate_code' if len(referrers) > 1 else 'deactivated')
            db.session.rollback()
            print(f"SHARE_ATTR_V1 invalid({reason}) user_id={user_id}")
            return self._track_result('invalid', False, '推广码无效')
        referrer = referrers[0]

        # 防自荐：自己的码不绑定
        if referrer.id == user_id:
            db.session.rollback()
            print(f"SHARE_ATTR_V1 self_referral user_id={user_id}")
            return self._track_result('self_referral', False, '不能自己推广自己')

        # 设备ID防刷（沿用原规则：同设备已有其他账号则不绑定）
        if user.device_id:
            same_device = User.query.filter(
                User.device_id == user.device_id,
                User.id != user_id
            ).first()
            if same_device:
                db.session.rollback()
                print(f"SHARE_ATTR_V1 device_blocked user_id={user_id}, "
                      f"referrer_id={referrer.id}")
                return self._track_result(
                    'device_blocked', False, '设备已存在，无法建立推广关系')

        relation = ReferralRelation(
            referrer_id=referrer.id,
            referee_id=user_id,
            scene=code,
            status='active',  # 用户已进入小程序，设为 active
            # PROMO_V3: 绑定时尚未绑手机号才是拉新新客；已注册老客
            # 后补绑推广关系不发176发丝，防存量账号互刷。
            acquisition_eligible=not bool(user.phone),
        )
        try:
            db.session.add(relation)
            db.session.commit()
        except IntegrityError:
            # 唯一约束兜底：并发抢先绑定成功，按 already_bound 幂等返回
            db.session.rollback()
            existing = (ReferralRelation.query.filter_by(referee_id=user_id)
                        .order_by(ReferralRelation.id.asc()).first())
            if existing:
                print(f"SHARE_ATTR_V1 already_bound(唯一约束) user_id={user_id}, "
                      f"referrer_id={existing.referrer_id}")
                return self._track_result(
                    'already_bound', True, '推广关系已存在',
                    referral_tracked=False, referrer_id=existing.referrer_id)
            print(f"SHARE_ATTR_V1 error(唯一冲突无关系) user_id={user_id}")
            return {'success': False, 'status': 'error', 'bound': False,
                    'clear_pending': False, 'message': '追踪失败，请重试'}

        print(f"SHARE_ATTR_V1 bound user_id={user_id}, referrer_id={referrer.id}")
        return self._track_result(
            'bound', True, '推广关系已建立',
            referral_tracked=True, referrer_id=referrer.id)

    # ---------- PROMO_V3 三层规则 ----------
    @staticmethod
    def _money(value):
        return Decimal(str(value or 0)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    @classmethod
    def threshold_for(cls, user):
        """提现/抵扣门槛：理发师店家100元，普通推广者10元。"""
        if user is not None and getattr(user, 'is_barber_shop', False):
            return cls.SHOP_UNLOCK_THRESHOLD
        return cls.UNLOCK_THRESHOLD

    @staticmethod
    def _is_privileged(user_id):
        """开发者/实验账号不参与真实推广收益，防测试污染客户账。"""
        try:
            from auth import is_developer, is_experiment_user
            return bool(is_developer(user_id) or is_experiment_user(user_id))
        except Exception:
            return False

    def grant_acquisition_reward(self, referee_id):
        """PROMO_V3 拉新：朋友绑手机号注册成功后，双方各得176梳子发丝。

        在 auth 绑手机同一事务内调用（不 commit，由调用方统一提交）：
        - 仅绑定推广关系时未绑手机的新客（acquisition_eligible）；
        - 防自荐（关系层已拦，这里再查）、同设备、注销、特权账号；
        - relation 条件 UPDATE 抢占 granted_at，解绑重绑/重试只发一次；
        - 手机号唯一由 PHONE_UNIQUE_V1 + uk_users_phone 保证。
        返回 {'granted': bool, 'hairs': int, 'referrer_id': id|None, 'reason': str}
        """
        relation = ReferralRelation.query.filter_by(referee_id=referee_id).first()
        if not relation:
            return {'granted': False, 'hairs': 0, 'referrer_id': None, 'reason': 'no_relation'}
        if not getattr(relation, 'acquisition_eligible', False):
            return {'granted': False, 'hairs': 0, 'referrer_id': relation.referrer_id,
                    'reason': 'not_eligible'}
        if relation.acquisition_reward_granted_at:
            return {'granted': False, 'hairs': 0, 'referrer_id': relation.referrer_id,
                    'reason': 'already_granted'}
        referee = User.query.get(referee_id)
        referrer = User.query.get(relation.referrer_id)
        if not referee or not referrer or referrer.id == referee.id:
            return {'granted': False, 'hairs': 0, 'referrer_id': relation.referrer_id,
                    'reason': 'invalid_user'}
        if not referee.phone:
            return {'granted': False, 'hairs': 0, 'referrer_id': referrer.id,
                    'reason': 'phone_not_bound'}
        if getattr(referee, 'is_deactivated', False) or getattr(referrer, 'is_deactivated', False):
            return {'granted': False, 'hairs': 0, 'referrer_id': referrer.id,
                    'reason': 'deactivated'}
        if referee.device_id and referrer.device_id and referee.device_id == referrer.device_id:
            print(f"PROMO_V3 acquisition device_blocked referee_id={referee_id} referrer_id={referrer.id}")
            return {'granted': False, 'hairs': 0, 'referrer_id': referrer.id,
                    'reason': 'device_blocked'}
        if self._is_privileged(referee.id) or self._is_privileged(referrer.id):
            print(f"PROMO_V3 acquisition privileged_skip referee_id={referee_id} referrer_id={referrer.id}")
            return {'granted': False, 'hairs': 0, 'referrer_id': referrer.id,
                    'reason': 'privileged'}
        # 条件更新抢占：并发绑手机/重试只有一个事务能把 granted_at 从 NULL 改掉
        now = datetime.now()
        claimed = (ReferralRelation.query
                   .filter(ReferralRelation.id == relation.id,
                           ReferralRelation.acquisition_reward_granted_at.is_(None))
                   .update({'acquisition_reward_granted_at': now,
                            'acquisition_reward_hairs': self.ACQUISITION_HAIRS,
                            'referee_registered_at': now,
                            'status': 'rewarded'},
                           synchronize_session=False))
        if claimed != 1:
            return {'granted': False, 'hairs': 0, 'referrer_id': referrer.id,
                    'reason': 'already_granted'}
        User.query.filter(User.id == referee.id).update(
            {User.comb_hairs: User.comb_hairs + self.ACQUISITION_HAIRS},
            synchronize_session=False)
        User.query.filter(User.id == referrer.id).update(
            {User.comb_hairs: User.comb_hairs + self.ACQUISITION_HAIRS,
             User.referral_count: User.referral_count + 1},
            synchronize_session=False)
        db.session.expire(referee)
        db.session.expire(referrer)
        print(f"PROMO_V3 acquisition granted referee_id={referee.id} "
              f"referrer_id={referrer.id} hairs_each={self.ACQUISITION_HAIRS}")
        return {'granted': True, 'hairs': self.ACQUISITION_HAIRS,
                'referrer_id': referrer.id, 'reason': 'granted'}

    def grant_payment_commission(self, order, order_type):
        """PROMO_V3 消费佣金：朋友充值/会员实付成功，推广者得5%。

        在 payment_service 发货事务内调用（不 commit）：订单状态、发丝/
        会员、佣金记录、推广者余额、财务流水同事务落库。
        免付订单（developer/experiment/0元）、特权账号、自荐、注销不发；
        event_key=pay:<type>:<order_no> 唯一键保证回调重试只发一次。
        店家与普通推广者同为5%，区别只在提现门槛（100/10元）。
        """
        amount = self._money(getattr(order, 'amount', 0))
        if amount <= 0 or getattr(order, 'payment_method', None) in ('developer', 'experiment'):
            return {'granted': False, 'amount': Decimal('0'), 'reason': 'free_order'}
        relation = ReferralRelation.query.filter_by(referee_id=order.user_id).first()
        if not relation:
            return {'granted': False, 'amount': Decimal('0'), 'reason': 'no_relation'}
        referrer = User.query.get(relation.referrer_id)
        if not referrer or referrer.id == order.user_id or getattr(referrer, 'is_deactivated', False):
            return {'granted': False, 'amount': Decimal('0'), 'reason': 'invalid_referrer'}
        if self._is_privileged(order.user_id) or self._is_privileged(referrer.id):
            print(f"PROMO_V3 commission privileged_skip order_no={order.order_no}")
            return {'granted': False, 'amount': Decimal('0'), 'reason': 'privileged'}
        event_key = f"pay:{order_type}:{order.order_no}"
        if CommissionRecord.query.filter_by(event_key=event_key).first():
            return {'granted': False, 'amount': Decimal('0'), 'reason': 'already_granted'}
        commission = self._money(amount * self.COMMISSION_RATE)
        if commission <= 0:
            return {'granted': False, 'amount': Decimal('0'), 'reason': 'zero'}
        is_shop = bool(getattr(referrer, 'is_barber_shop', False))
        record = CommissionRecord(
            user_id=referrer.id, referee_id=order.user_id,
            referral_id=relation.id, amount=commission, status='paid',
            reason=(f"PROMO_V3 {'店家' if is_shop else '推广'}佣金：好友"
                    f"{'开通会员' if order_type == 'member' else '充值'}"
                    f"实付¥{amount}的5%"),
            order_no=order.order_no, order_type=order_type,
            source_amount=amount, commission_rate=self.COMMISSION_RATE,
            event_key=event_key)
        db.session.add(record)
        User.query.filter(User.id == referrer.id).update(
            {User.cash_balance: User.cash_balance + commission,
             User.total_referral_earnings: User.total_referral_earnings + commission},
            synchronize_session=False)
        relation.commission_paid_at = datetime.now()
        from models import FinancialRecord
        db.session.add(FinancialRecord(
            user_id=referrer.id, record_type='commission', amount=commission,
            description=f"PROMO_V3 推广佣金 ¥{commission}（订单{order.order_no}实付5%）",
            payment_method=None, related_type='commission_record',
            related_id=relation.id, hairs_changed=None, status='success'))
        print(f"PROMO_V3 commission granted referrer_id={referrer.id} "
              f"referee_id={order.user_id} order_no={order.order_no} "
              f"source=¥{amount} commission=¥{commission} shop={is_shop}")
        return {'granted': True, 'amount': commission, 'referrer_id': referrer.id,
                'reason': 'granted'}

    def reverse_payment_commission(self, order_no, cumulative_refunded,
                                   refund_event_key):
        """PROMO_V3 退款扣回：按订单累计退款额的5%扣回已发佣金。

        在退款收尾事务内调用（不 commit）。累计口径防部分退款多次
        四舍五入漂移；event_key 唯一保证同一退款事件只扣一次。
        推广者余额可扣成负数（已提现时欠账，后续佣金先抵扣），
        负余额不能提现/抵扣。无佣金记录（无推广关系/免付单）直接跳过。
        """
        original = (CommissionRecord.query
                    .filter(CommissionRecord.order_no == order_no,
                            CommissionRecord.status == 'paid',
                            CommissionRecord.amount > 0)
                    .first())
        if not original:
            return {'reversed': False, 'amount': Decimal('0'), 'reason': 'no_commission'}
        if CommissionRecord.query.filter_by(event_key=refund_event_key).first():
            return {'reversed': False, 'amount': Decimal('0'), 'reason': 'already_reversed'}
        cumulative = self._money(cumulative_refunded)
        if cumulative <= 0:
            return {'reversed': False, 'amount': Decimal('0'), 'reason': 'zero'}
        target = min(self._money(cumulative * self.COMMISSION_RATE),
                     self._money(original.amount))
        already = db.session.query(
            db.func.coalesce(db.func.sum(CommissionRecord.amount), 0)).filter(
            CommissionRecord.order_no == order_no,
            CommissionRecord.status == 'reversed').scalar() or Decimal('0')
        already_reversed = -self._money(already)  # 存负数，取绝对值
        delta = target - already_reversed
        if delta <= 0:
            return {'reversed': False, 'amount': Decimal('0'), 'reason': 'nothing_to_reverse'}
        referrer = User.query.get(original.user_id)
        if not referrer:
            return {'reversed': False, 'amount': Decimal('0'), 'reason': 'invalid_referrer'}
        record = CommissionRecord(
            user_id=referrer.id, referee_id=original.referee_id,
            referral_id=original.referral_id, amount=-delta, status='reversed',
            reason=f"PROMO_V3 退款扣回佣金：订单{order_no}累计退款¥{cumulative}的5%",
            order_no=order_no, order_type=original.order_type,
            source_amount=cumulative, commission_rate=self.COMMISSION_RATE,
            event_key=refund_event_key)
        db.session.add(record)
        User.query.filter(User.id == referrer.id).update(
            {User.cash_balance: User.cash_balance - delta,
             User.total_referral_earnings: User.total_referral_earnings - delta},
            synchronize_session=False)
        from models import FinancialRecord
        db.session.add(FinancialRecord(
            user_id=referrer.id, record_type='commission', amount=-delta,
            description=f"PROMO_V3 退款扣回佣金 -¥{delta}（订单{order_no}）",
            payment_method=None, related_type='commission_record',
            related_id=original.referral_id, hairs_changed=None, status='success'))
        print(f"PROMO_V3 commission reversed referrer_id={referrer.id} "
              f"order_no={order_no} cumulative_refund=¥{cumulative} reversed=¥{delta}")
        return {'reversed': True, 'amount': delta, 'referrer_id': referrer.id,
                'reason': 'reversed'}

    def check_and_grant_commission(self, user_id):
        """旧素描佣金已下线（PROMO_V3）：保留方法名兼容旧调用，
        不再发放每2次素描0.03元；新佣金只走实付5%。"""
        return None

    def get_piggy_bank_stats(self, user_id):
        """
        获取存钱罐统计数据 + 佣金明细（带来源追溯）
        返回: {balance, local_consumption_unlocked, cash_withdrawal_unlocked, total_earnings, referral_count, commission_history}
        """
        user = User.query.get(user_id)
        if not user:
            return {"success": False, "error": "用户不存在"}

        balance = user.cash_balance or Decimal('0')
        threshold = self.threshold_for(user)
        unlocked = balance >= threshold

        # 获取佣金明细（带来源追溯）
        # PROMO_V3: 明细含退款扣回（负数），旧素描佣金存量一并可查
        commission_records = CommissionRecord.query.filter(
            CommissionRecord.user_id == user_id,
            CommissionRecord.status.in_(('paid', 'reversed'))
        ).order_by(CommissionRecord.created_at.desc()).all()

        commission_history = []
        for record in commission_records:
            # 查找被推广人信息
            referee = User.query.get(record.referee_id)
            commission_history.append({
                'amount': float(record.amount),
                'referee_id': record.referee_id,
                'referee_nickname': referee.nickname if referee else '未知用户',
                'reason': record.reason,
                'status': record.status,
                'order_no': getattr(record, 'order_no', None),
                'created_at': record.created_at.isoformat() if record.created_at else None
            })

        return {
            "success": True,
            "balance": float(balance),
            "local_consumption_unlocked": unlocked,
            "cash_withdrawal_unlocked": unlocked,
            "total_earnings": float(user.total_referral_earnings or Decimal('0')),
            "referral_count": user.referral_count or 0,
            "min_threshold": float(threshold),
            "is_barber_shop": bool(getattr(user, 'is_barber_shop', False)),
            "commission_rate": float(self.COMMISSION_RATE),
            "acquisition_hairs": self.ACQUISITION_HAIRS,
            "commission_history": commission_history  # 佣金明细（带来源追溯）
        }

    def consume_cash_for_hairs(self, user_id, amount):
        """MONEY_FIX_V2 现金兑换原子化：条件 UPDATE 一次扣现金+加发丝，
        并发兑换/提现共用同一余额条件，不能双花；记录同事务。"""
        user = User.query.get(user_id)
        if not user:
            return {"success": False, "error": "用户不存在"}
        try:
            amount = self._money(amount)
        except Exception:
            return {"success": False, "error": "请输入有效金额"}
        if amount <= 0:
            return {"success": False, "error": "请输入有效金额"}
        threshold = self.threshold_for(user)
        hairs_received = int(amount * self.EXCHANGE_RATE)
        if hairs_received <= 0:
            return {"success": False, "error": "金额太小"}
        try:
            updated = (User.query.filter(User.id == user_id,
                                         User.cash_balance >= amount,
                                         User.cash_balance >= threshold)
                       .update({User.cash_balance: User.cash_balance - amount,
                                User.comb_hairs: User.comb_hairs + hairs_received},
                               synchronize_session=False))
            if updated != 1:
                db.session.rollback()
                fresh = User.query.get(user_id)
                balance = fresh.cash_balance if fresh else Decimal('0')
                if balance < threshold:
                    return {"success": False,
                            "error": f"余额不足{threshold}元，无法使用此功能"}
                return {"success": False, "error": "余额不足或已被占用，请刷新后重试"}
            record = CashConsumptionRecord(
                user_id=user_id, cash_spent=amount,
                hairs_received=hairs_received,
                exchange_rate=f"1元={self.EXCHANGE_RATE}发丝")
            db.session.add(record)
            db.session.flush()
            from financial_service import FinancialService
            FinancialService.record_cash_consumption(
                user_id=user_id, cash_spent=float(amount),
                hairs_received=hairs_received, related_id=record.id,
                commit=False)
            db.session.commit()
            db.session.expire_all()
            fresh = User.query.get(user_id)
            print(f"MONEY_FIX_V2 cash exchange user_id={user_id} amount={amount} "
                  f"hairs={hairs_received}")
            return {"success": True, "cash_spent": float(amount),
                    "hairs_received": hairs_received,
                    "remaining_balance": float(fresh.cash_balance)}
        except Exception as e:
            db.session.rollback()
            return {"success": False, "error": str(e)}

    # ---------- MONEY_FIX_V2 提现打款与对账 ----------
    def _finalize_withdrawal_success(self, withdrawal, payment_no):
        claimed = (CashWithdrawalRecord.query
                   .filter(CashWithdrawalRecord.id == withdrawal.id,
                           CashWithdrawalRecord.status == 'processing')
                   .update({'status': 'success',
                            'wechat_payment_no': payment_no or '',
                            'processed_at': datetime.now()},
                           synchronize_session=False))
        if claimed != 1:
            db.session.rollback()
            return False
        from financial_service import FinancialService
        FinancialService.record_withdrawal(
            user_id=withdrawal.user_id, amount=float(withdrawal.amount),
            withdrawal_id=withdrawal.id, status='success', commit=False)
        db.session.commit()
        print(f"MONEY_FIX_V2 withdrawal success id={withdrawal.id}")
        return True

    def _finalize_withdrawal_failed(self, withdrawal, reason):
        """仅确定未打款时调用：抢占 processing->failed 后退回预扣。"""
        claimed = (CashWithdrawalRecord.query
                   .filter(CashWithdrawalRecord.id == withdrawal.id,
                           CashWithdrawalRecord.status == 'processing')
                   .update({'status': 'failed', 'fail_reason': str(reason)[:255],
                            'processed_at': datetime.now()},
                           synchronize_session=False))
        if claimed != 1:
            db.session.rollback()
            return False
        User.query.filter(User.id == withdrawal.user_id).update(
            {User.cash_balance: User.cash_balance + withdrawal.amount},
            synchronize_session=False)
        db.session.commit()
        print(f"MONEY_FIX_V2 withdrawal failed refunded id={withdrawal.id}")
        return True

    def reconcile_withdrawal(self, withdrawal_id):
        """对账 processing 提现：查微信单，成功收尾、确定失败退预扣、
        结果未知保持 processing 绝不退回（防双付）。管理员可反复调用。"""
        withdrawal = CashWithdrawalRecord.query.get(withdrawal_id)
        if not withdrawal:
            return {"success": False, "error": "提现记录不存在"}
        if withdrawal.status == 'success':
            return {"success": True, "status": "success", "already_processed": True}
        if withdrawal.status == 'failed':
            return {"success": True, "status": "failed", "already_processed": True}
        partner_trade_no = withdrawal.wechat_batch_no
        if not partner_trade_no:
            return {"success": False, "status": withdrawal.status,
                    "error": "缺少商户单号，需人工核对微信后台"}
        from wechat_pay import WeChatPayClient
        query = WeChatPayClient().query_transfer(partner_trade_no)
        if query.get('status') == 'SUCCESS':
            self._finalize_withdrawal_success(withdrawal, query.get('payment_no', ''))
            return {"success": True, "status": "success"}
        if query.get('status') == 'FAILED':
            self._finalize_withdrawal_failed(withdrawal, query.get('error', '微信付款失败'))
            return {"success": True, "status": "failed",
                    "error": query.get('error', '微信付款失败')}
        print(f"MONEY_FIX_V2 withdrawal reconcile unknown id={withdrawal.id} "
              f"partner_trade_no={partner_trade_no}")
        return {"success": False, "status": "processing",
                "error": "打款结果未知，已保持处理中，请稍后再次对账，勿重复提现"}

    def withdraw_cash(self, user_id, amount):
        """提现到微信零钱（MONEY_FIX_V2）。

        预扣与提现记录同事务；商户单号由记录ID派生并先落库；
        打款类修正为 WeChatPayClient（旧代码 import 不存在的 WeChatPay，
        提现永远失败）；结果未知查单对账，不直接退预扣。
        """
        user = User.query.get(user_id)
        if not user:
            return {"success": False, "error": "用户不存在"}
        if not user.openid:
            return {"success": False, "error": "请先绑定微信"}
        try:
            amount = self._money(amount)
        except Exception:
            return {"success": False, "error": "请输入有效金额"}
        if amount <= 0:
            return {"success": False, "error": "请输入有效金额"}
        threshold = self.threshold_for(user)
        balance = user.cash_balance or Decimal('0')
        if balance < threshold:
            return {"success": False, "error": f"余额不足{threshold}元，无法提现"}
        if balance < amount:
            return {"success": False, "error": f"余额不足，当前余额：{float(balance)}元"}
        if amount < Decimal('1.00'):
            return {"success": False, "error": "最低提现金额为1元"}

        # 预扣 + 记录同事务：任一失败整体回滚，不出现扣了没记录
        withdrawal = CashWithdrawalRecord(user_id=user_id, amount=amount,
                                          status='processing')
        db.session.add(withdrawal)
        db.session.flush()
        partner_trade_no = f"TX{withdrawal.id:020d}"
        withdrawal.wechat_batch_no = partner_trade_no
        updated = (User.query.filter(User.id == user_id,
                                     User.cash_balance >= amount,
                                     User.cash_balance >= threshold)
                   .update({User.cash_balance: User.cash_balance - amount},
                           synchronize_session=False))
        if updated != 1:
            db.session.rollback()
            return {"success": False, "error": "余额不足或已被占用，请刷新后重试"}
        db.session.commit()
        withdrawal_id = withdrawal.id
        openid = user.openid
        print(f"MONEY_FIX_V2 withdrawal reserved id={withdrawal_id} "
              f"partner_trade_no={partner_trade_no} amount={amount}")

        try:
            from wechat_pay import WeChatPayClient
            result = WeChatPayClient().enterprise_transfer(
                openid=openid, amount=float(amount),
                partner_trade_no=partner_trade_no,
                desc="发型迁移推广收益提现")
        except Exception as e:
            result = {'success': False, 'error': str(e), 'unknown': True}

        withdrawal = CashWithdrawalRecord.query.get(withdrawal_id)
        if result.get('success'):
            self._finalize_withdrawal_success(withdrawal, result.get('payment_no', ''))
            return {"success": True, "amount": float(amount), "status": "success",
                    "message": "提现成功，已到账微信零钱"}
        if not result.get('unknown'):
            self._finalize_withdrawal_failed(withdrawal, result.get('error', '提现失败'))
            return {"success": False, "error": result.get('error', '提现失败')}
        # 结果未知：立即查单对账一次，仍未知保持 processing 不退预扣
        reconciled = self.reconcile_withdrawal(withdrawal_id)
        if reconciled.get('status') == 'success':
            return {"success": True, "amount": float(amount), "status": "success",
                    "message": "提现成功，已到账微信零钱"}
        if reconciled.get('status') == 'failed':
            return {"success": False, "error": reconciled.get('error', '提现失败')}
        return {"success": False, "status": "processing",
                "error": "提现处理中，结果确认后自动到账或退回，请勿重复提现"}
