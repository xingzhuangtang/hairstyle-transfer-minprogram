#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
支付服务模块
支持微信支付、支付宝（禁用）
"""

import uuid
import time
from datetime import datetime, timedelta
from flask import request
from models import db, User, RechargeRecord, MemberOrder
from config import get_config, NORMAL_RECHARGE_RULES, VIP_RECHARGE_RULES, MEMBER_CONFIG, NEW_USER_BONUS, AUTO_GIFT_CONFIG
from wechat_pay import WeChatPay
# 支付宝功能暂时注释（SDK结构需要适配）
# from alipay_client import AlipayClient
# 云闪付已删除


class PaymentService:
    """支付服务"""

    def __init__(self):
        self.config = get_config()
        self.normal_recharge_rules = NORMAL_RECHARGE_RULES
        self.vip_recharge_rules = VIP_RECHARGE_RULES
        self.member_config = MEMBER_CONFIG
        self.new_user_bonus = NEW_USER_BONUS
        self.auto_gift_config = AUTO_GIFT_CONFIG

    def get_recharge_rules(self, user_level):
        """根据用户类型获取充值规则"""
        if user_level == 'vip':
            return self.vip_recharge_rules
        return self.normal_recharge_rules
    
    def generate_order_no(self, prefix='RE'):
        """生成订单号"""
        timestamp = int(time.time())
        random_str = uuid.uuid4().hex[:8].upper()
        return f"{prefix}{timestamp}{random_str}"
    
    def create_recharge_order(self, user_id, amount, payment_method, user=None):
        """
        创建充值订单

        Args:
            user_id: 用户ID
            amount: 充值金额
            payment_method: 支付方式 (wechat, alipay, unionpay)
            user: User 对象（可选，用于判断用户类型）

        Returns:
            dict: {success, order_no, error}
        """
        try:
            # 规范化支付方式（前端可能传 'wxpay'，数据库 ENUM 只接受 'wechat'）
            if payment_method == 'wxpay':
                payment_method = 'wechat'

            # 获取用户等级以选择对应充值规则
            user_level = 'normal'
            if user:
                user_level = user.member_level if user.member_level == 'vip' else 'normal'

            # 验证充值金额
            if amount not in self.normal_recharge_rules:
                return {
                    'success': False,
                    'error': '充值金额不合法'
                }

            # 获取充值规则
            rule = self.get_recharge_rules(user_level)[amount]
            
            # 生成订单号
            order_no = self.generate_order_no('RE')
            
            # 创建充值记录
            recharge_record = RechargeRecord(
                user_id=user_id,
                order_no=order_no,
                amount=float(amount),
                scissor_hairs=rule['scissor_hairs'],
                comb_hairs=rule['comb_hairs'],
                payment_method=payment_method,
                payment_status='pending'
            )
            
            db.session.add(recharge_record)
            db.session.commit()
            
            print(f"✅ 充值订单创建成功: order_no={order_no}, amount={amount}")
            
            return {
                'success': True,
                'order_no': order_no,
                'amount': amount,
                'scissor_hairs': rule['scissor_hairs'],
                'comb_hairs': rule['comb_hairs']
            }
            
        except Exception as e:
            db.session.rollback()
            print(f"❌ 充值订单创建失败: {e}")
            return {
                'success': False,
                'error': str(e)
            }
    
    def create_member_order(self, user_id, payment_method):
        """
        创建会员订单

        Args:
            user_id: 用户ID
            payment_method: 支付方式 (wechat, alipay, unionpay)

        Returns:
            dict: {success, order_no, error}
        """
        try:
            # 规范化支付方式（前端可能传 'wxpay'，数据库 ENUM 只接受 'wechat'）
            if payment_method == 'wxpay':
                payment_method = 'wechat'

            # 获取会员配置
            config = self.member_config['vip']
            
            # 生成订单号
            order_no = self.generate_order_no('MB')
            
            # 计算到期时间
            expire_at = datetime.now() + timedelta(days=config['duration_days'])
            
            # 创建会员订单
            member_order = MemberOrder(
                user_id=user_id,
                order_no=order_no,
                member_level='vip',  # 会员等级
                amount=float(config['price']),  # 确保是浮点数
                bonus_hairs=int(config.get('purchase_bonus', {}).get('comb_hairs', 0)),  # 确保是整数
                payment_method=payment_method,  # 使用传入的支付方式
                payment_status='pending',
                expire_at=expire_at
            )
            
            db.session.add(member_order)
            db.session.commit()
            
            print(f"✅ 会员订单创建成功: order_no={order_no}, amount={config['price']}")
            
            return {
                'success': True,
                'order_no': order_no,
                'amount': config['price'],
                'bonus_hairs': int(config.get('purchase_bonus', {}).get('comb_hairs', 0)),
                'expire_at': expire_at.isoformat()
            }
            
        except Exception as e:
            db.session.rollback()
            print(f"❌ 会员订单创建失败: {e}")
            return {
                'success': False,
                'error': str(e)
            }
    
    def process_recharge_success(self, order_no, transaction_id):
        """
        处理充值成功
        
        Args:
            order_no: 订单号
            transaction_id: 第三方交易号
        
        Returns:
            dict: {success, error}
        """
        try:
            # 查询订单
            order = RechargeRecord.query.filter_by(order_no=order_no).first()
            
            if not order:
                return {
                    'success': False,
                    'error': '订单不存在'
                }
            
            if order.payment_status == 'success':
                return {
                    'success': True,
                    'message': '订单已处理'
                }
            
            # 更新订单状态
            order.payment_status = 'success'
            order.transaction_id = transaction_id
            order.paid_at = datetime.now()
            
            # 增加用户头发丝
            user = User.query.get(order.user_id)
            user.scissor_hairs += order.scissor_hairs
            user.comb_hairs += order.comb_hairs
            user.total_recharge += order.amount
            
            # 记录财务流水
            from financial_service import FinancialService
            FinancialService.record_recharge(
                user_id=user.id,
                amount=float(order.amount),
                payment_method=order.payment_method,
                scissor_hairs=order.scissor_hairs,
                comb_hairs=order.comb_hairs,
                order_no=order.order_no,
                status='success'
            )
            
            db.session.commit()
            
            print(f"✅ 充值成功处理: order_no={order_no}, user_id={user.id}, "
                  f"scissor={order.scissor_hairs}, comb={order.comb_hairs}")
            
            return {
                'success': True,
                'user_id': user.id,
                'scissor_hairs': order.scissor_hairs,
                'comb_hairs': order.comb_hairs
            }
            
        except Exception as e:
            db.session.rollback()
            print(f"❌ 充值成功处理失败: {e}")
            return {
                'success': False,
                'error': str(e)
            }

    def process_refund_success(self, order_no, refund_no, refund_amount):
        """微信退款回调收尾（REFUND_FIX_V1 幂等版）。

        审批流已先扣发丝再发起退款，回调只做确认，绝不重复扣：
        - refund_no 对应退款申请（processing/approved）：直接成功返回，
          收尾由审批流完成；
        - 订单已 refunded：重复回调，成功返回；
        - 无对应申请（商户平台外部退款）：标记订单并按剪刀比例扣回一次。
        """
        import logging
        refund_logger = logging.getLogger('refund')
        try:
            from models import RefundApplication
            application = RefundApplication.query.filter_by(refund_no=refund_no).first() \
                if refund_no else None
            if application and application.status in ('processing', 'approved'):
                refund_logger.info(
                    f"[REFUND_FIX_V1] 回调确认（审批流收尾，不重复扣）: "
                    f"order_no={order_no}, refund_no={refund_no}, app={application.id}")
                return {'success': True, 'user_id': application.user_id,
                        'deducted_scissor': 0, 'deducted_comb': 0}

            order = RechargeRecord.query.filter_by(order_no=order_no).first()
            is_member = False
            if not order:
                order = MemberOrder.query.filter_by(order_no=order_no).first()
                is_member = order is not None
            if not order:
                return {'success': False, 'error': '原订单不存在'}
            if order.payment_status == 'refunded':
                refund_logger.info(
                    f"[REFUND_FIX_V1] 订单已退款（重复回调，幂等）: order_no={order_no}")
                return {'success': True, 'user_id': order.user_id,
                        'deducted_scissor': 0, 'deducted_comb': 0}
            if order.payment_status != 'success':
                return {'success': False,
                        'error': f'订单状态不允许退款，当前状态: {order.payment_status}'}

            refund_amount = float(refund_amount)
            if refund_amount <= 0 or refund_amount > float(order.amount):
                return {'success': False, 'error': '退款金额超过原订单金额'}
            user = User.query.get(order.user_id)
            if not user:
                return {'success': False, 'error': '用户不存在'}

            # 外部退款：充值只按比例扣剪刀（梳子赠送不扣），会员只标记订单
            deduct_scissor = 0
            if not is_member and float(order.amount) > 0:
                ratio = refund_amount / float(order.amount)
                deduct_scissor = min(user.scissor_hairs or 0,
                                     int((order.scissor_hairs or 0) * ratio))
                user.scissor_hairs = max(0, (user.scissor_hairs or 0) - deduct_scissor)

            cumulative = round(float(order.refund_amount or 0) + refund_amount, 2)
            order.refund_amount = cumulative
            order.refunded_at = datetime.now()
            if hasattr(order, 'refund_no'):
                order.refund_no = refund_no
            if cumulative >= float(order.amount) - 0.005:
                order.payment_status = 'refunded'

            from financial_service import FinancialService
            FinancialService.record_refund(
                user_id=user.id,
                refund_amount=refund_amount,
                refund_type='membership' if is_member else 'recharge',
                related_id=order.id
            )
            db.session.commit()
            refund_logger.info(
                f"[REFUND_FIX_V1] 外部退款回调处理完成: order_no={order_no}, "
                f"amount={refund_amount}, deduct_scissor={deduct_scissor}")
            return {'success': True, 'user_id': user.id,
                    'deducted_scissor': deduct_scissor, 'deducted_comb': 0}
        except Exception as e:
            db.session.rollback()
            refund_logger.error(f"[REFUND_FIX_V1] 退款回调处理异常: order_no={order_no}, error={e}")
            return {'success': False, 'error': str(e)}

    def process_member_success(self, order_no, transaction_id):
        """
        处理会员购买成功
        
        Args:
            order_no: 订单号
            transaction_id: 第三方交易号
        
        Returns:
            dict: {success, error}
        """
        try:
            # 查询订单
            order = MemberOrder.query.filter_by(order_no=order_no).first()
            
            if not order:
                return {
                    'success': False,
                    'error': '订单不存在'
                }
            
            if order.payment_status == 'success':
                return {
                    'success': True,
                    'message': '订单已处理'
                }
            
            # 更新订单状态
            order.payment_status = 'success'
            order.transaction_id = transaction_id
            order.paid_at = datetime.now()
            
            # 更新用户会员信息
            user = User.query.get(order.user_id)
            
            # MONEY_FIX_V1 到期时间：未过期续费叠加365天；否则从现在起365天
            # （order.expire_at 为空时不再买完即过期）
            if user.member_level == 'vip' and user.member_expire_at and user.member_expire_at > datetime.now():
                user.member_expire_at = user.member_expire_at + timedelta(days=365)
            else:
                base = order.expire_at if (order.expire_at and order.expire_at > datetime.now()) else datetime.now() + timedelta(days=365)
                user.member_expire_at = base
            order.expire_at = user.member_expire_at
            
            user.member_level = 'vip'
            
            # 赠送头发丝
            user.comb_hairs += order.bonus_hairs
            
            # 记录财务流水
            from financial_service import FinancialService
            FinancialService.record_member_purchase(
                user_id=user.id,
                amount=float(order.amount),
                payment_method=order.payment_method,
                bonus_hairs=order.bonus_hairs,
                order_no=order.order_no,
                status='success'
            )
            
            db.session.commit()
            
            print(f"✅ 会员购买成功处理: order_no={order_no}, user_id={user.id}, "
                  f"bonus_hairs={order.bonus_hairs}, expire_at={user.member_expire_at}")
            
            return {
                'success': True,
                'user_id': user.id,
                'bonus_hairs': order.bonus_hairs,
                'expire_at': user.member_expire_at.isoformat()
            }
            
        except Exception as e:
            db.session.rollback()
            print(f"❌ 会员购买成功处理失败: {e}")
            return {
                'success': False,
                'error': str(e)
            }


class WeChatPayService:
    """微信支付服务 (API v3)"""

    def __init__(self):
        """初始化微信支付服务"""
        from wechat_pay import WeChatPayClient
        self.wechat_pay = WeChatPayClient()

    def create_jsapi_order(self, order_no, amount, openid, body='发型迁移充值'):
        """
        创建 JSAPI 支付订单

        Args:
            order_no: 订单号
            amount: 金额（元）
            openid: 用户 openid
            body: 商品描述

        Returns:
            dict: {
                'success': bool,
                'prepay_id': str,
                'wxpay_params': dict,
                'error': str
            }
        """
        try:
            result = self.wechat_pay.create_jsapi_order(
                order_no=order_no,
                amount=amount,
                openid=openid,
                body=body
            )
            return result
        except Exception as e:
            print(f"❌ 创建微信支付订单失败: {e}")
            return {
                'success': False,
                'error': str(e)
            }

    def verify_callback(self, request_data):
        """
        验证支付回调

        Args:
            request_data: Flask request 对象或 dict

        Returns:
            dict: {
                'success': bool,
                'data': dict,
                'error': str
            }
        """
        try:
            result = self.wechat_pay.verify_callback(request_data)
            return result
        except Exception as e:
            print(f"❌ 验证微信支付回调失败: {e}")
            return {
                'success': False,
                'error': str(e)
            }

    def refund_order(self, order_no, refund_no, amount, reason='用户申请退款', total_amount=None):
        """
        发起微信退款

        Args:
            order_no: 原订单号
            refund_no: 退款单号
            amount: 退款金额（元）
            reason: 退款原因

        Returns:
            dict: {
                'success': bool,
                'refund_id': str,
                'error': str
            }
        """
        try:
            result = self.wechat_pay.refund_order(
                order_no=order_no,
                refund_no=refund_no,
                amount=amount,
                reason=reason,
                total_amount=total_amount
            )
            return result
        except Exception as e:
            print(f"❌ 发起微信退款失败: {e}")
            return {
                'success': False,
                'error': str(e)
            }


class AlipayService:
    """支付宝支付服务 (H5手机网站支付)"""

    def __init__(self):
        """初始化支付宝支付服务"""
        # 支付宝功能暂时注释（SDK结构需要适配）
        # from alipay_client import AlipayClient
        # self.alipay = AlipayClient()
        pass

    def create_wap_pay_order(self, order_no, amount, subject='发型迁移充值'):
        """
        创建H5手机网站支付订单

        Args:
            order_no: 订单号
            amount: 金额（元）
            subject: 商品标题

        Returns:
            dict: {
                'success': bool,
                'pay_url': str,
                'error': str
            }
        """
        try:
            result = self.alipay.create_wap_pay_order(
                order_no=order_no,
                amount=amount,
                subject=subject
            )
            return result
        except Exception as e:
            print(f"❌ 创建支付宝支付订单失败: {e}")
            return {
                'success': False,
                'error': str(e)
            }

    def verify_callback(self, request_data):
        """
        验证支付回调

        Args:
            request_data: Flask request 对象或 dict

        Returns:
            dict: {
                'success': bool,
                'data': dict,
                'error': str
            }
        """
        try:
            result = self.alipay.verify_callback(request_data)
            return result
        except Exception as e:
            print(f"❌ 验证支付宝支付回调失败: {e}")
            return {
                'success': False,
                'error': str(e)
            }

    def query_order(self, order_no):
        """
        查询订单状态

        Args:
            order_no: 订单号

        Returns:
            dict: {
                'success': bool,
                'trade_status': str,
                'error': str
            }
        """
        try:
            result = self.alipay.query_order(order_no)
            return result
        except Exception as e:
            return {
                'success': False,
                'error': str(e)
            }
