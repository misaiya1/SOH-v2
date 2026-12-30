# -*- coding: utf-8 -*-
"""检查 587 海辰/瑞浦网格库是否出现反常识的倒挂。

三类检查（t=0 全部为 100%，跳过）：
    1. 时间：同一工况，SOH 必须随年份单调不增
    2. 循环：同一倍率同一时间，循环次数越大 SOH 越低
    3. 倍率：同一循环次数同一时间，倍率越大 SOH 越低

用法: py tools/check_587_consistency.py [--tol 0.005]
返回码 0 = 无倒挂，1 = 有。
"""
import argparse
import os
import sqlite3
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
SOHDB = os.path.join(PROJ, 'SOHdatabase')
sys.path.insert(0, PROJ)
from cell_params import MEASURED_RATES_587  # noqa: E402

CYCLES = [1.0, 1.5, 2.0, 2.5, 3.0]


def load(db):
    conn = sqlite3.connect(db)
    tables, times = {}, {}
    for c in CYCLES:
        cur = conn.execute('select * from "工作次数=%.3f"' % c)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        tables[c] = {cols[i]: {r[0]: r[i] for r in rows} for i in range(1, len(cols))}
        times[c] = {r[0] for r in rows}
    conn.close()
    return tables, times


def check(path, tol):
    T, TT = load(path)
    rates = sorted(T[1.0], key=lambda x: float(x.split('=')[1]))
    bad = {'时间': [], '循环': [], '倍率': []}
    for c in CYCLES:
        for r in rates:
            ts = sorted(TT[c])
            for a, b in zip(ts[:-1], ts[1:]):
                va, vb = T[c][r].get(a), T[c][r].get(b)
                if va is None or vb is None or a == 0:
                    continue
                if (vb - va) * 100 > tol:
                    bad['时间'].append((r, c, a, b, (vb - va) * 100))
    for r in rates:
        for c1, c2 in zip(CYCLES[:-1], CYCLES[1:]):
            for t in sorted(TT[c1] & TT[c2]):
                if t == 0:
                    continue
                v1, v2 = T[c1][r].get(t), T[c2][r].get(t)
                if v1 is None or v2 is None:
                    continue
                if (v2 - v1) * 100 > tol:
                    bad['循环'].append((r, c1, c2, t, (v2 - v1) * 100))
    for c in CYCLES:
        for r1, r2 in zip(rates[:-1], rates[1:]):
            for t in sorted(TT[c]):
                if t == 0:
                    continue
                v1, v2 = T[c][r1].get(t), T[c][r2].get(t)
                if v1 is None or v2 is None:
                    continue
                if (v2 - v1) * 100 > tol:
                    bad['倍率'].append((r1, r2, c, t, (v2 - v1) * 100))
    return bad


def report(tag, bad):
    n = sum(len(v) for v in bad.values())
    if not n:
        print('  %s: 无倒挂' % tag)
        return 0
    for kind, items in bad.items():
        if not items:
            continue
        worst = max(items, key=lambda x: abs(x[-1]))
        print('  %s  %s 倒挂 %d 条，最大 %+.3f pp  @ %s'
              % (tag, kind, len(items), worst[-1], worst[:-1]))
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tol', type=float, default=0.005)
    args = ap.parse_args()
    total = 0
    for tag, f in (('海辰 HC', 'SOH_data_587_HC_grid.db'),
                   ('瑞浦 RP', 'SOH_data_587_RP_grid.db')):
        total += report(tag, check(os.path.join(SOHDB, f), args.tol))
    print('\n总倒挂: %d 条（阈值 %.3f 个百分点）' % (total, args.tol))
    return 0 if total == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
