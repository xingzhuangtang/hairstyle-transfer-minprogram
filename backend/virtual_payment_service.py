#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
微信虚拟支付服务（全平台）
用于小程序内虚拟商品购买（头发丝充值、VIP会员）
"""

import hashlib
import json
import time
import uuid
import requests
from datetime import datetime
from config import get_config


class WeChatVirtualPayService:
    """微信虚拟支付服务"""

    BASE_URL = "https://api.mch.weixin.qq.com"

    def __init__(self):
        self.config = get_config()
        self.mch_id = self.config.WECHAT_VIRTUAL_PAY_MCH_ID
        self.app_id = self.config.WECHAT_APP_ID

    def _generate_nonce_str(self):
        """生成随机字符串"""
        return uuid.uuid4().hex[:32]

    def _get_sign_key(self, env=0):
        """MONEY_FIX_V2 按环境取 AppKey，不跨环境兜底：
        现网只认现网 AppKey、沙箱只认沙箱 AppKey，未配置返回空，
        调用方 fail-closed（宁可不发货，不可伪造发货）。"""
        if env == 1:
            return self.config.VIRTUAL_SANDBOX_APP_KEY or ''
        return self.config.VIRTUAL_PRODUCTION_APP_KEY or ''

    def create_virtual_pay_order(self, user_openid, order_no, amount_yuan, goods_id, body, session_key, product_id=None, env=0):
        """
        创建虚拟支付订单（用于 wx.requestVirtualPayment）

        Args:
            user_openid: 用户 openid
            order_no: 商户订单号
            amount_yuan: 金额（元）
            goods_id: 虚拟商品 ID（微信后台配置的 productId）
            body: 商品描述
            session_key: ENTRY_FIX_V1 服务端缓存取的用户 session_key
                （禁止客户端回传/下发，见 session_key_cache）
            product_id: 兼容旧参数
            env: 0=正式环境, 1=沙箱环境

        Returns:
            dict: 虚拟支付参数，前端用于调起支付
        """
        # 虚拟支付使用"分"为单位，1元 = 100分
        amount_fen = int(amount_yuan * 100)

        sign_key = self._get_sign_key(env)
        if not sign_key:
            raise ValueError('虚拟支付 AppKey 未配置，拒绝下单（MONEY_FIX_V2 fail-closed）')
        if not session_key:
            raise ValueError('session_key 缺失，拒绝下单')

        # 构建 signData（不包含 mode，mode 是独立参数）
        # 使用 sort_keys=True 保证跨语言序列化一致性
        sign_data = {
            "offerId": self.config.VIRTUAL_OFFER_ID,
            "buyQuantity": 1,
            "env": env,
            "currencyType": "CNY",
            "productId": goods_id,
            "goodsPrice": amount_fen,
            "outTradeNo": order_no,
            "attach": body
        }

        # 使用 sorted keys + compact 格式（微信官方示例常用格式）
        sign_data_str = json.dumps(sign_data, sort_keys=True, separators=(',', ':'), ensure_ascii=False)

        # 生成支付签名（pay_sig）- 统一用 HMAC-SHA256
        pay_sig = self._generate_pay_sig(sign_data_str, sign_key)

        # 生成用户态签名（signature）- 使用 HMAC-SHA256，密钥是 session_key
        signature = self._generate_signature(sign_data_str, session_key)

        import logging
        logging.info(f"ENTRY_FIX_V1 MONEY_FIX_V2 virtual pay order signed env={env} order_no={order_no}")

        # 返回前端用于调起虚拟支付的参数
        return {
            "signData": sign_data_str,
            "pay_sig": pay_sig,
            "signature": signature,
            "mode": "short_series_goods"
        }

    def _generate_pay_sig(self, sign_data_str, app_key=None):
        """
        生成支付签名（pay_sig）
        签名算法：hmac_sha256(AppKey, "requestVirtualPayment&" + signData) 小写
        注意：wx.requestVirtualPayment 的 uri 固定为 "requestVirtualPayment"
        """
        import hmac
        if app_key is None:
            app_key = self._get_sign_key(0)
        # uri 固定为 "requestVirtualPayment"（微信官方文档规定）
        uri = "requestVirtualPayment"
        sign_content = f"{uri}&{sign_data_str}"
        signature = hmac.new(
            app_key.encode('utf-8'),
            sign_content.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()
        return signature

    def _generate_signature(self, sign_data_str, session_key):
        """
        生成用户态签名（signature）
        签名算法：hmac_sha256(session_key, signData) 小写
        """
        import hmac
        signature = hmac.new(
            session_key.encode('utf-8'),
            sign_data_str.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()
        return signature

    # ---------- MONEY_FIX_V2 消息推送验签（微信真实格式） ----------
    @staticmethod
    def _msg_signature(token, timestamp, nonce, encrypt=''):
        parts = sorted([token or '', str(timestamp or ''), str(nonce or '')] +
                       ([encrypt] if encrypt else []))
        return hashlib.sha1(''.join(parts).encode('utf-8')).hexdigest()

    @staticmethod
    def _xml_to_dict(raw):
        import xml.etree.ElementTree as ET
        text = raw.decode('utf-8') if isinstance(raw, (bytes, bytearray)) else str(raw or '')
        if '<!DOCTYPE' in text or '<!ENTITY' in text:
            raise ValueError('XML 含非法声明')
        root = ET.fromstring(text)
        def conv(elem):
            children = list(elem)
            if not children:
                return (elem.text or '').strip()
            return {c.tag: conv(c) for c in children}
        return conv(root)

    def _decrypt_message(self, encrypt):
        """消息推送安全模式解密（EncodingAESKey）。失败抛异常，调用方拒绝。"""
        import base64
        aes_key = base64.b64decode(
            (getattr(self.config, 'WECHAT_MESSAGE_ENCODING_AES_KEY', '') or '') + '=')
        if len(aes_key) != 32:
            raise ValueError('EncodingAESKey 未配置或不合法')
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        cipher = Cipher(algorithms.AES(aes_key), modes.CBC(aes_key[:16]))
        decryptor = cipher.decryptor()
        plain = decryptor.update(base64.b64decode(encrypt)) + decryptor.finalize()
        plain = plain[:-plain[-1]]  # PKCS7
        msg_len = int.from_bytes(plain[16:20], 'big')
        msg = plain[20:20 + msg_len]
        appid = plain[20 + msg_len:].decode('utf-8')
        if self.app_id and appid != self.app_id:
            raise ValueError('推送解密 appid 不匹配')
        return msg

    def verify_message_push(self, args, raw_body):
        """校验微信消息推送（发货/退款推送的真实通道）。

        明文模式：signature=sha1(sort(Token,timestamp,nonce))
        安全模式：msg_signature=sha1(sort(Token,timestamp,nonce,Encrypt))
        Token 未配置一律拒绝（fail-closed），旧自创 MD5 签名已删除。
        返回解析后的 dict 或 None。
        """
        import hmac as _hmac
        import logging
        token = getattr(self.config, 'WECHAT_MESSAGE_TOKEN', '') or ''
        if not token:
            logging.warning('MONEY_FIX_V2 virtual push rejected: WECHAT_MESSAGE_TOKEN 未配置')
            return None
        timestamp = (args or {}).get('timestamp', '')
        nonce = (args or {}).get('nonce', '')
        try:
            data = self._xml_to_dict(raw_body)
            if not isinstance(data, dict):
                return None
            encrypt = data.get('Encrypt') or ''
            if encrypt:
                expected = self._msg_signature(token, timestamp, nonce, encrypt)
                received = (args or {}).get('msg_signature', '')
                if not received or not _hmac.compare_digest(expected, received):
                    logging.warning('MONEY_FIX_V2 virtual push msg_signature mismatch')
                    return None
                data = self._xml_to_dict(self._decrypt_message(encrypt))
            else:
                expected = self._msg_signature(token, timestamp, nonce)
                received = (args or {}).get('signature', '')
                if not received or not _hmac.compare_digest(expected, received):
                    logging.warning('MONEY_FIX_V2 virtual push signature mismatch')
                    return None
            return data if isinstance(data, dict) else None
        except Exception as e:
            logging.warning(f'MONEY_FIX_V2 virtual push verify failed: {e}')
            return None

    def verify_callback(self, request_data):
        """旧 JSON+MD5 回调格式不是微信真实推送格式，MONEY_FIX_V2 删除，
        一律拒绝；真实发货走 verify_message_push，兜底走 query_order。"""
        import logging
        logging.warning('MONEY_FIX_V2 legacy virtual callback rejected (use message push)')
        return None

    def get_goods_id(self, goods_key):
        """
        根据商品键获取虚拟商品 ID

        Args:
            goods_key: 商品键（如 recharge_10, member_vip）

        Returns:
            str: 虚拟商品 ID，如果未配置返回 None
        """
        return self.config.WECHAT_VIRTUAL_GOODS_IDS.get(goods_key, "")

    def is_virtual_pay_enabled(self):
        """MONEY_FIX_V2: AppKey/OfferID 缺一不可，未配置不开放下单。"""
        return bool(self.config.VIRTUAL_OFFER_ID) and bool(self._get_sign_key(0))

    def _get_access_token(self):
        import logging
        app_secret = getattr(self.config, 'WECHAT_APP_SECRET', '') or ''
        if not self.app_id or not app_secret:
            return None
        try:
            resp = requests.get(
                'https://api.weixin.qq.com/cgi-bin/token',
                params={'grant_type': 'client_credential',
                        'appid': self.app_id, 'secret': app_secret}, timeout=10)
            data = resp.json()
            return data.get('access_token')
        except Exception as e:
            logging.error(f'MONEY_FIX_V2 access_token failed: {e}')
            return None

    def query_order(self, out_trade_no, env=0, openid=None):
        """MONEY_FIX_V2 按微信规范查单：POST /xpay/query_order，
        pay_sig=HMAC-SHA256(AppKey, '/xpay/query_order&'+原始body)。
        状态 2/3/4=已支付（待发货/发货中/已发货）。
        AppKey/access_token/openid 缺失 fail-closed 不确认支付。
        返回 {success, paid, status, amount_yuan, transaction_id, data, error}。
        """
        import logging
        sign_key = self._get_sign_key(env)
        if not sign_key:
            return {'success': False, 'paid': False, 'error': '虚拟支付 AppKey 未配置'}
        if not openid:
            return {'success': False, 'paid': False, 'error': '查单缺少 openid'}
        access_token = self._get_access_token()
        if not access_token:
            return {'success': False, 'paid': False, 'error': 'access_token 获取失败'}
        body = json.dumps({'openid': openid, 'env': env, 'order_id': out_trade_no},
                          separators=(',', ':'), ensure_ascii=False)
        pay_sig = self._generate_pay_sig_for_uri('/xpay/query_order', body, sign_key)
        try:
            resp = requests.post(
                'https://api.weixin.qq.com/xpay/query_order',
                params={'access_token': access_token, 'pay_sig': pay_sig},
                data=body.encode('utf-8'),
                headers={'Content-Type': 'application/json'}, timeout=10)
            result = resp.json()
        except Exception as e:
            logging.error(f'MONEY_FIX_V2 virtual query failed order_no={out_trade_no}: {e}')
            return {'success': False, 'paid': False, 'error': str(e)}
        if result.get('errcode') not in (0, None):
            logging.warning(f"MONEY_FIX_V2 virtual query errcode={result.get('errcode')} "
                            f"order_no={out_trade_no}")
            return {'success': False, 'paid': False,
                    'error': result.get('errmsg') or '查单失败', 'data': result}
        order = result.get('order') or {}
        if order.get('order_id') and order['order_id'] != out_trade_no:
            return {'success': False, 'paid': False, 'error': '查单订单号不匹配'}
        status = order.get('status')
        paid = status in (2, 3, 4)
        fee_fen = order.get('paid_fee') or order.get('order_fee') or 0
        logging.info(f'MONEY_FIX_V2 virtual query order_no={out_trade_no} '
                     f'status={status} paid={paid}')
        return {'success': True, 'paid': paid, 'status': status,
                'amount_yuan': int(fee_fen) / 100 if fee_fen else 0,
                'transaction_id': order.get('wx_order_id') or f'VIRTUAL_{out_trade_no}',
                'data': order}

    def _generate_pay_sig_for_uri(self, uri, body_str, app_key):
        import hmac
        return hmac.new(app_key.encode('utf-8'),
                        f'{uri}&{body_str}'.encode('utf-8'),
                        hashlib.sha256).hexdigest()
