"""
数据库工具函数模块
提供SQLite数据库的读写、查询等功能
"""

import pandas as pd
import numpy as np
import sqlite3
import os
import re
from typing import List, Dict, Union, Optional


def quote_identifier(identifier: str) -> str:
    """
    为SQL标识符（表名、列名）添加反引号，处理特殊字符

    参数:
    identifier: 表名或列名

    返回:
    处理后的标识符
    """
    # 如果标识符已经用反引号括起来，直接返回
    if identifier.startswith('`') and identifier.endswith('`'):
        return identifier

    # 检查标识符是否包含特殊字符
    # 特殊字符包括：空格、点号、等号、连字符、括号等
    special_chars_pattern = r'[ =\-\.\(\)\+\*\/]'
    if re.search(special_chars_pattern, identifier):
        return f'`{identifier}`'

    return identifier


# ==================== 写入SQLite数据库的函数 ====================
def write_to_sqlite(db_path: str, table_name: str, df: pd.DataFrame, if_exists: str = 'replace') -> bool:
    """
    将DataFrame写入SQLite数据库

    参数:
    db_path: 数据库文件路径
    table_name: 表格名称
    df: 要写入的DataFrame
    if_exists: 如果表已存在时的处理方式，可选 'fail', 'replace', 'append'

    返回:
    bool: 是否成功写入
    """
    try:
        # 创建数据库连接
        conn = sqlite3.connect(db_path)

        # 将DataFrame写入数据库
        df.to_sql(table_name, conn, if_exists=if_exists, index=False)

        print(f"数据已成功写入表格: {table_name}")
        return True
    except Exception as e:
        print(f"写入数据库时出错: {e}")
        return False
    finally:
        if 'conn' in locals():
            conn.close()


# ==================== 读取SQLite数据库的函数 ====================
def read_from_sqlite(db_path: str, table_name: str, columns: Optional[List[str]] = None) -> Optional[pd.DataFrame]:
    """
    从SQLite数据库读取数据

    参数:
    db_path: 数据库文件路径
    table_name: 表格名称
    columns: 要读取的列名列表，如果为None则读取所有列

    返回:
    DataFrame 或 None（如果读取失败）
    """
    try:
        # 创建数据库连接
        conn = sqlite3.connect(db_path)

        # 处理表名，添加反引号处理特殊字符
        quoted_table_name = quote_identifier(table_name)

        if columns is None:
            # 读取所有列
            query = f"SELECT * FROM {quoted_table_name}"
        else:
            # 读取指定列 - 使用反引号处理包含特殊字符的列名
            columns_quoted = [quote_identifier(col) for col in columns]
            columns_str = ', '.join(columns_quoted)
            query = f"SELECT {columns_str} FROM {quoted_table_name}"

        df = pd.read_sql_query(query, conn)
        # print(f"成功从表格 {table_name} 读取数据，共 {len(df)} 行，{len(df.columns)} 列")
        return df
    except Exception as e:
        print(f"读取数据库时出错: {e}")
        return None
    finally:
        if 'conn' in locals():
            conn.close()


def get_table_info(db_path: str, table_name: str) -> Optional[List[str]]:
    """
    获取表格的列信息

    参数:
    db_path: 数据库文件路径
    table_name: 表格名称

    返回:
    列名列表 或 None（如果获取失败）
    """
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        # 处理表名，添加反引号处理特殊字符
        quoted_table_name = quote_identifier(table_name)

        # 获取列信息
        cursor.execute(f"PRAGMA table_info({quoted_table_name})")
        columns_info = cursor.fetchall()

        # 提取列名
        column_names = [info[1] for info in columns_info]

        print(f"表格 {table_name} 的列名: {column_names}")
        return column_names
    except Exception as e:
        print(f"获取表格信息时出错: {e}")
        return None
    finally:
        if 'conn' in locals():
            conn.close()


def batch_read_tables(db_path: str, table_names: List[str],
                      columns: Optional[List[str]] = None) -> Dict[str, pd.DataFrame]:
    """
    批量读取多个表格

    参数:
    db_path: 数据库文件路径
    table_names: 表格名称列表
    columns: 要读取的列名列表，如果为None则读取所有列

    返回:
    字典，键为表格名称，值为对应的DataFrame
    """
    results = {}
    for table_name in table_names:
        print(f"\n正在读取表格: {table_name}")
        df = read_from_sqlite(db_path, table_name, columns)
        if df is not None:
            results[table_name] = df
    return results


# ==================== 高级查询函数 ====================
def query_specific_data(db_path: str, table_name: str,
                        conditions: Optional[str] = None,
                        columns: Optional[List[str]] = None) -> Optional[pd.DataFrame]:
    """
    执行自定义查询

    参数:
    db_path: 数据库文件路径
    table_name: 表格名称
    conditions: SQL WHERE条件字符串
    columns: 要查询的列名列表，如果为None则查询所有列

    返回:
    DataFrame 或 None
    """
    try:
        conn = sqlite3.connect(db_path)

        # 处理表名，添加反引号处理特殊字符
        quoted_table_name = quote_identifier(table_name)

        # 构建查询语句
        if columns is None:
            select_clause = "*"
        else:
            columns_quoted = [quote_identifier(col) for col in columns]
            select_clause = ", ".join(columns_quoted)

        query = f"SELECT {select_clause} FROM {quoted_table_name}"

        if conditions:
            query += f" WHERE {conditions}"

        df = pd.read_sql_query(query, conn)
        print(f"查询成功: {query}")
        return df
    except Exception as e:
        print(f"查询数据时出错: {e}")
        return None
    finally:
        if 'conn' in locals():
            conn.close()


def get_all_tables(db_path: str) -> List[str]:
    """
    获取数据库中的所有表格名称

    参数:
    db_path: 数据库文件路径

    返回:
    表格名称列表
    """
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        # 查询所有表格
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
        tables = cursor.fetchall()

        table_names = [table[0] for table in tables]
        print(f"数据库中的表格: {table_names}")
        return table_names
    except Exception as e:
        print(f"获取表格列表时出错: {e}")
        return []
    finally:
        if 'conn' in locals():
            conn.close()


def delete_table(db_path: str, table_name: str) -> bool:
    """
    删除数据库中的表格

    参数:
    db_path: 数据库文件路径
    table_name: 表格名称

    返回:
    bool: 是否成功删除
    """
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        # 处理表名，添加反引号处理特殊字符
        quoted_table_name = quote_identifier(table_name)

        cursor.execute(f"DROP TABLE IF EXISTS {quoted_table_name}")
        conn.commit()

        print(f"表格 {table_name} 已删除")
        return True
    except Exception as e:
        print(f"删除表格时出错: {e}")
        return False
    finally:
        if 'conn' in locals():
            conn.close()


# ==================== 测试函数 ====================
def test_database_functions():
    """测试数据库函数"""
    # 创建测试数据库
    test_db = "test_database.db"

    # 创建测试数据
    test_data = pd.DataFrame({
        '时间': ['2023-01-01', '2023-01-02', '2023-01-03'],
        'Rate=0.500': [1.2, 1.3, 1.4],
        '工作次数=1.000': [10, 20, 30]
    })

    # 测试写入
    table_name = "工作次数=1.000"
    write_to_sqlite(test_db, table_name, test_data)

    # 测试读取
    df = read_from_sqlite(test_db, table_name, ['时间', 'Rate=0.500'])
    if df is not None:
        print("测试读取成功:")
        print(df)

    # 测试查询
    df2 = query_specific_data(test_db, table_name, columns=['时间', 'Rate=0.500'])
    if df2 is not None:
        print("测试查询成功:")
        print(df2)

    # 清理测试数据库
    if os.path.exists(test_db):
        os.remove(test_db)


if __name__ == "__main__":
    # 运行测试
    test_database_functions()
