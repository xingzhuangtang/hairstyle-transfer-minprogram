#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试虚拟支付回调接口
模拟微信服务器发送支付成功回调
"""

import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

import requests
import json
import time
import uuid

# 后端服务器地址
BASE_URL = "http://localhost:5003"

def create_test_order():
    """创建一个测试充值订单"""
    print("=" * 60)
    print("步骤 1: 创建测试充值订单")
    print("=" * 60)
    
    # 使用测试用户 ID 61（大唐打头阵）
    # 注意：实际测试需要登录获取 token，这里模拟订单创建
    order_no = f"VP{int(time.time())}{str(uuid.uuid4().hex[:8])}"
    print(f"生成订单号: {order_no}")
    
    return order_no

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
        print("\n❌ 无法连接到后端服务器，请确保后端服务已启动")
        print(f"   后端地址: {BASE_URL}")
        return False
    except Exception as e:
        print(f"\n❌ 请求异常: {e}")
        return False

def test_frontend_notify():
    """测试前端支付成功通知接口"""
    print("\n" + "=" * 60)
    print("步骤 3: 测试前端支付成功通知接口")
    print("=" * 60)
    
    # 这个接口需要登录，无法直接测试
    print("️  前端通知接口需要登录 token，无法直接测试")
    print("   接口地址: POST /api/virtual-payment/notify")
    print("   需要参数: order_no, transaction_id")
    
    return None

def main():
    print("\n" + "=" * 60)
    print("虚拟支付回调测试")
    print("=" * 60)
    print(f"后端地址: {BASE_URL}")
    print(f"测试时间: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    
    # 检查后端是否运行
    print("\n检查后端服务状态...")
    try:
        response = requests.get(f"{BASE_URL}/", timeout=5)
        print(f"✅ 后端服务正在运行 (状态码: {response.status_code})")
    except:
        print(f"❌ 后端服务未运行，请先启动后端:")
        print(f"   cd /Users/tangxingzhuang/5.3_server/backend")
        print(f"   python app.py")
        return
    
    # 创建测试订单
    order_no = create_test_order()
    
    # 测试回调
    success = test_callback(order_no)
    
    # 测试前端通知
    test_frontend_notify()
    
    # 总结
    print("\n" + "=" * 60)
    print("测试总结")
    print("=" * 60)
    
    if success:
        print("✅ 虚拟支付回调接口正常工作")
        print("\n说明:")
        print("1. 后端能够接收并处理虚拟支付回调")
        print("2. 微信服务器发送回调后，后端会正确处理")
        print("3. 如果客户发丝没到账，可能是:")
        print("   - 前端没有调用 notify 接口")
        print("   - 网络问题导致回调丢失")
        print("   - 订单号不匹配")
    else:
        print(" 虚拟支付回调接口存在问题")
        print("\n可能原因:")
        print("1. 订单不存在（需要先创建订单）")
        print("2. 回调数据格式错误")
        print("3. 后端代码有 bug")
    
    print("\n" + "=" * 60)

if __name__ == "__main__":
    main()
