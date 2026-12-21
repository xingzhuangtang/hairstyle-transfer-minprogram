#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
综合测试：
1. 游客模式完整流程
2. 所有模式下生成失败退费机制
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import app, db
from models import User, ConsumptionRecord, FinancialRecord, GuestBonusRecord, InsufficientReminder
from account_service import AccountService
from hair_service import HairService
from config import GUEST_MODE_CONFIG


def cleanup_user(user):
    """清理测试用户关联数据"""
    FinancialRecord.query.filter(FinancialRecord.user_id == user.id).delete()
    ConsumptionRecord.query.filter(ConsumptionRecord.user_id == user.id).delete()
    InsufficientReminder.query.filter(InsufficientReminder.user_id == user.id).delete()
    GuestBonusRecord.query.filter(GuestBonusRecord.user_id == user.id).delete()
    db.session.delete(user)
    db.session.commit()


def test_guest_flow():
    """测试 1：游客模式完整流程"""
    print("\n" + "=" * 60)
    print("测试 1：游客模式完整流程")
    print("=" * 60)

    account_service = AccountService()

    # 清理旧测试数据
    existing = User.query.filter(User.openid == 'test_full_guest').first()
    if existing:
        cleanup_user(existing)

    # 创建游客
    user = User(openid='test_full_guest', user_type='guest', scissor_hairs=0, comb_hairs=0)
    db.session.add(user)
    db.session.commit()

    # 1.1 首次赠送 176
    result = account_service.grant_guest_initial_bonus(user)
    assert result.get('success'), f"首次赠送失败: {result}"
    assert user.comb_hairs == 176, f"期望 176，实际 {user.comb_hairs}"
    print(f"  ✅ 1.1 首次赠送: comb={user.comb_hairs}")

    # 1.2 模拟第 1 次生成（消耗 88）
    user.comb_hairs -= 88
    db.session.commit()
    print(f"  ✅ 1.2 第 1 次生成后: comb={user.comb_hairs}")

    # 1.3 模拟第 2 次生成（消耗 88）
    user.comb_hairs -= 88
    db.session.commit()
    print(f"  ✅ 1.3 第 2 次生成后: comb={user.comb_hairs}")

    # 1.4 第 3 次余额不足，应提示注册（无 4 小时续赠）
    result = account_service.handle_guest_insufficient_balance(user, 88)
    assert result['action'] == 'register', f"期望 register，实际 {result['action']}"
    assert '4 小时后' not in result.get('message', ''), f"不应包含 4 小时后: {result['message']}"
    print(f"  ✅ 1.4 余额不足提示: {result['message']}")

    # 1.5 注册后赠送 264
    user.user_type = 'registered'
    balance_before = user.get_total_hairs()
    result = account_service.register_user(user)
    db.session.commit()
    bonus = user.get_total_hairs() - balance_before
    assert bonus == 264, f"期望赠送 264，实际 {bonus}"
    print(f"  ✅ 1.5 注册赠送: +{bonus} (余额={user.get_total_hairs()})")

    cleanup_user(user)
    print("  ✅ 测试 1 全部通过\n")


def test_refund_flow(user_type, member_level, label):
    """测试生成失败退费（指定用户类型）"""
    print(f"\n{'=' * 60}")
    print(f"测试：{label} - 生成失败退费")
    print(f"{'=' * 60}")

    hair_service = HairService()

    # 清理旧数据
    existing = User.query.filter(User.openid == f'test_refund_{label}').first()
    if existing:
        cleanup_user(existing)

    # 创建用户
    user = User(
        openid=f'test_refund_{label}',
        user_type=user_type,
        member_level=member_level,
        scissor_hairs=500,
        comb_hairs=200
    )
    db.session.add(user)
    db.session.commit()

    cost = 88
    balance_before = user.get_total_hairs()
    print(f"  初始余额: {balance_before}")

    # 模拟扣费
    user.scissor_hairs -= cost
    consumption = ConsumptionRecord(
        user_id=user.id,
        service_type='combined',
        hairs_consumed=cost,
        scissor_deducted=cost,
        comb_deducted=0,
        status='success',
        task_id=f'test_task_{label}'
    )
    db.session.add(consumption)
    db.session.commit()

    balance_during = user.get_total_hairs()
    assert balance_during == balance_before - cost, "扣费不正确"
    print(f"  扣费后: {balance_during}")

    # 模拟生成失败，调用退费
    result = hair_service.refund_hairs(user, 'combined', f'test_task_{label}', reason='AI 服务超时')
    assert result['success'], f"退费失败: {result}"
    assert result['refunded_hairs'] == cost, f"退费金额错误: {result}"

    db.session.refresh(user)
    balance_after = user.get_total_hairs()
    assert balance_after == balance_before, f"余额未恢复: 期望 {balance_before}，实际 {balance_after}"

    db.session.refresh(consumption)
    assert consumption.status == 'failed', f"状态未更新: {consumption.status}"

    print(f"  退费后: {balance_after} (恢复 ✅)")
    print(f"  消费记录状态: {consumption.status} ✅")

    cleanup_user(user)
    print(f"  ✅ {label} 退费测试通过\n")


def test_refund_comb_deduct():
    """测试退费时梳子卡槽也退回"""
    print(f"\n{'=' * 60}")
    print(f"测试：梳子卡槽退费")
    print(f"{'=' * 60}")

    hair_service = HairService()

    existing = User.query.filter(User.openid == 'test_refund_comb').first()
    if existing:
        cleanup_user(existing)

    user = User(
        openid='test_refund_comb',
        user_type='registered',
        member_level='normal',
        scissor_hairs=100,
        comb_hairs=200
    )
    db.session.add(user)
    db.session.commit()

    cost = 88
    balance_before = user.get_total_hairs()

    # 模拟从梳子卡槽扣费
    user.comb_hairs -= cost
    consumption = ConsumptionRecord(
        user_id=user.id,
        service_type='combined',
        hairs_consumed=cost,
        scissor_deducted=0,
        comb_deducted=cost,
        status='success',
        task_id='test_task_comb'
    )
    db.session.add(consumption)
    db.session.commit()

    print(f"  初始: scissor={user.scissor_hairs}, comb={user.comb_hairs}")

    result = hair_service.refund_hairs(user, 'combined', 'test_task_comb', reason='测试退费')
    assert result['success'], f"退费失败: {result}"

    db.session.refresh(user)
    assert user.scissor_hairs == 100, f"scissor 未恢复: {user.scissor_hairs}"
    assert user.comb_hairs == 200, f"comb 未恢复: {user.comb_hairs}"
    assert user.get_total_hairs() == balance_before, "总余额未恢复"

    print(f"  退费后: scissor={user.scissor_hairs}, comb={user.comb_hairs} ✅")

    cleanup_user(user)
    print(f"  ✅ 梳子卡槽退费测试通过\n")


if __name__ == '__main__':
    with app.app_context():
        print("=" * 60)
        print("  综合测试：游客流程 + 退费机制")
        print("=" * 60)

        # 测试 1：游客模式
        test_guest_flow()

        # 测试 2-4：各模式退费
        test_refund_flow('guest', 'normal', '游客')
        test_refund_flow('registered', 'normal', '普通用户')
        test_refund_flow('registered', 'vip', '会员')

        # 测试 5：梳子卡槽退费
        test_refund_comb_deduct()

        print("=" * 60)
        print("  ✅ 所有测试通过！")
        print("=" * 60)
