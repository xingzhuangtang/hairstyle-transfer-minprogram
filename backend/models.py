#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数据库模型 + 认证服务
使用SQLAlchemy ORM
"""

import jwt
import requests
import time
import uuid
from datetime import datetime, timedelta
from functools import wraps
from flask import request, jsonify, g
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import Index, UniqueConstraint
from sqlalchemy.dialects.mysql import TINYINT as MYSQL_TINYINT
from config import get_config


db = SQLAlchemy()


# ==================== 数据库模型 ====================

class User(db.Model):
    """用户表"""
    __tablename__ = 'users'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    openid = db.Column(db.String(128), unique=True, nullable=True, comment='微信openid')
    unionid = db.Column(db.String(128), unique=True, nullable=True, comment='微信unionid')
    # PHONE_UNIQUE_V1: 一个手机号一个账号（模型 unique 声明不等于存量库已有唯一键，见下 SQL）
    phone = db.Column(db.String(20), unique=True, nullable=True, comment='手机号')
    device_id = db.Column(db.String(64), nullable=True, comment='主设备追踪ID（永不改变）')
    nickname = db.Column(db.String(100), nullable=True, comment='昵称')
    avatar_url = db.Column(db.String(500), nullable=True, comment='头像URL')
    member_level = db.Column(db.Enum('normal', 'premium', 'vip'), default='normal', comment='会员等级')
    member_expire_at = db.Column(db.DateTime, nullable=True, comment='会员到期时间')
    scissor_hairs = db.Column(db.Integer, default=0, comment='剪刀卡槽头发丝数量')
    comb_hairs = db.Column(db.Integer, default=0, comment='梳子卡槽头发丝数量')
    total_recharge = db.Column(db.Numeric(10, 2), default=0.00, comment='累计充值金额')
    total_consumed_hairs = db.Column(db.Integer, default=0, comment='累计消耗头发丝')
    user_type = db.Column(db.Enum('guest', 'registered'), default='registered', comment='用户类型')
    is_deactivated = db.Column(db.Boolean, default=False, comment='是否已注销')
    deactivated_at = db.Column(db.DateTime, nullable=True, comment='注销时间')
    # 推广返佣相关字段
    cash_balance = db.Column(db.Numeric(10, 2), default=0.00, comment='存钱罐余额(元)')
    total_referral_earnings = db.Column(db.Numeric(10, 2), default=0.00, comment='累计推广收益(元)')
    # SHARE_ATTR_V1: 推广码唯一（注销时置 None，MySQL 多 NULL 不冲突）。
    # 存量 MySQL 模型声明不会自动建约束，先查重复再执行（见 ReferralRelation 处 SQL）。
    referral_code = db.Column(db.String(32), unique=True, nullable=True, comment='用户专属推广码')
    # LOGIN_IDENTITY_V1 + PHONE_UNIQUE_V1: 存量库补唯一约束（模型声明
    # 不等于库里有，先查重复、人工核对处理重复行后再加；不要自动合并
    # 数据——合并已禁用，重复手机号靠特权解绑保留账号后给另一账号换号）。
    # uk_users_phone 是并发双绑的最后防线：没有它，行锁挡不住同号尚无行
    # 时的双写幻影，必须在清理重复后尽快补上。原查询/ALTER 如下：
    #   SELECT openid, COUNT(*) c FROM users WHERE openid IS NOT NULL
    #     GROUP BY openid HAVING c > 1;
    #   SELECT unionid, COUNT(*) c FROM users WHERE unionid IS NOT NULL
    #     GROUP BY unionid HAVING c > 1;
    #   SELECT phone, COUNT(*) c FROM users WHERE phone IS NOT NULL
    #     GROUP BY phone HAVING c > 1;
    #   SHOW INDEX FROM users WHERE Non_unique = 0;
    #   -- 上面三组都无重复、且对应唯一键不存在时才执行：
    #   ALTER TABLE users ADD UNIQUE KEY uk_users_openid (openid);
    #   ALTER TABLE users ADD UNIQUE KEY uk_users_unionid (unionid);
    #   ALTER TABLE users ADD UNIQUE KEY uk_users_phone (phone);
    referral_count = db.Column(db.Integer, default=0, comment='成功推广人数')
    # PROMO_V3: 理发师店家渠道标记，管理员开通；店家提现门槛100元，普通推广者10元。
    # 存量库必须先执行文末 DDL 再重启，否则 ORM 查询 users 新列会报错。
    is_barber_shop = db.Column(db.Boolean, default=False, comment='理发师店家渠道(PROMO_V3管理员开通)')
    barber_shop_since = db.Column(db.DateTime, nullable=True, comment='店家渠道开通时间')
    # 访客模式赠送追踪
    guest_bonus_used_count = db.Column(db.Integer, default=0, comment='游客免费额度使用次数')
    last_guest_bonus_time = db.Column(db.DateTime, nullable=True, comment='上次游客赠送时间')
    # 普通用户/会员赠送追踪
    registered_bonus_used_count = db.Column(db.Integer, default=0, comment='普通用户/会员免费额度使用次数')
    last_registered_bonus_time = db.Column(db.DateTime, nullable=True, comment='上次普通用户/会员赠送时间')
    # 退款权限（默认隐藏，管理员批准后显示）
    refund_enabled = db.Column(db.Boolean, default=False, comment='退款申请权限')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, comment='更新时间')

    # 索引
    __table_args__ = (
        Index('idx_openid', 'openid'),
        Index('idx_phone', 'phone'),
        Index('idx_device_id', 'device_id'),
        Index('idx_member_level', 'member_level'),
        Index('idx_is_deactivated', 'is_deactivated'),
        Index('idx_user_type', 'user_type'),
        {'comment': '用户表'}
    )

    def to_dict(self):
        """转换为字典"""
        from auth import is_admin, is_developer, is_experiment_user
        return {
            'id': self.id,
            'openid': self.openid,
            'unionid': self.unionid,
            'phone': self.phone,
            'device_id': self.device_id,
            'nickname': self.nickname,
            'avatar_url': self.avatar_url,
            'member_level': self.member_level,
            'member_expire_at': self.member_expire_at.isoformat() if self.member_expire_at else None,
            'scissor_hairs': self.scissor_hairs,
            'comb_hairs': self.comb_hairs,
            'total_hairs': self.scissor_hairs + self.comb_hairs,
            'total_recharge': float(self.total_recharge),
            'total_consumed_hairs': self.total_consumed_hairs,
            'user_type': self.user_type,
            'is_vip': self.is_vip(),
            'is_member_expired': self.is_member_expired(),
            'guest_bonus_used_count': self.guest_bonus_used_count,
            'last_guest_bonus_time': self.last_guest_bonus_time.isoformat() if self.last_guest_bonus_time else None,
            'registered_bonus_used_count': self.registered_bonus_used_count,
            'last_registered_bonus_time': self.last_registered_bonus_time.isoformat() if self.last_registered_bonus_time else None,
            # ACCOUNT_ISOLATION_V1: is_admin 只看 ADMIN_ACCOUNTS 白名单，
            # 不受开发者开关/APP_ENV 影响；传 self 使已注销账号三项皆 False
            'is_admin': is_admin(self),
            'is_developer': is_developer(self),
            'is_experiment': is_experiment_user(self),
            'experiment_mode': is_experiment_user(self),
            'cash_balance': float(self.cash_balance),
            'total_referral_earnings': float(self.total_referral_earnings),
            'referral_code': self.referral_code,
            'referral_count': self.referral_count,
            'is_barber_shop': bool(self.is_barber_shop),
            'barber_shop_since': self.barber_shop_since.isoformat() if self.barber_shop_since else None,
            'refund_enabled': self.refund_enabled
        }

    def is_vip(self):
        """是否为vip 会员"""
        return self.member_level == 'vip' and not self.is_member_expired()


    def is_premium(self):
        """是否为 premium 会员（陪跑会员）"""
        return self.is_vip()

    def is_member_expired(self):
        """会员是否已过期"""
        if self.member_level != 'vip':
            return True
        if not self.member_expire_at:
            return True
        return datetime.now() > self.member_expire_at

    def get_total_hairs(self):
        """获取总头发丝数量"""
        return self.scissor_hairs + self.comb_hairs

    def has_enough_hairs(self, required):
        """检查头发丝是否足够"""
        return self.get_total_hairs() >= required


class RechargeRecord(db.Model):
    """充值记录表"""
    __tablename__ = 'recharge_records'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='用户ID')
    order_no = db.Column(db.String(64), unique=True, nullable=False, comment='订单号')
    amount = db.Column(db.Numeric(10, 2), nullable=False, comment='充值金额')
    scissor_hairs = db.Column(db.Integer, nullable=False, comment='剪刀卡槽增加头发丝')
    comb_hairs = db.Column(db.Integer, nullable=False, comment='梳子卡槽增加头发丝')
    payment_method = db.Column(db.Enum('wechat', 'alipay', 'unionpay', 'wechat_virtual', 'developer', 'experiment'), nullable=False, comment='支付方式(developer/experiment=免付发货,不计收入)')
    payment_status = db.Column(db.Enum('pending', 'success', 'failed', 'refunded'), default='pending', comment='支付状态')
    transaction_id = db.Column(db.String(128), nullable=True, comment='第三方交易号')
    paid_at = db.Column(db.DateTime, nullable=True, comment='支付时间')
    refund_no = db.Column(db.String(64), nullable=True, comment='退款单号')
    refund_amount = db.Column(db.Numeric(10, 2), nullable=True, comment='退款金额')
    refunded_at = db.Column(db.DateTime, nullable=True, comment='退款时间')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')

    # 关联
    user = db.relationship('User', backref=db.backref('recharge_records', lazy=True))

    # 索引
    __table_args__ = (
        Index('idx_user_id', 'user_id'),
        Index('idx_order_no', 'order_no'),
        Index('idx_payment_status', 'payment_status'),
        {'comment': '充值记录表'}
    )

    def to_dict(self):
        """转换为字典"""
        return {
            'id': self.id,
            'user_id': self.user_id,
            'order_no': self.order_no,
            'amount': float(self.amount),
            'scissor_hairs': self.scissor_hairs,
            'comb_hairs': self.comb_hairs,
            'total_hairs': self.scissor_hairs + self.comb_hairs,
            'payment_method': self.payment_method,
            'payment_status': self.payment_status,
            'transaction_id': self.transaction_id,
            'paid_at': self.paid_at.isoformat() if self.paid_at else None,
            'created_at': self.created_at.isoformat()
        }


class MemberOrder(db.Model):
    """会员订单表"""
    __tablename__ = 'member_orders'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='用户ID')
    order_no = db.Column(db.String(64), unique=True, nullable=False, comment='订单号')
    member_level = db.Column(db.String(20), nullable=False, default='vip', comment='会员等级')
    amount = db.Column(db.Numeric(10, 2), nullable=False, comment='会员费用')
    bonus_hairs = db.Column(db.Integer, default=0, comment='赠送头发丝')
    payment_method = db.Column(db.Enum('wechat', 'alipay', 'unionpay', 'wechat_virtual', 'developer', 'experiment'), nullable=False, comment='支付方式(developer/experiment=免付发货,不计收入)')
    payment_status = db.Column(db.Enum('pending', 'success', 'failed', 'refunded'), default='pending', comment='支付状态')
    transaction_id = db.Column(db.String(128), nullable=True, comment='第三方交易号')
    paid_at = db.Column(db.DateTime, nullable=True, comment='支付时间')
    expire_at = db.Column(db.DateTime, nullable=True, comment='会员到期时间')
    refund_amount = db.Column(db.Numeric(10, 2), nullable=True, comment='退款金额')
    refunded_at = db.Column(db.DateTime, nullable=True, comment='退款时间')
    refund_days = db.Column(db.Integer, nullable=True, comment='退款天数(会员剩余天数)')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')

    # 关联
    user = db.relationship('User', backref=db.backref('member_orders', lazy=True))

    # 索引
    __table_args__ = (
        Index('idx_user_id', 'user_id'),
        Index('idx_order_no', 'order_no'),
        {'comment': '会员订单表'}
    )

    def to_dict(self):
        """转换为字典"""
        return {
            'id': self.id,
            'user_id': self.user_id,
            'order_no': self.order_no,
            'member_level': self.member_level,
            'amount': float(self.amount),
            'bonus_hairs': self.bonus_hairs,
            'payment_method': self.payment_method,
            'payment_status': self.payment_status,
            'transaction_id': self.transaction_id,
            'paid_at': self.paid_at.isoformat() if self.paid_at else None,
            'expire_at': self.expire_at.isoformat() if self.expire_at else None,
            'refund_amount': float(self.refund_amount) if self.refund_amount else None,
            'refunded_at': self.refunded_at.isoformat() if self.refunded_at else None,
            'refund_days': self.refund_days,
            'created_at': self.created_at.isoformat()
        }


class ConsumptionRecord(db.Model):
    """消费记录表"""
    __tablename__ = 'consumption_records'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='用户ID')
    task_id = db.Column(db.String(64), nullable=False, comment='任务ID')
    service_type = db.Column(db.Enum('hair_segment', 'face_merge', 'sketch', 'combined', 'fm_step', 'sk_step', 'drawing_video', 'drawing_video_creative', 'ai_hairstyle'), nullable=False, comment='服务类型')
    hairs_consumed = db.Column(db.Integer, nullable=False, comment='消耗头发丝数量')
    scissor_deducted = db.Column(db.Integer, default=0, comment='剪刀卡槽扣除')
    comb_deducted = db.Column(db.Integer, default=0, comment='梳子卡槽扣除')
    status = db.Column(db.Enum('success', 'failed'), default='success', comment='状态')
    result_url = db.Column(db.String(500), nullable=True, comment='结果图片URL')
    sketch_url = db.Column(db.String(500), nullable=True, comment='素描图片URL')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')

    # 关联
    user = db.relationship('User', backref=db.backref('consumption_records', lazy=True))

    # 索引
    # CHARGE_ATOMIC_V1: 同一用户同一任务同一服务只允许一条消费记录，
    # 扣费幂等靠它在并发下成立（task_id 本表为 NOT NULL，无 NULL 多行问题）。
    # 存量 MySQL 模型声明不会自动建约束，部署时先查/清重复再执行：
    #   SELECT user_id, task_id, service_type, COUNT(*) c FROM consumption_records
    #     GROUP BY user_id, task_id, service_type HAVING c > 1;
    #   -- 有重复先人工核对保留哪条（通常保留最早 success），删/改其余后再加约束
    #   ALTER TABLE consumption_records
    #     ADD UNIQUE KEY uq_consumption_user_task_service (user_id, task_id, service_type);
    __table_args__ = (
        UniqueConstraint('user_id', 'task_id', 'service_type',
                         name='uq_consumption_user_task_service'),
        Index('idx_user_id', 'user_id'),
        Index('idx_task_id', 'task_id'),
        Index('idx_created_at', 'created_at'),
        {'comment': '消费记录表'}
    )

    def to_dict(self):
        """转换为字典"""
        return {
            'id': self.id,
            'user_id': self.user_id,
            'task_id': self.task_id,
            'service_type': self.service_type,
            'hairs_consumed': self.hairs_consumed,
            'scissor_deducted': self.scissor_deducted,
            'comb_deducted': self.comb_deducted,
            'status': self.status,
            'result_url': self.result_url,
            'sketch_url': self.sketch_url,
            'created_at': self.created_at.isoformat()
        }


class HistoryRecord(db.Model):
    """历史记录表（仅vip 会员）"""
    __tablename__ = 'history_records'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='用户ID')
    task_id = db.Column(db.String(64), nullable=False, comment='任务ID')
    service_type = db.Column(db.Enum('hair_segment', 'face_merge', 'sketch', 'combined', 'fm_step', 'sk_step', 'drawing_video', 'drawing_video_creative', 'ai_hairstyle'), nullable=False, comment='服务类型')
    original_hair_url = db.Column(db.String(500), nullable=True, comment='原始发型图URL')
    customer_image_url = db.Column(db.String(500), nullable=True, comment='客户照片URL')
    result_url = db.Column(db.String(500), nullable=True, comment='结果图片URL')
    sketch_url = db.Column(db.String(500), nullable=True, comment='素描图片URL')
    model_version = db.Column(db.String(20), nullable=True, comment='模型版本')
    face_blend_ratio = db.Column(db.Numeric(3, 2), nullable=True, comment='脸型融合权重')
    expire_at = db.Column(db.DateTime, nullable=False, comment='过期时间（45天后自动删除）')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')

    # 关联
    user = db.relationship('User', backref=db.backref('history_records', lazy=True))

    # 索引
    __table_args__ = (
        Index('idx_user_id', 'user_id'),
        Index('idx_expire_at', 'expire_at'),
        Index('idx_task_id', 'task_id'),
        {'comment': '历史记录表'}
    )

    def to_dict(self):
        """转换为字典"""
        from datetime import datetime
        now = datetime.now()
        is_expired = self.expire_at < now if self.expire_at else False

        def rel(u):
            # HIST_IMG_V3: 存量地址含旧局域网IP，统一返回相对路径，前端拼当前 API_BASE_URL
            if u and '/static/' in u:
                return u[u.index('/static/'):]
            return u

        return {
            'id': self.id,
            'user_id': self.user_id,
            'task_id': self.task_id,
            'service_type': self.service_type,
            'original_hair_url': rel(self.original_hair_url),
            'customer_image_url': rel(self.customer_image_url),
            'result_url': rel(self.result_url),
            'result_image': rel(self.result_url),  # 前端兼容字段
            'sketch_url': rel(self.sketch_url),
            'model_version': self.model_version,
            'face_blend_ratio': float(self.face_blend_ratio) if self.face_blend_ratio else None,
            'expire_at': self.expire_at.isoformat(),
            'created_at': self.created_at.isoformat(),
            'is_expired': is_expired
        }


class DramaHistoryRecord(db.Model):
    """短剧视频历史记录表（所有用户可用）"""
    __tablename__ = 'drama_history_records'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='用户ID')
    task_id = db.Column(db.String(64), nullable=False, comment='任务ID')
    video_url = db.Column(db.String(500), nullable=False, comment='视频URL')
    source_image_url = db.Column(db.String(500), nullable=True, comment='源图片URL')
    template = db.Column(db.String(50), nullable=False, comment='短剧模板')
    template_name = db.Column(db.String(50), nullable=True, comment='模板名称')
    hairs_consumed = db.Column(db.Integer, default=0, comment='消耗发丝数量')
    expire_at = db.Column(db.DateTime, nullable=False, comment='过期时间（45天后自动删除）')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')

    # 关联
    user = db.relationship('User', backref=db.backref('drama_history_records', lazy=True))

    # 索引
    __table_args__ = (
        Index('idx_drama_user_id', 'user_id'),
        Index('idx_drama_expire_at', 'expire_at'),
        Index('idx_drama_task_id', 'task_id'),
        {'comment': '短剧视频历史记录表'}
    )

    def to_dict(self):
        """转换为字典"""
        from datetime import datetime
        now = datetime.now()
        is_expired = self.expire_at < now if self.expire_at else False

        return {
            'id': self.id,
            'user_id': self.user_id,
            'task_id': self.task_id,
            'video_url': self.video_url,
            'source_image_url': self.source_image_url,
            'template': self.template,
            'template_name': self.template_name,
            'hairs_consumed': self.hairs_consumed,
            'expire_at': self.expire_at.isoformat(),
            'created_at': self.created_at.isoformat(),
            'is_expired': is_expired
        }


class MemberReminder(db.Model):
    """会员到期提醒表"""
    __tablename__ = 'member_reminders'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='用户ID')
    member_expire_at = db.Column(db.DateTime, nullable=False, comment='会员到期时间')
    reminder_type = db.Column(db.Enum('15days', '7days', '1day'), nullable=False, comment='提醒类型')
    sent_at = db.Column(db.DateTime, default=datetime.now, comment='发送时间')
    status = db.Column(db.Enum('sent', 'failed'), default='sent', comment='状态')

    # 关联
    user = db.relationship('User', backref=db.backref('member_reminders', lazy=True))

    # 索引
    __table_args__ = (
        Index('idx_user_id', 'user_id'),
        Index('idx_member_expire_at', 'member_expire_at'),
        {'comment': '会员到期提醒表'}
    )

    def to_dict(self):
        """转换为字典"""
        return {
            'id': self.id,
            'user_id': self.user_id,
            'member_expire_at': self.member_expire_at.isoformat(),
            'reminder_type': self.reminder_type,
            'sent_at': self.sent_at.isoformat(),
            'status': self.status
        }


class InsufficientReminder(db.Model):
    """余额不足提醒表"""
    __tablename__ = 'insufficient_reminders'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='用户ID')
    reminded_at = db.Column(db.DateTime, default=datetime.now, comment='提醒时间')
    bonus_added = db.Column(db.Boolean, default=False, comment='是否已赠送')
    bonus_hairs = db.Column(db.Integer, default=0, comment='赠送头发丝数量')
    bonus_added_at = db.Column(db.DateTime, nullable=True, comment='赠送时间')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')

    # 关联
    user = db.relationship('User', backref=db.backref('insufficient_reminders', lazy=True))

    # 索引
    __table_args__ = (
        Index('idx_user_id', 'user_id'),
        Index('idx_reminded_at', 'reminded_at'),
        {'comment': '余额不足提醒表'}
    )

    def to_dict(self):
        """转换为字典"""
        return {
            'id': self.id,
            'user_id': self.user_id,
            'reminded_at': self.reminded_at.isoformat(),
            'bonus_added': self.bonus_added,
            'bonus_hairs': self.bonus_hairs,
            'bonus_added_at': self.bonus_added_at.isoformat() if self.bonus_added_at else None,
            'created_at': self.created_at.isoformat()
        }


class Device(db.Model):
    """设备管理表"""
    __tablename__ = 'devices'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='用户ID')
    device_id = db.Column(db.String(64), unique=True, nullable=False, comment='设备ID')
    device_name = db.Column(db.String(100), nullable=False, comment='设备名称')
    device_type = db.Column(db.String(20), nullable=True, comment='设备类型')
    is_primary = db.Column(db.Boolean, default=False, comment='是否主设备')
    bound_at = db.Column(db.DateTime, default=datetime.now, comment='绑定时间')
    last_active_at = db.Column(db.DateTime, default=datetime.now, comment='最后活跃时间')

    # 关联
    user = db.relationship('User', backref=db.backref('devices', lazy=True))

    # 索引
    __table_args__ = (
        Index('idx_user_id', 'user_id'),
        Index('idx_device_id', 'device_id'),
        {'comment': '设备管理表'}
    )

    def to_dict(self):
        """转换为字典"""
        return {
            'id': self.id,
            'user_id': self.user_id,
            'device_id': self.device_id,
            'device_name': self.device_name,
            'device_type': self.device_type,
            'is_primary': self.is_primary,
            'bound_at': self.bound_at.isoformat() if self.bound_at else None,
            'last_active_at': self.last_active_at.isoformat() if self.last_active_at else None
        }


class GuestBonusRecord(db.Model):
    """游客免费额度赠送记录表"""
    __tablename__ = 'guest_bonus_records'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='用户ID')
    openid = db.Column(db.String(128), nullable=False, comment='微信openid')
    bonus_type = db.Column(db.Enum('initial', 'auto_renew'), nullable=False, comment='赠送类型')
    hairs_added = db.Column(db.Integer, default=0, comment='赠送头发丝数量')
    trigger_reason = db.Column(db.String(50), default='insufficient_balance', comment='触发原因')
    reminded_at = db.Column(db.DateTime, nullable=False, comment='提醒时间')
    bonus_added_at = db.Column(db.DateTime, nullable=True, comment='赠送时间')
    next_check_time = db.Column(db.DateTime, nullable=True, comment='下次检查时间')
    is_completed = db.Column(db.Boolean, default=False, comment='是否已完成')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, comment='更新时间')

    # 关联
    user = db.relationship('User', backref=db.backref('guest_bonus_records', lazy=True))

    # 索引
    __table_args__ = (
        Index('idx_user_id', 'user_id'),
        Index('idx_openid', 'openid'),
        Index('idx_bonus_type', 'bonus_type'),
        Index('idx_is_completed', 'is_completed'),
        Index('idx_next_check_time', 'next_check_time'),
        {'comment': '游客免费额度赠送记录表'}
    )

    def to_dict(self):
        """转换为字典"""
        return {
            'id': self.id,
            'user_id': self.user_id,
            'openid': self.openid,
            'bonus_type': self.bonus_type,
            'hairs_added': self.hairs_added,
            'trigger_reason': self.trigger_reason,
            'reminded_at': self.reminded_at.isoformat() if self.reminded_at else None,
            'bonus_added_at': self.bonus_added_at.isoformat() if self.bonus_added_at else None,
            'next_check_time': self.next_check_time.isoformat() if self.next_check_time else None,
            'is_completed': self.is_completed,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class UserBonusRecord(db.Model):
    """普通用户/会员免费额度赠送记录表"""
    __tablename__ = 'user_bonus_records'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='用户ID')
    user_type_at_bonus = db.Column(db.Enum('normal', 'vip'), nullable=False, comment='赠送时用户类型')
    bonus_type = db.Column(db.Enum('auto_renew'), nullable=False, comment='赠送类型')
    hairs_added = db.Column(db.Integer, default=0, comment='赠送头发丝数量')
    reminded_at = db.Column(db.DateTime, nullable=False, comment='提醒时间')
    next_check_time = db.Column(db.DateTime, nullable=True, comment='下次检查时间')
    bonus_added_at = db.Column(db.DateTime, nullable=True, comment='赠送时间')
    is_completed = db.Column(db.Boolean, default=False, comment='是否已完成')
    has_consumption_before_bonus = db.Column(db.Boolean, default=False, comment='赠送前是否有消费')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, comment='更新时间')

    # 关联
    user = db.relationship('User', backref=db.backref('user_bonus_records', lazy=True))

    # 索引
    __table_args__ = (
        Index('idx_user_reminded', 'user_id', 'reminded_at'),
        Index('idx_next_check', 'next_check_time', 'is_completed'),
        {'comment': '普通用户/会员免费额度赠送记录表'}
    )

    def to_dict(self):
        """转换为字典"""
        return {
            'id': self.id,
            'user_id': self.user_id,
            'user_type_at_bonus': self.user_type_at_bonus,
            'bonus_type': self.bonus_type,
            'hairs_added': self.hairs_added,
            'reminded_at': self.reminded_at.isoformat() if self.reminded_at else None,
            'next_check_time': self.next_check_time.isoformat() if self.next_check_time else None,
            'bonus_added_at': self.bonus_added_at.isoformat() if self.bonus_added_at else None,
            'is_completed': self.is_completed,
            'has_consumption_before_bonus': self.has_consumption_before_bonus,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class Message(db.Model):
    """客户留言表"""
    __tablename__ = 'messages'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=True, comment='关联用户ID（如果已绑定）')
    name = db.Column(db.String(50), nullable=False, comment='用户姓名')
    phone = db.Column(db.String(20), nullable=False, comment='联系电话')
    content = db.Column(db.Text, nullable=False, comment='留言内容')
    status = db.Column(db.Enum('pending', 'processing', 'resolved'), default='pending', comment='处理状态')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')

    # 索引
    __table_args__ = (
        Index('idx_created_at', 'created_at'),
        Index('idx_user_id', 'user_id'),
        {'comment': '客户留言表'}
    )

    def to_dict(self):
        """转换为字典"""
        return {
            'id': self.id,
            'user_id': self.user_id,
            'name': self.name,
            'phone': self.phone,
            'content': self.content,
            'status': self.status,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class ChatMessage(db.Model):
    """实时聊天消息表"""
    __tablename__ = 'chat_messages'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='关联用户ID')
    sender_type = db.Column(db.Enum('user', 'admin'), nullable=False, comment='发送者类型')
    content = db.Column(db.Text, nullable=False, comment='消息内容')
    is_read = db.Column(db.Boolean, default=False, comment='是否已读（对admin消息而言）')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, comment='更新时间')

    # 索引
    __table_args__ = (
        Index('idx_user_created', 'user_id', 'created_at'),
        Index('idx_user_unread', 'user_id', 'sender_type', 'is_read'),
        {'comment': '实时聊天消息表'}
    )

    def to_dict(self):
        """转换为字典"""
        return {
            'id': self.id,
            'user_id': self.user_id,
            'sender_type': self.sender_type,
            'content': self.content,
            'is_read': self.is_read,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class ReferralRelation(db.Model):
    """推广关系表"""
    __tablename__ = 'referral_relations'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    referrer_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='推广人用户ID')
    referee_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='被推广人用户ID')
    scene = db.Column(db.String(128), nullable=False, comment='小程序码scene参数')
    status = db.Column(db.Enum('pending', 'active', 'rewarded'), default='pending', comment='状态')
    referee_registered_at = db.Column(db.DateTime, nullable=True, comment='被推广人注册时间')
    commission_paid_at = db.Column(db.DateTime, nullable=True, comment='佣金发放时间')
    # PROMO_V3 拉新奖励：仅绑定推广关系时尚未绑手机号的新客有资格，
    # 绑手机号注册时双方各得176发丝，granted_at 条件更新保证只发一次。
    acquisition_eligible = db.Column(db.Boolean, default=False, comment='拉新176发丝资格(绑定时未绑手机)')
    acquisition_reward_hairs = db.Column(db.Integer, default=0, comment='拉新奖励发丝(每人)')
    acquisition_reward_granted_at = db.Column(db.DateTime, nullable=True, comment='拉新奖励发放时间')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')

    # 关联
    referrer = db.relationship('User', foreign_keys=[referrer_id], backref=db.backref('referrals_made', lazy='dynamic'))
    referee = db.relationship('User', foreign_keys=[referee_id], backref=db.backref('referrals_received', lazy='dynamic'))

    # SHARE_ATTR_V1: 一个被推广人只能有一个上级，并发双绑靠唯一约束兜底
    # （migrate_referral_feature.py 建表时已有 uk_referee_id；若存量表是
    # create_all 建的则没有）。存量 MySQL 先确认/查重复再执行：
    #   SHOW INDEX FROM referral_relations WHERE Key_name = 'uk_referee_id';
    #   SELECT referee_id, COUNT(*) c FROM referral_relations
    #     GROUP BY referee_id HAVING c > 1;
    #   -- 有重复先人工核对保留最早一条，删其余后再加约束
    #   ALTER TABLE referral_relations ADD UNIQUE KEY uk_referee_id (referee_id);
    # 推广码同理（先查重复，注销置空的不算）：
    #   SELECT referral_code, COUNT(*) c FROM users
    #     WHERE referral_code IS NOT NULL
    #     GROUP BY referral_code HAVING c > 1;
    #   ALTER TABLE users ADD UNIQUE KEY uk_referral_code (referral_code);
    __table_args__ = (
        UniqueConstraint('referee_id', name='uk_referee_id'),
        Index('idx_referrer_id', 'referrer_id'),
        Index('idx_scene', 'scene'),
        Index('idx_status', 'status'),
        {'comment': '推广关系表'}
    )

    def to_dict(self):
        return {
            'id': self.id,
            'referrer_id': self.referrer_id,
            'referee_id': self.referee_id,
            'scene': self.scene,
            'status': self.status,
            'referee_registered_at': self.referee_registered_at.isoformat() if self.referee_registered_at else None,
            'commission_paid_at': self.commission_paid_at.isoformat() if self.commission_paid_at else None,
            'acquisition_eligible': bool(self.acquisition_eligible),
            'acquisition_reward_hairs': self.acquisition_reward_hairs or 0,
            'acquisition_reward_granted_at': self.acquisition_reward_granted_at.isoformat() if self.acquisition_reward_granted_at else None,
            'created_at': self.created_at.isoformat()
        }


class CommissionRecord(db.Model):
    """佣金记录表"""
    __tablename__ = 'commission_records'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='推广人用户ID')
    referee_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='好友用户ID')
    referral_id = db.Column(db.BigInteger, db.ForeignKey('referral_relations.id'), nullable=False, comment='推广关系ID')
    amount = db.Column(db.Numeric(10, 2), default=0, comment='佣金金额(元,退款扣回为负数)')
    reason = db.Column(db.String(255), default='promo_v3_payment', comment='佣金原因')
    status = db.Column(db.Enum('pending', 'paid', 'reversed'), default='paid', comment='状态(reversed=退款扣回)')
    # PROMO_V3: 实付5%佣金按订单幂等，退款扣回按退款事件幂等。
    order_no = db.Column(db.String(64), nullable=True, comment='来源订单号')
    order_type = db.Column(db.String(20), nullable=True, comment='recharge/member')
    source_amount = db.Column(db.Numeric(10, 2), nullable=True, comment='实付/退款金额基数')
    commission_rate = db.Column(db.Numeric(5, 4), nullable=True, comment='佣金比例')
    event_key = db.Column(db.String(128), unique=True, nullable=True, comment='幂等事件键')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')

    user = db.relationship('User', foreign_keys=[user_id], backref=db.backref('commission_records', lazy='dynamic'))

    __table_args__ = (
        UniqueConstraint('event_key', name='uk_commission_event_key'),
        Index('idx_user_id', 'user_id'),
        Index('idx_referral_id', 'referral_id'),
        Index('idx_commission_order_no', 'order_no'),
        {'comment': '佣金记录表'}
    )

    def to_dict(self):
        return {
            'id': self.id,
            'user_id': self.user_id,
            'referee_id': self.referee_id,
            'referral_id': self.referral_id,
            'amount': float(self.amount),
            'reason': self.reason,
            'status': self.status,
            'order_no': self.order_no,
            'order_type': self.order_type,
            'source_amount': float(self.source_amount) if self.source_amount is not None else None,
            'commission_rate': float(self.commission_rate) if self.commission_rate is not None else None,
            'created_at': self.created_at.isoformat()
        }


# PROMO_V3 存量库 DDL（必须先在数据库工具执行，再重启后端；新库 create_all 自动建）：
#   ALTER TABLE users ADD COLUMN is_barber_shop TINYINT(1) NOT NULL DEFAULT 0,
#     ADD COLUMN barber_shop_since DATETIME NULL;
#   ALTER TABLE referral_relations ADD COLUMN acquisition_eligible TINYINT(1) NOT NULL DEFAULT 0,
#     ADD COLUMN acquisition_reward_hairs INT NOT NULL DEFAULT 0,
#     ADD COLUMN acquisition_reward_granted_at DATETIME NULL;
#   ALTER TABLE commission_records MODIFY amount DECIMAL(10,2) NOT NULL DEFAULT 0,
#     MODIFY reason VARCHAR(255) NULL DEFAULT 'promo_v3_payment',
#     MODIFY status ENUM('pending','paid','reversed') DEFAULT 'paid',
#     ADD COLUMN order_no VARCHAR(64) NULL, ADD COLUMN order_type VARCHAR(20) NULL,
#     ADD COLUMN source_amount DECIMAL(10,2) NULL,
#     ADD COLUMN commission_rate DECIMAL(5,4) NULL,
#     ADD COLUMN event_key VARCHAR(128) NULL,
#     ADD UNIQUE KEY uk_commission_event_key (event_key),
#     ADD INDEX idx_commission_order_no (order_no);
# 旧素描佣金存量记录保留可查，event_key 为 NULL 不冲突；新规则不再产生旧佣金。

class CashWithdrawalRecord(db.Model):
    """提现记录表"""
    __tablename__ = 'cash_withdrawal_records'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    status = db.Column(db.Enum('pending', 'processing', 'success', 'failed'), default='pending')
    wechat_batch_no = db.Column(db.String(64), nullable=True, comment='微信批次号')
    wechat_payment_no = db.Column(db.String(64), nullable=True, comment='微信企业付款单号')
    fail_reason = db.Column(db.String(255), nullable=True, comment='失败原因')
    created_at = db.Column(db.DateTime, default=datetime.now)
    processed_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship('User', backref=db.backref('cash_withdrawal_records', lazy='dynamic'))

    __table_args__ = (
        Index('idx_user_id', 'user_id'),
        Index('idx_status', 'status'),
        {'comment': '提现记录表'}
    )

    def to_dict(self):
        return {
            'id': self.id,
            'user_id': self.user_id,
            'amount': float(self.amount),
            'status': self.status,
            'wechat_batch_no': self.wechat_batch_no,
            'wechat_payment_no': self.wechat_payment_no,
            'fail_reason': self.fail_reason,
            'created_at': self.created_at.isoformat(),
            'processed_at': self.processed_at.isoformat() if self.processed_at else None
        }


class CashConsumptionRecord(db.Model):
    """存钱罐本地消费记录表"""
    __tablename__ = 'cash_consumption_records'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False)
    cash_spent = db.Column(db.Numeric(10, 2), nullable=False)
    hairs_received = db.Column(db.Integer, nullable=False)
    exchange_rate = db.Column(db.String(50), nullable=True, comment='兑换比例描述')
    created_at = db.Column(db.DateTime, default=datetime.now)

    user = db.relationship('User', backref=db.backref('cash_consumption_records', lazy='dynamic'))

    __table_args__ = (
        Index('idx_user_id', 'user_id'),
        {'comment': '存钱罐本地消费记录表'}
    )

    def to_dict(self):
        return {
            'id': self.id,
            'user_id': self.user_id,
            'cash_spent': float(self.cash_spent),
            'hairs_received': self.hairs_received,
            'exchange_rate': self.exchange_rate,
            'created_at': self.created_at.isoformat()
        }


class RefundApplication(db.Model):
    """退款申请表"""
    __tablename__ = 'refund_applications'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='用户ID')
    applicant_name = db.Column(db.String(50), nullable=False, comment='申请人姓名')
    applicant_phone = db.Column(db.String(20), nullable=False, comment='申请人电话')
    applicant_wechat_id = db.Column(db.String(100), nullable=True, comment='申请人微信号')
    refund_type = db.Column(db.Enum('recharge', 'membership'), nullable=False, comment='退款类型')
    refund_amount = db.Column(db.Numeric(10, 2), nullable=False, comment='申请退款金额')
    reason = db.Column(db.Text, nullable=False, comment='退款原因')
    consumption_summary = db.Column(db.JSON, nullable=True, comment='消费使用情况摘要')
    suggestions = db.Column(db.Text, nullable=True, comment='对本项目的建议')
    # REFUND_FIX_V1: status 加 processing/failed/manual，新增订单绑定与实际退款字段。
    # 存量 MySQL 部署前必须先执行（未执行不要重启后端）：
    #   ALTER TABLE refund_applications
    #     MODIFY status ENUM('pending','approved','rejected','processing','failed','manual') DEFAULT 'pending',
    #     ADD COLUMN order_id BIGINT NULL COMMENT '绑定订单ID',
    #     ADD COLUMN order_no VARCHAR(64) NULL COMMENT '绑定订单号',
    #     ADD COLUMN actual_refund_amount DECIMAL(10,2) NULL COMMENT '实际退款金额',
    #     ADD COLUMN hairs_deducted INT DEFAULT 0 COMMENT '已扣回发丝',
    #     ADD COLUMN refund_no VARCHAR(64) NULL COMMENT '退款单号(申请ID派生)',
    #     ADD UNIQUE KEY uq_refund_no (refund_no),
    #     ADD INDEX idx_refund_order (order_id, refund_type);
    status = db.Column(db.Enum('pending', 'approved', 'rejected', 'processing', 'failed', 'manual'), default='pending', comment='审批状态')
    order_id = db.Column(db.BigInteger, nullable=True, comment='绑定订单ID')
    order_no = db.Column(db.String(64), nullable=True, comment='绑定订单号')
    actual_refund_amount = db.Column(db.Numeric(10, 2), nullable=True, comment='实际退款金额')
    hairs_deducted = db.Column(db.Integer, default=0, comment='已扣回发丝')
    refund_no = db.Column(db.String(64), unique=True, nullable=True, comment='退款单号(申请ID派生)')
    approved_by = db.Column(db.BigInteger, nullable=True, comment='审批人ID')
    approved_at = db.Column(db.DateTime, nullable=True, comment='审批时间')
    rejection_reason = db.Column(db.Text, nullable=True, comment='拒绝原因')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='申请时间')

    user = db.relationship('User', backref=db.backref('refund_applications', lazy=True))

    __table_args__ = (
        Index('idx_user_id', 'user_id'),
        Index('idx_status', 'status'),
        Index('idx_created_at', 'created_at'),
        {'comment': '退款申请表'}
    )

    def to_dict(self):
        return {
            'id': self.id,
            'user_id': self.user_id,
            'applicant_name': self.applicant_name,
            'applicant_phone': self.applicant_phone,
            'applicant_wechat_id': self.applicant_wechat_id,
            'refund_type': self.refund_type,
            'refund_amount': float(self.refund_amount),
            'reason': self.reason,
            'consumption_summary': self.consumption_summary,
            'suggestions': self.suggestions,
            'status': self.status,
            'order_id': self.order_id,
            'order_no': self.order_no,
            'actual_refund_amount': float(self.actual_refund_amount) if self.actual_refund_amount is not None else None,
            'hairs_deducted': self.hairs_deducted or 0,
            'refund_no': self.refund_no,
            'approved_by': self.approved_by,
            'approved_at': self.approved_at.isoformat() if self.approved_at else None,
            'rejection_reason': self.rejection_reason,
            'created_at': self.created_at.isoformat()
        }


class FinancialRecord(db.Model):
    """财务流水记录表"""
    __tablename__ = 'financial_records'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='用户ID')
    record_type = db.Column(db.Enum('recharge', 'member_purchase', 'refund', 'commission', 'withdrawal', 'cash_consumption'), nullable=False, comment='记录类型')
    amount = db.Column(db.Numeric(10, 2), nullable=False, comment='金额(元)，正数=收入，负数=支出')
    description = db.Column(db.String(255), nullable=False, comment='描述')
    payment_method = db.Column(db.String(50), nullable=True, comment='支付方式')
    related_id = db.Column(db.BigInteger, nullable=True, comment='关联记录ID')
    related_type = db.Column(db.String(50), nullable=True, comment='关联记录类型')
    hairs_changed = db.Column(db.Integer, nullable=True, comment='关联发丝变动数量')
    status = db.Column(db.Enum('success', 'pending', 'failed'), default='success', comment='状态')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')

    # 索引
    __table_args__ = (
        Index('idx_user_created', 'user_id', 'created_at'),
        Index('idx_user_type', 'user_id', 'record_type'),
        Index('idx_status', 'status'),
        {'comment': '财务流水记录表'}
    )

    def to_dict(self):
        """转换为字典"""
        return {
            'id': self.id,
            'user_id': self.user_id,
            'record_type': self.record_type,
            'amount': float(self.amount),
            'description': self.description,
            'payment_method': self.payment_method,
            'related_id': self.related_id,
            'related_type': self.related_type,
            'hairs_changed': self.hairs_changed,
            'status': self.status,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class UserHairstyleSuggestion(db.Model):
    """用户自定义发型推荐"""
    __tablename__ = 'user_hairstyle_suggestions'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='用户ID')
    name = db.Column(db.String(50), nullable=False, comment='发型名称')
    reference_image = db.Column(db.String(500), nullable=True, comment='参考图URL')
    sort_order = db.Column(db.Integer, default=0, comment='排序')
    overrides_default = db.Column(db.String(50), nullable=True, comment='覆盖的默认发型名称')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')

    user = db.relationship('User', backref=db.backref('hairstyle_suggestions', lazy='dynamic'))

    __table_args__ = (
        Index('idx_user_id', 'user_id'),
        Index('idx_overrides_default', 'overrides_default'),
        {'comment': '用户自定义发型推荐'}
    )

    def to_dict(self):
        return {
            'id': self.id,
            'user_id': self.user_id,
            'name': self.name,
            'reference_image': self.reference_image,
            'sort_order': self.sort_order,
            'overrides_default': self.overrides_default,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class UserHairstylePreference(db.Model):
    """HAIR_PREF_V1: 用户发型偏好（置顶 + 自定义图标）

    hairstyle_id 格式 lib:<发型名>（前端发型库按名标识）；
    pin_order 1-5 表示置顶顺序，NULL 表示仅自定义图标、未置顶。
    存量 MySQL 模型声明不会自动建表，须人工执行建表 DDL 后接口才可用：
      CREATE TABLE IF NOT EXISTS user_hairstyle_preferences (
        id BIGINT NOT NULL AUTO_INCREMENT,
        user_id BIGINT NOT NULL COMMENT '用户ID',
        hairstyle_id VARCHAR(64) NOT NULL COMMENT 'lib:<发型名>',
        pin_order TINYINT NULL COMMENT '1-5置顶，NULL仅图标',
        custom_icon_url VARCHAR(500) NULL COMMENT '自定义图标URL',
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
          ON UPDATE CURRENT_TIMESTAMP,
        PRIMARY KEY (id),
        UNIQUE KEY uk_uhp_user_hairstyle (user_id, hairstyle_id),
        UNIQUE KEY uk_uhp_user_pin (user_id, pin_order),
        KEY idx_uhp_user_id (user_id)
      ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='用户发型偏好';
    """
    __tablename__ = 'user_hairstyle_preferences'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey('users.id'), nullable=False, comment='用户ID')
    hairstyle_id = db.Column(db.String(64), nullable=False, comment='lib:<发型名>')
    # MySQL 落 TINYINT，其他方言（如本地 sqlite 调试）回退 SMALLINT
    pin_order = db.Column(
        db.SmallInteger().with_variant(MYSQL_TINYINT, 'mysql'),
        nullable=True, comment='1-5置顶，NULL仅图标')
    custom_icon_url = db.Column(db.String(500), nullable=True, comment='自定义图标URL')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, comment='更新时间')

    user = db.relationship('User', backref=db.backref('hairstyle_preferences', lazy='dynamic'))

    __table_args__ = (
        UniqueConstraint('user_id', 'hairstyle_id', name='uk_uhp_user_hairstyle'),
        UniqueConstraint('user_id', 'pin_order', name='uk_uhp_user_pin'),
        Index('idx_uhp_user_id', 'user_id'),
        {'comment': '用户发型偏好'}
    )

    def to_dict(self):
        return {
            'id': self.id,
            'user_id': self.user_id,
            'hairstyle_id': self.hairstyle_id,
            'pin_order': self.pin_order,
            'custom_icon_url': self.custom_icon_url,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


# ==================== 认证服务 ====================
# DEACTIVATE_FIX_V1: 以下 AuthService/login_required/developer_required 为死代码，
# 现行实现以 auth.py 为准；仍同步注销拦截，防止被误 import 后绕过。
# ACCOUNT_ISOLATION_V1: 死代码同步 is_admin/admin_required、get_current_user
# 注销收口（返回 None + g 标记）；本文件无手机号登录通道。

class AuthService:
    """认证服务"""

    def __init__(self):
        self.config = get_config()
        self.jwt_secret_key = self.config.JWT_SECRET_KEY
        self.jwt_access_token_expires = self.config.JWT_ACCESS_TOKEN_EXPIRES

    def generate_token(self, user_id):
        """生成 JWT Token"""
        payload = {
            "user_id": user_id,
            "exp": datetime.utcnow() + timedelta(seconds=self.jwt_access_token_expires),
            "iat": datetime.utcnow(),
        }
        token = jwt.encode(payload, self.jwt_secret_key, algorithm="HS256")
        return token

    def decode_token(self, token):
        """解码 JWT Token"""
        try:
            payload = jwt.decode(token, self.jwt_secret_key, algorithms=["HS256"])
            return payload
        except jwt.ExpiredSignatureError:
            return None
        except jwt.InvalidTokenError:
            return None

    def get_current_user(self):
        """获取当前登录用户（ACCOUNT_ISOLATION_V1 死代码同步 auth.py 口径）。

        已注销返回 None 并置 g.account_deactivated/g.deactivated_user_id，
        装饰器凭标记回 403 ACCOUNT_DEACTIVATED。
        """
        try:
            g.account_deactivated = False
            g.deactivated_user_id = None
        except Exception:
            pass
        token = request.headers.get("Authorization", "").replace("Bearer ", "")
        if not token:
            return None

        payload = self.decode_token(token)
        if not payload:
            return None

        user_id = payload.get("user_id")
        if not user_id:
            return None

        user = User.query.get(user_id)
        if user is not None and getattr(user, "is_deactivated", False):
            try:
                g.account_deactivated = True
                g.deactivated_user_id = user.id
            except Exception:
                pass
            print(f"ACCOUNT_ISOLATION_V1 models死代码 get_current_user 注销收口: user_id={user.id}")
            return None
        return user

    def wechat_login(self, code, device_info=None, nickname=None, avatar_url=None):
        """微信登录（支持游客模式、普通用户模式、会员模式）"""
        config = get_config()

        # 调用微信API获取openid
        if config.WECHAT_APP_ID and config.WECHAT_APP_SECRET:
            url = (
                f"https://api.weixin.qq.com/sns/jscode2session"
                f"?appid={config.WECHAT_APP_ID}"
                f"&secret={config.WECHAT_APP_SECRET}"
                f"&js_code={code}"
                f"&grant_type=authorization_code"
            )
            resp = requests.get(url, timeout=10)
            wx_data = resp.json()

            if "errcode" in wx_data and wx_data["errcode"] != 0:
                return None, {"error": "微信登录失败", "code": 4001}

            openid = wx_data.get("openid")
            unionid = wx_data.get("unionid")
        else:
            # 开发模式：使用测试openid
            openid = f"test_openid_{code}"
            unionid = None

        # LOGIN_IDENTITY_V1: 死代码同步查找顺序 openid -> unionid
        user = User.query.filter_by(openid=openid).first()
        login_reason = "openid_hit" if user else None
        if not user and unionid:
            user = User.query.filter_by(unionid=unionid).first()
            if user:
                user.openid = openid
                login_reason = "unionid_hit"
        print(f"LOGIN_IDENTITY_V1 login_reason={login_reason or 'new_guest'} "
              f"user_id={getattr(user, 'id', None)}")

        # DEACTIVATE_FIX_V1: 死代码同步拦截已注销重登
        if user and user.is_deactivated:
            print(f"DEACTIVATE_FIX_V1 models死代码拦截已注销: user_id={user.id}")
            return None, {"error": "该账号已注销，原余额和历史记录无法恢复。如需帮助请联系客服。",
                          "code": "ACCOUNT_DEACTIVATED"}

        if user:
            # 老用户
            is_new_user = False
            # 更新昵称和头像（如果前端传来）
            if nickname:
                user.nickname = nickname
            if avatar_url:
                user.avatar_url = avatar_url
            db.session.commit()
        else:
            # 新用户：注册（赠送1000头发丝）
            is_new_user = True
            user = register_user(
                openid=openid,
                unionid=unionid,
                nickname=nickname,
                avatar_url=avatar_url,
            )

        # 生成token
        token = self.generate_token(user.id)

        # 更新设备信息
        if device_info:
            self._update_device(user.id, device_info)

        return user, {
            "token": token,
            "user": user.to_dict(),
            "is_new_user": is_new_user,
        }

    def _update_device(self, user_id, device_info):
        """更新设备信息"""
        device_id = device_info.get("device_id")
        if not device_id:
            return

        device = Device.query.filter_by(device_id=device_id).first()
        if device:
            device.last_active_at = datetime.now()
            device.user_id = user_id
        else:
            device = Device(
                user_id=user_id,
                device_id=device_id,
                device_name=device_info.get("device_name", "Unknown"),
                device_type=device_info.get("device_type", "unknown"),
                is_primary=False,
            )
            db.session.add(device)

        db.session.commit()


def login_required(f):
    """登录验证装饰器"""

    @wraps(f)
    def decorated_function(*args, **kwargs):
        auth_service = AuthService()
        user = auth_service.get_current_user()

        if not user:
            # ACCOUNT_ISOLATION_V1: 注销 token 403，普通未登录 401
            if current_account_deactivated():
                return account_deactivated_response()
            return jsonify({"error": "未登录或登录已过期", "code": 401}), 401

        g.current_user = user
        return f(*args, **kwargs)

    return decorated_function


def register_user(openid=None, unionid=None, phone=None, nickname=None, avatar_url=None):
    """注册新用户（赠送1000头发丝）

    PHONE_UNIQUE_V1 死代码同步：phone 已被占用（含多行）直接抛错，
    不建第二个同号账号、不合并。现行绑手机逻辑在 auth.py
    _bind_phone_unique / unbind_phone，此处勿新增绑号/合并/解绑逻辑。
    """
    from config import INITIAL_BONUS_HAIR_COUNT
    from sqlalchemy.exc import IntegrityError

    if phone:
        phone_users = User.query.filter_by(phone=phone).all()
        if phone_users:
            print(f"PHONE_UNIQUE_V1 models死代码拒绝重复手机号建号 count={len(phone_users)}")
            raise ValueError("PHONE_ALREADY_BOUND: 该手机号已绑定其他账号")

    user = User(
        openid=openid,
        unionid=unionid,
        phone=phone,
        nickname=nickname,
        avatar_url=avatar_url,
        scissor_hairs=INITIAL_BONUS_HAIR_COUNT,
        comb_hairs=0,
    )
    db.session.add(user)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        print("PHONE_UNIQUE_V1 models死代码建号唯一键冲突")
        raise ValueError("PHONE_ALREADY_BOUND: 该手机号已绑定其他账号")
    return user


def grant_guest_initial_bonus(user_id, hairs=176):
    """赠送游客初始头发丝（用于首次进入）"""
    user = User.query.get(user_id)
    if not user:
        return False

    user.comb_hairs += hairs
    db.session.commit()
    return True


# ==================== 管理员 / 开发者权限 ====================
# ACCOUNT_ISOLATION_V1 死代码同步：口径与 auth.py 一致，现行请 import auth。

def current_account_deactivated():
    """本次请求 token 对应账号是否已注销（get_current_user 置的 g 标记）。"""
    try:
        return bool(g.get("account_deactivated"))
    except Exception:
        return False


def account_deactivated_response():
    return jsonify({"error": "账号已注销", "code": "ACCOUNT_DEACTIVATED"}), 403


def _resolve_user_id(user_or_id):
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
    """管理员：只看 ADMIN_ACCOUNTS 白名单，不受开发者开关/APP_ENV 影响。"""
    from config import ADMIN_ACCOUNTS
    if not ADMIN_ACCOUNTS:
        return False
    user_id, deactivated = _resolve_user_id(user_or_id)
    if user_id is None or deactivated:
        return False
    return user_id in ADMIN_ACCOUNTS


def admin_required(f):
    """管理员装饰器：非管理员（含未登录）404，注销 token 403。"""

    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = AuthService().get_current_user()
        if not user:
            if current_account_deactivated():
                return account_deactivated_response()
            return jsonify({"error": "Not Found", "code": 404}), 404
        if not is_admin(user):
            return jsonify({"error": "Not Found", "code": 404}), 404
        g.current_user = user
        return f(*args, **kwargs)

    return decorated_function


def is_developer_mode_enabled():
    """判断开发者模式是否已启用"""
    from config import DEVELOPER_MODE_ENABLED
    return DEVELOPER_MODE_ENABLED


def is_developer(user_id=None):
    """判断是否为开发者测试账号（有效开关+名单；接受 user 对象/id/None）。"""
    from config import DEVELOPER_ACCOUNTS

    if not is_developer_mode_enabled():
        return False

    if not DEVELOPER_ACCOUNTS:
        return False

    resolved_id, deactivated = _resolve_user_id(user_id)
    if resolved_id is None or deactivated:
        return False
    return resolved_id in DEVELOPER_ACCOUNTS


def developer_required(f):
    """开发者权限装饰器"""

    @wraps(f)
    def decorated_function(*args, **kwargs):
        auth_service = AuthService()
        user = auth_service.get_current_user()

        if not user:
            if current_account_deactivated():
                return account_deactivated_response()
            return jsonify({"error": "未登录或登录已过期", "code": 401}), 401

        if not is_developer(user.id):
            return jsonify({"error": "此功能仅限开发者账号使用", "code": 403}), 403

        g.current_user = user
        return f(*args, **kwargs)

    return decorated_function


# 实验账号权限（EXPERIMENT_V1，与 auth.py 同口径）
def is_experiment_mode_enabled():
    from config import EXPERIMENT_MODE_ENABLED
    return EXPERIMENT_MODE_ENABLED


def is_experiment_user(user_id=None):
    from config import EXPERIMENT_USER_IDS
    if not is_experiment_mode_enabled() or not EXPERIMENT_USER_IDS:
        return False
    resolved_id, deactivated = _resolve_user_id(user_id)
    if resolved_id is None or deactivated:
        return False
    return resolved_id in EXPERIMENT_USER_IDS


class Announcement(db.Model):
    """ANNOUNCE_V1: 系统公告（管理员发布，客户首页/公告页可见）

    存量 MySQL 须人工执行建表 DDL 后接口才可用（未建表时客户接口返回空列表）：
      CREATE TABLE IF NOT EXISTS announcements (
        id BIGINT NOT NULL AUTO_INCREMENT,
        title VARCHAR(200) NOT NULL,
        content TEXT NOT NULL,
        title_en VARCHAR(200) NULL,
        content_en TEXT NULL,
        is_pinned TINYINT(1) NOT NULL DEFAULT 0,
        is_active TINYINT(1) NOT NULL DEFAULT 1,
        starts_at DATETIME NULL,
        expires_at DATETIME NULL,
        created_by BIGINT NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        PRIMARY KEY (id),
        KEY idx_announce_active (is_active, is_pinned, created_at)
      ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='系统公告';
      CREATE TABLE IF NOT EXISTS announcement_reads (
        id BIGINT NOT NULL AUTO_INCREMENT,
        user_id BIGINT NOT NULL,
        announcement_id BIGINT NOT NULL,
        read_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (id),
        UNIQUE KEY uk_announce_read (user_id, announcement_id),
        KEY idx_announce_read_user (user_id)
      ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='公告已读';
    """
    __tablename__ = 'announcements'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    title = db.Column(db.String(200), nullable=False)
    content = db.Column(db.Text, nullable=False)
    title_en = db.Column(db.String(200), nullable=True)
    content_en = db.Column(db.Text, nullable=True)
    is_pinned = db.Column(db.Boolean, default=False)
    is_active = db.Column(db.Boolean, default=True)
    starts_at = db.Column(db.DateTime, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=True)
    created_by = db.Column(db.BigInteger, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    def to_dict(self, is_read=False):
        return {
            'id': self.id, 'title': self.title, 'content': self.content,
            'title_en': self.title_en, 'content_en': self.content_en,
            'is_pinned': bool(self.is_pinned), 'is_active': bool(self.is_active),
            'is_read': bool(is_read),
            'starts_at': self.starts_at.isoformat() if self.starts_at else None,
            'expires_at': self.expires_at.isoformat() if self.expires_at else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class AnnouncementRead(db.Model):
    """ANNOUNCE_V1: 公告已读记录"""
    __tablename__ = 'announcement_reads'

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(db.BigInteger, nullable=False)
    announcement_id = db.Column(db.BigInteger, nullable=False)
    read_at = db.Column(db.DateTime, default=datetime.now)


class GenerationResultCache(db.Model):
    """RESULT_CACHE_V1: 生成结果缓存库（一句话/迁移/提取/素描/
    手绘视频/发型立体展示）。

    相同输入（按用户隔离，cache_key 含 user_id 与输入指纹）命中给
    旧结果、不调上游 API，扣费仍走 consume_hairs/bundle 正常扣；
    前端传 force_regenerate=true 绕过并覆盖。短剧主角/素描短剧
    （随机剧情）不进本表；扫描/TTS 已自带缓存且免费。
    表由 result_cache 首次使用时 __table__.create(checkfirst=True)
    自建，无需人工 DDL；自建失败 fail-open 当未命中，不挡生成。
    存量库等价 DDL（仅供核对，不必手工执行）：
      CREATE TABLE IF NOT EXISTS generation_result_cache (
        cache_key VARCHAR(64) NOT NULL,
        user_id BIGINT NOT NULL,
        service_type VARCHAR(32) NOT NULL,
        result_url VARCHAR(500) NOT NULL,
        sketch_url VARCHAR(500) NULL,
        extra_json TEXT NULL,
        hit_count INT NOT NULL DEFAULT 0,
        last_hit_at DATETIME NULL,
        created_at DATETIME NULL,
        updated_at DATETIME NULL,
        PRIMARY KEY (cache_key),
        KEY idx_grc_user_service (user_id, service_type)
      ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='生成图结果缓存';
    """
    __tablename__ = 'generation_result_cache'

    cache_key = db.Column(db.String(64), primary_key=True, comment='输入指纹key(含user_id)')
    user_id = db.Column(db.BigInteger, nullable=False, comment='用户ID(按用户隔离)')
    service_type = db.Column(db.String(32), nullable=False, comment='ai_hairstyle/face_merge/combined/hair_segment')
    result_url = db.Column(db.String(500), nullable=False, comment='结果图URL')
    sketch_url = db.Column(db.String(500), nullable=True, comment='素描图URL(combined)')
    extra_json = db.Column(db.Text, nullable=True, comment='响应附加信息JSON')
    hit_count = db.Column(db.Integer, default=0, nullable=False, comment='命中次数')
    last_hit_at = db.Column(db.DateTime, nullable=True, comment='最近命中时间')
    created_at = db.Column(db.DateTime, default=datetime.now, comment='创建时间')
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, comment='更新时间')

    __table_args__ = (
        Index('idx_grc_user_service', 'user_id', 'service_type'),
        {'comment': '生成图结果缓存'}
    )
