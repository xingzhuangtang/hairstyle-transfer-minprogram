#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
退款业务服务 REFUND_FIX_V1

安全口径（2026-12-22 退款修复）：
- 审批只能由管理员 POST 接口显式 action=approve/reject 触发，旧 GET 链接不再执行。
- 申请必须绑定真实订单（order_id 指定或服务端绑定最近一笔可退订单），
  可退额 = min(申请额, 订单实付 - 已退累计) 再按已消耗发丝折算扣减，
  会员封顶订单实付且 <=99 元、剩余天数封顶 365。
- 通道分流：普通 wechat 走 APIv3（total=原订单总额）；wechat_virtual /
  alipay / unionpay / MANUAL_FIX 手动单无自动退款通道，申请置 manual 转人工，
  不假装成功；developer/experiment/0 元订单直接拒绝。
- 执行顺序：原子抢占 processing -> 先扣回发丝/取消会员并落快照 -> 调微信退款
  -> 成功收尾；微信失败回滚扣回并置 failed（可重试审批）。
- refund_no 由申请 id 派生落库，重复审批幂等。

依赖 ALTER（refund_applications 新增 order_id/order_no/actual_refund_amount/
hairs_deducted/refund_no，status 枚举加 processing/failed/manual），
见 models.RefundApplication 注释。未执行 ALTER 前不要重启后端。
"""

import hmac
import hashlib
import base64
import time
import logging
import math
from datetime import datetime

from app import db
from config import get_config

logger = logging.getLogger('refund')

# 无自动退款通道、需人工处理的支付方式
MANUAL_PAYMENT_METHODS = ('wechat_virtual', 'alipay', 'unionpay')
# 免付/测试订单，禁止进退款链
BLOCKED_PAYMENT_METHODS = ('developer', 'experiment')
HAIR_CASH_RATE = 0.01  # 0.01 元/发丝（既有口径，不改定价）
MEMBER_PRICE_CAP = 99.0
MEMBER_DAYS_CAP = 365


def _floor_cent(amount):
    return math.floor(float(amount) * 100 + 1e-9) / 100.0


class RefundService:
    """退款业务服务"""

    def __init__(self):
        self.config = get_config()

    # ---------- 旧审批 token（保留兼容，REFUND_FIX_V1 后不再用于执行审批） ----------
    @staticmethod
    def generate_approval_token(application_id):
        config = get_config()
        secret_key = config.JWT_SECRET_KEY
        timestamp = str(int(time.time()))
        message = f"{application_id}:{timestamp}"
        signature = hmac.new(
            secret_key.encode('utf-8'), message.encode('utf-8'), hashlib.sha256
        ).hexdigest()
        raw = f"{application_id}:{timestamp}:{signature}"
        return base64.urlsafe_b64encode(raw.encode()).decode()

    @staticmethod
    def verify_approval_token(token, max_age=86400):
        try:
            config = get_config()
            secret_key = config.JWT_SECRET_KEY
            raw = base64.urlsafe_b64decode(token.encode()).decode()
            parts = raw.split(':')
            if len(parts) != 3:
                return None, 'Invalid token format'
            application_id, timestamp, signature = parts
            if int(time.time()) - int(timestamp) > max_age:
                return None, 'Token expired'
            message = f"{application_id}:{timestamp}"
            expected = hmac.new(
                secret_key.encode('utf-8'), message.encode('utf-8'), hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(signature, expected):
                return None, 'Invalid signature'
            return int(application_id), None
        except Exception as e:
            return None, f'Token decode failed: {str(e)}'

    # ---------- 订单绑定与核算 ----------
    @staticmethod
    def already_refunded_amount(order, refund_type, exclude_application_id=None):
        """该订单已退累计（approved/processing 申请的实际退款额之和，
        订单已标 refunded 且无申请记录时用订单 refund_amount 兜底）。"""
        from models import RefundApplication
        query = db.session.query(
            db.func.coalesce(db.func.sum(RefundApplication.actual_refund_amount), 0)
        ).filter(
            RefundApplication.order_id == order.id,
            RefundApplication.refund_type == refund_type,
            RefundApplication.status.in_(('approved', 'processing')),
        )
        if exclude_application_id:
            query = query.filter(RefundApplication.id != exclude_application_id)
        total = query.scalar() or 0
        total = float(total)
        if total <= 0 and order.payment_status == 'refunded':
            total = float(order.refund_amount or order.amount or 0)
        return round(total, 2)

    def _bind_order(self, user, refund_type, order_id=None):
        """绑定可退订单。返回 (order, error_dict_or_None, manual_reason_or_None)"""
        from models import RechargeRecord, MemberOrder
        model = RechargeRecord if refund_type == 'recharge' else MemberOrder
        if order_id:
            order = model.query.filter_by(id=order_id, user_id=user.id).first()
            if not order:
                return None, {'success': False, 'error': '指定的订单不存在或不属于当前用户'}, None
        else:
            order = model.query.filter_by(
                user_id=user.id, payment_status='success'
            ).order_by(model.created_at.desc()).first()
            if not order:
                label = '充值' if refund_type == 'recharge' else '会员'
                return None, {'success': False, 'error': f'没有可退款的{label}订单'}, None

        if order.payment_status == 'refunded':
            # 部分退款后订单仍为 success；标 refunded 说明已全额退完
            return None, {'success': False, 'error': '该订单已退款，不能重复申请'}, None
        if order.payment_status != 'success':
            return None, {'success': False, 'error': f'订单状态不可退款: {order.payment_status}'}, None
        if float(order.amount or 0) <= 0:
            return None, {'success': False, 'error': '该订单金额为 0（测试/免付订单），不可退款'}, None
        if order.payment_method in BLOCKED_PAYMENT_METHODS:
            return None, {'success': False, 'error': '该订单为开发者/实验免付订单，不可退款'}, None

        manual_reason = None
        if order.payment_method in MANUAL_PAYMENT_METHODS:
            manual_reason = (
                '虚拟支付订单暂不支持自动退款，已转人工处理，请联系客服人工退款'
                if order.payment_method == 'wechat_virtual'
                else f'{order.payment_method} 订单暂不支持自动退款，已转人工处理，请联系客服'
            )
        elif order.payment_method != 'wechat':
            manual_reason = '该支付方式暂不支持自动退款，已转人工处理，请联系客服'
        elif order.transaction_id and str(order.transaction_id).startswith('MANUAL_FIX'):
            manual_reason = '该订单为人工修复订单，无真实微信支付流水，已转人工处理，请联系客服'
        return order, None, manual_reason

    def quote(self, user, refund_type, refund_amount=None, order_id=None, exclude_application_id=None):
        """服务端核算可退额（申请/计算/执行共用同一口径）。

        返回 dict：success 时含 order、gross_amount（封顶后申请额）、
        actual_refund（扣已消耗发丝折算后）、hairs_to_deduct、manual_reason 等。
        """
        if refund_type not in ('recharge', 'membership'):
            return {'success': False, 'error': '退款类型不合法'}
        order, error, manual_reason = self._bind_order(user, refund_type, order_id)
        if error:
            return error

        order_amount = float(order.amount)
        already = self.already_refunded_amount(order, refund_type, exclude_application_id)
        remaining_cash = round(order_amount - already, 2)
        if remaining_cash <= 0:
            return {'success': False, 'error': '该订单可退金额已退完'}

        scissor = user.scissor_hairs or 0
        comb = user.comb_hairs or 0
        total_hairs = scissor + comb
        result = {
            'success': True,
            'refund_type': refund_type,
            'order': order,
            'order_id': order.id,
            'order_no': order.order_no,
            'payment_method': order.payment_method,
            'manual_reason': manual_reason,
            'order_amount': order_amount,
            'already_refunded': already,
            'remaining_cash': remaining_cash,
            'scissor_hairs': scissor,
            'comb_hairs': comb,
            'total_hairs': total_hairs,
        }

        if refund_type == 'recharge':
            requested = float(refund_amount) if refund_amount else remaining_cash
            if requested <= 0:
                return {'success': False, 'error': '退款金额必须大于 0'}
            gross = _floor_cent(min(requested, remaining_cash))
            # 按比例应扣回剪刀发丝（梳子为赠送不扣，既有口径）
            ratio = gross / order_amount if order_amount > 0 else 0
            need_scissor = int((order.scissor_hairs or 0) * ratio)
            missing = max(0, need_scissor - scissor)
            cash_deduction = round(missing * HAIR_CASH_RATE, 2)
            actual = _floor_cent(max(0.0, gross - cash_deduction))
            result.update({
                'charge_amount': order_amount,
                'charge_hairs': (order.scissor_hairs or 0) + (order.comb_hairs or 0),
                'refund_amount_requested': gross,
                'gross_amount': gross,
                'hairs_to_deduct': need_scissor,
                'deduct_scissor': min(scissor, need_scissor),
                'deduct_comb': 0,
                'hairs_sufficient': missing == 0,
                'missing_hairs': missing,
                'cash_deduction': cash_deduction,
                'actual_refund': actual,
            })
        else:
            if user.member_level != 'vip' or not user.member_expire_at:
                return {'success': False, 'error': '当前非会员状态，无法申请会员退款'}
            if user.member_expire_at < datetime.now():
                return {'success': False, 'error': '会员已过期，无法申请退款'}
            remaining_days = min(
                MEMBER_DAYS_CAP,
                max(0, (user.member_expire_at - datetime.now()).days),
            )
            # 封顶订单实付且 <=99，剩余天数封顶 365，杜绝重算 >99
            price_cap = min(order_amount, MEMBER_PRICE_CAP, remaining_cash)
            calculated = _floor_cent(price_cap * remaining_days / MEMBER_DAYS_CAP)
            requested = float(refund_amount) if refund_amount else calculated
            gross = _floor_cent(min(requested, calculated)) if requested > 0 else calculated
            need_hairs = int(order.bonus_hairs or 1000)
            missing = max(0, need_hairs - total_hairs)
            cash_deduction = round(missing * HAIR_CASH_RATE, 2)
            actual = _floor_cent(max(0.0, gross - cash_deduction))
            # 梳子优先扣回（会员赠送发丝进梳子槽），不足扣剪刀
            deduct_comb = min(comb, need_hairs)
            deduct_scissor = min(scissor, need_hairs - deduct_comb)
            result.update({
                'member_price': price_cap,
                'remaining_days': remaining_days,
                'refund_amount_requested': gross,
                'gross_amount': gross,
                'hairs_to_deduct': need_hairs,
                'deduct_scissor': deduct_scissor,
                'deduct_comb': deduct_comb,
                'hairs_sufficient': missing == 0,
                'missing_hairs': missing,
                'cash_deduction': cash_deduction,
                'actual_refund': actual,
            })

        if result['actual_refund'] <= 0:
            return {
                'success': False,
                'error': '发丝已消耗折算后可退金额为 0，无法申请退款',
                'calculation': {k: v for k, v in result.items() if k != 'order'},
            }
        return result

    def generate_consumption_summary(self, user):
        from models import ConsumptionRecord
        recent = ConsumptionRecord.query.filter_by(user_id=user.id) \
            .order_by(ConsumptionRecord.created_at.desc()).limit(10).all()
        return {
            'total_spent': float(user.total_recharge or 0),
            'remaining_hairs': (user.scissor_hairs or 0) + (user.comb_hairs or 0),
            'scissor_hairs': user.scissor_hairs,
            'comb_hairs': user.comb_hairs,
            'total_consumed': user.total_consumed_hairs or 0,
            'recent_usage': [{
                'service_type': r.service_type,
                'hairs': r.hairs_consumed,
                'date': r.created_at.isoformat(),
            } for r in recent],
        }

    # ---------- 创建申请 ----------
    def create_application(self, user, refund_type, refund_amount, reason,
                           applicant_name, applicant_phone, suggestions=None,
                           order_id=None):
        from models import RefundApplication

        if not getattr(user, 'refund_enabled', False):
            return {'success': False, 'error': '退款申请权限未开通，请联系客服'}

        pending = RefundApplication.query.filter(
            RefundApplication.user_id == user.id,
            RefundApplication.status.in_(('pending', 'processing', 'manual')),
        ).first()
        if pending:
            return {'success': False, 'error': '您已有待处理的退款申请，请耐心等待审批'}

        q = self.quote(user, refund_type, refund_amount, order_id=order_id)
        if not q['success']:
            return {'success': False, 'error': q['error']}

        summary = self.generate_consumption_summary(user)
        summary['refund_fix_v1'] = {
            'order_id': q['order_id'],
            'order_no': q['order_no'],
            'payment_method': q['payment_method'],
            'gross_amount': q['gross_amount'],
            'actual_refund': q['actual_refund'],
            'manual_reason': q['manual_reason'],
        }
        application = RefundApplication(
            user_id=user.id,
            applicant_name=applicant_name,
            applicant_phone=applicant_phone,
            applicant_wechat_id=user.openid or '',
            refund_type=refund_type,
            refund_amount=q['gross_amount'],
            reason=reason,
            consumption_summary=summary,
            suggestions=suggestions,
            status='manual' if q['manual_reason'] else 'pending',
            order_id=q['order_id'],
            order_no=q['order_no'],
            actual_refund_amount=q['actual_refund'],
            hairs_deducted=0,
        )
        db.session.add(application)
        db.session.flush()
        application.refund_no = f"RF{application.id:08d}"
        db.session.commit()
        logger.info(
            f"[REFUND_FIX_V1] 申请创建 id={application.id} user={user.id} "
            f"type={refund_type} order_no={q['order_no']} gross={q['gross_amount']} "
            f"actual={q['actual_refund']} status={application.status}"
        )

        try:
            from refund_notifier import RefundNotifier
            calculation = {k: v for k, v in q.items() if k != 'order'}
            RefundNotifier().send_approval_notification_with_calculation(
                application, None, calculation)
        except Exception as e:
            print(f"⚠️  发送企业微信通知失败: {e}")

        return {
            'success': True,
            'application_id': application.id,
            'status': application.status,
            'manual': bool(q['manual_reason']),
            'message': q['manual_reason'] or '申请提交成功，请等待管理员审批',
            'refund_amount': q['gross_amount'],
            'actual_refund': q['actual_refund'],
            'order_id': q['order_id'],
        }

    # ---------- 审批 ----------
    def approve_application(self, application_id, admin_user_id=0,
                            action=None, rejection_reason=None):
        """显式 action 审批。action 必须为 'approve' 或 'reject'，
        拒绝必须带原因——不再用 rejection_reason 真值猜动作。"""
        from models import RefundApplication, User

        if action not in ('approve', 'reject'):
            return {'success': False, 'error': '审批动作不合法，必须显式传 action=approve/reject'}
        if action == 'reject' and not (rejection_reason and str(rejection_reason).strip()):
            return {'success': False, 'error': '拒绝退款必须填写拒绝原因'}

        application = RefundApplication.query.get(application_id)
        if not application:
            return {'success': False, 'error': '申请不存在'}
        if application.status == 'approved':
            return {'success': True, 'status': 'approved', 'already_processed': True,
                    'refund_no': application.refund_no,
                    'actual_refund': float(application.actual_refund_amount or 0)}
        if application.status == 'rejected':
            return {'success': True, 'status': 'rejected', 'already_processed': True}
        if application.status == 'processing':
            return {'success': False, 'error': '该申请正在处理中，请勿重复审批'}

        user = User.query.get(application.user_id)
        if not user:
            return {'success': False, 'error': '用户不存在'}

        if action == 'reject':
            claimed = db.session.query(RefundApplication).filter(
                RefundApplication.id == application_id,
                RefundApplication.status.in_(('pending', 'manual', 'failed')),
            ).update({
                RefundApplication.status: 'rejected',
                RefundApplication.rejection_reason: str(rejection_reason).strip(),
                RefundApplication.approved_by: admin_user_id,
                RefundApplication.approved_at: datetime.now(),
            }, synchronize_session=False)
            db.session.commit()
            if not claimed:
                return {'success': False, 'error': '申请状态已变更，无法重复审批'}
            logger.info(f"[REFUND_FIX_V1] 申请拒绝 id={application_id} by={admin_user_id}")
            return {'success': True, 'status': 'rejected'}

        # approve：manual 申请不能自动执行（无自动通道），保持 manual 转人工
        if application.status == 'manual':
            return {'success': False, 'status': 'manual',
                    'error': '该订单无自动退款通道（虚拟支付/手动单等），需人工退款后在后台核对，不能自动审批执行'}

        # 原子抢占，防并发双退
        claimed = db.session.query(RefundApplication).filter(
            RefundApplication.id == application_id,
            RefundApplication.status.in_(('pending', 'failed')),
        ).update({
            RefundApplication.status: 'processing',
            RefundApplication.approved_by: admin_user_id,
        }, synchronize_session=False)
        db.session.commit()
        if not claimed:
            return {'success': False, 'error': '申请状态已变更，无法重复审批'}
        db.session.expire_all()
        application = RefundApplication.query.get(application_id)
        user = User.query.get(application.user_id)
        return self._execute_refund(application, user, admin_user_id)

    def _restore_snapshot(self, application, user, snapshot):
        """微信退款失败时回滚先扣的发丝/会员。"""
        user.scissor_hairs = (user.scissor_hairs or 0) + int(snapshot.get('deduct_scissor') or 0)
        user.comb_hairs = (user.comb_hairs or 0) + int(snapshot.get('deduct_comb') or 0)
        if snapshot.get('member_level'):
            user.member_level = snapshot['member_level']
            expire = snapshot.get('member_expire_at')
            user.member_expire_at = datetime.fromisoformat(expire) if expire else None
        application.hairs_deducted = 0

    def _execute_refund(self, application, user, admin_user_id):
        """已抢占 processing 后执行：复核订单/金额 -> 先扣回 -> 微信退款 -> 收尾/回滚。"""
        from payment_service import WeChatPayService

        # 执行时按绑定订单复核（存量申请无 order_id 时绑定最近一笔并落库）
        q = self.quote(user, application.refund_type,
                       float(application.refund_amount or 0),
                       order_id=application.order_id, exclude_application_id=application.id)
        if not q['success']:
            application.status = 'failed'
            self._merge_summary(application, {'execute_error': q['error']})
            db.session.commit()
            logger.warning(f"[REFUND_FIX_V1] 执行复核失败 id={application.id}: {q['error']}")
            return {'success': False, 'status': 'failed', 'error': q['error']}

        if q['manual_reason']:
            application.status = 'manual'
            application.order_id = q['order_id']
            application.order_no = q['order_no']
            application.actual_refund_amount = q['actual_refund']
            self._merge_summary(application, {'manual_reason': q['manual_reason']})
            db.session.commit()
            logger.info(f"[REFUND_FIX_V1] 转人工 id={application.id}: {q['manual_reason']}")
            return {'success': False, 'status': 'manual', 'error': q['manual_reason']}

        order = q['order']
        actual = q['actual_refund']
        refund_no = application.refund_no or f"RF{application.id:08d}"

        # 先扣回发丝/取消会员并落快照，与状态同事务提交后再调微信
        snapshot = {
            'deduct_scissor': q['deduct_scissor'],
            'deduct_comb': q['deduct_comb'],
            'member_level': user.member_level if application.refund_type == 'membership' else None,
            'member_expire_at': user.member_expire_at.isoformat()
                if application.refund_type == 'membership' and user.member_expire_at else None,
            'actual_refund': actual,
            'gross_amount': q['gross_amount'],
            'remaining_days': q.get('remaining_days'),
        }
        user.scissor_hairs = max(0, (user.scissor_hairs or 0) - q['deduct_scissor'])
        user.comb_hairs = max(0, (user.comb_hairs or 0) - q['deduct_comb'])
        if application.refund_type == 'membership':
            user.member_level = 'normal'
            user.member_expire_at = None
        application.order_id = q['order_id']
        application.order_no = q['order_no']
        application.refund_amount = q['gross_amount']
        application.actual_refund_amount = actual
        application.hairs_deducted = q['deduct_scissor'] + q['deduct_comb']
        application.refund_no = refund_no
        self._merge_summary(application, {'snapshot': snapshot})
        db.session.commit()
        logger.info(
            f"[REFUND_FIX_V1] 先扣回 id={application.id} refund_no={refund_no} "
            f"actual={actual} deduct_scissor={q['deduct_scissor']} deduct_comb={q['deduct_comb']}"
        )

        # 调微信 APIv3：total=原订单总额，refund=实际退款额；同 refund_no 重试幂等
        refund_result = {'success': False, 'error': '未发起'}
        last_error = None
        for attempt in range(1, 4):
            refund_result = WeChatPayService().refund_order(
                order_no=order.order_no,
                refund_no=refund_no,
                amount=actual,
                total_amount=float(order.amount),
                reason=f"用户退款申请 #{application.id}",
            )
            if refund_result.get('success'):
                break
            last_error = str(refund_result.get('error') or '未知错误')
            logger.warning(
                f"[REFUND_FIX_V1] 微信退款失败 id={application.id} "
                f"attempt={attempt}/3 error={last_error}")
            if any(k in last_error for k in ('已退款', '重复', 'RESOURCE_ALREADY_EXISTS',
                                             'REFUND_EXISTS', 'already')):
                refund_result = {'success': True, 'refund_id': refund_result.get('refund_id'),
                                 'already_refunded': True}
                break
            if '余额不足' in last_error or 'NOT_ENOUGH' in last_error:
                break
            if attempt < 3:
                time.sleep(2 * attempt)

        if not refund_result.get('success'):
            # 回滚扣回，不悬空；置 failed 可重新审批重试
            self._restore_snapshot(application, user, snapshot)
            application.status = 'failed'
            self._merge_summary(application, {'execute_error': last_error})
            db.session.commit()
            logger.error(
                f"[REFUND_FIX_V1] 微信退款失败已回滚扣回 id={application.id} error={last_error}")
            return {'success': False, 'status': 'failed',
                    'error': f'微信退款发起失败，已回滚发丝扣回: {last_error}'}

        # 收尾：订单累计退款、申请 approved、财务/消费流水（同事务）
        from models import ConsumptionRecord, FinancialRecord
        cumulative = round(q['already_refunded'] + actual, 2)
        order.refund_amount = cumulative
        order.refunded_at = datetime.now()
        if hasattr(order, 'refund_no'):
            order.refund_no = refund_no
        if cumulative >= float(order.amount) - 0.005:
            order.payment_status = 'refunded'
        if application.refund_type == 'membership' and hasattr(order, 'refund_days'):
            order.refund_days = q.get('remaining_days')

        application.status = 'approved'
        application.approved_by = admin_user_id
        application.approved_at = datetime.now()
        self._merge_summary(application, {
            'wechat_refund_id': refund_result.get('refund_id'),
            'already_refunded_by_wechat': bool(refund_result.get('already_refunded')),
        })

        deducted = q['deduct_scissor'] + q['deduct_comb']
        if deducted > 0:
            exists = ConsumptionRecord.query.filter_by(
                user_id=user.id, task_id=f'refund_{application.id}',
                service_type='combined').first()
            if not exists:
                db.session.add(ConsumptionRecord(
                    user_id=user.id,
                    task_id=f'refund_{application.id}',
                    service_type='combined',
                    hairs_consumed=deducted,
                    scissor_deducted=q['deduct_scissor'],
                    comb_deducted=q['deduct_comb'],
                    status='success',
                ))
        # MONEY_COMP_V1 扣回保存点隔离：微信退款已发起，失败不回滚
        # 退款收尾（防重试重复退款），记待补偿到申请摘要。
        try:
            with db.session.begin_nested():
                from referral_service import ReferralService
                ReferralService().reverse_payment_commission(
                    order.order_no, cumulative,
                    f"refund:application:{application.id}:{refund_no}")
        except Exception as promo_error:
            self._merge_summary(application, {
                'commission_reverse_pending': True,
                'commission_reverse_error': str(promo_error)[:200],
            })
            logger.error(f"MONEY_COMP_V1 commission_reverse_pending "
                         f"id={application.id} order_no={order.order_no} "
                         f"cumulative={cumulative} error={promo_error}")

        db.session.add(FinancialRecord(
            user_id=user.id,
            record_type='refund',
            amount=-actual,
            description=f'退款 (申请#{application.id}, {refund_no})',
            payment_method='wechat',
            related_id=application.id,
            related_type='refund_application',
            hairs_changed=deducted,
            status='success',
        ))
        db.session.commit()
        logger.info(
            f"[REFUND_FIX_V1] 退款完成 id={application.id} refund_no={refund_no} "
            f"actual={actual} cumulative={cumulative}/{order.amount}")
        return {
            'success': True,
            'status': 'approved',
            'refund_no': refund_no,
            'actual_refund': actual,
            'refund_amount': actual,
            'remaining_days': q.get('remaining_days'),
            'wechat_refund_id': refund_result.get('refund_id'),
        }


    def manual_complete(self, application_id, admin_user_id=0):
        """PROMO_V3 人工退款收尾：虚拟支付等无自动通道订单，管理员在
        微信后台人工退款后点确认，系统才扣回发丝/取消会员、标记订单、
        按累计退款额扣回推广佣金。仅 manual 状态可执行，重复点幂等；
        金额以申请 actual_refund_amount 为准（申请时服务端核算），
        不接受前端传金额。"""
        from models import RefundApplication, User, ConsumptionRecord, FinancialRecord
        application = RefundApplication.query.get(application_id)
        if not application:
            return {'success': False, 'error': '申请不存在'}
        if application.status == 'approved':
            return {'success': True, 'status': 'approved', 'already_processed': True,
                    'actual_refund': float(application.actual_refund_amount or 0)}
        if application.status != 'manual':
            return {'success': False, 'error': '仅需人工处理的申请可确认人工退款'}
        user = User.query.get(application.user_id)
        if not user:
            return {'success': False, 'error': '用户不存在'}
        # 原子抢占 manual -> processing，防双击重复扣回
        claimed = db.session.query(RefundApplication).filter(
            RefundApplication.id == application_id,
            RefundApplication.status == 'manual',
        ).update({RefundApplication.status: 'processing',
                  RefundApplication.approved_by: admin_user_id},
                 synchronize_session=False)
        db.session.commit()
        if not claimed:
            return {'success': False, 'error': '申请状态已变更，请刷新'}
        db.session.expire_all()
        application = RefundApplication.query.get(application_id)
        user = User.query.get(application.user_id)
        q = self.quote(user, application.refund_type,
                       float(application.refund_amount or 0),
                       order_id=application.order_id,
                       exclude_application_id=application.id)
        if not q['success']:
            application.status = 'manual'
            db.session.commit()
            return {'success': False, 'status': 'manual', 'error': q['error']}
        order = q['order']
        actual = q['actual_refund']
        refund_no = application.refund_no or f"RF{application.id:08d}"
        user.scissor_hairs = max(0, (user.scissor_hairs or 0) - q['deduct_scissor'])
        user.comb_hairs = max(0, (user.comb_hairs or 0) - q['deduct_comb'])
        if application.refund_type == 'membership':
            user.member_level = 'normal'
            user.member_expire_at = None
        cumulative = round(q['already_refunded'] + actual, 2)
        order.refund_amount = cumulative
        order.refunded_at = datetime.now()
        if hasattr(order, 'refund_no'):
            order.refund_no = refund_no
        if cumulative >= float(order.amount) - 0.005:
            order.payment_status = 'refunded'
        application.status = 'approved'
        application.order_id = q['order_id']
        application.order_no = q['order_no']
        application.actual_refund_amount = actual
        application.hairs_deducted = q['deduct_scissor'] + q['deduct_comb']
        application.refund_no = refund_no
        application.approved_by = admin_user_id
        application.approved_at = datetime.now()
        self._merge_summary(application, {'manual_completed': True})
        deducted = q['deduct_scissor'] + q['deduct_comb']
        if deducted > 0 and not ConsumptionRecord.query.filter_by(
                user_id=user.id, task_id=f'refund_{application.id}',
                service_type='combined').first():
            db.session.add(ConsumptionRecord(
                user_id=user.id, task_id=f'refund_{application.id}',
                service_type='combined', hairs_consumed=deducted,
                scissor_deducted=q['deduct_scissor'],
                comb_deducted=q['deduct_comb'], status='success'))
        # MONEY_COMP_V1 人工退款已在微信后台完成，扣回失败不回滚收尾，记待补偿。
        try:
            with db.session.begin_nested():
                from referral_service import ReferralService
                ReferralService().reverse_payment_commission(
                    order.order_no, cumulative,
                    f"refund:application:{application.id}:{refund_no}")
        except Exception as promo_error:
            self._merge_summary(application, {
                'commission_reverse_pending': True,
                'commission_reverse_error': str(promo_error)[:200],
            })
            logger.error(f"MONEY_COMP_V1 commission_reverse_pending "
                         f"id={application_id} order_no={order.order_no} "
                         f"cumulative={cumulative} error={promo_error}")
        db.session.add(FinancialRecord(
            user_id=user.id, record_type='refund', amount=-actual,
            description=f'人工退款 (申请#{application.id}, {refund_no})',
            payment_method=order.payment_method, related_id=application.id,
            related_type='refund_application', hairs_changed=deducted,
            status='success'))
        db.session.commit()
        logger.info(f"[PROMO_V3] 人工退款收尾完成 id={application.id} "
                    f"order_no={order.order_no} actual={actual} cumulative={cumulative}")
        return {'success': True, 'status': 'approved', 'refund_no': refund_no,
                'actual_refund': actual}

    @staticmethod
    def _merge_summary(application, patch):
        summary = dict(application.consumption_summary or {})
        fix = dict(summary.get('refund_fix_v1') or {})
        fix.update(patch)
        summary['refund_fix_v1'] = fix
        application.consumption_summary = summary
