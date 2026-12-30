# -*- coding: utf-8 -*-
"""
把 587Ah 的循环 RTE 数据建成 app.py 能读的库（结构与 SOH 库完全一致）。

    表名  = f"工作次数={每天循环次数:.3f}"
    列    = 时间(年) + f"Rate={倍率:.3f}"
    单元格 = 该工况、该时间点的 RTE（0~1）

数据源
------
海辰 587Ah : 技术协议 PDF 第 13~14 页，"（2）≥604Ah"那组（与 cycle_db 同一组）
             同样只有 1 / 2 cycle/day；1.5 用 (RTE_1 + RTE_2)/2 补
瑞浦 588Ah : 03_瑞浦\瑞浦588Ah电芯SOH_20260905.xlsx「电芯SOH」的 RTE 列，9 个工况齐全
"""
import re
import sys
import os

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_cycle_db import build, add_averaged_table  # noqa: E402

BASE = r'D:\02_Jinko\03_FlaskProject\flaskProject'
RP_XLSX = (r'D:\02_Jinko\03_FlaskProject\老化测试数据\G3_587Ah\03_瑞浦'
           r'\瑞浦588Ah电芯SOH_20260905.xlsx')
RP_OUT = rf'{BASE}\SOHdatabase\SOH_data_587_RP_rte.db'
HC_OUT = rf'{BASE}\SOHdatabase\SOH_data_587_HC_rte.db'


# 海辰 604Ah 组的 RTE（%，PDF 第 13~14 页）
HC_RTE = {
    1.0: {
        0.50: [(0, 94.50), (1, 94.29), (2, 94.13), (3, 94.00), (4, 93.88),
               (5, 93.78), (6, 93.69), (7, 93.59), (8, 93.51), (9, 93.42),
               (10, 93.34), (11, 93.27), (12, 93.20), (13, 93.13), (14, 93.07),
               (15, 93.01), (16, 92.95), (17, 92.89), (18, 92.84), (19, 92.78),
               (20, 92.73)],
        0.33: [(0, 94.70), (1, 94.58), (2, 94.43), (3, 94.31), (4, 94.20),
               (5, 94.11), (6, 94.02), (7, 93.94), (8, 93.86), (9, 93.79),
               (10, 93.71), (11, 93.64), (12, 93.58), (13, 93.51), (14, 93.44),
               (15, 93.38), (16, 93.32), (17, 93.27), (18, 93.21), (19, 93.15),
               (20, 93.10)],
        0.25: [(0, 95.50), (1, 95.40), (2, 95.26), (3, 95.14), (4, 95.04),
               (5, 94.95), (6, 94.87), (7, 94.79), (8, 94.72), (9, 94.65),
               (10, 94.58), (11, 94.52), (12, 94.46), (13, 94.40), (14, 94.35),
               (15, 94.29), (16, 94.24), (17, 94.19), (18, 94.14), (19, 94.09),
               (20, 94.04)],
    },
    2.0: {
        0.50: [(0, 94.50), (1, 94.22), (2, 94.00), (3, 93.82), (4, 93.65),
               (5, 93.49), (6, 93.35), (7, 93.21), (8, 93.09), (9, 92.98),
               (10, 92.86), (11, 92.76), (12, 92.65)],
        0.33: [(0, 94.70), (1, 94.52), (2, 94.32), (3, 94.16), (4, 94.01),
               (5, 93.88), (6, 93.75), (7, 93.63), (8, 93.52), (9, 93.41),
               (10, 93.31), (11, 93.21), (12, 93.12), (13, 93.03)],
        0.25: [(0, 95.50), (1, 95.32), (2, 95.13), (3, 94.97), (4, 94.83),
               (5, 94.71), (6, 94.60), (7, 94.49), (8, 94.39), (9, 94.29),
               (10, 94.20), (11, 94.11), (12, 94.03), (13, 93.95)],
    },
}


def load_rp_rte():
    raw = pd.read_excel(RP_XLSX, sheet_name='电芯SOH', header=None)
    years = pd.to_numeric(raw.iloc[6:, 0], errors='coerce')
    out = {}
    for j in range(1, raw.shape[1], 2):
        label = str(raw.iloc[3, j])
        rate = float(re.search(r'([\d.]+)\s*P', label).group(1))
        per_day = float(re.search(r'([\d.]+)\s*cls/D', label).group(1))
        rte = pd.to_numeric(raw.iloc[6:, j + 1], errors='coerce')
        ok = years.notna() & rte.notna()
        out.setdefault(per_day, {})[rate] = list(
            zip(years[ok].astype(float), rte[ok].astype(float)))
    return out


if __name__ == '__main__':
    print('=== 瑞浦 588Ah RTE（来自 xlsx） ===')
    build(load_rp_rte(), RP_OUT)
    print('\n=== 海辰 587Ah RTE（来自 PDF 604Ah 组） ===')
    build(HC_RTE, HC_OUT, percent=True)
    add_averaged_table(HC_OUT)
