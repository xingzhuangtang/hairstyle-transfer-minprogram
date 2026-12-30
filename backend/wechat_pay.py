#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
微信支付模块 - API v3
使用官方 wechatpayv3 SDK 实现微信小程序支付
支持 JSAPI 支付、支付回调验证
"""

import os
import random
import string
from decimal import Decimal
from wechatpayv3 import WeChatPayType, WeChatPay
from config import get_config


class WeChatPayClient:
    """微信支付 API v3 客户端"""

    def __init__(self):
        """初始化微信支付客户端"""
        self.config = get_config()
        self.appid = self.config.WECHAT_APP_ID
        self.mch_id = self.config.WECHAT_MCH_ID
        self.env = self.config.WECHAT_PAY_ENV
        self.notify_url = self.config.WECHAT_NOTIFY_URL

        # 初始化微信支付客户端
        try:
            self.client = WeChatPay(
                wechatpay_type=WeChatPayType.MINIPROG,  # 小程序支付
                mchid=self.mch_id,
                private_key=self._load_private_key(),  # 私钥字符串
                cert_serial_no=self._get_cert_serial_no(),  # 证书序列号
                appid=self.appid,
                apiv3_key=self.config.WECHAT_PAY_API_V3_KEY,  # API v3密钥
                cert_dir=self._get_cert_dir(),  # 证书目录
                notify_url=self.notify_url
            )
            print(f"✅ 微信支付客户端初始化成功 (环境: {self.env})")
        except Exception as e:
            print(f"❌ 微信支付客户端初始化失败: {e}")
            raise

    def _load_private_key(self):
        """加载商户私钥"""
        try:
            with open(self.config.WECHAT_PAY_KEY_PATH, 'r') as f:
                private_key = f.read()
            return private_key
        except FileNotFoundError:
            raise Exception(
                f"商户私钥文件不存在: {self.config.WECHAT_PAY_KEY_PATH}\n"
                f"请检查 WECHAT_PAY_KEY_PATH 配置"
            )
        except Exception as e:
            raise Exception(f"加载商户私钥失败: {e}")

    def _get_cert_dir(self):
        """获取证书目录"""
        # 从证书路径中提取目录
        cert_dir = os.path.dirname(self.config.WECHAT_PAY_CERT_PATH)
        return cert_dir

    def _get_cert_serial_no(self):
        """获取证书序列号"""
        try:
            from cryptography import x509
            from cryptography.hazmat.backends import default_backend

            with open(self.config.WECHAT_PAY_CERT_PATH, 'rb') as f:
                cert = x509.load_pem_x509_certificate(f.read(), default_backend())

            serial_no = hex(cert.serial_number)[2:].upper()
            return serial_no
        except FileNotFoundError:
            raise Exception(
                f"商户证书文件不存在: {self.config.WECHAT_PAY_CERT_PATH}\n"
                f"请检查 WECHAT_PAY_CERT_PATH 配置"
            )
        except Exception as e:
            raise Exception(f"获取证书序列号失败: {e}")

    def create_jsapi_order(self, order_no, amount, openid, body='发型迁移充值'):
        """
        创建 JSAPI 支付订单 (API v3)

        Args:
            order_no: 订单号
            amount: 金额（元）
            openid: 用户 openid
            body: 商品描述

        Returns:
            dict: {
                'success': bool,
                'prepay_id': str,  # 预支付ID
                'wxpay_params': dict,  # 小程序支付参数
                'error': str
            }
        """
        try:
            # 转换为分
            total_fee = int(amount * 100)

            print(f"\n📱 创建微信支付订单...")
            print(f"   订单号: {order_no}")
            print(f"   金额: {amount} 元 ({total_fee} 分)")
            print("ENTRY_FIX_V1 wechat_pay openid_present=True")

            # 调用统一下单API
            # SDK返回: (response_dict, status_code)
            response = self.client.pay(
                description=body,
                out_trade_no=order_no,
                amount={'total': total_fee, 'currency': 'CNY'},
                payer={'openid': openid},
                notify_url=self.notify_url  # 显式传递回调地址
            )

            # 处理返回值 (可能是tuple或dict)
            # wechatpayv3 SDK返回: (status_code, response_dict)
            if isinstance(response, tuple):
                status_code, result = response
            else:
                result = response
                status_code = 200

            print(f"   SDK返回: status={status_code}")
            print(f"   响应内容: {result}")

            # 处理返回值可能是 JSON 字符串的情况
            if isinstance(result, str):
                try:
                    import json
                    result = json.loads(result)
                except:
                    pass

            # 检查响应
            if isinstance(result, dict) and result.get('prepay_id'):
                prepay_id = result['prepay_id']
                print(f"✅ 创建订单成功!")
                print(f"   PrepayID: {prepay_id}")

                # 生成小程序支付参数
                wxpay_params = self._generate_mini_pay_params(
                    prepay_id=prepay_id
                )

                print(f"   小程序支付参数已生成")

                return {
                    'success': True,
                    'prepay_id': prepay_id,
                    'wxpay_params': wxpay_params
                }
            else:
                error_msg = '创建订单失败：' + str(result) if result else '创建订单失败'
                print(f"❌ 创建订单失败: {error_msg}")
                return {
                    'success': False,
                    'error': error_msg
                }

        except Exception as e:
            print(f"❌ 创建微信支付订单异常: {e}")
            import traceback
            traceback.print_exc()
            return {
                'success': False,
                'error': str(e)
            }

    def _generate_mini_pay_params(self, prepay_id):
        """
        生成小程序支付参数

        Args:
            prepay_id: 预支付ID

        Returns:
            dict: 小程序支付所需参数
        """
        try:
            # 使用SDK的sign方法生成签名
            # 参数格式: [appId, timeStamp, nonceStr, package]
            import time
            import random
            import string

            timeStamp = str(int(time.time()))
            nonceStr = ''.join(random.choices(string.ascii_letters + string.digits, k=32))
            package = f"prepay_id={prepay_id}"

            # 调用SDK签名方法
            sign_str = self.client.sign([self.appid, timeStamp, nonceStr, package])

            return {
                'appId': self.appid,
                'timeStamp': timeStamp,
                'nonceStr': nonceStr,
                'package': package,
                'signType': 'RSA',
                'paySign': sign_str
            }
        except Exception as e:
            print(f"⚠️  生成支付参数失败: {e}")
            return {}

    def _callback_resource(self, request_data):
        """MONEY_FIX_V2: 用原始 body + 签名头走 SDK 验签解密。

        request_data 必须是 Flask request 对象；只传 JSON dict 拿不到
        Wechatpay-* 签名头，验签必然失败（旧 bug）。
        兼容 SDK 两种返回：(code,message,data) 元组与直接返回 dict，
        resource 可能是已解密 dict，也可能是待解密的 ciphertext 包。
        返回 (resource_dict, error_str)。
        """
        import json as _json
        if not hasattr(request_data, 'headers') or not hasattr(request_data, 'get_data'):
            return None, '回调验签需要原始请求（签名头+body），拒绝处理'
        body = request_data.get_data()
        if not body:
            return None, '回调 body 为空'
        result = self.client.callback(headers=request_data.headers, body=body)
        data = None
        if isinstance(result, tuple):
            if len(result) == 3:
                code, message, data = result
                if code != 200 or not data:
                    return None, message or '签名验证失败'
            elif len(result) == 2:
                code, data = result
                if code != 200 or not data:
                    return None, '签名验证失败'
            else:
                return None, '签名验证失败'
        elif isinstance(result, dict):
            data = result
        if not isinstance(data, dict) or not data:
            return None, '签名验证失败'
        if isinstance(data, str):
            data = _json.loads(data)
        resource = data.get('resource') if isinstance(data.get('resource'), dict) else data
        if resource.get('ciphertext'):
            decrypted = self.client.decrypt(
                ciphertext=resource.get('ciphertext', ''),
                nonce=resource.get('nonce', ''),
                associated_data=resource.get('associated_data', ''))
            resource = _json.loads(decrypted) if isinstance(decrypted, str) else decrypted
        if not isinstance(resource, dict) or not resource:
            return None, '回调解密结果为空'
        # 商户/应用身份核对（字段存在时必须一致）
        if resource.get('appid') and self.appid and resource['appid'] != self.appid:
            return None, '回调 appid 不匹配'
        if resource.get('mchid') and self.mch_id and str(resource['mchid']) != str(self.mch_id):
            return None, '回调 mchid 不匹配'
        return resource, None

    def verify_callback(self, request_data):
        """验证支付回调 (API v3, MONEY_FIX_V2)。request_data=Flask request。"""
        try:
            order_data, error = self._callback_resource(request_data)
            if error:
                print(f"MONEY_FIX_V2 wechat callback verify failed: {error}")
                return {'success': False, 'error': error}
            if order_data.get('trade_state') != 'SUCCESS':
                return {'success': False,
                        'error': f"支付未成功: {order_data.get('trade_state_desc', order_data.get('trade_state', '未知'))}"}
            amount_fen = (order_data.get('amount') or {}).get('total')
            if amount_fen is None or int(amount_fen) <= 0:
                return {'success': False, 'error': '回调金额缺失'}
            print(f"MONEY_FIX_V2 wechat callback verified order_no={order_data.get('out_trade_no')}")
            return {'success': True, 'data': {
                'order_no': order_data.get('out_trade_no'),
                'transaction_id': order_data.get('transaction_id'),
                'amount': int(amount_fen) / 100}}
        except Exception as e:
            print(f"MONEY_FIX_V2 wechat callback verify exception: {e}")
            return {'success': False, 'error': str(e)}

    def query_order(self, order_no):
        """
        查询微信支付订单状态 (API v3)

        Args:
            order_no: 商户订单号 (out_trade_no)

        Returns:
            dict: {
                'success': bool,
                'trade_state': str,  # SUCCESS/NOTPAY/CLOSED/REFUND/PAYERROR/USERPAYING
                'transaction_id': str,  # 微信支付订单号
                'error': str
            }
        """
        try:
            print(f"\n🔍 查询微信支付订单状态...")
            print(f"   订单号: {order_no}")

            # 调用查询订单API
            response = self.client.query(out_trade_no=order_no)

            # 处理返回值
            if isinstance(response, tuple):
                status_code, result = response
            else:
                result = response
                status_code = 200

            # 处理返回值可能是 JSON 字符串
            if isinstance(result, str):
                try:
                    import json
                    result = json.loads(result)
                except:
                    pass

            print(f"   SDK返回: status={status_code}")
            print(f"   响应内容: {result}")

            if isinstance(result, dict) and result.get('trade_state'):
                trade_state = result['trade_state']
                print(f"   交易状态: {trade_state}")

                return {
                    'success': True,
                    'trade_state': trade_state,
                    'transaction_id': result.get('transaction_id', ''),
                    'trade_state_desc': result.get('trade_state_desc', ''),
                    # MONEY_FIX_V2 查单发货同样核金额
                    'amount': ((result.get('amount') or {}).get('total') or 0) / 100
                }
            else:
                error_msg = '查询订单失败：' + str(result) if result else '查询订单失败'
                print(f"❌ {error_msg}")
                return {
                    'success': False,
                    'error': error_msg
                }

        except Exception as e:
            print(f"❌ 查询微信支付订单异常: {e}")
            import traceback
            traceback.print_exc()
            return {
                'success': False,
                'error': str(e)
            }

    def refund_order(self, order_no, refund_no, amount, reason='用户申请退款', total_amount=None):
        """
        发起退款请求 (API v3)

        Args:
            order_no: 原订单号 (out_trade_no)
            refund_no: 退款单号 (商户生成，唯一)
            amount: 退款金额（元）
            reason: 退款原因
            total_amount: 原订单总额（元），APIv3 amount.total 必须是原订单总额，
                不是退款额（REFUND_FIX_V1；不传时按全额退款兼容旧调用）

        Returns:
            dict: {
                'success': bool,
                'refund_id': str,  # 微信退款单号
                'error': str
            }
        """
        try:
            refund_amount_cents = int(round(float(amount) * 100))
            # REFUND_FIX_V1: total 写原订单总额，部分退款才不会被微信拒绝
            total_cents = int(round(float(total_amount) * 100)) if total_amount else refund_amount_cents
            if refund_amount_cents <= 0 or refund_amount_cents > total_cents:
                return {'success': False, 'error': '退款金额不合法或超过原订单总额'}

            print(f"\n💰 发起微信退款...")
            print(f"   原订单号: {order_no}")
            print(f"   退款单号: {refund_no}")
            print(f"   退款金额: {amount} 元 ({refund_amount_cents} 分)")

            # 调用退款API
            response = self.client.refund(
                out_trade_no=order_no,
                out_refund_no=refund_no,
                reason=reason,
                amount={
                    'refund': refund_amount_cents,
                    'total': total_cents,
                    'currency': 'CNY'
                }
            )

            # 处理返回值
            if isinstance(response, tuple):
                status_code, result = response
            else:
                result = response
                status_code = 200

            # 处理返回值可能是 JSON 字符串
            if isinstance(result, str):
                try:
                    import json
                    result = json.loads(result)
                except:
                    pass

            print(f"   SDK返回: status={status_code}")
            print(f"   响应内容: {result}")

            if isinstance(result, dict) and result.get('refund_id'):
                print(f"✅ 退款发起成功: refund_id={result['refund_id']}")
                return {
                    'success': True,
                    'refund_id': result['refund_id']
                }
            else:
                error_msg = self._parse_refund_error(result, status_code)
                print(f"❌ {error_msg}")
                return {
                    'success': False,
                    'error': error_msg
                }

        except Exception as e:
            print(f"❌ 发起退款异常: {e}")
            import traceback
            traceback.print_exc()
            return {
                'success': False,
                'error': str(e)
            }

    def _parse_refund_error(self, result, status_code):
        """解析退款失败的具体原因"""
        if not result:
            return '退款失败'

        error_msg = result.get('message', '') or result.get('code', '')

        # 商户号余额不足
        if any(kw in error_msg for kw in ['余额不足', 'balance not enough', 'NOTENOUGH']):
            return '商户号余额不足，无法发起退款，请先充值到商户号'

        # 订单已退款/重复退款
        if any(kw in error_msg for kw in ['已退款', 'refund repeated', 'ORDERREFUNDED']):
            return '该订单已退款，请勿重复操作'

        # 订单不存在
        if any(kw in error_msg for kw in ['订单不存在', 'order not found', 'ORDERNOTEXIST']):
            return '原支付订单不存在'

        # 退款金额超过订单金额
        if any(kw in error_msg for kw in ['超过', 'exceed', 'AMOUNTNOTMATCH']):
            return '退款金额超过原订单金额'

        # API 调用频率限制
        if status_code == 429 or 'frequency' in error_msg.lower():
            return '退款 API 调用过于频繁，请稍后重试'

        # 其他错误
        return f'退款失败: {error_msg or str(result)}'

    def verify_refund_callback(self, request_data):
        """验证退款回调 (API v3, MONEY_FIX_V2)。request_data=Flask request。"""
        try:
            refund_data, error = self._callback_resource(request_data)
            if error:
                print(f"MONEY_FIX_V2 refund callback verify failed: {error}")
                return {'success': False, 'error': error}
            refund_status = refund_data.get('refund_status', '')
            if refund_status != 'SUCCESS':
                return {'success': False, 'error': f"退款状态异常: {refund_status}"}
            refund_fen = (refund_data.get('amount') or {}).get('refund')
            if refund_fen is None or int(refund_fen) <= 0:
                return {'success': False, 'error': '退款回调金额缺失'}
            if not refund_data.get('out_refund_no'):
                return {'success': False, 'error': '退款回调缺少退款单号'}
            print(f"MONEY_FIX_V2 refund callback verified order_no={refund_data.get('out_trade_no')} "
                  f"refund_no={refund_data.get('out_refund_no')}")
            return {'success': True, 'data': {
                'order_no': refund_data.get('out_trade_no'),
                'refund_no': refund_data.get('out_refund_no'),
                'refund_id': refund_data.get('refund_id'),
                'status': refund_status,
                'amount': int(refund_fen) / 100}}
        except Exception as e:
            print(f"MONEY_FIX_V2 refund callback verify exception: {e}")
            return {'success': False, 'error': str(e)}

    def generate_response(self, success=True, message='OK'):
        """
        生成回调响应 (API v3 使用 JSON)

        Args:
            success: 是否成功
            message: 消息

        Returns:
            dict: 响应数据
        """
        return {
            'code': 'SUCCESS' if success else 'FAIL',
            'message': message
        }

    def enterprise_transfer(self, openid, amount, partner_trade_no, desc="提现"):
        """
        企业付款到个人微信零钱（API v2 接口）
        
        Args:
            openid: 用户openid
            amount: 金额（元），最低1元
            partner_trade_no: 商户订单号（唯一）
            desc: 付款说明

        Returns:
            dict: {success, payment_no, error}
        """
        import hashlib
        import xml.etree.ElementTree as ET
        from config import get_config

        config = get_config()
        
        # 企业付款使用 API v2 接口
        amount_cents = int(Decimal(str(amount)) * 100)
        
        # 构建请求参数
        params = {
            'mch_appid': self.appid,
            'mchid': self.mch_id,
            'nonce_str': ''.join(random.choices(string.ascii_letters + string.digits, k=32)),
            'partner_trade_no': partner_trade_no,
            'openid': openid,
            'check_name': 'NO_CHECK',
            'amount': str(amount_cents),
            'desc': desc,
            'spbill_create_ip': '127.0.0.1',
        }

        # 生成签名（API v2 MD5签名）
        sign = self._generate_v2_sign(params, config.WECHAT_API_KEY)
        params['sign'] = sign

        # 构建 XML
        xml_data = self._dict_to_xml(params)

        try:
            # 企业付款接口URL（需要商户证书）
            transfer_url = "https://api.mch.weixin.qq.com/mmpaymkttransfers/promotion/transfers"
            
            # 使用证书发送请求
            import requests
            cert_path = self.config.WECHAT_PAY_CERT_PATH
            key_path = self.config.WECHAT_PAY_KEY_PATH
            
            resp = requests.post(
                transfer_url,
                data=xml_data.encode('utf-8'),
                cert=(cert_path, key_path),
                headers={'Content-Type': 'application/xml'},
                timeout=15
            )

            # 解析响应XML
            root = ET.fromstring(resp.content)
            result = {elem.tag: elem.text for elem in root}

            if result.get('return_code') == 'SUCCESS' and result.get('result_code') == 'SUCCESS':
                return {
                    'success': True,
                    'payment_no': result.get('payment_no', ''),
                    'partner_trade_no': partner_trade_no
                }
            err_code = result.get('err_code', '')
            err_msg = result.get('err_code_des', result.get('return_msg', '提现失败'))
            # MONEY_FIX_V2 系统类错误结果未知：必须用同一单号查单对账，
            # 不能直接退回预扣（可能已打款，退回会双付）
            unknown = err_code in ('SYSTEMERROR', 'FREQUENCY_LIMITED') or \
                result.get('return_code') != 'SUCCESS'
            return {'success': False, 'error': err_msg,
                    'err_code': err_code, 'unknown': unknown}

        except Exception as e:
            # 超时/网络异常：打款结果未知，禁止退回预扣
            return {'success': False, 'error': str(e), 'unknown': True}

    def query_transfer(self, partner_trade_no):
        """MONEY_FIX_V2 企业付款查单对账（API v2 gettransferinfo）。
        返回 {success, status: SUCCESS/FAILED/PROCESSING/UNKNOWN, payment_no, error}。
        查不到/异常一律 UNKNOWN，调用方不得退回预扣。"""
        import hashlib
        import xml.etree.ElementTree as ET
        from config import get_config
        config = get_config()
        params = {
            'nonce_str': ''.join(random.choices(string.ascii_letters + string.digits, k=32)),
            'partner_trade_no': partner_trade_no,
            'mch_id': self.mch_id,
            'appid': self.appid,
        }
        params['sign'] = self._generate_v2_sign(params, config.WECHAT_API_KEY)
        try:
            import requests
            resp = requests.post(
                'https://api.mch.weixin.qq.com/mmpaymkttransfers/gettransferinfo',
                data=self._dict_to_xml(params).encode('utf-8'),
                cert=(self.config.WECHAT_PAY_CERT_PATH, self.config.WECHAT_PAY_KEY_PATH),
                headers={'Content-Type': 'application/xml'}, timeout=15)
            root = ET.fromstring(resp.content)
            result = {elem.tag: elem.text for elem in root}
            if result.get('return_code') != 'SUCCESS':
                return {'success': False, 'status': 'UNKNOWN',
                        'error': result.get('return_msg', '查单失败')}
            if result.get('result_code') != 'SUCCESS':
                if result.get('err_code') == 'NOT_FOUND':
                    return {'success': True, 'status': 'FAILED',
                            'error': result.get('err_code_des', '付款单不存在')}
                return {'success': False, 'status': 'UNKNOWN',
                        'error': result.get('err_code_des', '查单结果未知')}
            status = (result.get('status') or '').upper()
            mapped = {'SUCCESS': 'SUCCESS', 'FAILED': 'FAILED'}.get(status, 'PROCESSING')
            return {'success': True, 'status': mapped,
                    'payment_no': result.get('detail_id', ''),
                    'error': result.get('reason', '')}
        except Exception as e:
            return {'success': False, 'status': 'UNKNOWN', 'error': str(e)}

    def _generate_v2_sign(self, params, api_key):
        """API v2 MD5签名"""
        sorted_params = sorted(params.items())
        sign_str = '&'.join([f"{k}={v}" for k, v in sorted_params if v])
        sign_str += f"&key={api_key}"
        return hashlib.md5(sign_str.encode('utf-8')).hexdigest().upper()

    def _dict_to_xml(self, params):
        """字典转XML"""
        xml_parts = ['<xml>']
        for k, v in params.items():
            xml_parts.append(f'<{k}>{v}</{k}>')
        xml_parts.append('</xml>')
        return ''.join(xml_parts)


# 测试代码
if __name__ == '__main__':
    import sys

    print("=" * 60)
    print("微信支付模块测试")
    print("=" * 60)

    try:
        # 测试初始化
        wechat_pay = WeChatPay()
        print(f"\n✅ 初始化成功")
        print(f"   AppID: {wechat_pay.appid}")
        print(f"   商户号: {wechat_pay.mch_id}")
        print(f"   环境: {wechat_pay.env}")

        # 测试签名（需要真实证书才能测试）
        print(f"\n⚠️  完整功能测试需要:")
        print(f"   1. 配置商户证书路径 ✓")
        print(f"   2. 配置 API v3 密钥 ✓")
        print(f"   3. 使用真实订单号测试")

    except Exception as e:
        print(f"\n❌ 初始化失败: {e}")
        print(f"\n请检查:")
        print(f"   1. .env 文件是否配置了微信支付参数")
        print(f"   2. 证书文件路径是否正确")
        print(f"   3. API v3 密钥是否设置")
        sys.exit(1)

    print("\n" + "=" * 60)
