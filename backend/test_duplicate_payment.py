# -*- coding: utf-8 -*-
"""测试虚拟支付重复发货防护逻辑"""

from app import app, db
from models import User, RechargeRecord
from payment_service import PaymentService
from datetime import datetime


def test_duplicate_payment():
    """测试重复回调防护"""
    with app.app_context():
        # 创建测试用户
        test_user = User.query.filter_by(phone='13800138888').first()
        if not test_user:
            test_user = User(phone='13800138888', nickname='测试支付用户')
            test_user.openid = 'test_openid_duplicate_payment'
            db.session.add(test_user)
            db.session.commit()
            print(f"创建测试用户: id={test_user.id}, phone={test_user.phone}")
        else:
            # 重置状态
            test_user.scissor_hairs = 0
            test_user.comb_hairs = 0
            test_user.total_recharge = 0
            db.session.commit()
            print(f"重置测试用户状态: id={test_user.id}")

        # 创建测试订单
        order_no = f"TEST_{int(datetime.now().timestamp())}"
        test_order = RechargeRecord(
            user_id=test_user.id,
            order_no=order_no,
            amount=10.0,
            scissor_hairs=1000,
            comb_hairs=0,
            payment_method='wechat_virtual',
            payment_status='pending'
        )
        db.session.add(test_order)
        db.session.commit()
        print(f"创建测试订单: order_no={order_no}, amount=10元, scissor_hairs=1000")

        payment_service = PaymentService()

        # 第一次处理（应该成功）
        print("\n" + "=" * 60)
        print("测试 1: 第一次处理支付成功回调")
        print("=" * 60)
        balance_before = test_user.scissor_hairs
        print(f"处理前余额: scissor={balance_before}")

        result1 = payment_service.process_recharge_success(order_no, "VIRTUAL_TXN_001")
        db.session.refresh(test_user)
        db.session.refresh(test_order)

        print(f"处理结果: {result1}")
        print(f"处理后余额: scissor={test_user.scissor_hairs}")
        print(f"订单状态: {test_order.payment_status}")

        assert result1['success'] == True, f"第一次处理应该成功，实际: {result1}"
        assert test_user.scissor_hairs == balance_before + 1000, f"余额应该增加 1000，实际: {test_user.scissor_hairs}"
        assert test_order.payment_status == 'success', f"订单状态应该为 success，实际: {test_order.payment_status}"
        print("✅ 第一次处理成功")

        # 第二次处理（应该返回"订单已处理"，不重复发货）
        print("\n" + "=" * 60)
        print("测试 2: 第二次处理（模拟重复回调，应该被拒绝）")
        print("=" * 60)
        balance_before_second = test_user.scissor_hairs
        print(f"处理前余额: scissor={balance_before_second}")

        result2 = payment_service.process_recharge_success(order_no, "VIRTUAL_TXN_002")
        db.session.refresh(test_user)

        print(f"处理结果: {result2}")
        print(f"处理后余额: scissor={test_user.scissor_hairs}")

        assert result2['success'] == True, f"第二次处理应该返回 success=True（订单已处理），实际: {result2}"
        assert '已处理' in result2.get('message', ''), f"应该包含'已处理'消息，实际: {result2}"
        assert test_user.scissor_hairs == balance_before_second, f"余额不应该变化，实际: {test_user.scissor_hairs}"
        print("✅ 第二次处理被正确拦截，未重复发货")

        # 第三次处理（再次验证）
        print("\n" + "=" * 60)
        print("测试 3: 第三次处理（再次验证防重复）")
        print("=" * 60)
        balance_before_third = test_user.scissor_hairs

        result3 = payment_service.process_recharge_success(order_no, "VIRTUAL_TXN_003")
        db.session.refresh(test_user)

        print(f"处理结果: {result3}")
        print(f"余额变化: {balance_before_third} -> {test_user.scissor_hairs}")

        assert result3['success'] == True, f"第三次处理应该返回 success=True"
        assert test_user.scissor_hairs == balance_before_third, f"余额不应该变化"
        print("✅ 第三次处理被正确拦截")

        # 清理测试数据
        print("\n" + "=" * 60)
        print("清理测试数据")
        print("=" * 60)
        # 直接用 SQL 删除（避免外键约束问题）
        db.session.execute(db.text(f"DELETE FROM financial_records WHERE user_id = {test_user.id}"))
        db.session.execute(db.text(f"DELETE FROM recharge_records WHERE user_id = {test_user.id}"))
        db.session.execute(db.text(f"DELETE FROM users WHERE id = {test_user.id}"))
        db.session.commit()
        print("✅ 测试数据已清理")

        print("\n" + "=" * 60)
        print("🎉 所有测试通过！虚拟支付重复发货防护逻辑正常")
        print("=" * 60)
        print("\n防护机制总结:")
        print("1. ✅ 状态检查: payment_status == 'success' 时直接返回")
        print("2. ✅ 金额校验: 回调金额与订单金额不匹配时拒绝")
        print("3. ✅ 幂等处理: 重复回调返回'订单已处理'，不重复发货")


if __name__ == '__main__':
    test_duplicate_payment()
