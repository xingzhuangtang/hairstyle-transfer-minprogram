#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
检查用户充值记录
用于诊断充值成功但发丝未增加的问题
"""

import sys
from app import app
from models import db, User, RechargeRecord
from sqlalchemy import and_

def check_user_recharge(phone):
    """检查用户充值记录"""
    with app.app_context():
        # 查询用户
        user = User.query.filter_by(phone=phone).first()
        
        if not user:
            print(f"❌ 用户不存在: {phone}")
            return
        
        print(f"✅ 找到用户:")
        print(f"   用户ID: {user.id}")
        print(f"   手机号: {user.phone}")
        print(f"   昵称: {user.nickname}")
        print(f"   当前剪刀发丝: {user.scissor_hairs}")
        print(f"   当前梳子发丝: {user.comb_hairs}")
        print(f"   总计发丝: {user.scissor_hairs + user.comb_hairs}")
        print(f"   累计充值: {user.total_recharge}")
        print(f"   会员等级: {user.member_level}")
        print()
        
        # 查询充值记录
        recharge_records = RechargeRecord.query.filter_by(user_id=user.id).order_by(RechargeRecord.created_at.desc()).limit(20).all()
        
        if not recharge_records:
            print(f"⚠️  该用户没有充值记录")
            return
        
        print(f"📋 最近20条充值记录:")
        print("-" * 100)
        
        for record in recharge_records:
            print(f"订单号: {record.order_no}")
            print(f"  金额: {record.amount} 元")
            print(f"  剪刀发丝: {record.scissor_hairs}")
            print(f"  梳子发丝: {record.comb_hairs}")
            print(f"  支付方式: {record.payment_method}")
            print(f"  支付状态: {record.payment_status}")
            print(f"  创建时间: {record.created_at}")
            print(f"  支付时间: {record.paid_at}")
            print(f"  第三方交易号: {record.transaction_id}")
            print("-" * 100)
        
        # 统计各状态的订单
        pending_count = RechargeRecord.query.filter_by(user_id=user.id, payment_status='pending').count()
        success_count = RechargeRecord.query.filter_by(user_id=user.id, payment_status='success').count()
        failed_count = RechargeRecord.query.filter_by(user_id=user.id, payment_status='failed').count()
        
        print(f"\n📊 订单状态统计:")
        print(f"   待支付: {pending_count}")
        print(f"   已成功: {success_count}")
        print(f"   已失败: {failed_count}")
        
        # 检查是否有支付成功但发丝未增加的订单
        success_orders = RechargeRecord.query.filter_by(user_id=user.id, payment_status='success').all()
        if success_orders:
            print(f"\n✅ 支付成功的订单详情:")
            for order in success_orders:
                print(f"   {order.order_no}: {order.amount}元 -> 剪刀{order.scissor_hairs} + 梳子{order.comb_hairs}")

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print("用法: python check_user_recharge.py <手机号>")
        print("示例: python check_user_recharge.py 15001190323")
        sys.exit(1)
    
    phone = sys.argv[1]
    check_user_recharge(phone)
