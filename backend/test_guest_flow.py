#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试游客流程：
1. 新游客余额是否为 176
2. 生成 2 次后是否提示注册
3. 注册后是否 +264
4. 余额不足时是否不再出现 4 小时续赠
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import app, db
from models import User, GuestBonusRecord, FinancialRecord, ConsumptionRecord, InsufficientReminder
from account_service import AccountService
from config import GUEST_MODE_CONFIG


def test_guest_flow():
    with app.app_context():
        # 清理测试数据
        test_openid = 'test_guest_flow_openid_v2'
        # 先清理关联记录
        existing = User.query.filter(User.openid == test_openid).first()
        if existing:
            FinancialRecord.query.filter(FinancialRecord.user_id == existing.id).delete()
            ConsumptionRecord.query.filter(ConsumptionRecord.user_id == existing.id).delete()
            InsufficientReminder.query.filter(InsufficientReminder.user_id == existing.id).delete()
            GuestBonusRecord.query.filter(GuestBonusRecord.user_id == existing.id).delete()
            db.session.delete(existing)
            db.session.commit()

        account_service = AccountService()

        print("=" * 60)
        print("测试 1：新游客初始余额")
        print("=" * 60)

        # 创建游客用户
        user = User(
            openid=test_openid,
            user_type='guest',
            scissor_hairs=0,
            comb_hairs=0
        )
        db.session.add(user)
        db.session.commit()

        # 授予游客初始赠送
        result = account_service.grant_guest_initial_bonus(user)
        print(f"初始赠送结果: {result}")
        print(f"游客余额: scissor={user.scissor_hairs}, comb={user.comb_hairs}, total={user.get_total_hairs()}")
        print(f"配置值: initial_bonus={GUEST_MODE_CONFIG.get('initial_bonus')}")

        expected = GUEST_MODE_CONFIG.get('initial_bonus', 176)
        assert user.comb_hairs == expected, f"期望 {expected}，实际 {user.comb_hairs}"
        print("✅ 测试 1 通过：游客初始余额正确")

        print()
        print("=" * 60)
        print("测试 2：生成 2 次后余额不足提示")
        print("=" * 60)

        # 模拟消耗（综合处理 88 发丝/次）
        cost_per_generation = 88
        user.comb_hairs -= cost_per_generation  # 第 1 次
        print(f"第 1 次生成后余额: {user.get_total_hairs()}")

        user.comb_hairs -= cost_per_generation  # 第 2 次
        print(f"第 2 次生成后余额: {user.get_total_hairs()}")
        db.session.commit()

        # 尝试第 3 次，应该余额不足
        print(f"\n尝试第 3 次生成（需要 {cost_per_generation}，余额 {user.get_total_hairs()}）")
        result = account_service.handle_guest_insufficient_balance(user, cost_per_generation)
        print(f"余额不足处理结果: {result}")

        assert result['action'] == 'register', f"期望 register，实际 {result['action']}"
        assert '4 小时后' not in result['message'], f"消息不应包含 '4 小时后'：{result['message']}"
        print("✅ 测试 2 通过：余额不足提示正确（无 4 小时续赠）")

        print()
        print("=" * 60)
        print("测试 3：注册后赠送 264")
        print("=" * 60)

        # 模拟注册（user_type 从 guest 变为 registered）
        user.user_type = 'registered'
        balance_before = user.get_total_hairs()
        print(f"注册前余额: {balance_before}")

        result = account_service.register_user(user)
        db.session.commit()

        balance_after = user.get_total_hairs()
        bonus = balance_after - balance_before
        print(f"注册后余额: {balance_after}")
        print(f"赠送数量: {bonus}")
        print(f"配置值: registration_bonus={GUEST_MODE_CONFIG.get('registration_bonus')}")

        expected_bonus = GUEST_MODE_CONFIG.get('registration_bonus', 264)
        assert bonus == expected_bonus, f"期望赠送 {expected_bonus}，实际 {bonus}"
        print("✅ 测试 3 通过：注册赠送正确")

        print()
        print("=" * 60)
        print("测试 4：普通用户余额不足无 4 小时续赠")
        print("=" * 60)

        # 消耗到余额不足
        user.comb_hairs = 10
        user.scissor_hairs = 0
        db.session.commit()
        print(f"普通用户余额: {user.get_total_hairs()}")

        result = account_service.handle_registered_insufficient_balance(user, 88)
        print(f"余额不足处理结果: {result}")

        assert result['action'] == 'recharge', f"期望 recharge，实际 {result['action']}"
        assert '4 小时后' not in result['message'], f"消息不应包含 '4 小时后'：{result['message']}"
        print("✅ 测试 4 通过：普通用户余额不足提示正确（无 4 小时续赠）")

        # 清理测试数据
        FinancialRecord.query.filter(FinancialRecord.user_id == user.id).delete()
        ConsumptionRecord.query.filter(ConsumptionRecord.user_id == user.id).delete()
        InsufficientReminder.query.filter(InsufficientReminder.user_id == user.id).delete()
        GuestBonusRecord.query.filter(GuestBonusRecord.user_id == user.id).delete()
        db.session.delete(user)
        db.session.commit()

        print()
        print("=" * 60)
        print("✅ 所有测试通过！")
        print("=" * 60)


if __name__ == '__main__':
    test_guest_flow()
