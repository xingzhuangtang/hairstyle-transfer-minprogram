#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
账户服务模块
处理注册赠送、余额不足引导、账户注销等功能
"""

from datetime import datetime, timedelta
from models import db, User, ConsumptionRecord, InsufficientReminder, GuestBonusRecord, UserBonusRecord, RechargeRecord
from config import get_config, GUEST_MODE_CONFIG


class AccountService:
    """账户服务"""

    def __init__(self):
        self.config = get_config()
        # 注册赠送头发丝数量（约 3 次 AI 生成）
        self.register_bonus_hairs = 264
        # 已取消余额不足自动赠送
        self.normal_user_bonus_hairs = 0
        # 已取消余额不足自动赠送
        self.vip_user_bonus_hairs = 0
        # 一年之内最多赠送次数（0 = 取消自动赠送）
        self.max_bonus_times_per_year = 0

        # 访客模式配置
        self.guest_initial_bonus = GUEST_MODE_CONFIG.get('initial_bonus', 176)
        self.guest_auto_renew_bonus = GUEST_MODE_CONFIG.get('auto_renew_bonus', 0)
        self.guest_max_bonus_per_year = GUEST_MODE_CONFIG.get('max_bonus_per_year', 1)

    def register_user(self, user, commit=True):
        """
        用户注册时自动赠送头发丝（梳子卡槽）

        PROMISE_FIX_V1:
        - 必须已绑定手机号完成注册才可领取，游客（未绑手机）直接拒绝
        - 条件 UPDATE 原子发放：只有 registered_bonus_used_count 为 0/NULL
          的那一次更新能成功，并发重复调用只有一个能领到
        - commit=False 时不提交，由调用方（绑手机流程）在同一事务内提交

        Args:
            user: User 对象
            commit: 是否在本方法内提交事务

        Returns:
            dict: {success, bonus_hairs} 或 {success: False, error, code}
        """
        try:
            # PROMISE_FIX_V1: 未绑手机 = 未完成注册（游客），不发注册赠送
            if not getattr(user, 'phone', None):
                print(f"PROMISE_FIX_V1 注册赠送拒绝(未绑手机): user_id={user.id}")
                return {
                    'success': False,
                    'code': 'NOT_REGISTERED',
                    'error': '请先绑定手机号完成注册，再领取注册赠送'
                }

            # PROMISE_FIX_V1: 原子发放。条件更新同时加余额和打标记，
            # 已领过（count>0）或并发已被领走时更新行数为 0，不重复发。
            from sqlalchemy import or_
            updated = User.query.filter(
                User.id == user.id,
                or_(
                    User.registered_bonus_used_count == 0,
                    User.registered_bonus_used_count.is_(None)
                )
            ).update({
                'comb_hairs': User.comb_hairs + self.register_bonus_hairs,
                'registered_bonus_used_count': 1,
                'last_registered_bonus_time': datetime.now()
            }, synchronize_session=False)

            if not updated:
                if commit:
                    db.session.rollback()
                print(f"PROMISE_FIX_V1 注册赠送拒绝(已领取): user_id={user.id}")
                return {
                    'success': False,
                    'code': 'ALREADY_CLAIMED',
                    'error': '注册赠送已领取，不可重复领取'
                }

            # 创建财务记录
            from models import FinancialRecord
            bonus_record = FinancialRecord(
                user_id=user.id,
                record_type='recharge',
                amount=0,
                description=f'新用户注册赠送 {self.register_bonus_hairs} 梳子发丝',
                payment_method='registration_bonus',
                related_id=user.id,
                related_type='user_registration',
                hairs_changed=self.register_bonus_hairs,
                status='success'
            )
            db.session.add(bonus_record)

            if commit:
                db.session.commit()
            else:
                db.session.flush()

            # 条件 UPDATE 绕过了 session 内对象，过期后重读保证余额最新
            db.session.expire(user)

            print(f"PROMISE_FIX_V1 注册赠送到账: user_id={user.id}, "
                  f"bonus={self.register_bonus_hairs}, comb_hairs={user.comb_hairs}")

            return {
                'success': True,
                'bonus_hairs': self.register_bonus_hairs
            }

        except Exception as e:
            if commit:
                db.session.rollback()
            print(f"❌ PROMISE_FIX_V1 用户注册赠送头发丝失败：{e}")
            return {
                'success': False,
                'error': str(e)
            }

    def check_and_add_bonus_for_insufficient(self, user):
        """OLD_COPY_FIX_V1: 余额不足自动赠送已下线，不再发放。"""
        return {
            'success': True,
            'bonus_added': False,
            'hairs': 0,
            'action': 'register' if getattr(user, 'user_type', None) == 'guest' else 'recharge',
            'code': 'NO_AUTO_RENEW',
            'message': '免费额度无续赠；游客完成新用户注册再送 264 根发丝，注册用户可充值或升级会员享会员专享价',
        }

    def deactivate_account(self, user):
        """
        注销账户

        Args:
            user: User 对象

        Returns:
            dict: {success, error}
        """
        try:
            # 检查是否已经有注销记录
            if user.is_deactivated:
                return {
                    'success': False,
                    'code': 'ACCOUNT_DEACTIVATED',
                    'error': '账户已注销'
                }

            # DEACTIVATE_FIX_V1: 开发者/实验账号禁止注销（函数内导入避免循环导入）
            from auth import is_developer, is_experiment_user
            if is_developer(user.id) or is_experiment_user(user.id):
                print(f"DEACTIVATE_FIX_V1 拒绝注销开发者/实验账号: user_id={user.id}")
                return {
                    'success': False,
                    'code': 'DEVELOPER_ACCOUNT_CANNOT_DEACTIVATE',
                    'error': '开发者/实验账号禁止注销'
                }

            # 记录注销前的余额
            final_scissor_hairs = user.scissor_hairs
            final_comb_hairs = user.comb_hairs
            final_total_hairs = user.get_total_hairs()
            final_total_recharge = float(user.total_recharge)

            # 标记账户为已注销
            user.is_deactivated = True
            user.deactivated_at = datetime.now()

            # 头发丝归零（剩余发丝作废）
            user.scissor_hairs = 0
            user.comb_hairs = 0

            # DEACTIVATE_FIX_V1: 匿名化个人信息（隐私承诺：删除或匿名化）
            user.phone = None
            user.nickname = None
            user.avatar_url = None
            user.unionid = None
            user.referral_code = None
            # openid 保留：用于 wechat_login 识别已注销并拦截重登，
            # 清掉会让同一微信重新注册成新账号绕过注销。
            user.cash_balance = 0
            user.member_level = 'normal'
            user.member_expire_at = None

            # HAIR_PREF_V1: 注销连带删发型偏好行；建表 DDL 未执行时
            # 用 savepoint 跳过并打日志，不阻断注销本身
            try:
                from models import UserHairstylePreference
                with db.session.begin_nested():
                    _pref_deleted = UserHairstylePreference.query.filter_by(
                        user_id=user.id).delete(synchronize_session=False)
                print(f"HAIR_PREF_V1 deactivate deleted prefs "
                      f"user_id={user.id} count={_pref_deleted}")
            except Exception as _pref_err:
                print(f"HAIR_PREF_V1 deactivate skip prefs "
                      f"user_id={user.id} error={_pref_err}")

            db.session.commit()

            print(f"DEACTIVATE_FIX_V1 ✅ 账户注销成功：user_id={user.id}, "
                  f"scissor={final_scissor_hairs}, comb={final_comb_hairs}, "
                  f"total={final_total_hairs}, recharge={final_total_recharge}")

            return {
                'success': True,
                'code': 'ACCOUNT_DEACTIVATED',
                'message': '账户已注销',
                'final_balance': {
                    'scissor_hairs': final_scissor_hairs,
                    'comb_hairs': final_comb_hairs,
                    'total_hairs': final_total_hairs,
                    'total_recharge': final_total_recharge
                }
            }

        except Exception as e:
            db.session.rollback()
            print(f"❌ 账户注销失败：{e}")
            return {
                'success': False,
                'error': str(e)
            }

    def _get_guest_bonus_count_this_year(self, user):
        """
        获取用户本年度已使用的游客赠送次数

        Args:
            user: User 对象

        Returns:
            int: 本年度已赠送次数
        """
        year_start = datetime(datetime.now().year, 1, 1)
        count = GuestBonusRecord.query.filter(
            GuestBonusRecord.user_id == user.id,
            GuestBonusRecord.bonus_added_at >= year_start,
            GuestBonusRecord.is_completed == True
        ).count()
        return count

    def grant_guest_initial_bonus(self, user):
        """
        授予游客首次免费额度（176 根梳子发丝，约 2 次 AI 生成）

        Args:
            user: 用户对象（guest 类型）

        Returns:
            dict: {'success': bool, 'hairs': int, 'message': str, 'error': str}
        """
        try:
            # 检查年度上限
            bonus_count = self._get_guest_bonus_count_this_year(user)
            if bonus_count >= self.guest_max_bonus_per_year:
                return {
                    'success': False,
                    'error': '本年度游客免费额度已用完',
                    'code': 'GUEST_BONUS_EXHAUSTED'
                }

            # 检查是否已赠送过
            if user.guest_bonus_used_count > 0:
                return {
                    'success': False,
                    'error': '已享受过游客首次赠送',
                    'code': 'ALREADY_GRANTED'
                }

            # 赠送游客首次免费发丝（176 根）
            user.comb_hairs += self.guest_initial_bonus
            user.guest_bonus_used_count = 1
            user.last_guest_bonus_time = datetime.now()

            # 创建赠送记录
            record = GuestBonusRecord(
                user_id=user.id,
                openid=user.openid,
                bonus_type='initial',
                hairs_added=self.guest_initial_bonus,
                trigger_reason='first_visit',
                reminded_at=datetime.now(),
                bonus_added_at=datetime.now(),
                is_completed=True
            )

            db.session.add(record)

            # 创建财务记录
            from models import FinancialRecord
            bonus_record = FinancialRecord(
                user_id=user.id,
                record_type='recharge',
                amount=0,
                description=f'游客首次赠送 {self.guest_initial_bonus} 梳子发丝',
                payment_method='guest_initial_bonus',
                related_id=user.id,
                related_type='guest_bonus',
                hairs_changed=self.guest_initial_bonus,
                status='success'
            )
            db.session.add(bonus_record)

            db.session.commit()

            print(f"✅ 游客首次赠送头发丝：user_id={user.id}, openid={user.openid}, "
                  f"bonus={self.guest_initial_bonus}")

            return {
                'success': True,
                'hairs': self.guest_initial_bonus,
                'message': f'游客体验金{self.guest_initial_bonus}根发丝已发放'
            }

        except Exception as e:
            db.session.rollback()
            print(f"❌ 游客首次赠送头发丝失败：{e}")
            return {
                'success': False,
                'error': str(e)
            }

    def handle_guest_insufficient_balance(self, user, cost):
        """OLD_COPY_FIX_V1: 游客余额不足只引导注册，不建续赠记录。"""
        if user.user_type != 'guest':
            return None  # 非游客，走普通用户流程
        return {
            'action': 'register',
            'message': f'游客免费额度已用完且无续赠，完成新用户注册，再送 3 次免费生成（{self.register_bonus_hairs}根发丝）',
            'code': 'GUEST_BONUS_EXHAUSTED',
        }

    def check_and_grant_guest_bonus(self, user):
        """OLD_COPY_FIX_V1: 游客续赠已下线，不再发放。"""
        return {
            'success': False,
            'bonus_added': False,
            'hairs': 0,
            'action': 'register',
            'code': 'NO_AUTO_RENEW',
            'error': '免费额度无续赠；完成新用户注册，再送 3 次免费生成（264 根发丝）',
            'message': '免费额度无续赠；完成新用户注册，再送 3 次免费生成（264 根发丝）',
        }

    def _get_registered_bonus_count_this_year(self, user):
        """
        获取用户本年度已使用的普通用户/会员赠送次数

        Args:
            user: User 对象

        Returns:
            int: 本年度已赠送次数
        """
        year_start = datetime(datetime.now().year, 1, 1)
        count = UserBonusRecord.query.filter(
            UserBonusRecord.user_id == user.id,
            UserBonusRecord.bonus_added_at >= year_start,
            UserBonusRecord.is_completed == True
        ).count()
        return count

    def handle_registered_insufficient_balance(self, user, cost):
        """OLD_COPY_FIX_V1: 普通用户/会员余额不足只引导充值/会员，
        不建续赠记录、不返回可领取时间。"""
        vip_upgrade_message = None
        if user.member_level == 'normal':
            vip_upgrade_message = '升级会员享会员专享价：素描/综合/一句话生成发型 46 发丝/次'
        return {
            'action': 'recharge',
            'message': '免费额度已用完且无续赠，充值 10 元约可生成 11 次，或升级会员享会员专享价',
            'vip_upgrade_message': vip_upgrade_message,
            'annual_limit_reached': True,
        }

    def check_and_grant_registered_bonus(self, user):
        """OLD_COPY_FIX_V1: 普通用户/会员续赠已下线，不再发放。"""
        return {
            'success': False,
            'bonus_added': False,
            'hairs': 0,
            'action': 'recharge',
            'code': 'NO_AUTO_RENEW',
            'error': '免费额度无续赠；可充值发丝，或升级会员享会员专享价',
            'message': '免费额度无续赠；可充值发丝，或升级会员享会员专享价',
        }
