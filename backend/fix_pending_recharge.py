#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
修复待支付订单（精确版）
支持指定修复的订单数量和金额
"""

import sys
from datetime import datetime
from app import app
from models import db, User, RechargeRecord
from payment_service import PaymentService

def fix_pending_recharge(phone=None, user_id=None, dry_run=True, max_orders=None, amount_filter=None):
    """
    修复待支付订单
    
    Args:
        phone: 手机号（可选）
        user_id: 用户ID（可选）
        dry_run: 是否模拟运行（不实际修改数据）
        max_orders: 最多修复订单数（可选）
        amount_filter: 只修复指定金额的订单（可选）
    """
    with app.app_context():
        # 查询用户
        if phone:
            user = User.query.filter_by(phone=phone).first()
            if not user:
                print(f"❌ 用户不存在: {phone}")
                return
        elif user_id:
            user = User.query.get(user_id)
            if not user:
                print(f"❌ 用户不存在: ID={user_id}")
                return
        else:
            print("❌ 必须提供手机号或user_id")
            return
        
        print(f"✅ 找到用户:")
        print(f"   用户ID: {user.id}")
        print(f"   手机号: {user.phone}")
        print(f"   当前剪刀发丝: {user.scissor_hairs}")
        print(f"   当前梳子发丝: {user.comb_hairs}")
        print(f"   当前总计: {user.scissor_hairs + user.comb_hairs}")
        print()
        
        # 查询待支付订单
        query = RechargeRecord.query.filter_by(
            user_id=user.id,
            payment_status='pending'
        )
        
        if amount_filter:
            query = query.filter_by(amount=float(amount_filter))
        
        pending_orders = query.order_by(RechargeRecord.created_at.desc()).all()
        
        if not pending_orders:
            print(f"⚠️  该用户没有待支付订单")
            return
        
        # 限制修复数量
        if max_orders:
            orders_to_fix = pending_orders[:max_orders]
            print(f"📋 找到 {len(pending_orders)} 个待支付订单，将修复前 {max_orders} 个")
        else:
            orders_to_fix = pending_orders
            print(f"📋 找到 {len(pending_orders)} 个待支付订单，将全部修复")
        
        if amount_filter:
            print(f"   金额过滤: {amount_filter} 元")
        
        print("-" * 100)
        
        payment_service = PaymentService()
        fixed_count = 0
        total_scissor = 0
        total_comb = 0
        total_amount = 0
        
        for order in orders_to_fix:
            print(f"\n订单号: {order.order_no}")
            print(f"  金额: {order.amount} 元")
            print(f"  创建时间: {order.created_at}")
            print(f"  剪刀发丝: {order.scissor_hairs}")
            print(f"  梳子发丝: {order.comb_hairs}")
            
            if dry_run:
                print(f"  [模拟] 将标记为成功并增加发丝")
                fixed_count += 1
                total_scissor += order.scissor_hairs
                total_comb += order.comb_hairs
                total_amount += order.amount
            else:
                print(f"  [处理中] 标记为成功...")
                
                result = payment_service.process_recharge_success(
                    order_no=order.order_no,
                    transaction_id=f"MANUAL_FIX_{order.order_no}"
                )
                
                if result['success']:
                    print(f"  ✅ 处理成功")
                    fixed_count += 1
                    total_scissor += order.scissor_hairs
                    total_comb += order.comb_hairs
                    total_amount += order.amount
                else:
                    print(f"  ❌ 处理失败: {result.get('error')}")
        
        print("\n" + "=" * 100)
        print(f"📊 统计:")
        print(f"   修复订单数: {fixed_count}")
        print(f"   修复总金额: {total_amount} 元")
        print(f"   增加剪刀发丝: {total_scissor}")
        print(f"   增加梳子发丝: {total_comb}")
        print(f"   总计增加发丝: {total_scissor + total_comb}")
        
        if not dry_run:
            # 重新查询用户信息
            db.session.refresh(user)
            print(f"\n✅ 修复后用户余额:")
            print(f"   剪刀发丝: {user.scissor_hairs}")
            print(f"   梳子发丝: {user.comb_hairs}")
            print(f"   总计: {user.scissor_hairs + user.comb_hairs}")
            print(f"   累计充值: {user.total_recharge}")
        else:
            print(f"\n⚠️  这是模拟运行，实际数据未修改")
            print(f"   如需实际修复，请运行: python fix_pending_recharge.py {phone} --apply [选项]")

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print("用法:")
        print("  模拟运行: python fix_pending_recharge.py <手机号>")
        print("  实际修复: python fix_pending_recharge.py <手机号> --apply [选项]")
        print()
        print("选项:")
        print("  --limit N          只修复前N个订单")
        print("  --amount N         只修复金额为N元的订单")
        print()
        print("示例:")
        print("  # 模拟运行，查看所有待支付订单")
        print("  python fix_pending_recharge.py 15001190323")
        print()
        print("  # 只修复3个10元订单（用户说充了3个10元）")
        print("  python fix_pending_recharge.py 15001190323 --amount 10 --limit 3")
        print()
        print("  # 实际修复3个10元订单")
        print("  python fix_pending_recharge.py 15001190323 --amount 10 --limit 3 --apply")
        sys.exit(1)
    
    phone = sys.argv[1]
    dry_run = '--apply' not in sys.argv
    
    # 解析参数
    max_orders = None
    amount_filter = None
    
    if '--limit' in sys.argv:
        idx = sys.argv.index('--limit')
        if idx + 1 < len(sys.argv):
            max_orders = int(sys.argv[idx + 1])
    
    if '--amount' in sys.argv:
        idx = sys.argv.index('--amount')
        if idx + 1 < len(sys.argv):
            amount_filter = sys.argv[idx + 1]
    
    if dry_run:
        print("🔍 模拟运行模式（不修改数据）\n")
    else:
        print("⚠️  实际修复模式（将修改数据）\n")
        print("警告：这将修改数据库中的订单状态和用户余额！")
        confirm = input("确认继续？(yes/no): ")
        if confirm.lower() != 'yes':
            print("已取消")
            sys.exit(0)
        print()
    
    fix_pending_recharge(
        phone=phone,
        dry_run=dry_run,
        max_orders=max_orders,
        amount_filter=amount_filter
    )
