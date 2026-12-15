#!/usr/bin/env python3
"""
迁移脚本：添加 overrides_default 列到 user_hairstyle_suggestions 表
"""

import pymysql
from config import get_config

def migrate():
    config = get_config()

    conn = pymysql.connect(
        host=config.MYSQL_HOST,
        port=config.MYSQL_PORT,
        user=config.MYSQL_USER,
        password=config.MYSQL_PASSWORD,
        database=config.MYSQL_DATABASE,
        charset='utf8mb4'
    )

    cursor = conn.cursor()

    # 检查列是否已存在
    cursor.execute("""
        SELECT COUNT(*) FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'user_hairstyle_suggestions' AND COLUMN_NAME = 'overrides_default'
    """, (config.MYSQL_DATABASE,))

    if cursor.fetchone()[0] == 0:
        alter_sql = """
        ALTER TABLE user_hairstyle_suggestions
        ADD COLUMN overrides_default VARCHAR(50) NULL COMMENT '覆盖的默认发型名称' AFTER sort_order,
        ADD INDEX idx_overrides_default (overrides_default);
        """
        try:
            cursor.execute(alter_sql)
            conn.commit()
            print("✅ overrides_default 列添加成功")
        except Exception as e:
            print(f"❌ 添加列失败：{e}")
    else:
        print("✅ overrides_default 列已存在")

    cursor.close()
    conn.close()

if __name__ == '__main__':
    migrate()
