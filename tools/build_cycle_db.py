# -*- coding: utf-8 -*-
"""
把 587Ah 的循环老化数据建成 app.py 能读的 SOHdatabase/*.db

表结构（与 314 的 SOH_data.db 一致）：
    表名  = f"工作次数={每天循环次数:.3f}"        e.g. 工作次数=1.000
    列    = 时间(年) + f"Rate={倍率:.3f}"          e.g. Rate=0.500
    单元格 = 该工况下、该时间点的容量保持率 SOH（0~1）

数据源
------
瑞浦588Ah : 03_瑞浦\瑞浦588Ah电芯SOH_20260905.xlsx，sheet「电芯SOH」
            9 个工况 = 0.25/0.33/0.5P × 1/1.5/2 cycle/day，测试温度 27℃
海辰587Ah : 02_海辰\587Ah电芯技术协议(海辰-晶科）--单章.pdf 第 10~14 页
            取"（2）基于电芯最小容量（0.5P）≥604Ah"那组，只有 1/2 cycle/day 两列
            （表格是扫描件，数值为逐行人工转录，见下方 HC_604）

做法（方案 A）：只建源数据真实存在的 倍率×日循环 组合，不做插值/外插。
用户填了库里没有的组合时，app.py 会返回"该工况无循环老化数据"。

每张表只保留三条曲线都覆盖到的年数（避免 NaN 进 interp1d）。
"""
import re
import sqlite3

import numpy as np
import pandas as pd

BASE = r'D:\02_Jinko\03_FlaskProject\flaskProject'
RP_XLSX = (r'D:\02_Jinko\03_FlaskProject\老化测试数据\G3_587Ah\03_瑞浦'
           r'\瑞浦588Ah电芯SOH_20260905.xlsx')

RP_OUT = rf'{BASE}\SOHdatabase\SOH_data_587_RP.db'
HC_OUT = rf'{BASE}\SOHdatabase\SOH_data_587_HC.db'


# --------------------------------------------------------------------------
# 海辰 604Ah 系列：{日循环次数: {倍率: [(年, SOH%), ...]}}
# 来源：PDF 第 13~14 页（工况1 0.5P / 工况2 0.33P / 工况3 0.25P）
# --------------------------------------------------------------------------
HC_604 = {
    1.0: {
        0.50: [(0, 100.00), (1, 95.77), (2, 92.99), (3, 90.78), (4, 88.91),
               (5, 87.59), (6, 86.11), (7, 84.88), (8, 83.62), (9, 82.33),
               (10, 80.92), (11, 79.69), (12, 78.46), (13, 77.23), (14, 76.09),
               (15, 75.00), (16, 74.11), (17, 73.18), (18, 72.29), (19, 71.39),
               (20, 70.00)],
        0.33: [(0, 100.00), (1, 96.99), (2, 94.38), (3, 92.17), (4, 90.25),
               (5, 88.55), (6, 86.90), (7, 85.40), (8, 84.00), (9, 82.77),
               (10, 81.52), (11, 80.40), (12, 79.35), (13, 78.38), (14, 77.43),
               (15, 76.50), (16, 75.61), (17, 74.68), (18, 73.63), (19, 72.59),
               (20, 71.50)],
        0.25: [(0, 100.00), (1, 97.15), (2, 94.38), (3, 92.27), (4, 90.25),
               (5, 88.52), (6, 86.92), (7, 85.56), (8, 84.38), (9, 83.16),
               (10, 81.82), (11, 80.86), (12, 79.89), (13, 78.92), (14, 77.91),
               (15, 77.00), (16, 76.10), (17, 75.13), (18, 74.13), (19, 73.10),
               (20, 72.00)],
    },
    2.0: {
        0.50: [(0, 100.00), (1, 94.65), (2, 91.10), (3, 88.43), (4, 86.24),
               (5, 84.23), (6, 82.16), (7, 80.09), (8, 77.76), (9, 75.38),
               (10, 73.21), (11, 70.98), (12, 68.86)],
        0.33: [(0, 100.00), (1, 95.74), (2, 92.10), (3, 89.14), (4, 86.74),
               (5, 84.81), (6, 82.83), (7, 80.84), (8, 78.57), (9, 76.26),
               (10, 74.17), (11, 72.28), (12, 70.35), (13, 68.46)],
        0.25: [(0, 100.00), (1, 95.59), (2, 91.94), (3, 89.29), (4, 87.30),
               (5, 85.47), (6, 83.57), (7, 81.67), (8, 79.48), (9, 77.25),
               (10, 75.23), (11, 73.37), (12, 71.52), (13, 69.75)],
        # 0.5P 一列 PDF 只给到第 12 年（第 13 年空白），建库时该年留空
    },
}


def load_rp():
    """返回 {日循环次数: {倍率: [(年, SOH0~1), ...]}}"""
    raw = pd.read_excel(RP_XLSX, sheet_name='电芯SOH', header=None)
    years = pd.to_numeric(raw.iloc[6:, 0], errors='coerce')
    out = {}
    for j in range(1, raw.shape[1], 2):
        label = str(raw.iloc[3, j])
        rate = float(re.search(r'([\d.]+)\s*P', label).group(1))
        per_day = float(re.search(r'([\d.]+)\s*cls/D', label).group(1))
        soh = pd.to_numeric(raw.iloc[6:, j], errors='coerce')
        ok = years.notna() & soh.notna()
        series = list(zip(years[ok].astype(float), soh[ok].astype(float)))
        out.setdefault(per_day, {})[rate] = series
    return out


def add_averaged_table(out_path, src_a=1.0, src_b=2.0, dst=1.5):
    """用两张表逐点平均补一张表（海辰缺 1.5 cycle/day 的实测，按 SOH=(SOH_1+SOH_2)/2 补）"""
    conn = sqlite3.connect(out_path)
    ta = pd.read_sql_query(f'select * from "工作次数={src_a:.3f}"', conn)
    tb = pd.read_sql_query(f'select * from "工作次数={src_b:.3f}"', conn)
    n = min(len(ta), len(tb))
    ta, tb = ta.iloc[:n], tb.iloc[:n]
    avg = ta.copy()
    for c in ta.columns:
        if c != '时间':
            avg[c] = (ta[c].values + tb[c].values) / 2
    # 某一年只要有任一倍率在两源曲线都有值就保留（海辰第 13 年：0.25/0.33P 可平均，0.5P 缺 -> 留空）
    ok = avg.drop(columns=['时间']).notna().any(axis=1).values
    n_keep = int(np.argmin(ok)) if not ok.all() else len(avg)
    avg = avg.iloc[:n_keep]
    avg.to_sql(f'工作次数={dst:.3f}', conn, if_exists='replace', index=False)
    conn.commit()
    conn.close()
    print(f'   补表 工作次数={dst:.3f}: {len(avg)} 行（= {src_a} 与 {src_b} 逐点平均）')


def build(data, out_path, percent=False):
    """按 日循环次数 建表；每条曲线只取公共年数范围

    percent=True 表示源数据的 SOH 是百分数（100.00 这种），会先除 100。
    """
    import os
    if os.path.exists(out_path):
        os.remove(out_path)
    scale = 0.01 if percent else 1.0
    conn = sqlite3.connect(out_path)
    summary = []
    for per_day in sorted(data):
        curves = data[per_day]
        # 取最长曲线的年数；某条曲线提前结束的位置留空（app 插值前会剔除空值）
        max_year = max(series[-1][0] for series in curves.values())
        times = np.arange(0, int(max_year) + 1, dtype=float)
        df = pd.DataFrame({'时间': times})
        for rate in sorted(curves):
            ys = dict(curves[rate])
            vals = np.array([ys.get(float(t), np.nan) for t in times], dtype=float) * scale
            finite = np.isfinite(vals)
            if finite.sum() < 2:
                raise ValueError(f'{out_path} 工作次数={per_day} Rate={rate}: 有效数据不足')
            # 只允许"末尾缺数据"，不允许中间有洞
            first_nan = int(np.argmax(~finite)) if (~finite).any() else len(vals)
            if not (finite[:first_nan].all() and (~finite[first_nan:]).all()):
                raise ValueError(f'{out_path} 工作次数={per_day} Rate={rate}: 年数网格中间有空洞')
            if not np.all(np.diff(vals[:first_nan]) <= 0):
                raise ValueError(f'{out_path} 工作次数={per_day} Rate={rate}: SOH 非单调下降')
            df[f'Rate={rate:.3f}'] = vals
        table = f'工作次数={per_day:.3f}'
        df.to_sql(table, conn, if_exists='replace', index=False)
        summary.append((table, len(df), list(df.columns[1:])))
    conn.commit()
    conn.close()
    print(f'-> {out_path}')
    for t, n, cols in summary:
        print(f'   {t}: {n} 行 (年 0~{n - 1}), 列 {cols}')
    return summary


if __name__ == '__main__':
    print('=== 瑞浦 588Ah（来自 xlsx） ===')
    build(load_rp(), RP_OUT)
    print('\n=== 海辰 587Ah 604Ah 系列（来自 PDF） ===')
    build(HC_604, HC_OUT, percent=True)
    add_averaged_table(HC_OUT)
