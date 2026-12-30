# -*- coding: utf-8 -*-
"""
把 587 两家电芯的"老化参数"从库文件导出成一个 xlsx，便于人工查看/审核。

内存 -> 单一文件 587_老化参数.xlsx，共 8 个 sheet（每家 4 个）：
    海辰_循环_1.0次每天 / 海辰_循环_1.5次每天 / 海辰_循环_2.0次每天   <- 参数 6（cycle_db）
    海辰_日历老化                                                    <- 参数 9（storage_csv）
    瑞浦_…… 同上

输出目录：项目根下的 01_老化参数
"""
import os
import sqlite3
import sys

import pandas as pd

BASE = r'D:\02_Jinko\03_FlaskProject\flaskProject'
OUT_DIR = os.path.join(BASE, '01_老化参数')
OUT_FILE = os.path.join(OUT_DIR, '587_老化参数.xlsx')

sys.path.insert(0, BASE)
from cell_params import get_cell_params

JOBS = [('HC', '海辰'), ('RP', '瑞浦')]


def collect(gys, label):
    """返回 {sheet名: DataFrame}"""
    p = get_cell_params('587_nonLi', gys)
    db_path = os.path.join(BASE, p['cycle_db'])
    csv_path = os.path.join(BASE, 'Storage_data', p['storage_csv'])

    conn = sqlite3.connect(db_path)
    tables = [r[0] for r in conn.execute(
        "select name from sqlite_master where type='table' order by name")]
    out = {}
    for t in tables:
        cycles = float(t.split('=')[1])
        out[f'{label}_循环_{cycles:.1f}次每天'] = pd.read_sql_query(
            f'select * from "{t}"', conn)
    conn.close()

    out[f'{label}_日历老化'] = pd.read_csv(csv_path)
    return out


if __name__ == '__main__':
    sheets = {}
    for gys, label in JOBS:
        sheets.update(collect(gys, label))

    os.makedirs(OUT_DIR, exist_ok=True)
    with pd.ExcelWriter(OUT_FILE, engine='openpyxl') as writer:
        for name, df in sheets.items():
            df.to_excel(writer, sheet_name=name, index=False)

    print(f'-> {OUT_FILE}')
    for name, df in sheets.items():
        print(f'   [{name}] {df.shape[0]} 行 × {df.shape[1]} 列')
