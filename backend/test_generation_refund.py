#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试生成失败退费：
故意让一次生成失败，看发丝是否退回
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import app, db
from models import User, ConsumptionRecord
from hair_service import HairService
from config import GUEST_MODE_CONFIG


def test_generation_refund():
    with app.app_context():
        # 清理测试数据
        test_openid = 'test_generation_refund_openid'
        existing = User.query.filter(User.openid == test_openid).first()
        if existing:
            ConsumptionRecord.query.filter(ConsumptionRecord.user_id == existing.id).delete()
            db.session.delete(existing)
            db.session.commit()

        hair_service = HairService()

        print("=" * 60)
        print("测试：生成失败退费")
        print("=" * 60)

        # 创建用户并充值
        user = User(
            openid=test_openid,
            user_type='registered',
            member_level='normal',
            scissor_hairs=500,
            comb_hairs=200
        )
        db.session.add(user)
        db.session.commit()

        balance_before = user.get_total_hairs()
        print(f"生成前余额: {balance_before} (scissor={user.scissor_hairs}, comb={user.comb_hairs})")

        # 模拟扣费（综合处理 88 发丝）
        cost = 88
        user.scissor_hairs -= cost
        consumption = ConsumptionRecord(
            user_id=user.id,
            service_type='combined',
            hairs_consumed=cost,
            scissor_deducted=cost,
            comb_deducted=0,
            status='success',
            task_id='test_task_001'
        )
        db.session.add(consumption)
        db.session.commit()

        balance_during = user.get_total_hairs()
        print(f"扣费后余额（生成中）: {balance_during}")
        assert balance_during == balance_before - cost, f"扣费不正确"

        # 模拟生成失败，调用退费
        print(f"\n模拟生成失败，调用退费...")
        refund_result = hair_service.refund_hairs(user, 'combined', 'test_task_001', reason='AI 服务超时')
        print(f"退费结果: {refund_result}")

        db.session.refresh(user)
        balance_after = user.get_total_hairs()
        print(f"退费后余额: {balance_after} (scissor={user.scissor_hairs}, comb={user.comb_hairs})")

        # 验证
        assert refund_result['success'], f"退费应该成功：{refund_result}"
        assert refund_result['refunded_hairs'] == cost, f"退费金额应为 {cost}，实际 {refund_result['refunded_hairs']}"
        assert balance_after == balance_before, f"退费后余额应恢复为 {balance_before}，实际 {balance_after}"

        # 验证消费记录状态
        db.session.refresh(consumption)
        assert consumption.status == 'failed', f"消费记录状态应为 failed，实际 {consumption.status}"

        print("✅ 生成失败退费测试通过：发丝已正确退回")

        # 清理测试数据
        ConsumptionRecord.query.filter(ConsumptionRecord.user_id == user.id).delete()
        db.session.delete(user)
        db.session.commit()

        print()
        print("=" * 60)
        print("✅ 所有测试通过！")
        print("=" * 60)


if __name__ == '__main__':
    test_generation_refund()
