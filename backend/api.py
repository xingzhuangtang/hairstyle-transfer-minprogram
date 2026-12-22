#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
API路由模块
商业化相关API接口
"""

from flask import Blueprint, request, jsonify, g, current_app
from datetime import datetime
import json
import os
import re
import time
import certifi
import config
from auth import AuthService, login_required, vip_required, optional_login, is_developer
from sms_service import SMSService
from payment_service import PaymentService
from hair_service import HairService
from member_service import MemberService
from account_service import AccountService
from financial_service import FinancialService
from models import db, User, ConsumptionRecord, HistoryRecord, Device, Message, FinancialRecord, RechargeRecord
from sqlalchemy import func as sql_func

# 创建蓝图
api_bp = Blueprint('api', __name__, url_prefix='/api')


# ============================================
# 限流工具
# ============================================

_rate_limit_store = {}

def check_rate_limit(key, max_requests=5, window_seconds=60):
    """
    简单的内存限流检查
    
    Args:
        key: 限流键（如 IP 或手机号）
        max_requests: 时间窗口内最大请求数
        window_seconds: 时间窗口（秒）
    
    Returns:
        tuple: (allowed: bool, remaining: int, retry_after: int)
    """
    now = time.time()
    store_key = f"rate_limit:{key}"
    
    if store_key not in _rate_limit_store:
        _rate_limit_store[store_key] = []
    
    timestamps = _rate_limit_store[store_key]
    # 清理过期记录
    timestamps[:] = [t for t in timestamps if now - t < window_seconds]
    
    if len(timestamps) >= max_requests:
        oldest = min(timestamps)
        retry_after = int(window_seconds - (now - oldest)) + 1
        return False, 0, retry_after
    
    timestamps.append(now)
    remaining = max_requests - len(timestamps)
    return True, remaining, 0


def get_client_ip():
    """获取客户端真实IP"""
    if request.headers.get('X-Forwarded-For'):
        return request.headers.get('X-Forwarded-For').split(',')[0].strip()
    return request.remote_addr or 'unknown'


# ============================================
# 认证相关接口
# ============================================

@api_bp.route('/auth/wechat/login', methods=['POST'])
def wechat_login():
    """微信登录"""
    try:
        data = request.get_json()
        code = data.get('code')

        if not code:
            return jsonify({'error': '缺少code参数'}), 400

        # 获取设备信息（可选）
        device_info = data.get('device_info')
        
        # 获取微信昵称和头像（可选）
        nickname = data.get('nickname')
        avatar_url = data.get('avatar_url')

        auth_service = AuthService()
        result = auth_service.wechat_login(code, device_info=device_info, nickname=nickname, avatar_url=avatar_url)

        if result['success']:
            return jsonify(result)
        elif result.get('code') == 'ACCOUNT_DEACTIVATED':
            # DEACTIVATE_FIX_V1
            return jsonify({'success': False, 'error': result['error'],
                            'code': 'ACCOUNT_DEACTIVATED'}), 403
        else:
            return jsonify({'error': result['error']}), 400

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/auth/phone/send-code', methods=['POST'])
def send_sms_code():
    """发送短信验证码"""
    try:
        data = request.get_json()
        phone = data.get('phone')
        
        if not phone:
            return jsonify({'error': '缺少phone参数'}), 400
        
        # 限流：同一手机号每分钟最多5次
        allowed, _, retry_after = check_rate_limit(f"sms_phone:{phone}", max_requests=5, window_seconds=60)
        if not allowed:
            return jsonify({'error': f'发送过于频繁，请{retry_after}秒后重试'}), 429
        
        # 限流：同一IP每分钟最多10次
        client_ip = get_client_ip()
        allowed, _, retry_after = check_rate_limit(f"sms_ip:{client_ip}", max_requests=10, window_seconds=60)
        if not allowed:
            return jsonify({'error': f'请求过于频繁，请{retry_after}秒后重试'}), 429
        
        sms_service = SMSService()
        result = sms_service.send_code(phone)
        
        if result['success']:
            return jsonify(result)
        else:
            return jsonify({'error': result['error']}), 400
            
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/auth/phone/login', methods=['POST'])
def phone_login():
    """手机号登录"""
    try:
        data = request.get_json()
        phone = data.get('phone')
        code = data.get('code')
        device_info = data.get('device_info')
        
        if not phone or not code:
            return jsonify({'error': '缺少phone或code参数'}), 400
        
        auth_service = AuthService()
        result = auth_service.phone_login(phone, code, device_info=device_info)
        
        if result['success']:
            return jsonify(result)
        elif result.get('code') == 'ACCOUNT_DEACTIVATED':
            # DEACTIVATE_FIX_V1
            return jsonify({'success': False, 'error': result['error'],
                            'code': 'ACCOUNT_DEACTIVATED'}), 403
        else:
            return jsonify({'error': result['error']}), 400

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/auth/bind-phone', methods=['POST'])
@login_required
def bind_phone():
    """绑定手机号（支持账号合并）"""
    try:
        data = request.get_json()
        phone = data.get('phone')
        code = data.get('code')
        
        if not phone or not code:
            return jsonify({'error': '缺少phone或code参数'}), 400
        
        user = g.current_user
        auth_service = AuthService()
        result = auth_service.bind_phone_with_merge(user.id, phone, code)

        if result['success']:
            return jsonify(result)
        elif result.get('code') == 'ACCOUNT_DEACTIVATED':
            # DEACTIVATE_FIX_V1
            return jsonify({'success': False, 'error': result['error'],
                            'code': 'ACCOUNT_DEACTIVATED'}), 403
        else:
            return jsonify({'error': result['error']}), 400

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/auth/merge-account', methods=['POST'])
@login_required
def merge_account():
    """合并账号（当手机号已被其他用户绑定时）"""
    try:
        data = request.get_json()
        phone = data.get('phone')
        code = data.get('code')
        
        if not phone or not code:
            return jsonify({'error': '缺少phone或code参数'}), 400
        
        user = g.current_user
        auth_service = AuthService()
        result = auth_service.bind_phone_with_merge(user.id, phone, code)

        if result['success']:
            return jsonify(result)
        elif result.get('code') == 'ACCOUNT_DEACTIVATED':
            # DEACTIVATE_FIX_V1
            return jsonify({'success': False, 'error': result['error'],
                            'code': 'ACCOUNT_DEACTIVATED'}), 403
        else:
            return jsonify({'error': result['error']}), 400

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/auth/get-session-key', methods=['POST'])
@login_required
def get_session_key():
    """用 wx.login 的 code 换取 session_key（用于虚拟支付签名）"""
    try:
        import requests as http_requests
        from config import get_config
        
        data = request.get_json()
        code = data.get('code')
        
        if not code:
            return jsonify({'success': False, 'error': '缺少 code 参数'}), 400
        
        cfg = get_config()
        url = "https://api.weixin.qq.com/sns/jscode2session"
        params = {
            "appid": cfg.WECHAT_APP_ID,
            "secret": cfg.WECHAT_APP_SECRET,
            "js_code": code,
            "grant_type": "authorization_code",
        }
        
        response = http_requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        result = response.json()
        
        if "errcode" in result:
            return jsonify({'success': False, 'error': result['errmsg']}), 400
        
        session_key = result.get("session_key")
        if not session_key:
            return jsonify({'success': False, 'error': '获取 session_key 失败'}), 500
        
        return jsonify({
            'success': True,
            'session_key': session_key
        })
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# ============================================
# 用户相关接口
# ============================================

@api_bp.route('/user/info', methods=['GET'])
@optional_login
def get_user_info():
    """获取用户信息（支持游客）"""
    try:
        user = g.current_user

        # 游客或未登录用户
        if not user:
            return jsonify({
                'success': True,
                'user': None,
                'balance': {'scissor_hairs': 0, 'comb_hairs': 0, 'total': 0},
                'is_guest': True
            })

        hair_service = HairService()
        member_service = MemberService()

        from auth import is_experiment_user
        return jsonify({
            'success': True,
            'user': user.to_dict(),
            'balance': hair_service.get_user_balance(user),
            'member': member_service.get_member_info(user),
            'experiment_mode': is_experiment_user(user.id),
        })

    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@api_bp.route('/account/check-guest-bonus', methods=['POST'])
@login_required
def check_guest_bonus():
    """OLD_COPY_FIX_V1: 续赠已下线。兼容旧前端调用，只返回无续赠
    与注册引导，不再发放、不再返回可领取时间字段。"""
    return jsonify({
        'success': True,
        'bonus_added': False,
        'hairs': 0,
        'action': 'register',
        'code': 'NO_AUTO_RENEW',
        'message': '免费额度无续赠；游客完成新用户注册，再送 3 次免费生成（264 根发丝）',
    })


@api_bp.route('/guest/bonus-status', methods=['GET'])
@login_required
def guest_bonus_status():
    """获取游客额度使用状态"""
    try:
        user = g.current_user
        account_service = AccountService()

        return jsonify({
            'success': True,
            'user_type': user.user_type,
            'bonus_used_count': user.guest_bonus_used_count,
            'max_bonus_per_year': account_service.guest_max_bonus_per_year,
            'remaining_bonus': account_service.guest_max_bonus_per_year - user.guest_bonus_used_count,
            'last_bonus_time': user.last_guest_bonus_time.isoformat() if user.last_guest_bonus_time else None
        })

    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@api_bp.route('/user/update', methods=['PUT'])
@login_required
def update_user_info():
    """更新用户信息"""
    try:
        data = request.get_json()
        user = g.current_user
        
        # 更新允许的字段
        if 'nickname' in data:
            user.nickname = data['nickname']
        if 'avatar_url' in data:
            user.avatar_url = data['avatar_url']
        
        db.session.commit()
        
        return jsonify({
            'success': True,
            'user': user.to_dict()
        })
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@api_bp.route('/user/test-recharge', methods=['POST'])
@login_required
def test_recharge():
    """
    测试充值接口（仅开发环境）
    用于开发测试时快速给用户充值发丝
    """
    try:
        # 检查是否为开发环境
        from config import get_config
        config = get_config()
        if not config.DEBUG:
            return jsonify({'error': '此接口仅在开发环境可用'}), 403

        data = request.get_json()
        user = g.current_user

        # 获取充值数量（默认88根）
        comb_hairs = data.get('comb_hairs', 88)
        scissor_hairs = data.get('scissor_hairs', 0)

        # 充值到用户账户
        user.comb_hairs += comb_hairs
        user.scissor_hairs += scissor_hairs

        db.session.commit()

        print(f"✅ 测试充值成功: user_id={user.id}, comb_hairs=+{comb_hairs}, scissor_hairs=+{scissor_hairs}")

        return jsonify({
            'success': True,
            'message': f'测试充值成功！获得{comb_hairs}根梳子发丝和{scissor_hairs}根剪刀发丝',
            'user': user.to_dict()
        })

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


# ============================================
# 设备管理相关接口
# ============================================

@api_bp.route('/device/list', methods=['GET'])
@optional_login
def list_devices():
    """获取用户绑定的设备列表（支持游客）"""
    try:
        user = g.current_user

        # 游客模式返回空设备列表
        if not user:
            return jsonify({
                'success': True,
                'devices': [],
                'device_count': 0,
                'max_devices': 2,
                'is_guest': True
            })

        devices = Device.query.filter_by(user_id=user.id).order_by(Device.bound_at.desc()).all()

        return jsonify({
            'success': True,
            'devices': [d.to_dict() for d in devices],
            'device_count': len(devices),
            'max_devices': 2
        })

    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@api_bp.route('/device/bind', methods=['POST'])
@login_required
def bind_device():
    """绑定设备（游客首次访问自动调用）"""
    try:
        data = request.get_json()
        device_id = data.get('device_id')
        device_name = data.get('device_name', '未知设备')
        device_type = data.get('device_type', 'unknown')

        if not device_id:
            return jsonify({'error': '缺少device_id参数'}), 400

        user = g.current_user

        # 检查设备是否已被当前用户绑定
        existing_device = Device.query.filter_by(user_id=user.id, device_id=device_id).first()
        if existing_device:
            # 更新最后活跃时间
            existing_device.last_active_at = datetime.now()
            db.session.commit()
            return jsonify({
                'success': True,
                'message': '设备已绑定',
                'device': existing_device.to_dict()
            })

        # 检查是否已达到最大设备数
        device_count = Device.query.filter_by(user_id=user.id).count()
        if device_count >= 2:
            return jsonify({
                'success': False,
                'error': '已达到最大设备绑定数量（2个）',
                'code': 'MAX_DEVICES_REACHED'
            }), 400

        # 检查设备是否已被其他用户绑定
        other_user_device = Device.query.filter_by(device_id=device_id).first()
        if other_user_device and other_user_device.user_id != user.id:
            return jsonify({
                'success': False,
                'error': '该设备已被其他账户绑定',
                'code': 'DEVICE_ALREADY_BOUND'
            }), 400

        # 创建新设备记录
        new_device = Device(
            user_id=user.id,
            device_id=device_id,
            device_name=device_name,
            device_type=device_type,
            is_primary=(device_count == 0)  # 第一个设备设为主设备
        )
        db.session.add(new_device)
        db.session.commit()

        # 如果用户还没有 device_id，设置它（永不改变的金线）
        if not user.device_id:
            user.device_id = device_id
            db.session.commit()

        return jsonify({
            'success': True,
            'message': '设备绑定成功',
            'device': new_device.to_dict()
        })

    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


@api_bp.route('/device/unbind', methods=['POST'])
@login_required
def unbind_device():
    """解绑设备"""
    try:
        data = request.get_json()
        device_id = data.get('device_id')

        if not device_id:
            return jsonify({'error': '缺少device_id参数'}), 400

        user = g.current_user

        # 查找设备
        device = Device.query.filter_by(user_id=user.id, device_id=device_id).first()
        if not device:
            return jsonify({'error': '设备不存在'}), 404

        # 检查是否至少保留一个设备
        device_count = Device.query.filter_by(user_id=user.id).count()
        if device_count <= 1:
            return jsonify({
                'success': False,
                'error': '至少需要保留一个设备',
                'code': 'MIN_DEVICES_REQUIRED'
            }), 400

        db.session.delete(device)
        db.session.commit()

        return jsonify({
            'success': True,
            'message': '设备解绑成功'
        })

    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': str(e)}), 500


# ============================================
# 充值相关接口
# ============================================

@api_bp.route('/recharge/rules', methods=['GET'])
def get_recharge_rules():
    """获取充值规则"""
    try:
        from config import RECHARGE_RULES, NORMAL_RECHARGE_RULES, VIP_RECHARGE_RULES

        # 返回两种规则
        rules = {
            'normal': [],
            'vip': []
        }

        for amount, rule in NORMAL_RECHARGE_RULES.items():
            rules['normal'].append({
                'amount': amount,
                'scissor_hairs': rule['scissor_hairs'],
                'comb_hairs': rule['comb_hairs'],
                'total_hairs': rule['scissor_hairs'] + rule['comb_hairs']
            })

        for amount, rule in VIP_RECHARGE_RULES.items():
            rules['vip'].append({
                'amount': amount,
                'scissor_hairs': rule['scissor_hairs'],
                'comb_hairs': rule['comb_hairs'],
                'total_hairs': rule['scissor_hairs'] + rule['comb_hairs']
            })

        return jsonify({'success': True, 'rules': rules})

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/recharge/create-order', methods=['POST'])
@login_required
def create_recharge_order():
    """创建充值订单"""
    try:
        data = request.get_json()
        amount = data.get('amount')
        payment_method = data.get('payment_method')
        
        if not amount or not payment_method:
            return jsonify({'error': '缺少amount或payment_method参数'}), 400
        
        user = g.current_user
        payment_service = PaymentService()
        result = payment_service.create_recharge_order(user.id, amount, payment_method, user=user)
        
        if result['success']:
            return jsonify(result)
        else:
            return jsonify({'error': result['error']}), 400
            
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/recharge/pay', methods=['POST'])
@login_required
def pay_recharge():
    """支付充值 - 支持微信支付"""
    try:
        data = request.get_json()
        order_no = data.get('order_no')
        payment_method = data.get('payment_method')

        if not order_no or not payment_method:
            return jsonify({'error': '缺少order_no或payment_method参数'}), 400

        user = g.current_user

        # 规范化支付方式
        if payment_method == 'wxpay':
            payment_method = 'wechat'

        # 根据支付方式调用对应的支付接口
        if payment_method == 'wechat':
            from payment_service import WeChatPayService
            from models import RechargeRecord

            # 查询订单信息
            order = RechargeRecord.query.filter_by(order_no=order_no).first()

            if not order:
                return jsonify({'error': '订单不存在'}), 404

            # 验证订单所属用户
            if order.user_id != user.id:
                return jsonify({'error': '无权操作此订单'}), 403

            # 验证订单状态
            if order.payment_status == 'success':
                return jsonify({'error': '订单已支付'}), 400

            if order.payment_status == 'cancelled':
                return jsonify({'error': '订单已取消'}), 400

            # 创建微信支付订单
            if not user.openid:
                return jsonify({
                    'error': '充值功能需要绑定微信账号，请先通过微信登录',
                    'code': 'NEED_WECHAT_BIND'
                }), 400

            wechat_service = WeChatPayService()
            result = wechat_service.create_jsapi_order(
                order_no=order_no,
                amount=float(order.amount),
                openid=user.openid,
                body='发型迁移充值'
            )

            if result['success']:
                return jsonify({
                    'success': True,
                    'prepay_id': result['prepay_id'],
                    'wxpay_params': result['wxpay_params']
                })
            else:
                return jsonify({'error': result['error']}), 400

        elif payment_method == 'alipay':
            # 支付宝H5支付
            from payment_service import AlipayService
            from models import RechargeRecord

            # 查询订单信息
            order = RechargeRecord.query.filter_by(order_no=order_no).first()

            if not order:
                return jsonify({'error': '订单不存在'}), 404

            # 验证订单所属用户
            if order.user_id != user.id:
                return jsonify({'error': '无权操作此订单'}), 403

            # 验证订单状态
            if order.payment_status == 'success':
                return jsonify({'error': '订单已支付'}), 400

            if order.payment_status == 'cancelled':
                return jsonify({'error': '订单已取消'}), 400

            # 创建支付宝H5支付订单
            alipay_service = AlipayService()
            result = alipay_service.create_wap_pay_order(
                order_no=order_no,
                amount=float(order.amount),
                subject='发型迁移充值'
            )

            if result['success']:
                # 返回支付URL
                pay_url = result['pay_url']

                # 构建H5支付页面的完整URL
                from config import get_config
                config = get_config()
                base_url = config.get_config_by_prefix('FLASK_').get('SERVER_NAME', 'localhost:5003')

                # 如果是本地开发，使用http；生产环境使用https
                if 'localhost' in base_url or '127.0.0.1' in base_url:
                    base_url = 'http://' + base_url
                else:
                    base_url = 'https://' + base_url

                h5_pay_url = f"{base_url}/pay/alipay/h5?order_no={order_no}&amount={order.amount}&pay_url={pay_url}"

                return jsonify({
                    'success': True,
                    'h5_pay_url': h5_pay_url,
                    'pay_url': pay_url
                })
            else:
                return jsonify({'error': result['error']}), 400

        else:
            # 不支持的支付方式
            return jsonify({'error': '不支持的支付方式，仅支持微信支付'}), 400

    except Exception as e:
        print(f"❌ 支付充值失败: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@api_bp.route('/recharge/orders', methods=['GET'])
@login_required
def get_recharge_orders():
    """获取充值订单列表"""
    try:
        user = g.current_user
        page = request.args.get('page', 1, type=int)
        page_size = request.args.get('page_size', 20, type=int)
        
        from models import RechargeRecord
        query = RechargeRecord.query.filter_by(user_id=user.id).order_by(
            RechargeRecord.created_at.desc()
        )
        
        total = query.count()
        orders = query.offset((page - 1) * page_size).limit(page_size).all()
        
        return jsonify({
            'orders': [o.to_dict() for o in orders],
            'total': total,
            'page': page,
            'page_size': page_size
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/recharge/order/status', methods=['GET'])
@login_required
def get_recharge_order_status():
    """查询单个充值订单状态"""
    try:
        user = g.current_user
        order_no = request.args.get('order_no')

        if not order_no:
            return jsonify({'error': '缺少订单号'}), 400

        from models import RechargeRecord
        order = RechargeRecord.query.filter_by(
            user_id=user.id,
            order_no=order_no
        ).first()

        if not order:
            return jsonify({'error': '订单不存在'}), 404

        return jsonify({
            'success': True,
            'order_no': order.order_no,
            'amount': float(order.amount),
            'scissor_hairs': order.scissor_hairs,
            'comb_hairs': order.comb_hairs,
            'payment_method': order.payment_method,
            'payment_status': order.payment_status,
            'paid_at': order.paid_at.isoformat() if order.paid_at else None,
            'created_at': order.created_at.isoformat()
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/recharge/query-wechat/<order_no>', methods=['GET'])
@login_required
def query_wechat_pay_status(order_no):
    """主动查询微信支付状态（当回调未到达时使用）"""
    try:
        from models import RechargeRecord
        from payment_service import WeChatPayService, PaymentService

        user = g.current_user
        order = RechargeRecord.query.filter_by(
            user_id=user.id,
            order_no=order_no
        ).first()

        if not order:
            return jsonify({'error': '订单不存在'}), 404

        # 如果订单已经是 success，直接返回
        if order.payment_status == 'success':
            return jsonify({
                'success': True,
                'payment_status': 'success',
                'source': 'local'
            })

        # 调用微信支付 API 查询订单状态
        wechat_service = WeChatPayService()
        result = wechat_service.wechat_pay.query_order(order_no)

        if result.get('success'):
            trade_state = result.get('trade_state')

            if trade_state == 'SUCCESS':
                # 支付成功，处理订单
                payment_service = PaymentService()
                transaction_id = result.get('transaction_id', f"QUERY_{order_no}")
                process_result = payment_service.process_recharge_success(
                    order_no=order_no,
                    transaction_id=transaction_id
                )

                if process_result['success']:
                    return jsonify({
                        'success': True,
                        'payment_status': 'success',
                        'source': 'wechat_query'
                    })
                else:
                    return jsonify({
                        'success': False,
                        'error': process_result.get('error', '处理失败')
                    })
            elif trade_state in ['CLOSED', 'REVOKED', 'PAYERROR']:
                # 支付失败或关闭
                order.payment_status = 'failed'
                db.session.commit()
                return jsonify({
                    'success': True,
                    'payment_status': 'failed',
                    'source': 'wechat_query'
                })
            else:
                # 仍在支付中
                return jsonify({
                    'success': True,
                    'payment_status': 'pending',
                    'source': 'wechat_query'
                })
        else:
            return jsonify({
                'success': False,
                'error': result.get('error', '查询失败')
            })

    except Exception as e:
        print(f"❌ 查询微信支付状态异常: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


@api_bp.route('/recharge/callback/wechat', methods=['POST'])
def wechat_pay_callback():
    """微信支付回调 - 统一处理充值和会员订单"""
    try:
        from payment_service import WeChatPayService, PaymentService

        # 获取回调数据
        request_data = request.get_json()

        # 验证签名并解密数据
        wechat_service = WeChatPayService()
        verify_result = wechat_service.verify_callback(request_data)

        if not verify_result['success']:
            print(f"❌ 微信支付回调验证失败：{verify_result['error']}")
            return jsonify(wechat_service.wechat_pay.generate_response(
                success=False,
                message=verify_result['error']
            ))

        # 处理订单
        order_no = verify_result['data']['order_no']
        transaction_id = verify_result['data']['transaction_id']

        print(f"\n📨 收到微信支付回调")
        print(f"   订单号：{order_no}")
        print(f"   微信订单号：{transaction_id}")

        payment_service = PaymentService()

        # 根据订单号前缀判断订单类型
        if order_no.startswith('MB'):
            # 会员订单
            print(f"   订单类型：会员订单")
            process_result = payment_service.process_member_success(
                order_no=order_no,
                transaction_id=transaction_id
            )
            order_type = '会员订单'
        else:
            # 充值订单（默认）
            print(f"   订单类型：充值订单")
            process_result = payment_service.process_recharge_success(
                order_no=order_no,
                transaction_id=transaction_id
            )
            order_type = '充值订单'

        if process_result['success']:
            print(f"✅ {order_type}处理成功")
            return jsonify(wechat_service.wechat_pay.generate_response(
                success=True,
                message='OK'
            ))
        else:
            print(f"❌ 处理{order_type}失败：{process_result['error']}")
            return jsonify(wechat_service.wechat_pay.generate_response(
                success=False,
                message=process_result['error']
            ))

    except Exception as e:
        print(f"❌ 微信支付回调处理异常：{e}")
        import traceback
        traceback.print_exc()
        from payment_service import WeChatPayService
        wechat_service = WeChatPayService()
        return jsonify(wechat_service.wechat_pay.generate_response(
            success=False,
            message=str(e)
        ))


@api_bp.route('/recharge/callback/refund', methods=['POST'])
def wechat_refund_callback():
    """微信退款回调 - 自动扣回发丝"""
    import logging
    import json
    from logging_config import log_security_event

    refund_logger = logging.getLogger('refund')
    refund_logger.setLevel(logging.INFO)

    # 退款回调独立日志文件
    if not refund_logger.handlers:
        handler = logging.FileHandler('logs/refund_callback.log', encoding='utf-8')
        handler.setFormatter(logging.Formatter(
            '%(asctime)s [%(levelname)s] %(message)s'
        ))
        refund_logger.addHandler(handler)

    try:
        from payment_service import WeChatPayService, PaymentService

        request_data = request.get_json()
        ip = request.remote_addr

        refund_logger.info(f"[REFUND_CALLBACK] 收到回调请求, IP={ip}")

        wechat_service = WeChatPayService()
        verify_result = wechat_service.verify_refund_callback(request_data)

        if not verify_result['success']:
            error_msg = verify_result.get('error', '未知错误')
            refund_logger.warning(f"[REFUND_CALLBACK] 验证失败: {error_msg}, IP={ip}")
            log_security_event(
                event_type='refund_callback_verify_failed',
                details={'error': error_msg, 'ip': ip}
            )
            return jsonify(wechat_service.wechat_pay.generate_response(
                success=False,
                message=error_msg
            ))

        order_no = verify_result['data']['order_no']
        refund_no = verify_result['data']['refund_no']
        refund_amount = verify_result['data']['amount']
        refund_id = verify_result['data'].get('refund_id', '')

        refund_logger.info(
            f"[REFUND_CALLBACK] 验证通过: order_no={order_no}, refund_no={refund_no}, "
            f"refund_id={refund_id}, amount={refund_amount}"
        )

        # 带重试的退款处理（最多3次）
        payment_service = PaymentService()
        max_retries = 3
        last_error = None

        for attempt in range(1, max_retries + 1):
            try:
                process_result = payment_service.process_refund_success(
                    order_no=order_no,
                    refund_no=refund_no,
                    refund_amount=refund_amount
                )

                if process_result['success']:
                    user_id = process_result.get('user_id')
                    deduct_scissor = process_result.get('deducted_scissor', 0)
                    deduct_comb = process_result.get('deducted_comb', 0)

                    refund_logger.info(
                        f"[REFUND_CALLBACK] 处理成功: user_id={user_id}, "
                        f"扣回 scissor={deduct_scissor}, comb={deduct_comb}, "
                        f"attempt={attempt}"
                    )

                    return jsonify(wechat_service.wechat_pay.generate_response(
                        success=True,
                        message='OK'
                    ))
                else:
                    last_error = process_result.get('error', '未知错误')
                    # 如果是"已退款"则认为是正常重复回调
                    if '已退款' in last_error:
                        refund_logger.info(
                            f"[REFUND_CALLBACK] 订单已退款（重复回调，正常）: order_no={order_no}"
                        )
                        return jsonify(wechat_service.wechat_pay.generate_response(
                            success=True,
                            message='OK'
                        ))
                    refund_logger.warning(
                        f"[REFUND_CALLBACK] 处理失败 (attempt {attempt}/{max_retries}): {last_error}"
                    )
                    if attempt < max_retries:
                        import time
                        time.sleep(1)
                        continue
                    break

            except Exception as e:
                last_error = str(e)
                refund_logger.warning(
                    f"[REFUND_CALLBACK] 处理异常 (attempt {attempt}/{max_retries}): {last_error}"
                )
                if attempt < max_retries:
                    import time
                    time.sleep(1)

        # 所有重试均失败
        refund_logger.error(
            f"[REFUND_CALLBACK] 退款处理最终失败: order_no={order_no}, "
            f"refund_no={refund_no}, error={last_error}"
        )
        log_security_event(
            event_type='refund_callback_process_failed',
            details={
                'order_no': order_no,
                'refund_no': refund_no,
                'refund_id': refund_id,
                'amount': refund_amount,
                'error': last_error
            },
            level='ERROR'
        )
        return jsonify(wechat_service.wechat_pay.generate_response(
            success=False,
            message=last_error or '处理失败'
        ))

    except Exception as e:
        refund_logger.error(f"[REFUND_CALLBACK] 回调处理异常: {e}")
        import traceback
        traceback.print_exc()
        log_security_event(
            event_type='refund_callback_exception',
            details={'error': str(e)},
            level='CRITICAL'
        )
        from payment_service import WeChatPayService
        wechat_service = WeChatPayService()
        return jsonify(wechat_service.wechat_pay.generate_response(
            success=False,
            message=str(e)
        ))


@api_bp.route('/recharge/callback/alipay', methods=['POST'])
def alipay_pay_callback():
    """支付宝支付回调 - 充值"""
    try:
        from payment_service import AlipayService, PaymentService

        # 获取回调数据（支付宝使用form-data）
        request_data = request

        print(f"\n📨 收到支付宝支付回调 (充值)")

        # 验证签名
        alipay_service = AlipayService()
        verify_result = alipay_service.verify_callback(request_data)

        if not verify_result['success']:
            print(f"❌ 支付宝回调验证失败: {verify_result['error']}")
            return 'failure'

        # 处理订单
        order_no = verify_result['data']['order_no']
        transaction_id = verify_result['data']['trade_no']

        print(f"   订单号: {order_no}")
        print(f"   支付宝交易号: {transaction_id}")

        payment_service = PaymentService()
        process_result = payment_service.process_recharge_success(
            order_no=order_no,
            transaction_id=transaction_id
        )

        if process_result['success']:
            print(f"✅ 充值订单处理成功")
            return 'success'
        else:
            print(f"❌ 处理充值失败: {process_result['error']}")
            return 'failure'

    except Exception as e:
        print(f"❌ 支付宝回调处理异常: {e}")
        import traceback
        traceback.print_exc()
        return 'failure'


# ============================================
# 会员相关接口
# ============================================

@api_bp.route('/member/info', methods=['GET'])
@login_required
def get_member_info():
    """获取会员信息"""
    try:
        user = g.current_user
        member_service = MemberService()
        result = member_service.get_member_info(user)
        
        return jsonify(result)
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/member/buy', methods=['POST'])
@login_required
def buy_member():
    """购买会员"""
    try:
        data = request.get_json()
        payment_method = data.get('payment_method')
        
        if not payment_method:
            return jsonify({'error': '缺少payment_method参数'}), 400
        
        user = g.current_user
        payment_service = PaymentService()
        result = payment_service.create_member_order(user.id, payment_method)
        
        if result['success']:
            return jsonify(result)
        else:
            return jsonify({'error': result['error']}), 400
            
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/member/pay', methods=['POST'])
@login_required
def pay_member():
    """支付会员订单 - 支持微信支付"""
    try:
        data = request.get_json()
        order_no = data.get('order_no')
        payment_method = data.get('payment_method')

        if not order_no or not payment_method:
            return jsonify({'error': '缺少 order_no 或 payment_method 参数'}), 400

        user = g.current_user

        # 规范化支付方式
        if payment_method == 'wxpay':
            payment_method = 'wechat'

        if payment_method == 'wechat':
            from payment_service import WeChatPayService
            from models import MemberOrder

            order = MemberOrder.query.filter_by(order_no=order_no).first()
            if not order:
                return jsonify({'error': '订单不存在'}), 404
            if order.user_id != user.id:
                return jsonify({'error': '无权操作此订单'}), 403
            if order.payment_status == 'success':
                return jsonify({'error': '订单已支付'}), 400

            wechat_service = WeChatPayService()
            result = wechat_service.create_jsapi_order(
                order_no=order_no,
                amount=float(order.amount),
                openid=user.openid,
                body='发型迁移陪跑会员'
            )

            if result['success']:
                return jsonify({
                    'success': True,
                    'prepay_id': result['prepay_id'],
                    'wxpay_params': result['wxpay_params']
                })
            else:
                return jsonify({'error': result['error']}), 400

        elif payment_method == 'alipay':
            from payment_service import AlipayService
            from models import MemberOrder

            order = MemberOrder.query.filter_by(order_no=order_no).first()
            if not order:
                return jsonify({'error': '订单不存在'}), 404
            if order.user_id != user.id:
                return jsonify({'error': '无权操作此订单'}), 403
            if order.payment_status == 'success':
                return jsonify({'error': '订单已支付'}), 400

            alipay_service = AlipayService()
            result = alipay_service.create_wap_pay_order(
                order_no=order_no,
                amount=float(order.amount),
                subject='发型迁移陪跑会员'
            )

            if result['success']:
                return jsonify({
                    'success': True,
                    'h5_pay_url': result['pay_url']
                })
            else:
                return jsonify({'error': result['error']}), 400

        else:
            return jsonify({'error': '不支持的支付方式'}), 400

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/member/orders', methods=['GET'])
@login_required
def get_member_orders():
    """获取会员订单列表"""
    try:
        user = g.current_user
        page = request.args.get('page', 1, type=int)
        page_size = request.args.get('page_size', 20, type=int)
        
        member_service = MemberService()
        result = member_service.get_member_orders(user, page, page_size)
        
        return jsonify(result)

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/member/callback/wechat', methods=['POST'])
def member_pay_callback():
    """微信支付回调 - 会员购买"""
    try:
        from payment_service import WeChatPayService, PaymentService

        # 获取回调数据
        request_data = request.get_json()

        print(f"\n📨 收到微信支付回调 (会员购买)")

        # 验证签名并解密数据
        wechat_service = WeChatPayService()
        verify_result = wechat_service.verify_callback(request_data)

        if not verify_result['success']:
            print(f"❌ 会员支付回调验证失败: {verify_result['error']}")
            return jsonify(wechat_service.wechat_pay.generate_response(
                success=False,
                message=verify_result['error']
            ))

        # 处理会员订单
        order_no = verify_result['data']['order_no']
        transaction_id = verify_result['data']['transaction_id']

        print(f"   订单号: {order_no}")
        print(f"   微信订单号: {transaction_id}")

        payment_service = PaymentService()
        process_result = payment_service.process_member_success(
            order_no=order_no,
            transaction_id=transaction_id
        )

        if process_result['success']:
            print(f"✅ 会员订单处理成功")
            return jsonify(wechat_service.wechat_pay.generate_response(
                success=True,
                message='OK'
            ))
        else:
            print(f"❌ 处理会员购买失败: {process_result['error']}")
            return jsonify(wechat_service.wechat_pay.generate_response(
                success=False,
                message=process_result['error']
            ))

    except Exception as e:
        print(f"❌ 会员支付回调处理异常: {e}")
        import traceback
        traceback.print_exc()
        from payment_service import WeChatPayService
        wechat_service = WeChatPayService()
        return jsonify(wechat_service.wechat_pay.generate_response(
            success=False,
            message=str(e)
        ))


# ============================================
# 头发丝消费相关接口
# ============================================

@api_bp.route('/consume/check', methods=['GET'])
@login_required
def check_hair_balance():
    """检查头发丝余额"""
    try:
        user = g.current_user
        hair_service = HairService()
        result = hair_service.get_user_balance(user)
        
        return jsonify(result)
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/consume/records', methods=['GET'])
@login_required
def get_consumption_records():
    """获取消费记录列表"""
    try:
        user = g.current_user
        page = request.args.get('page', 1, type=int)
        page_size = request.args.get('page_size', 20, type=int)
        
        hair_service = HairService()
        result = hair_service.get_consumption_records(user, page, page_size)
        
        return jsonify(result)
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================
# 历史记录相关接口（vip 会员专属）
# ============================================

@api_bp.route('/history/list', methods=['GET'])
@vip_required
def get_history_records():
    """获取历史记录列表"""
    try:
        user = g.current_user
        page = request.args.get('page', 1, type=int)
        page_size = request.args.get('page_size', 20, type=int)

        # HIST_IMG_V5: 视频类存量记录（短剧误入图片历史）不返回
        query = HistoryRecord.query.filter_by(user_id=user.id).filter(
            HistoryRecord.service_type.notin_(['drawing_video', 'drawing_video_creative'])
        ).order_by(
            HistoryRecord.created_at.desc()
        )

        total = query.count()
        records = query.offset((page - 1) * page_size).limit(page_size).all()

        return jsonify({
            'records': [r.to_dict() for r in records],
            'total': total,
            'page': page,
            'page_size': page_size
        })

    except Exception as e:
        import logging
        logging.error(f'History list error: {e}')
        return jsonify({'error': '服务器内部错误'}), 500


@api_bp.route('/history/download', methods=['GET'])
@vip_required
def download_history_record():
    """下载历史记录图片"""
    try:
        record_id = request.args.get('record_id')

        if not record_id:
            return jsonify({'error': '缺少record_id参数'}), 400

        user = g.current_user
        record = HistoryRecord.query.filter_by(
            id=record_id,
            user_id=user.id
        ).first()

        if not record:
            return jsonify({'error': '记录不存在'}), 404

        image_type = request.args.get('type', 'result')  # result, sketch, original, customer

        # 根据类型获取对应的图片 URL
        image_url = None
        if image_type == 'result':
            image_url = record.result_url
        elif image_type == 'sketch':
            image_url = record.sketch_url
        elif image_type == 'original':
            image_url = record.original_hair_url
        elif image_type == 'customer':
            image_url = record.customer_image_url
        else:
            return jsonify({'error': '不支持的图片类型'}), 400

        if not image_url:
            return jsonify({'error': '该类型图片不存在'}), 404

        # 这里需要返回图片URL或直接返回图片

        return jsonify({
            'success': True,
            'download_url': image_url,
            'image_type': image_type,
            'record_id': record_id
        })

    except Exception as e:
        import logging
        logging.error(f'History download error: {e}')
        return jsonify({'error': '服务器内部错误'}), 500


@api_bp.route('/history/delete', methods=['DELETE'])
@vip_required
def delete_history_record():
    """删除历史记录（包括图片）"""
    try:
        record_id = request.args.get('record_id')
        
        if not record_id:
            return jsonify({'error': '缺少record_id参数'}), 400
        
        user = g.current_user
        record = HistoryRecord.query.filter_by(
            id=record_id,
            user_id=user.id
        ).first()
        
        if not record:
            return jsonify({'error': '记录不存在'}), 404
        
        # 删除图片文件
        from member_service import MemberService
        member_service = MemberService()
        
        if record.result_url:
            member_service._delete_image_file(record.result_url)
        
        if record.sketch_url:
            member_service._delete_image_file(record.sketch_url)
        
        # 删除数据库记录
        db.session.delete(record)
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': '删除成功'
        })
        
    except Exception as e:
        db.session.rollback()
        import logging
        logging.error(f'History delete error: {e}')
        return jsonify({'error': '服务器内部错误'}), 500


# ============================================
# 短剧视频历史记录接口（所有用户可用）
# ============================================

@api_bp.route('/drama-history/list', methods=['GET'])
@login_required
def get_drama_history_records():
    """获取短剧视频历史记录列表"""
    try:
        user = g.current_user
        page = request.args.get('page', 1, type=int)
        page_size = request.args.get('page_size', 20, type=int)
        
        # 限制每页数量
        page_size = min(page_size, 50)
        
        from models import DramaHistoryRecord
        from datetime import datetime
        
        # 查询未过期的记录
        now = datetime.now()
        query = DramaHistoryRecord.query.filter_by(user_id=user.id)
        
        # 按创建时间倒序
        query = query.order_by(DramaHistoryRecord.created_at.desc())
        
        # 分页
        pagination = query.paginate(page=page, per_page=page_size, error_out=False)
        
        records = []
        for record in pagination.items:
            record_dict = record.to_dict()
            # 如果已过期，标记为过期但仍返回
            records.append(record_dict)
        
        return jsonify({
            'success': True,
            'records': records,
            'page': page,
            'page_size': page_size,
            'total': pagination.total,
            'has_more': pagination.has_next
        })
        
    except Exception as e:
        import logging
        logging.error(f'Drama history list error: {e}')
        return jsonify({'error': '服务器内部错误'}), 500


@api_bp.route('/drama-history/delete', methods=['DELETE'])
@login_required
def delete_drama_history_record():
    """删除短剧视频历史记录"""
    try:
        record_id = request.args.get('record_id')
        
        if not record_id:
            return jsonify({'error': '缺少record_id参数'}), 400
        
        user = g.current_user
        from models import DramaHistoryRecord
        
        record = DramaHistoryRecord.query.filter_by(
            id=record_id,
            user_id=user.id
        ).first()
        
        if not record:
            return jsonify({'error': '记录不存在'}), 404
        
        # 删除视频文件
        if record.video_url:
            try:
                # 解析本地路径
                if '/static/results/' in record.video_url:
                    filename = record.video_url.split('/static/results/')[-1]
                    local_path = os.path.join(current_app.config.get('RESULT_FOLDER', 'static/results'), filename)
                    if os.path.exists(local_path):
                        os.remove(local_path)
            except Exception as e:
                import logging
                logging.warning(f'删除视频文件失败: {e}')
        
        # 删除数据库记录
        db.session.delete(record)
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': '删除成功'
        })
        
    except Exception as e:
        db.session.rollback()
        import logging
        logging.error(f'Drama history delete error: {e}')
        return jsonify({'error': '服务器内部错误'}), 500


# ============================================
# 账户服务相关接口
# ============================================

@api_bp.route('/account/register-bonus', methods=['POST'])
@login_required
def register_bonus():
    """注册赠送补发（PROMISE_FIX_V1）

    正常注册已在绑手机事务内自动发放；本接口只给修复前注册、没领到的
    老用户补发。必须已绑定手机号，未绑手机的游客拒绝；原子防重，
    重复调用不双领。
    """
    try:
        from account_service import AccountService
        account_service = AccountService()
        user = g.current_user

        result = account_service.register_user(user)

        if result['success']:
            result['user'] = user.to_dict()
            return jsonify(result)
        else:
            status = 403 if result.get('code') == 'NOT_REGISTERED' else 400
            return jsonify({'error': result['error'],
                            'code': result.get('code')}), status

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/account/check-bonus', methods=['POST'])
@login_required
def check_bonus():
    """OLD_COPY_FIX_V1: 余额不足自动赠送已下线。兼容旧调用，只返回
    无续赠与注册/充值引导，不再发放、不再返回可领取时间字段。"""
    user = g.current_user
    if getattr(user, 'user_type', None) == 'guest':
        action = 'register'
        message = '免费额度无续赠；完成新用户注册，再送 3 次免费生成（264 根发丝）'
    else:
        action = 'recharge'
        message = '免费额度无续赠；可充值发丝，或升级会员享会员专享价'
    return jsonify({
        'success': True,
        'bonus_added': False,
        'hairs': 0,
        'action': action,
        'code': 'NO_AUTO_RENEW',
        'message': message,
    })


@api_bp.route('/account/deactivate', methods=['POST'])
@login_required
def deactivate_account():
    """注销账户"""
    try:
        from account_service import AccountService
        account_service = AccountService()
        user = g.current_user
        
        # 提醒用户一次
        return jsonify({
            'success': True,
            'message': '请确认注销账户，数字货币里面的财产将视作自动放弃并作废。'
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/account/confirm-deactivate', methods=['POST'])
@login_required
def confirm_deactivate():
    """确认注销账户"""
    try:
        from account_service import AccountService
        account_service = AccountService()
        user = g.current_user
        
        result = account_service.deactivate_account(user)

        if result['success']:
            return jsonify(result)
        else:
            # DEACTIVATE_FIX_V1: 带 code 返回；注销类拒绝用 403
            code = result.get('code', 'DEACTIVATE_FAILED')
            status = 403 if code in ('ACCOUNT_DEACTIVATED',
                                      'DEVELOPER_ACCOUNT_CANNOT_DEACTIVATE') else 400
            return jsonify({'success': False, 'error': result['error'],
                            'code': code}), status

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/upload', methods=['POST'])
@optional_login
def upload_file():
    """上传图片"""
    try:
        print(f"\n📤 收到上传请求")
        print(f"   Files in request: {list(request.files.keys())}")
        print(f"   Request headers: {dict(request.headers)}")

        # 检查是否有文件
        if 'file' not in request.files:
            print(f"   ❌ 没有找到'file'字段")
            return jsonify({'error': '没有上传文件'}), 400

        file = request.files['file']
        print(f"   ✅ 文件名: {file.filename}")
        print(f"   ✅ 文件大小: {len(file.read())} bytes")
        file.seek(0)  # 重置文件指针

        # 检查文件名
        if file.filename == '':
            print(f"   ❌ 文件名为空")
            return jsonify({'error': '文件名为空'}), 400

        # 保存文件
        from werkzeug.utils import secure_filename
        import os
        import uuid

        ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'bmp'}
        UPLOAD_FOLDER = 'static/uploads'

        def allowed_file(filename):
            return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

        if not allowed_file(file.filename):
            return jsonify({'error': '不支持的文件格式'}), 400

        # 生成唯一文件名
        ext = file.filename.rsplit('.', 1)[1].lower()
        filename = f"upload_{uuid.uuid4().hex[:8]}.{ext}"

        # 使用绝对路径，基于 api.py 所在位置
        BASE_DIR = os.path.dirname(os.path.abspath(__file__))
        UPLOAD_FOLDER = os.path.join(BASE_DIR, 'static', 'uploads')
        filepath = os.path.join(UPLOAD_FOLDER, filename)

        # 确保目录存在
        os.makedirs(UPLOAD_FOLDER, exist_ok=True)

        # 保存文件
        file.save(filepath)

        # 上传到阿里云 OSS，获取公网可访问的 URL
        try:
            from app import upload_to_oss
            oss_url = upload_to_oss(filepath)
            print(f"   ✅ OSS上传成功: {oss_url}")

            # 上传成功后删除本地临时文件
            import os
            os.remove(filepath)

            url = oss_url
        except Exception as oss_err:
            # OSS 上传失败时，降级为本地URL（仅用于开发调试）
            print(f"   ⚠️ OSS上传失败，使用本地URL: {oss_err}")
            protocol = request.scheme
            host = request.host
            url = f'{protocol}://{host}/static/uploads/{filename}'

        print(f"   ✅ 返回URL: {url}")

        return jsonify({
            'success': True,
            'url': url
        })

    except Exception as e:
        return jsonify({'error': f'上传失败: {str(e)}'}), 500



# ============================================
# 开发者工具接口（仅本地开发启用）
# ============================================

@api_bp.route('/dev/toggle-vip', methods=['POST'])
@login_required
def toggle_vip():
    """
    切换会员等级（开发者/管理员专属）
    用于开发测试时快速切换会员状态

    注意：此接口仅在本机开发环境启用，生产环境访问返回 404
    """
    try:
        from auth import is_developer

        # 如果开发者功能未启用，直接返回 404（不暴露接口存在）
        if not is_developer():
            return jsonify({'error': 'Not Found'}), 404

        user = g.current_user

        # 二次检查是否为开发者账号
        if not is_developer(user.id):
            return jsonify({'error': '此功能仅限开发者账号使用'}), 403

        # 切换会员等级
        if user.member_level == 'vip':
            user.member_level = 'normal'
            user.member_expire_at = None
            message = '已切换为普通用户'
        else:
            user.member_level = 'vip'
            # 设置永久的会员到期时间
            from datetime import datetime
            user.member_expire_at = datetime(2099, 12, 31, 23, 59, 59)
            message = '已切换为 VIP 会员'

        db.session.commit()

        return jsonify({
            'success': True,
            'message': message,
            'user': user.to_dict()
        })

    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@api_bp.route('/dev/reset-test-user', methods=['POST'])
@login_required
def reset_test_user():
    """
    删除当前用户，清除所有数据（测试专用）
    用于开发者模拟新客户从零开始的体验
    下次登录时会创建全新的游客账户并授予首次福利

    注意：此接口仅限开发者账号使用，删除操作不可恢复
    """
    try:
        from auth import is_developer

        user = g.current_user

        # 检查是否为开发者账号
        if not is_developer(user.id):
            return jsonify({'error': '此功能仅限开发者账号使用'}), 403

        user_id = user.id
        openid = user.openid

        # 删除用户的所有关联数据
        from models import ConsumptionRecord, HistoryRecord, RechargeRecord, MemberOrder
        from models import InsufficientReminder, GuestBonusRecord, UserBonusRecord, Device, MemberReminder
        from models import ChatMessage, Message, ReferralRelation, CommissionRecord
        from models import CashWithdrawalRecord, CashConsumptionRecord, RefundApplication, FinancialRecord

        # 删除关联记录
        ConsumptionRecord.query.filter_by(user_id=user_id).delete()
        HistoryRecord.query.filter_by(user_id=user_id).delete()
        RechargeRecord.query.filter_by(user_id=user_id).delete()
        MemberOrder.query.filter_by(user_id=user_id).delete()
        InsufficientReminder.query.filter_by(user_id=user_id).delete()
        GuestBonusRecord.query.filter_by(user_id=user_id).delete()
        UserBonusRecord.query.filter_by(user_id=user_id).delete()
        Device.query.filter_by(user_id=user_id).delete()
        MemberReminder.query.filter_by(user_id=user_id).delete()
        ChatMessage.query.filter_by(user_id=user_id).delete()
        Message.query.filter_by(user_id=user_id).delete()
        ReferralRelation.query.filter(
            (ReferralRelation.referrer_id == user_id) | (ReferralRelation.referee_id == user_id)
        ).delete(synchronize_session=False)
        CommissionRecord.query.filter_by(user_id=user_id).delete()
        CashWithdrawalRecord.query.filter_by(user_id=user_id).delete()
        CashConsumptionRecord.query.filter_by(user_id=user_id).delete()
        RefundApplication.query.filter_by(user_id=user_id).delete()
        FinancialRecord.query.filter_by(user_id=user_id).delete()

        # 仅重置发丝余额和会员等级，保留账户属性（开发者身份、手机号等）
        user.scissor_hairs = 0
        user.comb_hairs = 0
        user.member_level = 'normal'
        user.member_expire_at = None
        db.session.commit()

        print(f"✅ 测试用户已重置：user_id={user_id}, openid={openid}")

        return jsonify({
            'success': True,
            'message': '发丝余额和会员等级已重置，账户属性保留'
        })

    except Exception as e:
        db.session.rollback()
        print(f"❌ 重置测试用户失败：{e}")
        return jsonify({'error': str(e)}), 500


# ============================================
# 实验账号接口（EXPERIMENT_V1）
# 仅 EXPERIMENT_MODE_ENABLED=true 且 user_id 在 EXPERIMENT_USER_IDS 时可用；
# 其余情况（含生产关开关、普通用户、未登录）一律 404，不暴露接口存在。
# 快照为进程内存保存：首次改动前自动存实验前状态，重启后端后快照丢失，
# 此时一键恢复走默认状态（注册/普通/梳子264/剪刀0）。不新建表、无迁移。
# ============================================

# REVIEW_FIX_V1: 快照仅实验账号使用（预期单用户），进程内存保存；上限10个防未来多账号时无限增长，超限清最旧。
_EXPERIMENT_SNAPSHOT_MAX = 10
_experiment_snapshots = {}


def _experiment_guard():
    """返回实验用户；非实验（含开关关）返回 None，调用方回 404。"""
    from auth import is_experiment_user
    user = g.current_user
    if not user or not is_experiment_user(user.id):
        return None
    return user


def _experiment_snapshot(user):
    if user.id not in _experiment_snapshots:
        while len(_experiment_snapshots) >= _EXPERIMENT_SNAPSHOT_MAX:
            _experiment_snapshots.pop(next(iter(_experiment_snapshots)))  # 清最旧
        _experiment_snapshots[user.id] = {
            'scissor_hairs': user.scissor_hairs,
            'comb_hairs': user.comb_hairs,
            'member_level': user.member_level,
            'member_expire_at': user.member_expire_at,
            'user_type': user.user_type,
            'guest_bonus_used_count': user.guest_bonus_used_count,
            'last_guest_bonus_time': user.last_guest_bonus_time,
            'registered_bonus_used_count': user.registered_bonus_used_count,
            'last_registered_bonus_time': user.last_registered_bonus_time,
        }
        print(f"EXPERIMENT_V1 snapshot saved user_id={user.id}", flush=True)


def _experiment_state(user):
    return {
        'user_id': user.id,
        'user_type': user.user_type,
        'member_level': user.member_level,
        'member_expire_at': user.member_expire_at.isoformat() if user.member_expire_at else None,
        'is_vip': user.is_vip(),
        'scissor_hairs': user.scissor_hairs,
        'comb_hairs': user.comb_hairs,
        'total_hairs': (user.scissor_hairs or 0) + (user.comb_hairs or 0),
        'has_snapshot': user.id in _experiment_snapshots,
    }


@api_bp.route('/experiment/status', methods=['GET'])
@login_required
def experiment_status():
    user = _experiment_guard()
    if user is None:
        return jsonify({'error': 'Not Found'}), 404
    return jsonify({'success': True, 'experiment_mode': True,
                    'state': _experiment_state(user), 'user': user.to_dict()})


@api_bp.route('/experiment/reset-balance', methods=['POST'])
@login_required
def experiment_reset_balance():
    user = _experiment_guard()
    if user is None:
        return jsonify({'error': 'Not Found'}), 404
    try:
        data = request.get_json(silent=True) or {}
        if 'scissor_hairs' not in data and 'comb_hairs' not in data:
            return jsonify({'success': False, 'error': '需传 scissor_hairs 和/或 comb_hairs'}), 400
        values = {}
        for field in ('scissor_hairs', 'comb_hairs'):
            if field in data:
                v = data[field]
                if isinstance(v, bool) or not isinstance(v, int) or v < 0 or v > 1000000:
                    return jsonify({'success': False, 'error': f'{field} 须为 0-1000000 整数'}), 400
                values[field] = v
        _experiment_snapshot(user)
        for field, v in values.items():
            setattr(user, field, v)
        db.session.commit()
        print(f"EXPERIMENT_V1 reset-balance user_id={user.id} {values} "
              f"total={_experiment_state(user)['total_hairs']}", flush=True)
        return jsonify({'success': True, 'message': '实验余额已重置',
                        'state': _experiment_state(user), 'user': user.to_dict()})
    except Exception as e:
        db.session.rollback()
        print(f"EXPERIMENT_V1 reset-balance failed user_id={user.id} error={e}", flush=True)
        return jsonify({'success': False, 'error': str(e)}), 500


@api_bp.route('/experiment/identity', methods=['POST'])
@login_required
def experiment_identity():
    user = _experiment_guard()
    if user is None:
        return jsonify({'error': 'Not Found'}), 404
    try:
        from datetime import timedelta
        data = request.get_json(silent=True) or {}
        identity = data.get('identity')
        if identity not in ('guest', 'registered', 'member', 'expired_member'):
            return jsonify({'success': False,
                            'error': 'identity 须为 guest/registered/member/expired_member'}), 400
        _experiment_snapshot(user)
        if identity == 'guest':
            # 仅改 user_type 模拟游客（不解绑手机/openid）；赠送计数清零便于测游客额度
            user.user_type = 'guest'
            user.member_level = 'normal'
            user.member_expire_at = None
            user.guest_bonus_used_count = 0
            user.last_guest_bonus_time = None
        elif identity == 'registered':
            user.user_type = 'registered'
            user.member_level = 'normal'
            user.member_expire_at = None
            user.registered_bonus_used_count = 0
            user.last_registered_bonus_time = None
        elif identity == 'member':
            user.user_type = 'registered'
            user.member_level = 'vip'
            user.member_expire_at = datetime.now() + timedelta(days=365)
        else:  # expired_member
            user.user_type = 'registered'
            user.member_level = 'vip'
            user.member_expire_at = datetime.now() - timedelta(days=1)
        db.session.commit()
        print(f"EXPERIMENT_V1 identity user_id={user.id} identity={identity} "
              f"user_type={user.user_type} member_level={user.member_level} "
              f"expire_at={user.member_expire_at}", flush=True)
        return jsonify({'success': True, 'message': f'已切换为 {identity}',
                        'state': _experiment_state(user), 'user': user.to_dict()})
    except Exception as e:
        db.session.rollback()
        print(f"EXPERIMENT_V1 identity failed user_id={user.id} error={e}", flush=True)
        return jsonify({'success': False, 'error': str(e)}), 500


@api_bp.route('/experiment/restore', methods=['POST'])
@login_required
def experiment_restore():
    user = _experiment_guard()
    if user is None:
        return jsonify({'error': 'Not Found'}), 404
    try:
        snap = _experiment_snapshots.pop(user.id, None)
        if snap:
            for field, v in snap.items():
                setattr(user, field, v)
            restored = 'snapshot'
        else:
            # 无快照（如后端重启后）：恢复默认实验前状态
            user.user_type = 'registered'
            user.member_level = 'normal'
            user.member_expire_at = None
            user.scissor_hairs = 0
            user.comb_hairs = 264
            restored = 'default'
        db.session.commit()
        print(f"EXPERIMENT_V1 restore user_id={user.id} restored={restored} "
              f"state={_experiment_state(user)}", flush=True)
        return jsonify({'success': True, 'message': '已一键恢复', 'restored': restored,
                        'state': _experiment_state(user), 'user': user.to_dict()})
    except Exception as e:
        db.session.rollback()
        print(f"EXPERIMENT_V1 restore failed user_id={user.id} error={e}", flush=True)
        return jsonify({'success': False, 'error': str(e)}), 500


# ============================================
# 用户协议与隐私政策接口
# ============================================

@api_bp.route('/legal/user-agreement', methods=['GET'])
def get_user_agreement():
    """获取用户协议内容"""
    try:
        agreement = {
            'title': '用户协议',
            'version': '1.0.0',
            'update_date': '2026-04-01',
            'content': """
<h2>一、协议确认</h2>
<p>欢迎您使用发型迁移服务！在使用本产品前，请仔细阅读本用户协议（以下简称"本协议"）。当您注册、登录或使用本服务时，即表示您已阅读、理解并同意接受本协议的全部内容。</p>

<h2>二、服务内容</h2>
<p>1. 发型迁移服务利用人工智能技术，为用户提供发型虚拟试戴、素描转换等服务。</p>
<p>2. 本服务通过阿里巴巴云服务 API 实现发型分割、人脸融合等功能。</p>
<p>3. 用户需要充值购买"发丝"（虚拟货币）来使用各项服务。</p>

<h2>三、用户注册与账号</h2>
<p>1. 用户可以通过微信小程序授权登录或手机号验证码登录。</p>
<p>2. 用户应保证提供的信息真实、准确、完整。</p>
<p>3. 用户应妥善保管账号信息，不得将账号转让、出售或出租给他人。</p>
<p>4. 如发现账号被盗用，应立即通知平台。</p>

<h2>四、虚拟财产</h2>
<p>1. "发丝"是本服务内的虚拟货币，用于购买各项服务。</p>
<p>2. 发丝可通过充值购买或平台活动获得。</p>
<p>3. 发丝不可兑换为法定货币，不可转让。</p>
<p>4. 用户注销账号时，剩余发丝将自动作废。</p>

<h2>五、会员服务</h2>
<p>1. VIP 会员享受会员专享价：发型提取 10 发丝/次、发型迁移 20 发丝/次、素描/综合/一句话生成发型 46 发丝/次、手绘视频 146 发丝/次、短剧主角/发型立体展示 600 发丝/次。</p>
<p>2. 会员有效期为 365 天，到期后自动降级为普通用户。</p>
<p>3. 会员到期时间可在个人中心查看；到期后自动降级为普通用户，续费后恢复会员专享价。</p>
<p>4. 会员购买即赠送 1000 发丝。</p>

<h2>六、用户行为规范</h2>
<p>1. 用户不得上传违法、色情、暴力、侵权的图片内容。</p>
<p>2. 用户不得利用本服务从事任何违法犯罪活动。</p>
<p>3. 用户不得对本服务进行反向工程、反编译或试图提取源代码。</p>
<p>4. 用户不得利用平台漏洞获取不当利益。</p>

<h2>七、知识产权</h2>
<p>1. 本服务的软件、界面设计、代码等知识产权归平台所有。</p>
<p>2. 用户上传的图片著作权归用户或原权利人所有。</p>
<p>3. 平台生成的结果图片，用户拥有使用权。</p>

<h2>八、隐私保护</h2>
<p>1. 平台重视用户隐私保护，详细规则请见《隐私政策》。</p>
<p>2. 用户上传的图片仅用于服务处理，不做其他用途。</p>
<p>3. VIP 会员的历史记录保留 45 天，到期后自动删除。</p>

<h2>九、服务变更与中断</h2>
<p>1. 平台有权根据业务需要调整服务内容，调整前将提前公告。</p>
<p>2. 因系统维护、网络故障等原因导致服务中断，平台将尽快修复。</p>
<p>3. 因不可抗力导致的服务中断，平台不承担责任。</p>

<h2>十、免责声明</h2>
<p>1. 因用户操作不当导致的服务失败，平台不承担责任。</p>
<p>2. 因第三方服务（如阿里云 API）故障导致的服务问题，平台协助解决但不承担直接责任。</p>
<p>3. 用户使用服务生成的图片引发的版权纠纷，由用户自行承担。</p>

<h2>十一、协议变更</h2>
<p>平台有权根据法律法规变更或业务调整修改本协议，修改后将重新提示用户同意。</p>

<h2>十二、争议解决</h2>
<p>本协议适用中华人民共和国法律。因本协议引起的争议，双方应友好协商解决；协商不成的，可向平台所在地人民法院提起诉讼。</p>

<h2>十三、联系方式</h2>
<p>如您对本协议有任何疑问，请通过平台内客服渠道联系我们。</p>
"""
        }
        return jsonify(agreement)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/legal/privacy-policy', methods=['GET'])
def get_privacy_policy():
    """获取隐私政策内容"""
    try:
        policy = {
            'title': '隐私政策',
            'version': '1.0.0',
            'update_date': '2026-04-01',
            'content': """
<h2>一、引言</h2>
<p>发型迁移（以下简称"我们"）非常重视用户的隐私保护。本隐私政策（以下简称"本政策"）旨在向您说明我们在您使用服务过程中如何收集、使用、存储、共享和保护您的个人信息，以及您享有的权利。</p>
<p>请您在使用我们的产品前，仔细阅读并了解本隐私政策。</p>

<h2>二、信息收集</h2>
<p>我们可能收集以下类型的信息：</p>
<p><strong>1. 账号信息</strong></p>
<ul>
    <li>微信 openid、unionid（用于用户身份识别）</li>
    <li>手机号码（用于验证码登录）</li>
    <li>昵称、头像（用户自愿提供）</li>
</ul>
<p><strong>2. 使用服务产生的信息</strong></p>
<ul>
    <li>上传的原始发型图片、客户照片</li>
    <li>服务生成的结果图片、素描图片</li>
    <li>消费记录、充值记录</li>
    <li>历史记录（VIP 会员专属，保留 45 天）</li>
</ul>
<p><strong>3. 设备与日志信息</strong></p>
<ul>
    <li>设备型号、操作系统版本</li>
    <li>网络状态、IP 地址</li>
    <li>服务使用记录、操作日志</li>
</ul>

<h2>三、信息使用</h2>
<p>我们可能将收集的信息用于以下用途：</p>
<p>1. 提供发型迁移服务，处理用户上传图片。</p>
<p>2. 记录消费、充值历史，管理虚拟财产。</p>
<p>3. 账户状态、余额与服务结果等服务通知。</p>
<p>4. 改进服务质量，优化用户体验。</p>
<p>5. 防范欺诈和滥用，保障服务安全。</p>

<h2>四、信息共享与披露</h2>
<p><strong>1. 第三方服务共享</strong></p>
<p>为实现特定功能，我们可能与以下第三方共享必要的信息：</p>
<ul>
    <li><strong>阿里巴巴云服务</strong>：上传的图片将传输至阿里云 API 进行发型分割、人脸融合处理。</li>
    <li><strong>微信支付</strong>：支付订单信息将与微信支付共享以完成支付。</li>
    <li><strong>短信服务商</strong>：手机号码将提供给短信服务商以发送验证码。</li>
</ul>
<p><strong>2. 法定披露</strong></p>
<p>在以下情况下，我们可能依法披露您的个人信息：</p>
<ul>
    <li>根据法律法规要求或政府部门要求。</li>
    <li>为执行本协议或保护我们及他人的合法权益。</li>
    <li>为防止欺诈或其他非法活动。</li>
</ul>

<h2>五、信息存储</h2>
<p><strong>1. 存储地点</strong></p>
<p>我们在中华人民共和国境内收集和产生的个人信息，将存储在境内阿里云服务器。</p>
<p><strong>2. 存储期限</strong></p>
<ul>
    <li>账号信息：存储至用户注销账号。</li>
    <li>消费/充值记录：根据相关法律法规要求保存。</li>
    <li>VIP 会员历史记录：保留 45 天后自动删除。</li>
    <li>日志信息：保留 6 个月后删除。</li>
</ul>
<p><strong>3. 安全措施</strong></p>
<p>我们采取加密传输、访问控制等技术措施保护您的信息安全。</p>

<h2>六、您的权利</h2>
<p><strong>1. 访问权</strong></p>
<p>您可以随时查看您的账号信息、消费记录、历史记录。</p>
<p><strong>2. 更正权</strong></p>
<p>您可以修改您的昵称、头像等个人信息。</p>
<p><strong>3. 删除权</strong></p>
<p>在以下情况下，您可以要求我们删除您的个人信息：</p>
<ul>
    <li>我们违反法律法规收集、使用信息。</li>
    <li>我们违反约定收集、使用信息。</li>
    <li>您注销账号。</li>
</ul>
<p><strong>4. 注销权</strong></p>
<p>您可以申请注销账号。注销后，我们将删除或匿名化处理您的个人信息，但法律法规另有规定的除外。</p>
<p><strong>5. 撤回同意</strong></p>
<p>您可以撤回对收集、使用个人信息的授权。撤回后，我们可能无法继续为您提供对应服务。</p>

<h2>七、未成年人保护</h2>
<p>1. 我们非常重视对未成年人个人信息的保护。</p>
<p>2. 若您是 14 周岁以下的未成年人，应在监护人监护、指导下使用本服务。</p>
<p>3. 若您是未成年人的监护人，请监督被监护人的使用行为。</p>

<h2>八、政策更新</h2>
<p>1. 我们可能适时修订本政策内容。</p>
<p>2. 对于重大变更，我们将在变更生效前通过页面提示、弹窗等方式另行告知。</p>
<p>3. 若您继续使用服务，即表示同意更新后的政策。</p>

<h2>九、联系我们</h2>
<p>如您对本隐私政策有任何疑问、意见或建议，或希望行使您的权利，请通过平台内客服渠道联系我们。</p>
"""
        }
        return jsonify(policy)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================
# 客户留言相关接口
# ============================================

@api_bp.route('/messages', methods=['POST'])
def submit_message():
    """提交客户留言（无需登录，游客可提交）"""
    try:
        data = request.get_json()
        name = data.get('name')
        phone = data.get('phone')
        content = data.get('content')

        # 验证必填参数
        if not name:
            return jsonify({'error': '姓名不能为空'}), 400
        if not phone:
            return jsonify({'error': '联系电话不能为空'}), 400
        if not content:
            return jsonify({'error': '留言内容不能为空'}), 400

        # 验证姓名长度
        if len(name) > 20:
            return jsonify({'error': '姓名最多20个字符'}), 400

        # 验证电话格式（11位数字）
        if not phone.isdigit() or len(phone) != 11:
            return jsonify({'error': '请输入正确的11位手机号码'}), 400

        # 验证内容长度
        if len(content) > 500:
            return jsonify({'error': '留言内容最多500个字符'}), 400

        # 限流：同一IP每小时最多提交3次留言
        client_ip = get_client_ip()
        allowed, _, retry_after = check_rate_limit(f"msg_ip:{client_ip}", max_requests=3, window_seconds=3600)
        if not allowed:
            return jsonify({'error': f'提交过于频繁，请稍后再试'}), 429

        # 尝试关联用户（通过手机号查找已注册用户）
        matched_user = User.query.filter_by(phone=phone.strip()).first()
        user_id = matched_user.id if matched_user else None

        # 创建留言记录
        message = Message(
            user_id=user_id,
            name=name.strip(),
            phone=phone.strip(),
            content=content.strip()
        )
        db.session.add(message)
        db.session.commit()

        # 如果关联到用户，同时创建一条聊天消息并发送企业微信通知
        if matched_user:
            try:
                from chat_service import ChatService
                success, msg_text, chat_msg = ChatService.send_message(
                    user_id=matched_user.id,
                    content=f"[留言] {content.strip()}"
                )
                if success:
                    print(f"✅ 留言已同步到聊天系统: user_id={matched_user.id}")
            except Exception as e:
                print(f"⚠️ 留言同步到聊天系统失败: {e}")
        else:
            # 未关联到用户，直接发送企业微信通知（无聊天系统关联）
            try:
                from chat_notifier import ChatNotifier
                from chat_service import generate_reply_token
                # 使用手机号生成临时 token，管理员点击后可查看留言详情
                notifier = ChatNotifier()
                reply_token = generate_reply_token(phone)
                reply_url = f"{notifier.base_url}/api/chat/reply?token={reply_token}"
                preview = content[:100] + ("..." if len(content) > 100 else "")
                notifier.send_template_card(
                    title="新客户留言",
                    desc=f"{name.strip()} 发来了一条留言",
                    description=f"姓名: {name.strip()}\n电话: {phone.strip()}\n留言: {preview}",
                    reply_url=reply_url
                )
                print(f"✅ 未关联用户的留言已通知企业微信: phone={phone}")
            except Exception as e:
                print(f"⚠️ 留言企业微信通知失败: {e}")

        return jsonify({
            'success': True,
            'message': '留言提交成功，感谢您的反馈！'
        })

    except Exception as e:
        db.session.rollback()
        import logging
        logging.error(f'Message submit error: {e}')
        return jsonify({'error': '服务器内部错误'}), 500


@api_bp.route('/messages', methods=['GET'])
def get_messages():
    """获取留言列表（管理后台用，需要开发者权限）"""
    try:
        from auth import is_developer
        
        # 检查开发者权限
        if not is_developer():
            return jsonify({'error': '无权访问此接口'}), 403
        
        # 获取分页参数
        page = request.args.get('page', 1, type=int)
        page_size = request.args.get('page_size', 50, type=int)
        
        # 限制 page_size 范围
        page_size = min(page_size, 100)
        
        # 查询留言，按创建时间倒序
        query = Message.query.order_by(Message.created_at.desc())
        total = query.count()
        messages = query.offset((page - 1) * page_size).limit(page_size).all()
        
        return jsonify({
            'success': True,
            'messages': [m.to_dict() for m in messages],
            'total': total,
            'page': page,
            'page_size': page_size
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/admin/refund/enable', methods=['POST'])
def admin_enable_refund():
    """管理员批准用户退款权限（开发者专用）"""
    try:
        from auth import is_developer

        # 检查开发者权限
        if not is_developer():
            return jsonify({'error': '无权访问此接口'}), 403

        data = request.get_json()
        user_id = data.get('user_id')

        if not user_id:
            return jsonify({'error': '缺少user_id参数'}), 400

        user = User.query.get(user_id)
        if not user:
            return jsonify({'error': '用户不存在'}), 404

        # 开通退款权限
        user.refund_enabled = True
        db.session.commit()

        print(f"✅ 已为用户开通退款权限: user_id={user_id}, phone={user.phone}")

        return jsonify({
            'success': True,
            'message': f'已为用户 {user.nickname or user.phone} 开通退款权限'
        })

    except Exception as e:
        db.session.rollback()
        import logging
        logging.error(f'Admin enable refund error: {e}')
        return jsonify({'error': '服务器内部错误'}), 500


@api_bp.route('/admin/refund/users', methods=['GET'])
def admin_refund_users():
    """查询用户列表（退款权限管理，开发者专用）"""
    try:
        from auth import is_developer

        if not is_developer():
            return jsonify({'error': '无权访问此接口'}), 403

        phone = request.args.get('phone', '').strip()
        page = request.args.get('page', 1, type=int)
        page_size = request.args.get('page_size', 20, type=int)

        query = User.query
        if phone:
            query = query.filter(User.phone.like(f'%{phone}%'))

        query = query.order_by(User.id.desc())
        pagination = query.offset((page - 1) * page_size).limit(page_size + 1).all()

        has_more = len(pagination) > page_size
        users = pagination[:page_size]

        return jsonify({
            'success': True,
            'users': [{
                'id': u.id,
                'nickname': u.nickname or '',
                'phone': u.phone or '',
                'scissor_hairs': u.scissor_hairs or 0,
                'comb_hairs': u.comb_hairs or 0,
                'member_level': u.member_level or 'normal',
                'refund_enabled': u.refund_enabled or False,
                'created_at': u.created_at.isoformat() if u.created_at else ''
            } for u in users],
            'has_more': has_more,
            'page': page,
            'page_size': page_size
        })

    except Exception as e:
        import logging
        logging.error(f'Admin refund users error: {e}')
        return jsonify({'error': '服务器内部错误'}), 500


@api_bp.route('/admin/refund/toggle', methods=['POST'])
def admin_refund_toggle():
    """切换用户退款权限（开发者专用）"""
    try:
        from auth import is_developer

        if not is_developer():
            return jsonify({'error': '无权访问此接口'}), 403

        data = request.get_json()
        user_id = data.get('user_id')

        if not user_id:
            return jsonify({'error': '缺少user_id参数'}), 400

        user = User.query.get(user_id)
        if not user:
            return jsonify({'error': '用户不存在'}), 404

        user.refund_enabled = not user.refund_enabled
        db.session.commit()

        status = '开通' if user.refund_enabled else '关闭'
        print(f"{'✅' if user.refund_enabled else '🔒'} 已{status}用户退款权限: user_id={user_id}, phone={user.phone}")

        return jsonify({
            'success': True,
            'refund_enabled': user.refund_enabled,
            'message': f'已{status}用户 {user.nickname or user.phone} 的退款权限'
        })

    except Exception as e:
        db.session.rollback()
        import logging
        logging.error(f'Admin refund toggle error: {e}')
        return jsonify({'error': '服务器内部错误'}), 500


@api_bp.route('/admin/refund/applications', methods=['GET'])
def admin_refund_applications():
    """查看所有退款申请（开发者专用）"""
    try:
        from auth import is_developer
        from models import RefundApplication

        if not is_developer():
            return jsonify({'error': '无权访问此接口'}), 403

        status = request.args.get('status', 'all').strip()
        phone = request.args.get('phone', '').strip()
        page = request.args.get('page', 1, type=int)
        page_size = request.args.get('page_size', 20, type=int)

        query = RefundApplication.query

        # 按状态筛选
        if status != 'all' and status in ('pending', 'approved', 'rejected', 'processing', 'failed', 'manual'):
            query = query.filter_by(status=status)

        # 按手机号搜索
        if phone:
            query = query.join(User).filter(User.phone.like(f'%{phone}%'))

        query = query.order_by(RefundApplication.created_at.desc())
        pagination = query.offset((page - 1) * page_size).limit(page_size + 1).all()

        has_more = len(pagination) > page_size
        applications = pagination[:page_size]

        return jsonify({
            'success': True,
            'applications': [{
                'id': a.id,
                'user_id': a.user_id,
                'user_phone': a.user.phone if a.user else '',
                'user_nickname': a.user.nickname if a.user else '',
                'applicant_name': a.applicant_name,
                'applicant_phone': a.applicant_phone,
                'refund_type': a.refund_type,
                'refund_amount': float(a.refund_amount) if a.refund_amount else 0,
                'actual_refund_amount': float(a.actual_refund_amount) if getattr(a, 'actual_refund_amount', None) is not None else None,
                'order_id': getattr(a, 'order_id', None),
                'order_no': getattr(a, 'order_no', None),
                'refund_no': getattr(a, 'refund_no', None),
                'hairs_deducted': getattr(a, 'hairs_deducted', 0) or 0,
                'reason': a.reason,
                'status': a.status,
                'approved_at': a.approved_at.isoformat() if a.approved_at else None,
                'rejection_reason': a.rejection_reason,
                'created_at': a.created_at.isoformat() if a.created_at else ''
            } for a in applications],
            'total': query.count(),
            'has_more': has_more,
            'page': page,
            'page_size': page_size
        })

    except Exception as e:
        import logging
        logging.error(f'Admin refund applications error: {e}')
        return jsonify({'error': '服务器内部错误'}), 500


@api_bp.route('/admin/refund/applications/<int:application_id>/approve', methods=['POST'])
@api_bp.route('/admin/refund/applications/<int:application_id>/reject', methods=['POST'])
def admin_refund_decide(application_id):
    """管理员审批退款（REFUND_FIX_V1：POST + 开发者鉴权，action 显式分支）"""
    try:
        from auth import is_developer
        if not is_developer():
            return jsonify({'error': '无权访问此接口'}), 403
        action = 'approve' if request.path.endswith('/approve') else 'reject'
        data = request.get_json(silent=True) or {}
        rejection_reason = (data.get('rejection_reason') or data.get('reason') or '').strip()
        if action == 'reject' and not rejection_reason:
            return jsonify({'error': '拒绝退款必须填写拒绝原因'}), 400
        admin = AuthService().get_current_user()
        from refund_service import RefundService
        result = RefundService().approve_application(
            application_id=application_id,
            admin_user_id=admin.id if admin else 0,
            action=action,
            rejection_reason=rejection_reason or None,
        )
        if result.get('success'):
            return jsonify(result)
        return jsonify(result), 400
    except Exception as e:
        db.session.rollback()
        import logging
        logging.error(f'[REFUND_FIX_V1] Admin refund decide error: {e}')
        return jsonify({'error': '服务器内部错误'}), 500


# ==================== 微信虚拟支付 API（iOS端）====================

@api_bp.route("/virtual-pay/create-order", methods=["POST"])
@login_required
def create_virtual_pay_order():
    """创建虚拟支付订单（全平台），用于购买头发丝充值或VIP会员"""
    try:
        import uuid
        from datetime import timedelta
        from virtual_payment_service import WeChatVirtualPayService
        from models import RechargeRecord, MemberOrder
        from config import DEVELOPER_MODE_ENABLED, DEVELOPER_ACCOUNTS
        from auth import is_experiment_user

        user = g.current_user
        data = request.get_json()

        if not data:
            return jsonify({"error": "请求参数不能为空"}), 400

        order_type = data.get("order_type")  # 'recharge' 或 'member'
        amount = data.get("amount")  # 金额（元）
        goods_key = data.get("goods_key")  # 商品键，如 recharge_10, member_vip
        session_key = data.get("session_key")  # 用户 session_key（从 wx.login 获取）
        env = data.get("env", 0)  # 0=正式环境, 1=沙箱环境

        if not order_type or not amount or not goods_key or not session_key:
            return jsonify({"error": "参数不完整，需要 session_key"}), 400

        # 检查虚拟支付是否已启用
        virtual_pay_service = WeChatVirtualPayService()
        if not virtual_pay_service.is_virtual_pay_enabled():
            return jsonify({
                "error": "虚拟支付功能暂未开通",
                "code": "VIRTUAL_PAY_NOT_ENABLED"
            }), 503

        # 获取虚拟商品 ID
        goods_id = virtual_pay_service.get_goods_id(goods_key)
        if not goods_id:
            return jsonify({"error": "商品配置错误"}), 400

        # MONEY_FIX_V1 服务端价格表校验：金额/商品/env 不由客户端决定
        import os as _os
        env = 1 if _os.getenv("WECHAT_PAY_ENV", "production") == "sandbox" else 0
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return jsonify({"error": "金额不合法"}), 400
        if order_type == "recharge":
            if amount not in (10.0, 20.0, 50.0, 100.0) or goods_key != f"recharge_{int(amount)}":
                return jsonify({"error": "充值金额与商品不匹配"}), 400
        elif order_type == "member":
            if amount != 99.0 or goods_key != "member_vip":
                return jsonify({"error": "会员金额与商品不匹配"}), 400
        else:
            return jsonify({"error": "不支持的订单类型"}), 400

        # 生成订单号
        order_no = f"VP{int(time.time())}{str(uuid.uuid4().hex[:8])}"

        # 开发者/实验账号：建单即发货（免付），订单金额记 0、payment_method 标记，
        # 不污染收入统计；实验优先于开发者标记。DEV_GRANT_V1 / EXPERIMENT_V1
        is_developer = DEVELOPER_MODE_ENABLED and user.id in DEVELOPER_ACCOUNTS
        grant_kind = 'experiment' if is_experiment_user(user.id) else ('developer' if is_developer else None)
        grant_marker = 'EXPERIMENT_V1' if grant_kind == 'experiment' else 'DEV_GRANT_V1'
        payment_status = "success" if grant_kind else "pending"

        # 根据订单类型创建记录
        if order_type == "recharge":
            # 根据用户类型和充值金额获取正确的发丝数量
            from config import RECHARGE_RULES
            user_level = user.member_level if hasattr(user, 'member_level') and user.member_level else "normal"
            recharge_rules = RECHARGE_RULES.get(user_level, RECHARGE_RULES["normal"])
            amount_int = int(amount)
            rule = recharge_rules.get(amount_int, {"scissor_hairs": int(amount * 10), "comb_hairs": 0})
            
            scissor_hairs = rule.get("scissor_hairs", int(amount * 10))
            comb_hairs = rule.get("comb_hairs", 0)
            
            order = RechargeRecord(
                user_id=user.id,
                order_no=order_no,
                amount=0 if grant_kind else float(amount),
                scissor_hairs=scissor_hairs,
                comb_hairs=comb_hairs,
                payment_method=grant_kind or "wechat_virtual",
                payment_status=payment_status,
                transaction_id=f"{grant_kind}:{order_no}" if grant_kind else None,
                paid_at=datetime.now() if grant_kind else None,
            )
            db.session.add(order)
            
            # 开发者/实验：立即充值（加到正确的卡槽）
            if grant_kind:
                user.scissor_hairs += scissor_hairs
                user.comb_hairs += comb_hairs
                # 记录财务流水
                from financial_service import FinancialService
                FinancialService.record_recharge(
                    user_id=user.id,
                    amount=0,
                    payment_method=grant_kind,
                    scissor_hairs=scissor_hairs,
                    comb_hairs=comb_hairs,
                    order_no=order_no,
                    status='success',
                    grant_marker=grant_marker
                )
                print(f"{grant_marker} grant recharge user_id={user.id} order_no={order_no} "
                      f"list_amount={float(amount)} recorded_amount=0 "
                      f"scissor=+{scissor_hairs} comb=+{comb_hairs}", flush=True)
        elif order_type == "member":
            order = MemberOrder(
                user_id=user.id,
                order_no=order_no,
                member_level="vip",
                amount=0 if grant_kind else float(amount),
                bonus_hairs=1000,
                payment_method=grant_kind or "wechat_virtual",
                payment_status=payment_status,
                transaction_id=f"{grant_kind}:{order_no}" if grant_kind else None,
                paid_at=datetime.now() if grant_kind else None,
                expire_at=datetime.now() + timedelta(days=365),  # MONEY_FIX_V1
            )
            db.session.add(order)
            
            # 开发者/实验：立即开通会员
            if grant_kind:
                user.member_level = "vip"
                # 如果已经是未过期的会员，累计365天；否则从当前时间算365天
                if user.member_expire_at and user.member_expire_at > datetime.now():
                    user.member_expire_at = user.member_expire_at + timedelta(days=365)
                else:
                    user.member_expire_at = datetime.now() + timedelta(days=365)
                user.comb_hairs += 1000
                # 记录财务流水
                from financial_service import FinancialService
                FinancialService.record_member_purchase(
                    user_id=user.id,
                    amount=0,
                    payment_method=grant_kind,
                    bonus_hairs=1000,
                    order_no=order_no,
                    status='success',
                    grant_marker=grant_marker
                )
                print(f"{grant_marker} grant member user_id={user.id} order_no={order_no} "
                      f"list_amount={float(amount)} recorded_amount=0 bonus_comb=+1000", flush=True)
        else:
            return jsonify({"error": "不支持的订单类型"}), 400

        db.session.commit()

        # 生成虚拟支付参数（开发者模式下也需要返回，前端逻辑保持一致）
        body = "发型迁移充值" if order_type == "recharge" else "发型迁移陪跑会员"
        pay_params = virtual_pay_service.create_virtual_pay_order(
            user_openid=user.openid,
            order_no=order_no,
            amount_yuan=float(amount),
            goods_id=goods_id,
            body=body,
            session_key=session_key,
            env=env,
        )

        return jsonify({
            "success": True,
            "order_no": order_no,
            "virtual_pay_params": pay_params,
            "is_developer_mode": bool(grant_kind),  # 前端可根据此字段决定是否轮询（兼容旧字段）
            "grant_kind": grant_kind,
        })

    except Exception as e:
        import logging
        logging.error(f"创建虚拟支付订单失败: {e}")
        return jsonify({"error": str(e)}), 500


@api_bp.route("/virtual-pay/callback", methods=["POST"])
def virtual_pay_callback():
    """虚拟支付回调接口，微信服务器在用户完成支付后调用"""
    try:
        import logging
        from virtual_payment_service import WeChatVirtualPayService
        from payment_service import PaymentService
        from models import MemberOrder

        virtual_pay_service = WeChatVirtualPayService()
        payment_service = PaymentService()

        callback_data = request.get_json(silent=True) or {}
        if not callback_data and request.form:
            callback_data = request.form.to_dict()
        logging.info(f"虚拟支付回调: IP={request.remote_addr}, data={callback_data}")

        verified_data = virtual_pay_service.verify_callback(callback_data)
        if not verified_data:
            logging.warning("MONEY_FIX_V1 回调验签失败，拒绝发货")
            return jsonify({"return_code": "FAIL", "return_msg": "签名验证失败"}), 400

        if "PayInfo" in verified_data and isinstance(verified_data["PayInfo"], dict):
            verified_data.update(verified_data["PayInfo"])

        order_no = (verified_data.get("OutTradeNo") or verified_data.get("out_trade_no")
                    or verified_data.get("outTradeNo"))
        if not order_no:
            logging.error(f"虚拟支付回调缺少订单号，数据: {verified_data}")
            return jsonify({"return_code": "FAIL", "return_msg": "订单号缺失"}), 400

        pay_status = verified_data.get("Status")
        if pay_status is None:
            pay_status = verified_data.get("result_code") or verified_data.get("status")

        if pay_status in ("SUCCESS", "success", "0", 0):
            transaction_id = (verified_data.get("TransactionId") or verified_data.get("transaction_id")
                              or verified_data.get("transactionId") or f"VIRTUAL_{order_no}")
            order = RechargeRecord.query.filter_by(order_no=order_no).first()
            if order:
                callback_fee = (verified_data.get("Fee") or verified_data.get("total_fee") or 0)
                callback_amount = float(callback_fee) / 100
                if callback_amount <= 0 or abs(float(order.amount) - callback_amount) > 0.01:  # MONEY_FIX_V1 无金额也拒绝
                    logging.error(f"充值回调金额不匹配：订单={order.amount}, 回调={callback_amount}, raw_fee={callback_fee}")
                    return jsonify({"return_code": "FAIL", "return_msg": "金额不匹配"}), 400
                result = payment_service.process_recharge_success(order_no, transaction_id)
                if result['success']:
                    logging.info(f"虚拟支付充值回调成功: {order_no}, 金额={order.amount}")
                    return jsonify({"return_code": "SUCCESS", "return_msg": "OK"})
                else:
                    logging.error(f"虚拟支付充值回调处理失败: {order_no}, error={result.get('error')}")
                    return jsonify({"return_code": "FAIL", "return_msg": result.get('error', '处理失败')}), 500
            else:
                order = MemberOrder.query.filter_by(order_no=order_no).first()
                if order:
                    callback_fee = (verified_data.get("Fee") or verified_data.get("total_fee") or 0)
                    callback_amount = float(callback_fee) / 100
                    if callback_amount <= 0 or abs(float(order.amount) - callback_amount) > 0.01:  # MONEY_FIX_V1 无金额也拒绝
                        logging.error(f"会员回调金额不匹配：订单={order.amount}, 回调={callback_amount}, raw_fee={callback_fee}")
                        return jsonify({"return_code": "FAIL", "return_msg": "金额不匹配"}), 400
                    result = payment_service.process_member_success(order_no, transaction_id)
                    if result['success']:
                        logging.info(f"虚拟支付会员回调成功: {order_no}")
                        return jsonify({"return_code": "SUCCESS", "return_msg": "OK"})
                    else:
                        logging.error(f"虚拟支付会员回调处理失败: {order_no}, error={result.get('error')}")
                        return jsonify({"return_code": "FAIL", "return_msg": result.get('error', '处理失败')}), 500
                else:
                    logging.error(f"虚拟支付回调找不到订单: {order_no}")
                    return jsonify({"return_code": "FAIL", "return_msg": "订单不存在"}), 404

            return jsonify({"return_code": "SUCCESS", "return_msg": "OK"})
        else:
            order = RechargeRecord.query.filter_by(order_no=order_no).first() or \
                    MemberOrder.query.filter_by(order_no=order_no).first()
            if order:
                order.payment_status = "failed"
                db.session.commit()
                logging.warning(f"虚拟支付回调支付失败: {order_no}, status={pay_status}")

            return jsonify({"return_code": "FAIL", "return_msg": "支付失败"})

    except Exception as e:
        import logging
        logging.error(f"虚拟支付回调处理失败: {e}", exc_info=True)
        return jsonify({"return_code": "FAIL", "return_msg": str(e)}), 500


@api_bp.route("/virtual-pay/order-status/<order_no>", methods=["GET"])
@login_required
def get_virtual_pay_order_status(order_no):
    """查询虚拟支付订单状态，前端轮询使用"""
    try:
        from models import RechargeRecord, MemberOrder

        user = g.current_user

        # 查找订单
        order = RechargeRecord.query.filter_by(order_no=order_no, user_id=user.id).first()
        if not order:
            order = MemberOrder.query.filter_by(order_no=order_no, user_id=user.id).first()

        if not order:
            return jsonify({"error": "订单不存在"}), 404

        return jsonify({
            "success": True,
            "order_no": order.order_no,
            "payment_status": order.payment_status,
            "amount": float(order.amount),
            "created_at": order.created_at.isoformat() if order.created_at else None,
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@api_bp.route("/virtual-pay/notify-success", methods=["POST"])
@login_required
def virtual_pay_notify_success():
    """
    前端支付成功后通知后端
    微信虚拟支付的回调主要通过前端 wx.requestVirtualPayment 的 success 回调获取
    """
    try:
        import logging
        from models import RechargeRecord, MemberOrder
        from payment_service import PaymentService

        user = g.current_user
        data = request.get_json(silent=True) or {}

        order_no = data.get("order_no")
        if not order_no:
            return jsonify({"error": "订单号缺失"}), 400

        logging.info(f"前端虚拟支付成功通知: order_no={order_no}, user_id={user.id}, data={data}")

        # 查找订单
        order = RechargeRecord.query.filter_by(order_no=order_no, user_id=user.id).first()
        if not order:
            order = MemberOrder.query.filter_by(order_no=order_no, user_id=user.id).first()

        if not order:
            return jsonify({"error": "订单不存在"}), 404

        # 如果订单已经是 success，直接返回
        if order.payment_status == 'success':
            return jsonify({"success": True, "message": "订单已处理"})

        # MONEY_FIX_V1 前端通知不可信：必须向微信查单确认已支付才发货，
        # 查不到/未支付/查单失败一律不发货，等待微信回调发货。
        from virtual_payment_service import WeChatVirtualPayService
        import os as _os
        _env = 1 if _os.getenv("WECHAT_PAY_ENV", "production") == "sandbox" else 0
        query = WeChatVirtualPayService().query_order(order_no, env=_env)
        qdata = query.get("data") or {}
        qstatus = str(query.get("status") or qdata.get("status") or qdata.get("trade_state") or "").upper()
        if not query.get("success") or qstatus not in ("SUCCESS", "PAID", "0"):
            logging.warning(f"MONEY_FIX_V1 notify-success 查单未确认已支付，不发货: {order_no} status={qstatus}")
            return jsonify({"success": False, "payment_status": "pending",
                            "message": "等待微信支付确认"}), 202
        transaction_id = qdata.get("transaction_id") or qdata.get("TransactionId") or f"QUERY_{order_no}"
        if isinstance(order, RechargeRecord):
            result = PaymentService().process_recharge_success(order_no, transaction_id)
        else:
            result = PaymentService().process_member_success(order_no, transaction_id)
        if result.get('success'):
            logging.info(f"MONEY_FIX_V1 查单确认后发货成功: {order_no}")
            return jsonify({"success": True, "message": "订单处理成功"})
        logging.error(f"MONEY_FIX_V1 发货失败: {order_no}, error={result.get('error')}")
        return jsonify({"error": result.get('error', '处理失败')}), 500

    except Exception as e:
        import logging
        logging.error(f"前端虚拟支付成功通知处理失败: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


@api_bp.route("/virtual-pay/query/<order_no>", methods=["GET"])
@login_required
def query_virtual_pay_order(order_no):
    """主动查询虚拟支付订单状态（补偿机制）"""
    try:
        import logging
        from datetime import datetime, timedelta
        from models import RechargeRecord, MemberOrder
        from payment_service import PaymentService

        user = g.current_user

        # 查找订单
        order = RechargeRecord.query.filter_by(order_no=order_no, user_id=user.id).first()
        if not order:
            order = MemberOrder.query.filter_by(order_no=order_no, user_id=user.id).first()

        if not order:
            return jsonify({"error": "订单不存在"}), 404

        # 如果订单已经是 success，直接返回
        if order.payment_status == 'success':
            return jsonify({
                "success": True,
                "payment_status": "success",
                "source": "local"
            })

        # 如果订单是 pending 且创建超过 2 分钟，尝试主动查询
        if order.payment_status == 'pending' and order.created_at:
            time_diff = datetime.now() - order.created_at
            if time_diff > timedelta(minutes=2):
                logging.info(f"主动查询虚拟支付订单: {order_no}, 创建时间: {order.created_at}")

                # 对于普通微信支付订单，可以调用微信 API 查询
                if order.payment_method == 'wechat':
                    try:
                        from payment_service import WeChatPayService
                        wechat_service = WeChatPayService()
                        result = wechat_service.wechat_pay.query_order(order_no)

                        if result.get('success'):
                            trade_state = result.get('trade_state')
                            if trade_state == 'SUCCESS':
                                payment_service = PaymentService()
                                transaction_id = result.get('transaction_id', f"QUERY_{order_no}")
                                process_result = payment_service.process_recharge_success(order_no, transaction_id)

                                if process_result['success']:
                                    return jsonify({
                                        "success": True,
                                        "payment_status": "success",
                                        "source": "wechat_query"
                                    })
                            elif trade_state in ['CLOSED', 'REVOKED', 'PAYERROR']:
                                order.payment_status = 'failed'
                                db.session.commit()
                                return jsonify({
                                    "success": True,
                                    "payment_status": "failed",
                                    "source": "wechat_query"
                                })
                    except Exception as e:
                        logging.error(f"查询微信支付订单失败: {order_no}, error={e}")

        return jsonify({
            "success": True,
            "order_no": order.order_no,
            "payment_status": order.payment_status,
            "amount": float(order.amount),
            "created_at": order.created_at.isoformat() if order.created_at else None,
            "source": "local"
        })

    except Exception as e:
        import logging
        logging.error(f"查询虚拟支付订单失败: {order_no}, error={e}")
        return jsonify({"error": str(e)}), 500


# ============================================
# 推广返佣相关接口
# ============================================

@api_bp.route('/referral/qrcode', methods=['POST'])
@login_required
def referral_qrcode():
    """生成或获取用户的推广小程序码"""
    try:
        from referral_service import ReferralService
        referral_service = ReferralService()
        user = g.current_user

        result = referral_service.get_or_create_qrcode(user.id)
        if result.get('success'):
            return jsonify(result)
        else:
            return jsonify({'error': result.get('error', '生成失败')}), 500

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/referral/qrcode-image', methods=['GET'])
@login_required
def referral_qrcode_image():
    """代理二维码图片，通过服务器域名提供，解决 wx.getImageInfo 域名白名单问题"""
    try:
        from referral_service import ReferralService
        referral_service = ReferralService()
        user = g.current_user

        result = referral_service.get_or_create_qrcode(user.id)
        if not result.get('success'):
            return jsonify({'error': result.get('error', '生成失败')}), 500

        qrcode_url = result.get('qrcode_url')
        if not qrcode_url:
            return jsonify({'error': '二维码URL不存在'}), 404

        import requests as req
        resp = req.get(qrcode_url, timeout=10)
        if resp.status_code != 200:
            return jsonify({'error': '图片获取失败'}), 500

        return resp.content, 200, {'Content-Type': 'image/png'}

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/proxy/resource', methods=['GET'])
@login_required
def proxy_resource():
    """
    通用资源代理接口
    通过服务器域名代理外部资源（如 OSS 图片），解决微信小程序域名白名单问题

    用法: GET /api/proxy/resource?url=<encoded_url>
    示例: /api/proxy/resource?url=https%3A%2F%2Foss.example.com%2Fimage.png
    """
    try:
        from urllib.parse import unquote
        target_url = request.args.get('url', '')

        if not target_url:
            return jsonify({'error': '缺少 url 参数'}), 400

        target_url = unquote(target_url)
        print(f'[Proxy] Requesting URL: {target_url[:100]}...')

        # 安全检查：只允许代理白名单中的域名
        allowed_domains = [
            'oss-cn-shanghai.aliyuncs.com',
            'hair-transfer-bucket.oss-cn-shanghai.aliyuncs.com',
            'rh-images-tos.xiaoyaoyou.com',  # RunningHub 视频存储
        ]

        from urllib.parse import urlparse
        parsed = urlparse(target_url)
        if parsed.hostname not in allowed_domains:
            print(f'[Proxy] Domain not in whitelist: {parsed.hostname}')
            return jsonify({'error': '域名不在白名单中'}), 403

        import requests as req
        resp = req.get(target_url, timeout=120)
        if resp.status_code != 200:
            print(f'[Proxy] OSS request failed with status: {resp.status_code}')
            return jsonify({'error': '资源获取失败'}), 500

        content_type = resp.headers.get('Content-Type', 'application/octet-stream')
        # 从 URL 路径检测文件类型（兼容带查询参数的 OSS URL）
        url_path = parsed.path.lower()
        if url_path.endswith('.mp4') and 'video' not in content_type:
            content_type = 'video/mp4'
        elif url_path.endswith(('.png', '.jpg', '.jpeg', '.gif', '.webp')) and 'image' not in content_type:
            ext_map = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp'}
            for ext, ct in ext_map.items():
                if url_path.endswith(ext):
                    content_type = ct
                    break
        print(f'[Proxy] Returning content: {len(resp.content)} bytes, Content-Type: {content_type}')
        return resp.content, 200, {'Content-Type': content_type}

    except Exception as e:
        print(f'[Proxy] Error: {str(e)}')
        return jsonify({'error': str(e)}), 500


@api_bp.route('/proxy/video', methods=['GET'])
@login_required
def proxy_video():
    """
    视频代理接口（需登录，SEC_PROXY_V1）
    专门用于视频播放，解决微信小程序域名白名单问题

    用法: GET /api/proxy/video?url=<encoded_url>
    示例: GET /api/proxy/video?url=https%3A%2F%2Frh-images-tos.xiaoyaoyou.com%2Fvideo.mp4
    """
    try:
        # SEC_PROXY_V1 限流：单用户+IP 每分钟30次
        allowed, _, retry_after = check_rate_limit(
            f"proxy_video:{g.current_user.id}:{get_client_ip()}", max_requests=30, window_seconds=60)
        if not allowed:
            return jsonify({'error': '请求过于频繁，请稍后再试', 'retry_after': retry_after}), 429
        from urllib.parse import unquote
        target_url = request.args.get('url', '')

        if not target_url:
            return jsonify({'error': '缺少 url 参数'}), 400

        target_url = unquote(target_url)
        print(f'[Video Proxy] SEC_PROXY_V1 user={g.current_user.id} Requesting URL: {target_url[:100]}...')

        # 安全检查：只允许代理白名单中的域名
        allowed_domains = [
            'rh-images-tos.xiaoyaoyou.com',  # RunningHub 视频存储
        ]

        from urllib.parse import urlparse
        parsed = urlparse(target_url)
        if parsed.hostname not in allowed_domains:
            print(f'[Video Proxy] Domain not in whitelist: {parsed.hostname}')
            return jsonify({'error': '域名不在白名单中'}), 403

        import requests as req
        # Forward range headers for video seeking support
        forward_headers = {}
        if request.headers.get('Range'):
            forward_headers['Range'] = request.headers.get('Range')
        
        resp = req.get(target_url, timeout=120, stream=True, headers=forward_headers)
        if resp.status_code not in [200, 206]:
            print(f'[Video Proxy] Request failed with status: {resp.status_code}')
            return jsonify({'error': '资源获取失败'}), 500

        content_type = resp.headers.get('Content-Type', 'video/mp4')
        content_length = resp.headers.get('Content-Length')
        
        # Build response headers
        response_headers = {
            'Content-Type': 'video/mp4',
            'Content-Disposition': 'attachment; filename="drama.mp4"',
            'Accept-Ranges': 'bytes'
        }
        if content_length:
            response_headers['Content-Length'] = content_length
        if resp.status_code == 206:
            response_headers['Content-Range'] = resp.headers.get('Content-Range', '')
        
        print(f'[Video Proxy] Streaming video, Status: {resp.status_code}, Content-Type: {content_type}, Size: {content_length}')
        
        # Use streaming response for large files
        from flask import Response
        def generate():
            for chunk in resp.iter_content(chunk_size=8192):
                yield chunk
        
        return Response(generate(), status=resp.status_code, headers=response_headers)

    except Exception as e:
        print(f'[Video Proxy] Error: {str(e)}')
        return jsonify({'error': str(e)}), 500


@api_bp.route('/referral/track', methods=['POST'])
def referral_track():
    """
    SHARE_ATTR_V1: 分享/扫码归因上报。
    body {scene: 推广码, ref: 推广码} 任一或两者同值（分享 path 带 ref，
    扫码 scene 即推广码）。终态（bound/already_bound/self_referral/
    invalid/device_blocked）一律 HTTP 200 + status + clear_pending=True，
    前端清 pending、不弹错；未登录 401 / 异常 500 时 clear_pending=False，
    前端保留 pending 待登录后补报或稍后重试。老用户可上报，已有上级不覆盖。
    """
    try:
        # auth.py 现行 AuthService（旧实现误用 models 死代码，不查注销）
        user = AuthService().get_current_user()
        if not user:
            return jsonify({'success': False, 'status': 'unauthenticated',
                            'bound': False, 'clear_pending': False,
                            'error': '请先登录', 'code': 401}), 401
        if getattr(user, 'is_deactivated', False):
            return jsonify({'success': False, 'status': 'deactivated',
                            'bound': False, 'clear_pending': True,
                            'error': '账号已注销', 'code': 403}), 403

        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            data = {}
        code = (data.get('ref') or data.get('scene')
                or data.get('referral_code') or data.get('code') or '')

        from referral_service import ReferralService
        result = ReferralService().track_referral(user.id, code)
        if result.get('status') == 'error':
            return jsonify(result), 500
        return jsonify(result)

    except Exception as e:
        print(f"SHARE_ATTR_V1 track 异常: {e}")
        return jsonify({'success': False, 'status': 'error',
                        'bound': False, 'clear_pending': False,
                        'error': '追踪失败，请重试'}), 500


@api_bp.route('/referral/piggy-bank', methods=['GET'])
@login_required
def piggy_bank_stats():
    """获取存钱罐统计数据"""
    try:
        from referral_service import ReferralService
        referral_service = ReferralService()
        user = g.current_user

        result = referral_service.get_piggy_bank_stats(user.id)
        return jsonify(result)

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/referral/consume-cash', methods=['POST'])
@login_required
def consume_cash():
    """本地消费：用现金余额购买发丝"""
    try:
        from referral_service import ReferralService
        referral_service = ReferralService()
        user = g.current_user
        data = request.get_json()
        amount = data.get('amount')

        if not amount or amount <= 0:
            return jsonify({'error': '请输入有效金额'}), 400

        result = referral_service.consume_cash_for_hairs(user.id, amount)
        if result.get('success'):
            return jsonify(result)
        else:
            return jsonify({'error': result.get('error', '消费失败')}), 400

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/referral/withdraw', methods=['POST'])
@login_required
def withdraw_cash():
    """提现到微信零钱"""
    try:
        from referral_service import ReferralService
        referral_service = ReferralService()
        user = g.current_user
        data = request.get_json()
        amount = data.get('amount')

        if not amount or amount <= 0:
            return jsonify({'error': '请输入有效金额'}), 400

        result = referral_service.withdraw_cash(user.id, amount)
        if result.get('success'):
            return jsonify(result)
        else:
            return jsonify({'error': result.get('error', '提现失败')}), 400

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/referral/withdrawal-records', methods=['GET'])
@login_required
def withdrawal_records():
    """获取提现记录列表"""
    try:
        from models import CashWithdrawalRecord
        user = g.current_user
        page = request.args.get('page', 1, type=int)
        page_size = request.args.get('page_size', 20, type=int)
        page_size = min(page_size, 50)

        query = CashWithdrawalRecord.query.filter_by(user_id=user.id).order_by(
            CashWithdrawalRecord.created_at.desc()
        )
        total = query.count()
        records = query.offset((page - 1) * page_size).limit(page_size).all()

        return jsonify({
            'success': True,
            'records': [r.to_dict() for r in records],
            'total': total,
            'page': page
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================
# 退款申请相关接口
# ============================================

@api_bp.route('/refund/recharge-options', methods=['GET'])
@login_required
def get_refund_recharge_options():
    """充值退款可选订单（REFUND_FIX_V1：refund_enabled 校验、通道分流、已退累计封顶）"""
    try:
        from models import RechargeRecord, RefundApplication
        from refund_service import RefundService, MANUAL_PAYMENT_METHODS, BLOCKED_PAYMENT_METHODS

        user = g.current_user
        if not getattr(user, 'refund_enabled', False):
            return jsonify({'error': '退款申请权限未开通，请联系客服'}), 403

        has_pending = RefundApplication.query.filter(
            RefundApplication.user_id == user.id,
            RefundApplication.status.in_(('pending', 'processing', 'manual')),
        ).first() is not None

        orders = RechargeRecord.query.filter_by(
            user_id=user.id
        ).order_by(RechargeRecord.created_at.desc()).all()
        scissor_hairs = user.scissor_hairs or 0

        options = []
        for order in orders:
            amount = float(order.amount or 0)
            order_scissor = order.scissor_hairs or 0
            status_val = order.payment_status
            can_refund = False
            manual = False
            refundable_amount = 0.0
            reason = ''

            if has_pending:
                reason = '有待处理申请'
            elif status_val == 'refunded':
                reason = '已退款'
            elif status_val != 'success':
                reason = f'状态: {status_val}'
            elif amount <= 0 or order.payment_method in BLOCKED_PAYMENT_METHODS:
                reason = '测试/免付订单不可退'
            elif order_scissor == 0:
                reason = '发丝已耗尽'
            else:
                already = RefundService.already_refunded_amount(order, 'recharge')
                remaining_cash = round(amount - already, 2)
                ratio = min(1.0, scissor_hairs / order_scissor) if order_scissor > 0 else 0
                refundable_amount = round(min(remaining_cash, amount * ratio), 2)
                if refundable_amount <= 0:
                    reason = '发丝已耗尽或可退金额已退完'
                elif order.payment_method in MANUAL_PAYMENT_METHODS or \
                        (order.transaction_id and str(order.transaction_id).startswith('MANUAL_FIX')):
                    manual = True
                    reason = '需人工退款（虚拟支付等无自动通道），提交后联系客服'
                elif order.payment_method != 'wechat':
                    manual = True
                    reason = '需人工退款，提交后联系客服'
                else:
                    can_refund = True

            options.append({
                'id': order.id,
                'order_id': order.id,
                'order_no': order.order_no,
                'amount': amount,
                'scissor_hairs': order_scissor,
                'comb_hairs': order.comb_hairs or 0,
                'payment_method': order.payment_method,
                'payment_status': status_val,
                'created_at': order.created_at.isoformat() if order.created_at else '',
                'can_refund': can_refund,
                'manual': manual,
                'refundable_amount': refundable_amount,
                'reason': reason,
                'display': f"¥{amount}{' (可退¥' + f'{refundable_amount}' + ')' if can_refund else ' (' + reason + ')' if reason else ''}"
            })

        return jsonify({
            'success': True,
            'options': options,
            'has_pending_refund': has_pending,
            'current_scissor_hairs': scissor_hairs
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/refund/calculate', methods=['POST'])
@login_required
def calculate_refund():
    """退款核算（REFUND_FIX_V1：服务端绑定订单封顶，会员金额服务端算，
    查看清单不再通知管理员，只正式申请才通知）"""
    try:
        from refund_service import RefundService
        user = g.current_user
        if not getattr(user, 'refund_enabled', False):
            return jsonify({'error': '退款申请权限未开通，请联系客服'}), 403
        data = request.get_json(silent=True) or {}
        refund_type = data.get('refund_type')
        if refund_type not in ('recharge', 'membership'):
            return jsonify({'error': '退款类型不合法'}), 400
        try:
            refund_amount = float(data['refund_amount']) if data.get('refund_amount') not in (None, '') else None
        except (TypeError, ValueError):
            return jsonify({'error': '退款金额不合法'}), 400
        if refund_type == 'recharge' and (not refund_amount or refund_amount <= 0):
            return jsonify({'error': '退款金额不合法'}), 400

        q = RefundService().quote(user, refund_type, refund_amount,
                                  order_id=data.get('order_id'))
        if not q['success']:
            return jsonify({'error': q['error'],
                            'calculation': q.get('calculation')}), 400
        result = {k: v for k, v in q.items() if k not in ('order', 'success')}
        result['user_info'] = {
            'nickname': user.nickname or '未设置',
            'phone': user.phone or '未绑定',
            'user_id': user.id,
        }
        return jsonify({'success': True, 'calculation': result})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/refund/apply', methods=['POST'])
@login_required
def apply_refund():
    """提交退款申请（REFUND_FIX_V1：refund_enabled 校验、订单绑定、
    会员金额服务端 calculate 回填、虚拟支付转人工）"""
    try:
        from refund_service import RefundService
        user = g.current_user
        if not getattr(user, 'refund_enabled', False):
            return jsonify({'error': '退款申请权限未开通，请联系客服'}), 403
        data = request.get_json(silent=True) or {}
        refund_type = data.get('refund_type')
        reason = data.get('reason')
        applicant_name = data.get('applicant_name')
        applicant_phone = data.get('applicant_phone')
        suggestions = data.get('suggestions')

        if refund_type not in ('recharge', 'membership'):
            return jsonify({'error': '退款类型不合法'}), 400
        try:
            refund_amount = float(data['refund_amount']) if data.get('refund_amount') not in (None, '') else None
        except (TypeError, ValueError):
            return jsonify({'error': '退款金额不合法'}), 400
        if refund_type == 'recharge' and (not refund_amount or refund_amount <= 0):
            return jsonify({'error': '退款金额不合法'}), 400
        if refund_type == 'recharge' and not data.get('order_id'):
            return jsonify({'error': '请选择要退款的充值记录'}), 400
        if not reason or not reason.strip():
            return jsonify({'error': '请填写退款原因'}), 400
        if not applicant_name or not applicant_name.strip():
            return jsonify({'error': '请填写姓名'}), 400
        if not applicant_phone or not re.match(r'^1\d{10}$', applicant_phone):
            return jsonify({'error': '请填写正确的手机号'}), 400

        result = RefundService().create_application(
            user=user,
            refund_type=refund_type,
            refund_amount=refund_amount,
            reason=reason.strip(),
            applicant_name=applicant_name.strip(),
            applicant_phone=applicant_phone.strip(),
            suggestions=suggestions.strip() if suggestions else None,
            order_id=data.get('order_id'),
        )
        if result['success']:
            return jsonify(result)
        return jsonify({'error': result['error']}), 400
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/refund/approve', methods=['GET'])
def approve_refund():
    """旧企业微信 GET 审批链接已停用（REFUND_FIX_V1：防预取/误点/无登录执行，
    一律不再执行退款，请到小程序管理员页审批）"""
    import logging
    logging.getLogger('refund').warning('[REFUND_FIX_V1] 旧 GET 审批链接被访问，已拒绝执行')
    return """<!DOCTYPE html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>退款审批</title></head>
<body style="font-family:-apple-system,sans-serif;padding:40px 20px;text-align:center">
<h2>审批链接已停用</h2>
<p>为安全起见，退款审批不再通过链接执行。<br>请打开小程序管理员页「退款管理-申请记录」进行审批。</p>
</body></html>""", 410


@api_bp.route('/refund/status/<int:application_id>', methods=['GET'])
@login_required
def refund_status(application_id):
    """查询退款申请状态"""
    try:
        from models import RefundApplication

        user = g.current_user
        application = RefundApplication.query.filter_by(
            id=application_id, user_id=user.id
        ).first()

        if not application:
            return jsonify({'error': '申请不存在'}), 404

        return jsonify({
            'success': True,
            'application': application.to_dict()
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/refund/applications', methods=['GET'])
@login_required
def refund_applications_list():
    """获取当前用户的退款申请列表"""
    try:
        from models import RefundApplication

        user = g.current_user
        page = request.args.get('page', 1, type=int)
        page_size = request.args.get('page_size', 20, type=int)

        query = RefundApplication.query.filter_by(user_id=user.id)\
            .order_by(RefundApplication.created_at.desc())

        total = query.count()
        applications = query.offset((page - 1) * page_size).limit(page_size).all()

        return jsonify({
            'success': True,
            'applications': [a.to_dict() for a in applications],
            'total': total,
            'page': page
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ==================== 实时聊天 API ====================

@api_bp.route('/chat/send', methods=['POST'])
@login_required
def chat_send():
    """用户发送聊天消息"""
    try:
        from chat_service import ChatService

        user = g.current_user
        data = request.get_json()
        content = data.get('content', '').strip()

        if not content:
            return jsonify({'success': False, 'error': '消息内容不能为空'}), 400

        success, message, chat_message = ChatService.send_message(user.id, content)
        if success:
            return jsonify({
                'success': True,
                'message': chat_message.to_dict()
            })
        else:
            return jsonify({'success': False, 'error': message}), 400

    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@api_bp.route('/chat/messages', methods=['GET'])
@login_required
def chat_get_messages():
    """获取聊天消息（增量轮询）"""
    try:
        from chat_service import ChatService

        user = g.current_user
        since = request.args.get('since', None)
        limit = request.args.get('limit', 50, type=int)

        messages = ChatService.get_messages(user.id, since=since, limit=limit)
        unread_count = ChatService.get_unread_count(user.id)

        return jsonify({
            'success': True,
            'messages': [m.to_dict() for m in messages],
            'unread_count': unread_count
        })

    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@api_bp.route('/chat/unread-count', methods=['GET'])
@login_required
def chat_unread_count():
    """获取未读消息数"""
    try:
        from chat_service import ChatService

        user = g.current_user
        count = ChatService.get_unread_count(user.id)

        return jsonify({
            'success': True,
            'unread_count': count
        })

    except Exception as e:
        import logging
        logging.error(f'Chat unread count error: {e}')
        return jsonify({'success': False, 'error': '服务器内部错误'}), 500


@api_bp.route('/chat/mark-read', methods=['POST'])
@login_required
def chat_mark_read():
    """标记所有未读消息为已读（清除角标）"""
    try:
        from models import Message
        from models import ChatMessage

        user = g.current_user

        # 1. 标记聊天消息为已读
        ChatMessage.query.filter_by(
            user_id=user.id,
            sender_type='admin',
            is_read=False
        ).update({'is_read': True})

        # 2. 标记留言为已处理（resolved）
        Message.query.filter_by(
            user_id=user.id,
            status='processing'
        ).update({'status': 'resolved'})

        db.session.commit()

        return jsonify({'success': True})

    except Exception as e:
        import logging
        logging.error(f'Chat mark-read error: {e}')
        return jsonify({'success': False, 'error': '服务器内部错误'}), 500


@api_bp.route('/chat/reply', methods=['GET', 'POST'])
def chat_reply():
    """
    管理员回复页面（H5）
    支持两种来源：
    1. 用户聊天消息（token = user_id）
    2. 客户留言（token = phone）
    GET: 显示回复表单
    POST: 提交回复
    """
    from chat_service import verify_reply_token, ChatService
    from flask import render_template_string

    token = request.args.get('token', '') or (request.form.get('token', '') if request.form else '')

    # 验证 token
    identifier, id_type = verify_reply_token(token)
    if not identifier:
        return render_template_string('''
            <html><head><meta charset="utf-8"><title>链接无效</title></head>
            <body style="padding:40px;text-align:center;font-family:sans-serif;">
                <h2>链接已过期或无效</h2>
                <p>请从企业微信中重新点击通知链接</p>
            </body></html>
        '''), 403

    if request.method == 'POST':
        content = request.form.get('content', '').strip()
        if not content:
            return render_template_string('''
                <html><head><meta charset="utf-8"><title>回复失败</title></head>
                <body style="padding:40px;text-align:center;font-family:sans-serif;">
                    <h2>回复内容不能为空</h2>
                    <a href="javascript:history.back()">返回</a>
                </body></html>
            '''), 400

        if id_type == 'user_id':
            # 回复聊天消息
            success, message, chat_message = ChatService.reply_message(identifier, content)
            if success:
                from models import User
                user = User.query.get(identifier)
                user_info = f"{user.nickname or '用户'}（{user.phone or '未绑定手机'}）" if user else '用户'
                return render_template_string('''
                    <html><head><meta charset="utf-8"><title>回复成功</title></head>
                    <body style="padding:40px;text-align:center;font-family:sans-serif;">
                        <h2 style="color:#07c160;">✅ 回复成功</h2>
                        <p>已回复给 {{ user_info }}</p>
                        <p style="margin-top:30px;"><a href="javascript:history.back()">继续回复</a></p>
                    </body></html>
                ''', user_info=user_info)
            else:
                return render_template_string('''
                    <html><head><meta charset="utf-8"><title>回复失败</title></head>
                    <body style="padding:40px;text-align:center;font-family:sans-serif;">
                        <h2 style="color:red;">回复失败</h2>
                        <p>{{ error }}</p>
                        <a href="javascript:history.back()">返回</a>
                    </body></html>
                ''', error=message), 500
        else:
            # 回复留言：标记为已处理
            from models import Message
            msg = Message.query.filter_by(phone=identifier, status='pending').order_by(
                Message.created_at.desc()
            ).first()
            if msg:
                msg.status = 'processing'
                db.session.commit()
                print(f"✅ 留言已标记为处理中: id={msg.id}, phone={identifier}")

            return render_template_string('''
                <html><head><meta charset="utf-8"><title>已收到回复</title></head>
                <body style="padding:40px;text-align:center;font-family:sans-serif;">
                    <h2 style="color:#07c160;">✅ 已收到回复</h2>
                    <p>该留言已标记为处理中，后续可通过电话 {{ phone }} 联系客户</p>
                </body></html>
            ''', phone=identifier)

    # GET: 显示回复表单
    from models import User, ChatMessage, Message

    if id_type == 'user_id':
        user = User.query.get(identifier)
        user_info = f"{user.nickname or '用户'}（{user.phone or '未绑定手机'}）" if user else '用户'
        source_type = 'chat'

        # 获取最近的聊天记录
        recent_messages = ChatMessage.query.filter_by(user_id=identifier)\
            .order_by(ChatMessage.created_at.desc()).limit(10).all()
        recent_messages.reverse()
    else:
        # 留言来源
        msg = Message.query.filter_by(phone=identifier).order_by(
            Message.created_at.desc()
        ).first()
        if msg:
            user_info = f"{msg.name}（{msg.phone}）"
            if msg.status == 'pending':
                msg.status = 'processing'
                db.session.commit()
        else:
            user_info = f"留言用户（{identifier}）"
        source_type = 'message'
        recent_messages = []

    return render_template_string('''
        <html>
        <head>
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <title>{{ '回复留言' if source_type == 'message' else '回复用户消息' }}</title>
            <style>
                * { margin: 0; padding: 0; box-sizing: border-box; }
                body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #f5f5f5; }
                .header { background: #07c160; color: white; padding: 16px; text-align: center; }
                .header h2 { font-size: 18px; }
                .user-info { background: white; padding: 12px 16px; border-bottom: 1px solid #eee; }
                .user-info span { color: #666; font-size: 14px; }
                .messages { padding: 16px; max-height: 400px; overflow-y: auto; }
                .message { margin-bottom: 12px; padding: 10px 14px; border-radius: 8px; max-width: 80%; font-size: 14px; line-height: 1.5; }
                .message.user { background: #95ec69; margin-left: auto; }
                .message.admin { background: white; margin-right: auto; }
                .message .time { font-size: 11px; color: #999; margin-top: 4px; }
                .reply-form { position: fixed; bottom: 0; left: 0; right: 0; background: white; padding: 12px; border-top: 1px solid #eee; display: flex; gap: 8px; }
                .reply-form textarea { flex: 1; padding: 10px; border: 1px solid #ddd; border-radius: 6px; font-size: 14px; resize: none; height: 44px; }
                .reply-form button { padding: 0 20px; background: #07c160; color: white; border: none; border-radius: 6px; font-size: 14px; }
                .reply-form button:active { background: #06ad56; }
                .spacer { height: 80px; }
                .message-content { background: white; padding: 16px; margin: 12px; border-radius: 8px; }
                .message-content p { margin-bottom: 8px; font-size: 14px; line-height: 1.6; }
                .message-content .label { color: #999; }
                .message-content .value { color: #333; }
                {% if source_type == 'message' %}
                .phone-link { color: #07c160; text-decoration: none; }
                .phone-link:active { color: #06ad56; }
                {% endif %}
            </style>
        </head>
        <body>
            <div class="header"><h2>{{ '回复留言' if source_type == 'message' else '回复用户消息' }}</h2></div>
            <div class="user-info"><span>来源：{{ user_info }}</span></div>
            {% if source_type == 'message' %}
            <div class="message-content">
                {% if msg %}
                <p><span class="label">姓名：</span><span class="value">{{ msg.name }}</span></p>
                <p><span class="label">电话：</span><a class="phone-link" href="tel:{{ msg.phone }}">{{ msg.phone }}</a></p>
                <p><span class="label">留言：</span></p>
                <p style="white-space:pre-wrap;">{{ msg.content }}</p>
                <p style="color:#999;font-size:12px;margin-top:8px;">{{ msg.created_at.strftime('%Y-%m-%d %H:%M') }}</p>
                {% endif %}
            </div>
            {% else %}
            <div class="messages">
                {% for m in messages %}
                <div class="message {{ m.sender_type }}">
                    {{ m.content }}
                    <div class="time">{{ m.created_at.strftime('%Y-%m-%d %H:%M') }}</div>
                </div>
                {% endfor %}
            </div>
            {% endif %}
            <div class="spacer"></div>
            <form class="reply-form" method="POST" action="/api/chat/reply">
                <input type="hidden" name="token" value="{{ token }}">
                <textarea name="content" placeholder="{{ '输入回复备注（可选）' if source_type == 'message' else '输入回复...' }}" ></textarea>
                <button type="submit">{{ '确认已处理' if source_type == 'message' else '发送' }}</button>
            </form>
        </body>
        </html>
    ''', user_info=user_info, messages=recent_messages, token=token, source_type=source_type, msg=msg if id_type == 'message' else None)


# ==================== 财务流水 API ====================

@api_bp.route('/financial/records', methods=['GET'])
@login_required
def get_financial_records():
    """获取用户财务流水记录"""
    try:

        user = g.current_user
        page = request.args.get('page', 1, type=int)
        page_size = request.args.get('page_size', 20, type=int)
        record_type = request.args.get('record_type', None)  # 可选：按类型筛选

        result = FinancialService.get_user_financial_records(
            user_id=user.id,
            page=page,
            page_size=page_size,
            record_type=record_type
        )

        return jsonify(result)

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@api_bp.route('/financial/summary', methods=['GET'])
@login_required
def get_financial_summary():
    """获取用户财务汇总统计"""
    try:
        from models import FinancialRecord
        from decimal import Decimal

        user = g.current_user

        # 总收入（充值）
        total_recharge = db.session.query(
            db.func.sum(FinancialRecord.amount)
        ).filter(
            FinancialRecord.user_id == user.id,
            FinancialRecord.record_type == 'recharge',
            FinancialRecord.status == 'success'
        ).scalar() or Decimal('0')

        # 总支出（退款为负数，取绝对值）
        total_refund = db.session.query(
            db.func.sum(db.func.abs(FinancialRecord.amount))
        ).filter(
            FinancialRecord.user_id == user.id,
            FinancialRecord.record_type == 'refund',
            FinancialRecord.status == 'success'
        ).scalar() or Decimal('0')

        # 推广总收入
        total_commission = db.session.query(
            db.func.sum(FinancialRecord.amount)
        ).filter(
            FinancialRecord.user_id == user.id,
            FinancialRecord.record_type == 'commission',
            FinancialRecord.status == 'success'
        ).scalar() or Decimal('0')

        # 提现总支出
        total_withdrawal = db.session.query(
            db.func.sum(db.func.abs(FinancialRecord.amount))
        ).filter(
            FinancialRecord.user_id == user.id,
            FinancialRecord.record_type == 'withdrawal',
            FinancialRecord.status == 'success'
        ).scalar() or Decimal('0')

        # 本地消费支出
        total_cash_consumption = db.session.query(
            db.func.sum(db.func.abs(FinancialRecord.amount))
        ).filter(
            FinancialRecord.user_id == user.id,
            FinancialRecord.record_type == 'cash_consumption',
            FinancialRecord.status == 'success'
        ).scalar() or Decimal('0')

        return jsonify({
            'success': True,
            'summary': {
                'total_recharge': float(total_recharge),
                'total_refund': float(total_refund),
                'total_commission': float(total_commission),
                'total_withdrawal': float(total_withdrawal),
                'total_cash_consumption': float(total_cash_consumption),
                'net_recharge': float(total_recharge - total_refund),
                'net_commission': float(total_commission - total_withdrawal - total_cash_consumption)
            }
        })

    except Exception as e:
        import logging
        logging.error(f'Financial summary error: {e}')
        return jsonify({'error': '服务器内部错误'}), 500


# ============================================
# 开发者端客户档案 API
# ============================================

def _mask_phone(phone):
    """手机号脱敏：中间 4 位替换为 ****"""
    if not phone or len(phone) < 7:
        return phone
    return phone[:3] + '****' + phone[7:]


def _check_dev_permission():
    """检查开发者权限，非开发者返回 404（不暴露接口存在）"""
    auth_service = AuthService()
    user = auth_service.get_current_user()
    if not user or not is_developer(user.id):
        return None, (jsonify({'success': False, 'error': '资源不存在'}), 404)
    return user, None


@api_bp.route('/dev/dashboard', methods=['GET'])
def dev_dashboard():
    """
    客户存量大盘
    - 用户级别分布统计（guest/normal/vip_active/vip_expired）
    - 资产总览（总用户数、流通发丝总量、累计充值金额、人均充值）
    - Redis 缓存 300 秒
    """
    user, err = _check_dev_permission()
    if err:
        return err

    try:
        from cache_service import get_cache_service
        cache = get_cache_service()
        cache_key = 'dev:dashboard:v1'

        # 尝试从缓存读取
        cached = cache.get(cache_key)
        if cached:
            return jsonify({'success': True, **cached})

        # 用户级别分布统计
        # guest 用户数
        guest_count = User.query.filter_by(user_type='guest').count()
        # normal 用户数（registered 且 member_level='normal'）
        normal_count = User.query.filter_by(user_type='registered', member_level='normal').count()
        # vip_active：registered 且 member_level='vip' 且未过期
        now = datetime.now()
        vip_active_count = User.query.filter(
            User.user_type == 'registered',
            User.member_level == 'vip',
            User.member_expire_at > now
        ).count()
        # vip_expired：registered 且 member_level='vip' 但已过期
        vip_expired_count = User.query.filter(
            User.user_type == 'registered',
            User.member_level == 'vip',
            User.member_expire_at <= now
        ).count()

        # 资产总览
        total_users = User.query.count()
        # 流通发丝总量（scissor_hairs + comb_hairs）
        total_hairs_result = db.session.query(
            sql_func.coalesce(sql_func.sum(User.scissor_hairs), 0),
            sql_func.coalesce(sql_func.sum(User.comb_hairs), 0)
        ).first()
        total_scissor_hairs = int(total_hairs_result[0] or 0)
        total_comb_hairs = int(total_hairs_result[1] or 0)
        total_hairs = total_scissor_hairs + total_comb_hairs

        # 累计充值金额
        total_recharge_result = db.session.query(
            sql_func.coalesce(sql_func.sum(User.total_recharge), 0)
        ).scalar()
        total_recharge = float(total_recharge_result or 0)

        # 人均充值
        avg_recharge = round(total_recharge / total_users, 2) if total_users > 0 else 0

        data = {
            'user_distribution': {
                'guest': guest_count,
                'normal': normal_count,
                'vip_active': vip_active_count,
                'vip_expired': vip_expired_count,
            },
            'overview': {
                'total_users': total_users,
                'total_hairs': total_hairs,
                'total_scissor_hairs': total_scissor_hairs,
                'total_comb_hairs': total_comb_hairs,
                'total_recharge': total_recharge,
                'avg_recharge': avg_recharge,
            }
        }

        # 写入缓存
        cache.set(cache_key, data, expire_seconds=300)

        return jsonify({'success': True, **data})

    except Exception as e:
        import logging
        logging.error(f'Dev dashboard error: {e}')
        return jsonify({'success': False, 'error': '服务器内部错误'}), 500


@api_bp.route('/dev/customers', methods=['GET'])
def dev_customers():
    """
    客户全景列表
    - 分页查询（page, page_size，上限 100）
    - 排序支持：created_at_desc/asc, recharge_desc, hairs_desc, last_active
    - 筛选支持：member_level, user_type, phone（模糊）, nickname（模糊）
    - 手机号脱敏
    """
    user, err = _check_dev_permission()
    if err:
        return err

    try:
        # 分页参数
        page = max(int(request.args.get('page', 1)), 1)
        page_size = min(max(int(request.args.get('page_size', 20)), 1), 100)

        # 排序参数
        sort_by = request.args.get('sort_by', 'created_at_desc')

        # 筛选参数
        filter_level = request.args.get('level')  # guest/normal/vip
        filter_phone = request.args.get('phone', '').strip()
        filter_nickname = request.args.get('nickname', '').strip()

        # 构建查询
        query = User.query

        # 应用筛选（三级分类：游客/普通/会员）
        if filter_level:
            if filter_level == 'guest':
                query = query.filter(User.user_type == 'guest')
            elif filter_level == 'normal':
                query = query.filter(User.user_type == 'registered', User.member_level == 'normal')
            elif filter_level == 'vip':
                query = query.filter(User.user_type == 'registered', User.member_level == 'vip')
        if filter_phone:
            query = query.filter(User.phone.like(f'%{filter_phone}%'))
        if filter_nickname:
            query = query.filter(User.nickname.like(f'%{filter_nickname}%'))

        # 应用排序
        if sort_by == 'created_at_asc':
            query = query.order_by(User.created_at.asc())
        elif sort_by == 'recharge_desc':
            query = query.order_by(User.total_recharge.desc())
        elif sort_by == 'hairs_desc':
            # 按总发丝排序（scissor_hairs + comb_hairs）
            query = query.order_by((User.scissor_hairs + User.comb_hairs).desc())
        elif sort_by == 'last_active':
            # 按最后活跃时间排序（使用 updated_at 近似）
            query = query.order_by(User.updated_at.desc())
        else:
            # 默认按创建时间倒序
            query = query.order_by(User.created_at.desc())

        # 总数
        total = query.count()

        # 分页
        users = query.offset((page - 1) * page_size).limit(page_size).all()

        # 格式化结果
        items = []
        for u in users:
            items.append({
                'id': u.id,
                'nickname': u.nickname,
                'phone': _mask_phone(u.phone),
                'user_type': u.user_type,
                'member_level': u.member_level,
                'member_expire_at': u.member_expire_at.isoformat() if u.member_expire_at else None,
                'scissor_hairs': u.scissor_hairs,
                'comb_hairs': u.comb_hairs,
                'total_hairs': (u.scissor_hairs or 0) + (u.comb_hairs or 0),
                'total_recharge': float(u.total_recharge or 0),
                'total_consumed_hairs': u.total_consumed_hairs or 0,
                'is_vip': u.is_vip(),
                'created_at': u.created_at.isoformat() if u.created_at else None,
                'updated_at': u.updated_at.isoformat() if u.updated_at else None,
            })

        return jsonify({
            'success': True,
            'data': {
                'items': items,
                'total': total,
                'page': page,
                'page_size': page_size,
                'total_pages': (total + page_size - 1) // page_size if page_size > 0 else 0,
            }
        })

    except Exception as e:
        import logging
        logging.error(f'Dev customers error: {e}')
        return jsonify({'success': False, 'error': '服务器内部错误'}), 500


@api_bp.route('/dev/customers/<int:customer_id>', methods=['GET'])
def dev_customer_detail(customer_id):
    """
    客户详情
    - 返回完整用户信息 + 最近 10 条消费/财务/充值记录
    - Redis 缓存 120 秒
    """
    user, err = _check_dev_permission()
    if err:
        return err

    try:
        from cache_service import get_cache_service
        cache = get_cache_service()
        cache_key = f'dev:customer:{customer_id}:v1'

        # 尝试从缓存读取
        cached = cache.get(cache_key)
        if cached:
            return jsonify({'success': True, **cached})

        # 查询用户
        target_user = User.query.get(customer_id)
        if not target_user:
            return jsonify({'success': False, 'error': '用户不存在'}), 404

        # 最近 10 条消费记录
        consumption_records = ConsumptionRecord.query.filter_by(
            user_id=customer_id
        ).order_by(ConsumptionRecord.created_at.desc()).limit(10).all()

        # 最近 10 条财务记录
        financial_records = FinancialRecord.query.filter_by(
            user_id=customer_id
        ).order_by(FinancialRecord.created_at.desc()).limit(10).all()

        # 最近 10 条充值记录
        recharge_records = RechargeRecord.query.filter_by(
            user_id=customer_id
        ).order_by(RechargeRecord.created_at.desc()).limit(10).all()

        data = {
            'user': {
                'id': target_user.id,
                'openid': target_user.openid,
                'unionid': target_user.unionid,
                'phone': _mask_phone(target_user.phone),
                'device_id': target_user.device_id,
                'nickname': target_user.nickname,
                'avatar_url': target_user.avatar_url,
                'member_level': target_user.member_level,
                'member_expire_at': target_user.member_expire_at.isoformat() if target_user.member_expire_at else None,
                'scissor_hairs': target_user.scissor_hairs,
                'comb_hairs': target_user.comb_hairs,
                'total_hairs': (target_user.scissor_hairs or 0) + (target_user.comb_hairs or 0),
                'total_recharge': float(target_user.total_recharge or 0),
                'total_consumed_hairs': target_user.total_consumed_hairs or 0,
                'user_type': target_user.user_type,
                'is_vip': target_user.is_vip(),
                'is_deactivated': target_user.is_deactivated,
                'cash_balance': float(target_user.cash_balance or 0),
                'total_referral_earnings': float(target_user.total_referral_earnings or 0),
                'referral_code': target_user.referral_code,
                'referral_count': target_user.referral_count or 0,
                'created_at': target_user.created_at.isoformat() if target_user.created_at else None,
                'updated_at': target_user.updated_at.isoformat() if target_user.updated_at else None,
            },
            'consumption_records': [r.to_dict() for r in consumption_records],
            'financial_records': [r.to_dict() for r in financial_records],
            'recharge_records': [r.to_dict() for r in recharge_records],
        }

        # 写入缓存
        cache.set(cache_key, data, expire_seconds=120)

        return jsonify({'success': True, **data})

    except Exception as e:
        import logging
        logging.error(f'Dev customer detail error: {e}')
        return jsonify({'success': False, 'error': '服务器内部错误'}), 500


@api_bp.route('/dev/search', methods=['GET'])
def dev_search():
    """
    精准查询
    - 参数：phone（完整手机号，精确匹配）
    - 返回客户详情，额外返回 found: true/false
    """
    user, err = _check_dev_permission()
    if err:
        return err

    try:
        phone = request.args.get('phone', '').strip()
        if not phone:
            return jsonify({'success': False, 'error': '缺少 phone 参数'}), 400

        # 精确匹配手机号
        target_user = User.query.filter_by(phone=phone).first()

        if not target_user:
            return jsonify({
                'success': True,
                'found': False,
                'user': None,
                'consumption_records': [],
                'financial_records': [],
                'recharge_records': [],
            })

        # 最近 10 条消费记录
        consumption_records = ConsumptionRecord.query.filter_by(
            user_id=target_user.id
        ).order_by(ConsumptionRecord.created_at.desc()).limit(10).all()

        # 最近 10 条财务记录
        financial_records = FinancialRecord.query.filter_by(
            user_id=target_user.id
        ).order_by(FinancialRecord.created_at.desc()).limit(10).all()

        # 最近 10 条充值记录
        recharge_records = RechargeRecord.query.filter_by(
            user_id=target_user.id
        ).order_by(RechargeRecord.created_at.desc()).limit(10).all()

        return jsonify({
            'success': True,
            'found': True,
            'user': {
                'id': target_user.id,
                'openid': target_user.openid,
                'unionid': target_user.unionid,
                'phone': _mask_phone(target_user.phone),
                'device_id': target_user.device_id,
                'nickname': target_user.nickname,
                'avatar_url': target_user.avatar_url,
                'member_level': target_user.member_level,
                'member_expire_at': target_user.member_expire_at.isoformat() if target_user.member_expire_at else None,
                'scissor_hairs': target_user.scissor_hairs,
                'comb_hairs': target_user.comb_hairs,
                'total_hairs': (target_user.scissor_hairs or 0) + (target_user.comb_hairs or 0),
                'total_recharge': float(target_user.total_recharge or 0),
                'total_consumed_hairs': target_user.total_consumed_hairs or 0,
                'user_type': target_user.user_type,
                'is_vip': target_user.is_vip(),
                'is_deactivated': target_user.is_deactivated,
                'cash_balance': float(target_user.cash_balance or 0),
                'total_referral_earnings': float(target_user.total_referral_earnings or 0),
                'referral_code': target_user.referral_code,
                'referral_count': target_user.referral_count or 0,
                'created_at': target_user.created_at.isoformat() if target_user.created_at else None,
                'updated_at': target_user.updated_at.isoformat() if target_user.updated_at else None,
            },
            'consumption_records': [r.to_dict() for r in consumption_records],
            'financial_records': [r.to_dict() for r in financial_records],
            'recharge_records': [r.to_dict() for r in recharge_records],
        })

    except Exception as e:
        import logging
        logging.error(f'Dev search error: {e}')
        return jsonify({'success': False, 'error': '服务器内部错误'}), 500


@api_bp.route('/dev/today', methods=['GET'])
def dev_today():
    """
    今日动态看板
    - 今日新增用户（总数 + 分级别）
    - 今日活跃用户（有消费记录的去重用户数）
    - 今日充值金额/笔数
    - 今日消费笔数（按 service_type 分组）
    - Redis 缓存 60 秒
    """
    user, err = _check_dev_permission()
    if err:
        return err

    try:
        from cache_service import get_cache_service
        cache = get_cache_service()
        today_str = datetime.now().strftime('%Y-%m-%d')
        cache_key = f'dev:today:v1:{today_str}'

        # 尝试从缓存读取
        cached = cache.get(cache_key)
        if cached:
            return jsonify({'success': True, **cached})

        # 今日时间范围
        today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)

        # 今日新增用户（总数）
        new_users_total = User.query.filter(User.created_at >= today_start).count()

        # 今日新增用户（分级别）
        new_users_guest = User.query.filter(
            User.created_at >= today_start, User.user_type == 'guest'
        ).count()
        new_users_normal = User.query.filter(
            User.created_at >= today_start, User.user_type == 'registered', User.member_level == 'normal'
        ).count()
        new_users_vip = User.query.filter(
            User.created_at >= today_start, User.user_type == 'registered', User.member_level == 'vip'
        ).count()

        # 今日活跃用户（有消费记录的去重用户数）
        active_users_result = db.session.query(
            sql_func.count(sql_func.distinct(ConsumptionRecord.user_id))
        ).filter(
            ConsumptionRecord.created_at >= today_start
        ).scalar()
        active_users = int(active_users_result or 0)

        # 今日充值金额/笔数（仅统计成功的充值记录）
        recharge_result = db.session.query(
            sql_func.count(RechargeRecord.id),
            sql_func.coalesce(sql_func.sum(RechargeRecord.amount), 0)
        ).filter(
            RechargeRecord.created_at >= today_start,
            RechargeRecord.payment_status == 'success'
        ).first()
        today_recharge_count = int(recharge_result[0] or 0)
        today_recharge_amount = float(recharge_result[1] or 0)

        # 今日消费笔数（按 service_type 分组）
        consumption_by_type = db.session.query(
            ConsumptionRecord.service_type,
            sql_func.count(ConsumptionRecord.id)
        ).filter(
            ConsumptionRecord.created_at >= today_start,
            ConsumptionRecord.status == 'success'
        ).group_by(ConsumptionRecord.service_type).all()

        consumption_type_stats = {row[0]: int(row[1]) for row in consumption_by_type}
        today_consumption_total = sum(consumption_type_stats.values())

        data = {
            'date': today_str,
            'new_users': {
                'total': new_users_total,
                'guest': new_users_guest,
                'normal': new_users_normal,
                'vip': new_users_vip,
            },
            'active_users': active_users,
            'recharge': {
                'count': today_recharge_count,
                'amount': today_recharge_amount,
            },
            'consumption': {
                'total': today_consumption_total,
                'by_service_type': consumption_type_stats,
            }
        }

        # 写入缓存
        cache.set(cache_key, data, expire_seconds=60)

        return jsonify({'success': True, **data})

    except Exception as e:
        import logging
        logging.error(f'Dev today error: {e}')
        return jsonify({'success': False, 'error': '服务器内部错误'}), 500


# ============================================
# 手绘视频 API
# ============================================

@api_bp.route('/drawing-video/latest-sketch', methods=['GET'])
@login_required
def get_latest_sketch():
    """获取用户最近一次素描结果（用于手绘视频生成）"""
    try:
        user = g.current_user

        sketch_types = ('sketch', 'combined', 'sk_step')
        record = HistoryRecord.query.filter(
            HistoryRecord.user_id == user.id,
            HistoryRecord.service_type.in_(sketch_types),
            HistoryRecord.sketch_url.isnot(None),
            HistoryRecord.sketch_url != ''
        ).order_by(HistoryRecord.created_at.desc()).first()

        if not record:
            record = ConsumptionRecord.query.filter(
                ConsumptionRecord.user_id == user.id,
                ConsumptionRecord.service_type.in_(sketch_types),
                ConsumptionRecord.result_url.isnot(None),
                ConsumptionRecord.result_url != ''
            ).order_by(ConsumptionRecord.created_at.desc()).first()

            if record:
                sketch_url = record.result_url
                style = 'pencil'
            else:
                return jsonify({
                    'success': False,
                    'error': '没有找到素描记录，请先完成素描'
                }), 404
        else:
            sketch_url = record.sketch_url or record.result_url
            style = 'pencil'
            if record.model_version:
                style = record.model_version

        # 统一转换为相对路径（处理旧的内网IP地址）
        if sketch_url and sketch_url.startswith('http'):
            from urllib.parse import urlparse
            parsed = urlparse(sketch_url)
            sketch_url = parsed.path  # 只保留路径部分，如 /static/results/xxx.png

        hair_service = HairService()
        cost = hair_service.calculate_cost(user, 'drawing_video')

        return jsonify({
            'success': True,
            'sketch_url': sketch_url,
            'style': style,
            'cost': cost,
            'record_id': record.id if hasattr(record, 'id') else None
        })

    except Exception as e:
        import logging
        logging.error(f'Get latest sketch error: {e}')
        return jsonify({'success': False, 'error': '服务器错误'}), 500


@api_bp.route('/drawing-video/generate', methods=['POST'])
@login_required
def generate_drawing_video():
    """生成手绘视频"""
    try:
        import os
        import httpx
        user = g.current_user
        data = request.get_json() or {}
        style = data.get('style', 'pencil')
        mode = data.get('mode', 'programmatic')
        regenerate_sketch = data.get('regenerate_sketch', False)

        print(f"📹 视频生成 - 收到请求: style={style}, mode={mode}, regenerate_sketch={regenerate_sketch}, sketch_url={data.get('sketch_url', 'N/A')}")

        # OLD_COPY_FIX_V1: 旧 AI 创意视频（mode='creative'）已下线，明确拒绝，
        # 不扣费。短剧主角走独立接口，其 drawing_video_creative 计价类型不受影响。
        if mode == 'creative':
            return jsonify({
                'success': False,
                'error': '该生成方式已下线，请使用手绘视频或短剧主角',
                'code': 'CREATIVE_MODE_REMOVED',
            }), 400

        service_type = 'drawing_video'

        hair_service = HairService()
        cost = hair_service.calculate_cost(user, service_type)
        combined_cost = hair_service.calculate_cost(user, 'combined')

        # PROMISE_FIX_V1: 综合费（迁移+素描 88/46）只在本次重新生成素描时
        # 收取。首页流程进来时综合费已在迁移+素描一步扣过，这里再收就是
        # 重复扣（实扣376/192，标签288/146）。首次生成只收视频费200/100，
        # 全流程合计 88+200=288（会员46+100=146），与标签一致；
        # 重新生成素描时收 88+200=288，与重新生成确认价一致。
        charge_combined = bool(regenerate_sketch)
        total_cost = cost + (combined_cost if charge_combined else 0)
        print(f"PROMISE_FIX_V1 手绘视频计价: mode={mode}, "
              f"regenerate_sketch={regenerate_sketch}, video_cost={cost}, "
              f"combined_cost={combined_cost if charge_combined else 0}, "
              f"total_cost={total_cost}")

        if not user.has_enough_hairs(total_cost):
            return jsonify({
                'success': False,
                'error': '余额不足',
                'code': 'INSUFFICIENT_BALANCE',
                'required': total_cost,
                'available': user.get_total_hairs()
            }), 402

        sketch_url = data.get('sketch_url')
        new_sketch_url = None
        original_result_url = None  # 保存原始图片 URL（重新生成时需要返回给前端）

        if regenerate_sketch:
            import uuid
            import tempfile as _tf
            result_local = _tf.mktemp(suffix='.png', prefix='result_')
            print(f"📹 视频生成 - 需要重新生成素描, style={style}")
            try:
                from bailian_sketch_converter import BailianSketchConverter
                from app import upload_to_oss, get_full_url

                result_url = data.get('result_url')
                source_label = '前端传入'

                def _is_valid_source(url):
                    if not url:
                        return False
                    lower = url.lower()
                    if lower.endswith('.mp4') or lower.endswith('.mov') or lower.endswith('.avi'):
                        return False
                    return True

                if not _is_valid_source(result_url):
                    result_url = None

                if not result_url:
                    record = HistoryRecord.query.filter(
                        HistoryRecord.user_id == user.id,
                        HistoryRecord.service_type == 'combined',
                        HistoryRecord.result_url.isnot(None),
                        HistoryRecord.result_url != ''
                    ).order_by(HistoryRecord.created_at.desc()).first()

                    if not record:
                        record = HistoryRecord.query.filter(
                            HistoryRecord.user_id == user.id,
                            HistoryRecord.service_type.in_(('sketch', 'sk_step')),
                            HistoryRecord.result_url.isnot(None),
                            HistoryRecord.result_url != ''
                        ).order_by(HistoryRecord.created_at.desc()).first()

                    if not record:
                        return jsonify({
                            'success': False,
                            'error': '没有找到原始记录，无法重新生成素描'
                        }), 404

                    result_url = record.result_url
                    source_label = f'历史记录(id={record.id}, type={record.service_type})'

                if not _is_valid_source(result_url):
                    print(f"📹 视频生成 - 源文件不是图片: {result_url}")
                    return jsonify({'success': False, 'error': '原始记录文件类型错误，请重新进行发型迁移'}), 400

                original_result_url = result_url
                print(f"📹 视频生成 - 原图来源: {source_label}, result_url: {result_url}")

                from urllib.parse import urlparse as _urlparse
                parsed_r = _urlparse(result_url)
                result_path = parsed_r.path if parsed_r.scheme else result_url

                base_dir = os.path.dirname(os.path.abspath(__file__))

                if result_path.startswith('/static/'):
                    local_full = os.path.join(base_dir, result_path.lstrip('/'))
                    if os.path.exists(local_full):
                        import shutil
                        shutil.copy(local_full, result_local)
                        file_size = os.path.getsize(local_full)
                        print(f"📹 视频生成 - 原图已从本地复制: {local_full} ({file_size} bytes)")
                    else:
                        print(f"📹 视频生成 - 原图本地文件不存在: {local_full}")
                        return jsonify({'success': False, 'error': '原图文件不存在'}), 400
                else:
                    with httpx.Client(verify=certifi.where(), timeout=60) as client:
                        resp = client.get(result_url)
                        resp.raise_for_status()
                        with open(result_local, 'wb') as f:
                            f.write(resp.content)
                    print(f"📹 视频生成 - 原图已下载: {result_local}")

                result_oss_url = upload_to_oss(result_local)
                print(f"📹 视频生成 - 原图已上传OSS: {result_oss_url}")

                sketch_filename = f"sketch_{uuid.uuid4().hex[:12]}_{style}.png"
                results_dir = os.path.join(base_dir, 'static', 'results')
                os.makedirs(results_dir, exist_ok=True)
                sketch_local_path = os.path.join(results_dir, sketch_filename)

                converter = BailianSketchConverter()
                sketch_result_url, sketch_info = converter.convert(
                    image_url=result_oss_url,
                    style=style,
                    local_file_path=result_local
                )
                print(f"📹 视频生成 - 素描转换完成: result_url={sketch_result_url}, info_success={sketch_info.get('success', False)}")

                if sketch_result_url and sketch_result_url.startswith('http'):
                    with httpx.Client(verify=certifi.where(), timeout=60) as client:
                        resp = client.get(sketch_result_url)
                        resp.raise_for_status()
                        with open(sketch_local_path, 'wb') as f:
                            f.write(resp.content)
                    new_sketch_url = get_full_url(f"/static/results/{sketch_filename}")
                    sketch_url = new_sketch_url
                    print(f"📹 视频生成 - 新素描已保存: {sketch_local_path}, URL: {new_sketch_url}")
                else:
                    print(f"📹 视频生成 - 素描转换未返回有效URL: {sketch_result_url}")
                    return jsonify({'success': False, 'error': '素描转换失败，未返回有效结果'}), 500

            except Exception as e:
                import traceback
                print(f"📹 视频生成 - 重新生成素描失败: {e}")
                traceback.print_exc()
                return jsonify({'success': False, 'error': f'重新生成素描失败: {str(e)}'}), 500
            finally:
                if os.path.exists(result_local):
                    os.remove(result_local)

        # 如果没有提供 sketch_url，从历史记录获取
        if not sketch_url:
            record = HistoryRecord.query.filter(
                HistoryRecord.user_id == user.id,
                HistoryRecord.service_type.in_(('sketch', 'combined', 'sk_step')),
                HistoryRecord.sketch_url.isnot(None),
                HistoryRecord.sketch_url != ''
            ).order_by(HistoryRecord.created_at.desc()).first()

            if record:
                sketch_url = record.sketch_url or record.result_url
            else:
                return jsonify({
                    'success': False,
                    'error': '没有找到素描记录，请先完成素描'
                }), 404
        
        print(f"📹 视频生成 - 使用 sketch_url: {sketch_url}")

        import tempfile

        local_image = tempfile.mktemp(suffix='.png', prefix='sketch_')
        try:
            # 提取路径部分（兼容相对路径和完整URL）
            from urllib.parse import urlparse
            parsed = urlparse(sketch_url)
            url_path = parsed.path if parsed.scheme else sketch_url

            print(f"📹 视频生成 - 解析路径: url_path={url_path}")

            # 支持本地文件路径（/static/...）
            if url_path.startswith('/static/'):
                base_dir = os.path.dirname(os.path.abspath(__file__))
                local_path = os.path.join(base_dir, url_path.lstrip('/'))
                print(f"📹 视频生成 - 本地路径: {local_path}, 存在: {os.path.exists(local_path)}")
                
                if os.path.exists(local_path):
                    import shutil
                    shutil.copy(local_path, local_image)
                    print(f"📹 视频生成 - 文件已复制到临时位置: {local_image}")
                else:
                    # 列出 results 目录帮助调试
                    results_dir = os.path.join(base_dir, 'static', 'results')
                    if os.path.exists(results_dir):
                        files = os.listdir(results_dir)
                        print(f"📹 视频生成 - results 目录文件列表: {files[:10]}")  # 只显示前10个
                    
                    return jsonify({
                        'success': False, 
                        'error': f'素描文件不存在: {os.path.basename(local_path)}。请重新生成素描后再试。',
                        'debug': {
                            'requested_path': local_path,
                            'results_dir_exists': os.path.exists(results_dir),
                            'available_files': os.listdir(results_dir) if os.path.exists(results_dir) else []
                        }
                    }), 400
            else:
                # 下载远程文件
                print(f"📹 视频生成 - 下载远程文件: {sketch_url}")
                with httpx.Client(verify=certifi.where(), timeout=60) as client:
                    resp = client.get(sketch_url)
                    resp.raise_for_status()
                    with open(local_image, 'wb') as f:
                        f.write(resp.content)
                print(f"📹 视频生成 - 远程文件已下载: {local_image}")

            from drawing_video_generator import DrawingVideoGenerator
            generator = DrawingVideoGenerator()
            video_path = generator.generate_video(local_image, style=style)

            from app import upload_to_oss
            video_url = upload_to_oss(video_path)

            import uuid
            task_id = str(uuid.uuid4())

            # PROMISE_FIX_V1: 只有本次重新生成了素描才扣 combined 费用，
            # 首次生成素描已在首页综合处理时扣过，不重复扣。
            # 扣费时点在视频生成成功之后，生成失败不扣费。
            # CHARGE_ATOMIC_V1: 视频费+综合费一笔原子扣总价（288/146 口径不变），
            # 保留两条独立消费记录及 combined 的历史/佣金口径；整笔失败全回滚，
            # 不再出现第一笔已扣、第二笔失败不退。扣费失败不带 video_url 交付。
            charges = [{
                'service_type': service_type,
                'task_id': task_id,
                'kwargs': {'result_url': video_url, 'sketch_url': sketch_url},
            }]
            if charge_combined:
                charges.append({
                    'service_type': 'combined',
                    'task_id': str(uuid.uuid4()),
                    'kwargs': {
                        'result_url': original_result_url or sketch_url,
                        'sketch_url': sketch_url,
                    },
                })
            consume_result = hair_service.consume_hairs_bundle(user, charges)

            if not consume_result['success']:
                print(f"CHARGE_ATOMIC_V1 手绘视频扣费失败不交付: user_id={user.id}, "
                      f"total_cost={total_cost}, error={consume_result.get('error')}")
                return jsonify(consume_result), 400

            print(f"CHARGE_ATOMIC_V1 手绘视频原子扣费成功: user_id={user.id}, "
                  f"total_cost={consume_result['hairs_consumed']}, "
                  f"remaining_total={consume_result.get('remaining_total')}")

            resp_data = {
                'success': True,
                'video_url': video_url,
                'cost': consume_result['hairs_consumed'],
                'remaining_hairs': consume_result['remaining_total'],
                'mode': mode
            }
            if new_sketch_url:
                resp_data['sketch_url'] = new_sketch_url
            
            # 重新生成时，返回原始图片 URL（前端需要显示原图）
            if regenerate_sketch and original_result_url:
                resp_data['result_url'] = original_result_url
            
            return jsonify(resp_data)

        finally:
            if os.path.exists(local_image):
                os.remove(local_image)
            try:
                if 'video_path' in dir() and os.path.exists(video_path):
                    os.remove(video_path)
            except Exception:
                pass

    except Exception as e:
        import logging
        logging.error(f'Generate drawing video error: {e}')
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': '视频生成失败'}), 500


# ============================================
# 全局错误处理（防止堆栈泄漏）
# ============================================

@api_bp.errorhandler(500)
def handle_internal_error(error):
    """处理500错误，返回通用消息"""
    import logging
    logging.error(f'Internal server error: {error}')
    return jsonify({'error': '服务器内部错误'}), 500


@api_bp.errorhandler(404)
def handle_not_found(error):
    """处理404错误"""
    return jsonify({'error': '请求的资源不存在'}), 404


@api_bp.errorhandler(405)
def handle_method_not_allowed(error):
    """处理405错误"""
    return jsonify({'error': '不支持的请求方法'}), 405
