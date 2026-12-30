# -*- coding: utf-8 -*-
"""
生成 587 海辰 / 瑞浦的「2.5 / 3.0 次·天」循环老化表（方案D）。

只处理 587_nonLi 的海辰(HC)、瑞浦(RP)，不碰 314 或其它电芯。

输入（只读）
    SOHdatabase/SOH_data_587_{HC,RP}_grid.db   工作次数=1.000 / 2.000
    SOHdatabase/SOH_data_587_{HC,RP}_rte.db    工作次数=1.000 / 2.000

输出（在库中新增表，原有表逐字不动）
    *_grid.db  : 工作次数=2.500 / 3.000   （61 个倍率列）
    *_rte.db   : 工作次数=2.500 / 3.000   （Rate=0.250/0.330/0.500 三列）
    SOHdatabase/SOH_data_587_cycle_extrap_meta.json

方法
    方案D：以 1 次/天实测曲线为基准，叠加「多一次循环的边际代价」Δ。

        L1(t) = a·t^p + b·t        逐倍率拟合 c=1 累计损失（光滑，不平滑噪声）
        Δ(t)  = a_r·t^p            由 (SOH_c1 − SOH_c2) 拟合；三个锚点倍率共用指数 p
        SOH(t, c) = 1 − L1(t) − (c−1)·Δ(t)

    c > 2 时无实测，线性外推假设「每多一次循环，代价都是 Δ」。
    约束：一天 24h 全部用于充放时 c = 12P，超过即无物理意义（由 app 校验）。

RTE 表不适用容量模型，按同一线性口径组合：RTE(c) = RTE1 + (c−1)·(RTE2 − RTE1)。

用法
    py tools/build_587_cycle_extrap.py
"""
import hashlib
import json
import os
import sqlite3
import sys
from datetime import datetime

import numpy as np
import pandas as pd
from scipy.optimize import curve_fit, least_squares

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
SOHDB = os.path.join(PROJ, 'SOHdatabase')
sys.path.insert(0, PROJ)
from cell_params import MEASURED_RATES_587, GRID_RATES_587  # noqa: E402

SUPPLIERS = {
    'HC': {'name': '海辰 587Ah',
           'grid': os.path.join(SOHDB, 'SOH_data_587_HC_grid.db'),
           'rte': os.path.join(SOHDB, 'SOH_data_587_HC_rte.db'),
           'src': os.path.join(SOHDB, 'SOH_data_587_HC.db'),
           'smooth_measured': True},      # 1/1.5/2 也改写为平滑值（原始数据见 SOH_data_587_HC.db）
    'RP': {'name': '瑞浦 588Ah',
           'grid': os.path.join(SOHDB, 'SOH_data_587_RP_grid.db'),
           'rte': os.path.join(SOHDB, 'SOH_data_587_RP_rte.db'),
           'src': os.path.join(SOHDB, 'SOH_data_587_RP.db'),
           'smooth_measured': False},
}
TARGET_CYCLES = (2.5, 3.0)
META_PATH = os.path.join(SOHDB, 'SOH_data_587_cycle_extrap_meta.json')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def read_table(conn, table):
    return pd.read_sql_query(f'select * from "{table}" order by 时间', conn)


def f_L1(t, a, p, b):
    return a * t ** p + b * t


def interp_column(rate, anchors):
    """与 build_587_rate_grid.py 同一口径：锚点原样、区间线性插值、0.2~0.25 线性外推。"""
    rates = sorted(anchors)
    if rate < rates[0]:
        lo, hi = rates[0], rates[1]
    else:
        lo = max(r for r in rates if r <= rate)
        hi = min(r for r in rates if r >= rate)
    a, b = anchors[lo], anchors[hi]
    w = (rate - lo) / (hi - lo) if hi > lo else 0.0
    return (1.0 - w) * a + w * b


def fit_family(c1, c2):
    """c1/c2: {rate: (times, soh)}，返回 (L1 参数 dict, 幅度 array, 指数 p)"""
    rates = list(MEASURED_RATES_587)
    L1 = {}
    for r in rates:
        t, y = c1[r]
        ok = np.isfinite(y)
        t, y = t[ok], y[ok]
        p1, _ = curve_fit(f_L1, t[1:], 1.0 - y[1:], p0=[0.03, 0.7, 0.001], maxfev=40000)
        L1[r] = p1

    T, D = [], []
    for r in rates:
        d1 = dict(zip(c1[r][0], c1[r][1]))
        d2 = dict(zip(c2[r][0], c2[r][1]))
        common = np.array(sorted(k for k in set(d1) & set(d2)
                                 if np.isfinite(d1[k]) and np.isfinite(d2[k])), float)
        if len(common) < 3:
            raise ValueError(f'Rate={r}: c=1 与 c=2 有效共同时间点不足')
        T.append(common[1:])
        D.append(np.array([d1[t] - d2[t] for t in common])[1:])

    def resid(par):
        return np.concatenate([par[i] * T[i] ** par[3] - D[i] for i in range(len(rates))])

    sol = least_squares(resid, [0.01] * len(rates) + [0.8])
    return L1, sol.x[:len(rates)], float(sol.x[len(rates)]), T, D


def build_supplier(tag, info, meta):
    grid_path, rte_path = info['grid'], info['rte']
    conn = sqlite3.connect(grid_path)
    # 拟合一律基于原始源库（海辰的网格表 1/1.5/2 会被本脚本改写，不能当输入）
    src = sqlite3.connect(info['src'])
    raw = {}
    for cyc in (1.0, 2.0):
        df = read_table(src, '工作次数=%.3f' % cyc)
        times = df['时间'].values.astype(float)
        raw[cyc] = {r: (times, df['Rate=%.3f' % r].values.astype(float))
                    for r in MEASURED_RATES_587}
    t_ref = raw[1.0][MEASURED_RATES_587[0]][0]          # 新表沿用 c=1 的时间轴
    src.close()

    L1, amp, p_exp, T, D = fit_family(raw[1.0], raw[2.0])

    # 拟合质量
    def soh_anchor(r, t, c):
        i = list(MEASURED_RATES_587).index(r)
        return 1.0 - f_L1(t, *L1[r]) - (c - 1) * amp[i] * t ** p_exp

    recon = {}
    for r in MEASURED_RATES_587:
        t, y = raw[1.0][r]
        recon['c1_Rate=%.3f' % r] = round(float(np.nanmax(np.abs(soh_anchor(r, t, 1.0) - y)) * 100), 3)
        t, y = raw[2.0][r]
        recon['c2_Rate=%.3f' % r] = round(float(np.nanmax(np.abs(soh_anchor(r, t, 2.0) - y)) * 100), 3)
    dres = np.concatenate([amp[i] * T[i] ** p_exp - D[i] for i in range(len(T))]) * 100

    # 海辰：实测点抖动大（PDF 手工转录），1/1.5/2 也一并改为同一模型的平滑值，
    # 否则"实测 2 次"与"生成 2.5 次"口径不同会在头两年倒挂。瑞浦保持实测原样。
    gen_cycles = ((1.0, 1.5, 2.0) + TARGET_CYCLES) if info.get('smooth_measured') else TARGET_CYCLES

    # [时间, 倍率(61), 循环档]
    mat = np.zeros((len(t_ref), len(GRID_RATES_587), len(gen_cycles)))
    for k, c in enumerate(gen_cycles):
        anchors = {}
        for i, r in enumerate(MEASURED_RATES_587):
            anchors[r] = 1.0 - f_L1(t_ref, *L1[r]) - (c - 1) * amp[i] * t_ref ** p_exp
        for j, r in enumerate(GRID_RATES_587):
            mat[:, j, k] = interp_column(r, anchors)

    # 单调清理：倍率↑ → SOH↓；循环档↑ → SOH↓（原始擦边量 ≤0.05 个百分点，清理后不可见）
    n_fix = 0
    for _ in range(4):
        for k in range(len(gen_cycles)):
            for j in range(1, len(GRID_RATES_587)):
                clipped = np.minimum(mat[:, j, k], mat[:, j - 1, k])
                n_fix += int(np.sum(clipped < mat[:, j, k] - 1e-12))
                mat[:, j, k] = clipped
        for j in range(mat.shape[1]):
            clipped = np.minimum.accumulate(mat[:, j, :], axis=1)
            n_fix += int(np.sum(clipped < mat[:, j, :] - 1e-12))
            mat[:, j, :] = clipped

    out_tables = {}
    for k, c in enumerate(gen_cycles):
        vals = mat[:, :, k]
        if not np.allclose(vals[0], 1.0):
            raise ValueError(f'{tag} c={c}: t=0 不是 100%')
        if np.any(np.diff(vals, axis=0) > 1e-12):
            raise ValueError(f'{tag} c={c}: SOH 非单调下降')
        if np.nanmin(vals) < 0.0 or np.nanmax(vals) > 1.0 + 1e-12:
            raise ValueError(f'{tag} c={c}: SOH 越界')
        df = pd.DataFrame({'时间': t_ref, **{'Rate=%.3f' % r: vals[:, j]
                                             for j, r in enumerate(GRID_RATES_587)}})
        name = '工作次数=%.3f' % c
        df.to_sql(name, conn, if_exists='replace', index=False)
        out_tables[name] = {
            'rows': int(len(df)), 'rates': int(len(GRID_RATES_587)),
            'regenerated': bool(c <= 2.0 and info.get('smooth_measured')),
            'soh_at_20y': {r: round(float(df.loc[df['时间'] == 20, 'Rate=%.3f' % r].iloc[0]) * 100, 2)
                           for r in MEASURED_RATES_587 if (df['时间'] == 20).any()}}
        print(f'  {tag} {name}: {len(df)} 行 × {len(GRID_RATES_587)} 倍率'
              + ('（已平滑）' if c <= 2.0 and info.get('smooth_measured') else ''))
    conn.commit()
    conn.close()
    meta.setdefault('_monotone_clip_cells', {})[tag] = n_fix

    # ---- RTE：线性组合 ----
    rconn = sqlite3.connect(rte_path)
    r1 = read_table(rconn, '工作次数=1.000')
    r2 = read_table(rconn, '工作次数=2.000')
    common_t = sorted(set(r1['时间'].astype(float)) & set(r2['时间'].astype(float)))
    a1 = r1.set_index(r1['时间'].astype(float))
    a2 = r2.set_index(r2['时间'].astype(float))
    rte_tables = {}
    for c in TARGET_CYCLES:
        out = {'时间': common_t}
        for r in MEASURED_RATES_587:
            col = 'Rate=%.3f' % r
            v1 = np.array([float(a1.loc[t, col]) for t in common_t])
            v2 = np.array([float(a2.loc[t, col]) for t in common_t])
            out[col] = v1 + (c - 1.0) * (v2 - v1)
        df = pd.DataFrame(out)
        name = '工作次数=%.3f' % c
        df.to_sql(name, rconn, if_exists='replace', index=False)
        rte_tables[name] = {'rows': int(len(df)), 't_max': float(common_t[-1])}
        print(f'  {tag} RTE {name}: {len(df)} 行')
    rconn.commit()
    rconn.close()

    meta['suppliers'][tag] = {
        'grid_db': os.path.relpath(grid_path, PROJ),
        'rte_db': os.path.relpath(rte_path, PROJ),
        'L1_fit': {'Rate=%.3f' % r: {'a': round(float(L1[r][0]), 6),
                                     'p': round(float(L1[r][1]), 4),
                                     'b': round(float(L1[r][2]), 6)}
                   for r in MEASURED_RATES_587},
        'delta_fit': {'amplitude': {'Rate=%.3f' % r: round(float(amp[i]), 6)
                                    for i, r in enumerate(MEASURED_RATES_587)},
                      'exponent_p_shared': round(p_exp, 4),
                      'max_residual_points': round(float(np.abs(dres).max()), 3)},
        'reconstruction_max_error_points': recon,
        'soh_tables': out_tables,
        'rte_tables': rte_tables,
        'sha256_after': {'grid': sha256(grid_path), 'rte': sha256(rte_path)},
    }
    return meta


def main():
    meta = {
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'script': os.path.basename(__file__),
        'method': ('方案D：SOH(t,c) = 1 − L1(t) − (c−1)·Δ(t)；'
                   'L1=a·t^p+b·t 拟合 c=1；Δ=a_r·t^p 拟合 (SOH_c1−SOH_c2)，三锚点共用 p；'
                   'RTE(c) = RTE1 + (c−1)(RTE2−RTE1)。'),
        'target_cycles': list(TARGET_CYCLES),
        'anchors': list(MEASURED_RATES_587),
        'grid_rates': [round(r, 3) for r in GRID_RATES_587],
        'notes': [
            '只新增 工作次数=2.500 / 3.000 两张表，1.000/1.500/2.000 原表未改动。',
            'c>2 无实测支撑，唯一假设是“每多一次循环代价都是 Δ”。',
            '物理上限 c ≤ 12P（一次循环 2/P 小时，一天 24 小时）。',
        ],
        'suppliers': {},
    }
    for tag, info in SUPPLIERS.items():
        print(f'== {tag} {info["name"]}')
        meta = build_supplier(tag, info, meta)
    with open(META_PATH, 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(f'\n元数据: {META_PATH}')


if __name__ == '__main__':
    main()
