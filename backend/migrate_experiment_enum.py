# -*- coding: utf-8 -*-
"""扩展 payment_method ENUM 支持 developer/experiment（幂等：已含新值则跳过）"""

from app import app, db

TARGET_ENUM = "ENUM('wechat','alipay','unionpay','wechat_virtual','developer','experiment')"


def _column_type(table):
    row = db.session.execute(db.text(
        "SELECT COLUMN_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t AND COLUMN_NAME = 'payment_method'"
    ), {'t': table}).fetchone()
    return row[0] if row else None


def migrate():
    with app.app_context():
        changed = False
        for table in ('recharge_records', 'member_orders'):
            col_type = _column_type(table) or ''
            if "'developer'" in col_type and "'experiment'" in col_type:
                print(f"⏭️  {table}.payment_method 已含 developer/experiment，跳过")
                continue
            print(f"执行 {table} 数据库 ALTER...")
            db.session.execute(db.text(
                f"ALTER TABLE {table} MODIFY payment_method {TARGET_ENUM} NOT NULL"
            ))
            changed = True
            print(f"✅ {table}.payment_method ENUM 扩展成功")
        if changed:
            db.session.commit()
        print("\n✅ 数据库迁移完成")


if __name__ == '__main__':
    migrate()
