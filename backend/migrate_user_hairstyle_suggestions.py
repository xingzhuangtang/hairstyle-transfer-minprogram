#!/usr/bin/env python3
"""
迁移脚本：创建用户自定义发型推荐表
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

    create_table_sql = """
    CREATE TABLE IF NOT EXISTS user_hairstyle_suggestions (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,
        user_id BIGINT NOT NULL COMMENT '用户ID',
        name VARCHAR(50) NOT NULL COMMENT '发型名称',
        reference_image VARCHAR(500) NULL COMMENT '参考图URL',
        sort_order INT DEFAULT 0 COMMENT '排序',
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
        INDEX idx_user_id (user_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='用户自定义发型推荐';
    """

    try:
        cursor.execute(create_table_sql)
        conn.commit()
        print("✅ user_hairstyle_suggestions 表创建成功")
    except Exception as e:
        print(f"❌ 创建表失败: {e}")
    finally:
        cursor.close()
        conn.close()

if __name__ == '__main__':
    migrate()
