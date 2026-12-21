# -*- coding: utf-8 -*-
"""测试注册赠送防重复领取逻辑"""

from app import app, db
from models import User
from account_service import AccountService


def test_duplicate_bonus():
    """测试重复领取注册赠送"""
    with app.app_context():
        # 创建测试用户
        test_user = User.query.filter_by(phone='13800138999').first()
        if not test_user:
            test_user = User(phone='13800138999', nickname='测试用户')
            test_user.openid = 'test_openid_duplicate_bonus'
            db.session.add(test_user)
            db.session.commit()
            print(f"创建测试用户: id={test_user.id}, phone={test_user.phone}")
        else:
            # 重置状态
            test_user.registered_bonus_used_count = 0
            test_user.comb_hairs = 0
            db.session.commit()
            print(f"重置测试用户状态: id={test_user.id}")

        account_service = AccountService()

        # 第一次领取
        print("\n" + "=" * 60)
        print("测试 1: 第一次领取注册赠送")
        print("=" * 60)
        balance_before = test_user.comb_hairs
        print(f"领取前余额: {balance_before}")

        result1 = account_service.register_user(test_user)
        db.session.refresh(test_user)

        print(f"领取结果: {result1}")
        print(f"领取后余额: {test_user.comb_hairs}")
        print(f"registered_bonus_used_count: {test_user.registered_bonus_used_count}")

        assert result1['success'] == True, f"第一次领取应该成功，实际: {result1}"
        assert test_user.comb_hairs == balance_before + 264, f"余额应该增加 264，实际: {test_user.comb_hairs}"
        assert test_user.registered_bonus_used_count == 1, f"count 应该为 1，实际: {test_user.registered_bonus_used_count}"
        print("✅ 第一次领取成功")

        # 第二次领取（应该失败）
        print("\n" + "=" * 60)
        print("测试 2: 第二次领取（应该被拒绝）")
        print("=" * 60)
        balance_before_second = test_user.comb_hairs
        print(f"领取前余额: {balance_before_second}")

        result2 = account_service.register_user(test_user)
        db.session.refresh(test_user)

        print(f"领取结果: {result2}")
        print(f"领取后余额: {test_user.comb_hairs}")
        print(f"registered_bonus_used_count: {test_user.registered_bonus_used_count}")

        assert result2['success'] == False, f"第二次领取应该失败，实际: {result2}"
        assert '重复领取' in result2.get('error', ''), f"错误信息应包含'重复领取'，实际: {result2.get('error')}"
        assert test_user.comb_hairs == balance_before_second, f"余额不应该变化，实际: {test_user.comb_hairs}"
        assert test_user.registered_bonus_used_count == 1, f"count 应该仍为 1，实际: {test_user.registered_bonus_used_count}"
        print("✅ 第二次领取被正确拒绝")

        # 第三次领取（应该失败）
        print("\n" + "=" * 60)
        print("测试 3: 第三次领取（应该被拒绝）")
        print("=" * 60)
        balance_before_third = test_user.comb_hairs

        result3 = account_service.register_user(test_user)
        db.session.refresh(test_user)

        print(f"领取结果: {result3}")
        print(f"余额变化: {balance_before_third} -> {test_user.comb_hairs}")

        assert result3['success'] == False, f"第三次领取应该失败，实际: {result3}"
        assert test_user.comb_hairs == balance_before_third, f"余额不应该变化"
        print("✅ 第三次领取被正确拒绝")

        # 清理测试数据
        print("\n" + "=" * 60)
        print("清理测试数据")
        print("=" * 60)
        # 先删除关联的财务记录
        from models import FinancialRecord
        FinancialRecord.query.filter_by(user_id=test_user.id, payment_method='registration_bonus').delete()
        db.session.delete(test_user)
        db.session.commit()
        print("✅ 测试数据已清理")

        print("\n" + "=" * 60)
        print("🎉 所有测试通过！注册赠送防重复逻辑正常")
        print("=" * 60)


if __name__ == '__main__':
    test_duplicate_bonus()
