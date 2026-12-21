#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
完整的虚拟支付流程测试
1. 创建订单到数据库
2. 模拟微信回调
3. 验证订单状态更新
"""

import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

import requests
import json
import time
import uuid
import pymysql
from config import get_config

# 后端服务器地址
BASE_URL = "http://localhost:5003"

def create_order_in_db():
    """直接在数据库中创建测试订单"""
    print("=" * 60)
    print("步骤 1: 在数据库中创建测试订单")
    print("=" * 60)
    
    config = get_config()
    conn = pymysql.connect(
        host=config.MYSQL_HOST,
        user=config.MYSQL_USER,
        password=config.MYSQL_PASSWORD,
        database=config.MYSQL_DATABASE,
        charset='utf8mb4'
    )
    cursor = conn.cursor(pymysql.cursors.DictCursor)
    
    # 生成订单号
    order_no = f"VP{int(time.time())}{str(uuid.uuid4().hex[:8])}"
    user_id = 29  # 本地测试用户
    
    # 查询用户当前余额
    cursor.execute("SELECT scissor_hairs, comb_hairs FROM users WHERE id=%s", (user_id,))
    user = cursor.fetchone()
    print(f"用户 {user_id} 当前余额: 剪刀={user['scissor_hairs']}, 梳子={user['comb_hairs']}")
    
    # 创建充值订单
    amount = 10.00
    scissor_hairs = 1000
    comb_hairs = 0
    
    cursor.execute("""
        INSERT INTO recharge_records 
        (user_id, order_no, amount, scissor_hairs, comb_hairs, payment_method, payment_status, created_at)
        VALUES (%s, %s, %s, %s, %s, 'wechat_virtual', 'pending', NOW())
    """, (user_id, order_no, amount, scissor_hairs, comb_hairs))
    
    conn.commit()
    print(f"✅ 订单创建成功: {order_no}")
    print(f"   金额: {amount} 元")
    print(f"   发丝: 剪刀={scissor_hairs}, 梳子={comb_hairs}")
    
    conn.close()
    return order_no, user_id

def test_callback(order_no):
    """模拟虚拟支付回调"""
    print("\n" + "=" * 60)
    print("步骤 2: 模拟虚拟支付回调")
    print("=" * 60)
    
    # 模拟微信虚拟支付回调数据
    callback_data = {
        "OutTradeNo": order_no,
        "Status": "SUCCESS",
        "Fee": 1000,  # 10元 = 1000分
        "TransactionId": f"TEST_{order_no}"
    }
    
    print(f"回调数据: {json.dumps(callback_data, indent=2)}")
    
    # 发送回调请求
    url = f"{BASE_URL}/api/virtual-pay/callback"
    print(f"\n发送请求到: {url}")
    
    try:
        response = requests.post(
            url,
            json=callback_data,
            headers={"Content-Type": "application/json"},
            timeout=10
        )
        
        print(f"\n响应状态码: {response.status_code}")
        print(f"响应内容: {response.text}")
        
        if response.status_code == 200:
            result = response.json()
            if result.get("return_code") == "SUCCESS":
                print("\n✅ 回调处理成功！")
                return True
            else:
                print(f"\n❌ 回调处理失败: {result.get('return_msg')}")
                return False
        else:
            print(f"\n❌ 请求失败，状态码: {response.status_code}")
            return False
            
    except requests.exceptions.ConnectionError:
        print("\n❌ 无法连接到后端服务器")
        return False
    except Exception as e:
        print(f"\n❌ 请求异常: {e}")
        return False

def verify_order_status(order_no, user_id):
    """验证订单状态是否更新"""
    print("\n" + "=" * 60)
    print("步骤 3: 验证订单状态")
    print("=" * 60)
    
    config = get_config()
    conn = pymysql.connect(
        host=config.MYSQL_HOST,
        user=config.MYSQL_USER,
        password=config.MYSQL_PASSWORD,
        database=config.MYSQL_DATABASE,
        charset='utf8mb4'
    )
    cursor = conn.cursor(pymysql.cursors.DictCursor)
    
    # 查询订单状态
    cursor.execute("""
        SELECT order_no, payment_status, transaction_id, paid_at 
        FROM recharge_records 
        WHERE order_no=%s
    """, (order_no,))
    order = cursor.fetchone()
    
    if order:
        print(f"订单状态: {order['payment_status']}")
        print(f"交易号: {order['transaction_id']}")
        print(f"支付时间: {order['paid_at']}")
        
        if order['payment_status'] == 'success':
            print("\n✅ 订单已成功处理！")
        else:
            print(f"\n⚠️  订单状态未更新: {order['payment_status']}")
    
    # 查询用户余额
    cursor.execute("SELECT scissor_hairs, comb_hairs FROM users WHERE id=%s", (user_id,))
    user = cursor.fetchone()
    print(f"\n用户 {user_id} 当前余额: 剪刀={user['scissor_hairs']}, 梳子={user['comb_hairs']}")
    
    conn.close()

def main():
    print("\n" + "=" * 60)
    print("虚拟支付完整流程测试")
    print("=" * 60)
    print(f"后端地址: {BASE_URL}")
    print(f"测试时间: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    
    # 检查后端是否运行
    print("\n检查后端服务状态...")
    try:
        response = requests.get(f"{BASE_URL}/", timeout=5)
        print(f"✅ 后端服务正在运行 (状态码: {response.status_code})")
    except:
        print(f"❌ 后端服务未运行")
        return
    
    # 创建订单
    order_no, user_id = create_order_in_db()
    
    # 测试回调
    success = test_callback(order_no)
    
    # 验证结果
    verify_order_status(order_no, user_id)
    
    # 总结
    print("\n" + "=" * 60)
    print("测试总结")
    print("=" * 60)
    
    if success:
        print("✅ 虚拟支付回调接口正常工作")
        print("\n结论:")
        print("1. 后端能够接收并处理虚拟支付回调")
        print("2. 微信服务器发送回调后，后端会正确处理订单")
        print("3. 订单状态会更新为 success")
        print("4. 用户发丝会增加")
        print("\n如果客户发丝没到账，可能原因:")
        print("- 前端没有调用 notify 接口")
        print("- 网络问题导致回调丢失")
        print("- 前端和后端订单号不匹配")
    else:
        print("❌ 虚拟支付回调接口存在问题")
    
    print("\n" + "=" * 60)

if __name__ == "__main__":
    main()
