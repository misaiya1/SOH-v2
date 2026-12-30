# -*- coding: utf-8 -*-
"""
生成 314 超配（cell_type = '314_nonLi_pro'）的倍率网格循环库。

输入（只读，不改动）
    SOHdatabase/source/01_技术协议_工况寿命表_长表_ZQ.xlsx   Sheet2
        9 个工况：0.25 / 0.33 / 0.5P × 1 / 1.5 / 2 次/天，年 0~25，
        SOH 与 RTE 各一列。SOH 是"当前容量/额定容量"（额定 = 314Ah），
        年 0 = 328/314 = 1.0446，不是 1.0。
        用 Sheet2 而不是 Sheet1：Sheet1 把 >100% 的部分截成 100%，
        年 0、年 1 出现平台，会吃掉首年衰减（2026-11-13 定）。

输出
    SOHdatabase/SOH_data_314pro_grid.db
        工作次数=1.000 / 1.500 / 2.000   原表 9 条曲线
        工作次数=2.500 / 3.000           方案D 外推（见下）
        倍率列 Rate=0.100 ~ 0.500，步长 0.005，共 81 列
    SOHdatabase/SOH_data_314pro_grid_meta.json

倍率口径（与 build_587_rate_grid.py 相同）
    0.25 / 0.33 / 0.5     原样复制（协议表给定，逐点不变）
    0.25 < rate < 0.5     相邻锚点线性插值
    0.10 <= rate < 0.25   用 0.25 与 0.33 两点连线线性外推
    相邻锚点任一缺值时      该点留空（app.py 插值前会剔除空值）

每天循环次数口径（与 build_587_cycle_extrap.py 相同，方案D）
    SOH(t,c) = 1 - L1(t) - (c-1)·Δ(t)
    L1(t) = a·t^p + b·t         逐倍率拟合 c=1 的累计损失
    Δ(t)  = a_r·t^p             由 (SOH_c1 - SOH_c2) 拟合，三锚点共用指数 p
    c > 2 无实测，唯一假设是"每多一次循环，代价都是 Δ"。

注意
    1. 1/1.5/2 三档全部保留协议表原值，不做平滑（方案D 只用于生成 2.5/3）。
    2. 2 次/天在协议表里只到第 17~18 年，2.5/3 的口径照 587 的做法：
       生成表沿用 1 次/天的时间轴（0~25 年），超出实测段的 Δ 由幂律延伸。
    3. 0.25P × 3 次/天 正好 24 小时、零静置，按用户决定予以保留（不做拦截）。
    4. 参考温度与阿伦尼乌斯参数不在本脚本内，见 cell_params.py。

用法
    py tools/build_314pro_grid.py
"""
import hashlib
import json
import os
import re
import sqlite3
import sys
from datetime import datetime

import numpy as np
import pandas as pd
import openpyxl
from scipy.optimize import curve_fit, least_squares

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
SOHDB = os.path.join(PROJ, 'SOHdatabase')

SRC_XLSX = os.path.join(SOHDB, 'source', '01_技术协议_工况寿命表_长表_ZQ.xlsx')
SHEET = 'Sheet2'
OUT_DB = os.path.join(SOHDB, 'SOH_data_314pro_grid.db')
OUT_RTE = os.path.join(SOHDB, 'SOH_data_314pro_rte.db')
META_PATH = os.path.join(SOHDB, 'SOH_data_314pro_grid_meta.json')

MEASURED_RATES = (0.25, 0.33, 0.5)
MEASURED_CYCLES = (1.0, 1.5, 2.0)
TARGET_CYCLES = (2.5, 3.0)
GRID_RANGE = (0.10, 0.50)
GRID_STEP = 0.005
GRID_RATES = [round(GRID_RANGE[0] + GRID_STEP * i, 3)
              for i in range(round((GRID_RANGE[1] - GRID_RANGE[0]) / GRID_STEP) + 1)]

# 协议表 Sheet2 的行号不写死（见 read_source）：工况名在"充放电倍率"行，
# 年份在"年限"行下面连续 26 行。


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def read_source(path):
    """返回 {(rateP, cycles): (years ndarray, soh ndarray, rte ndarray)}

    版式不写死行号：标题行删掉/增加都会整体上移下移，按"年限""充放电倍率"
    两个表头定位，兼容 2026-11-13 前后的两种排法。
    """
    ws = openpyxl.load_workbook(path, data_only=True)[SHEET]
    header_row = name_row = year_col = None
    for r in range(1, 15):
        for c in range(1, ws.max_column + 1):
            v = str(ws.cell(row=r, column=c).value or '').strip()
            if v == '年限' and header_row is None:
                header_row, year_col = r, c
            elif v == '充放电倍率' and name_row is None:
                name_row = r
    if header_row is None or year_col is None:
        raise ValueError('找不到"年限"表头')
    if name_row is None:
        raise ValueError('找不到"充放电倍率"行')

    first_soh = year_col + 1
    out = {}
    for k in range(9):
        col = first_soh + 2 * k
        name = ws.cell(row=name_row, column=col).value
        m = re.search(r'([\d.]+)\s*P.*?([\d.]+)\s*次', str(name))
        if not m:
            raise ValueError(f'无法解析工况名: {name!r}')
        rate, cyc = float(m.group(1)), float(m.group(2))
        years, soh, rte = [], [], []
        for r in range(header_row + 1, header_row + 27):
            y = ws.cell(row=r, column=year_col).value
            s = ws.cell(row=r, column=col).value
            e = ws.cell(row=r, column=col + 1).value
            if y is None:
                continue
            years.append(int(y))
            soh.append(float(s) if s is not None else np.nan)
            rte.append(float(e) if e is not None else np.nan)
        out[(rate, cyc)] = (np.array(years, float), np.array(soh, float), np.array(rte, float))
        print(f'  {rate:g}P / {cyc:g} 次/天: {len(years)} 行, '
              f'年 {years[0]}~{years[-1]}, 末年 SOH={soh[-1]:.4f}')
    missing = [(r, c) for r in MEASURED_RATES for c in MEASURED_CYCLES if (r, c) not in out]
    if missing:
        raise ValueError(f'缺少工况: {missing}')
    return out


def interp_column(rate, anchors):
    """按倍率插值/外推一条曲线；anchors = {rate: np.array}。返回 (values, kind)。"""
    for a, vals in anchors.items():
        if abs(rate - a) < 1e-9:
            return vals.copy(), 'anchor'

    rates = sorted(anchors)
    if rate < rates[0]:
        lo, hi = rates[0], rates[1]
        kind = 'extrap'
    else:
        lo = max(r for r in rates if r <= rate)
        hi = min(r for r in rates if r >= rate)
        kind = 'interp'

    a, b = anchors[lo], anchors[hi]
    w = (rate - lo) / (hi - lo)
    mask = np.isfinite(a) & np.isfinite(b)
    out = np.full(len(a), np.nan, dtype=float)
    out[mask] = (1.0 - w) * a[mask] + w * b[mask]
    return out, kind


def check_series(vals, table, rate):
    finite = np.isfinite(vals)
    if finite.sum() < 2:
        raise ValueError(f'{table} Rate={rate:.3f}: 有效点不足')
    first_nan = int(np.argmax(~finite)) if (~finite).any() else len(vals)
    if not (finite[:first_nan].all() and (~finite[first_nan:]).all()):
        raise ValueError(f'{table} Rate={rate:.3f}: 年数网格中间有空洞')
    if np.any(np.diff(vals[:first_nan]) > 1e-9):
        raise ValueError(f'{table} Rate={rate:.3f}: SOH 非单调下降')
    # 314 超配的库按 Sheet2 存"当前容量/额定容量"，年 0 = 328/314 = 1.0446，上限放到 1.05
    if np.nanmax(vals) > 1.05 + 1e-9 or np.nanmin(vals) < 0.0:
        raise ValueError(f'{table} Rate={rate:.3f}: SOH 越界 [0, 1.05]')


def leave_middle_out(anchors):
    """用 0.25 与 0.5 推 0.33，返回误差（百分点）统计。"""
    if not all(r in anchors for r in MEASURED_RATES):
        return None
    a, b, c = anchors[0.25], anchors[0.33], anchors[0.5]
    w = (0.33 - 0.25) / (0.5 - 0.25)
    mask = np.isfinite(a) & np.isfinite(b) & np.isfinite(c)
    if not mask.any():
        return None
    err = np.abs((1.0 - w) * a[mask] + w * c[mask] - b[mask]) * 100
    return {'mean_points': round(float(err.mean()), 4),
            'max_points': round(float(err.max()), 4),
            'n_points': int(mask.sum())}


# ---------------- 方案D ----------------

def f_L1(t, a, p, b):
    return a * t ** p + b * t


def fit_delta(t, delta):
    """对 (SOH_c1 − SOH_c2) 拟合 a·t^p，用于把边际代价延伸到实测段之后。"""
    ok = np.isfinite(delta) & (t >= 1.0)
    if ok.sum() < 3:
        raise ValueError('边际代价有效点不足，无法延伸')
    p, _ = curve_fit(lambda x, a, pp: a * x ** pp, t[ok], delta[ok],
                     p0=[0.01, 0.8], maxfev=40000)
    return float(p[0]), float(p[1])


def main():
    print(f'源文件: {SRC_XLSX}')
    if not os.path.exists(SRC_XLSX):
        raise SystemExit('源文件不存在，请先把 01_技术协议_工况寿命表_长表_ZQ.xlsx 放到 SOHdatabase/source/')
    src = read_source(SRC_XLSX)

    # 1) 基础表 1 / 1.5 / 2 次/天
    base = {}          # cycles -> {rate: (years, soh)}
    for c in MEASURED_CYCLES:
        base[c] = {r: (src[(r, c)][0], src[(r, c)][1]) for r in MEASURED_RATES}
    t_axis = base[1.0][MEASURED_RATES[0]][0]          # 1 次/天的时间轴（0~25）

    # 2) 方案D：Δ(t) = SOH(1 次) − SOH(2 次)，逐倍率；超出实测段用 a·t^p 延伸
    delta_fit = {}
    delta_curves = {}
    for r in MEASURED_RATES:
        y1, y2 = base[1.0][r][1], base[2.0][r][1]
        d = y1 - y2                       # 共同年份内是实测差值，之后是 NaN
        a, p = fit_delta(t_axis, d)
        d_ext = d.copy()
        tail = ~np.isfinite(d_ext)
        d_ext[tail] = a * t_axis[tail] ** p
        delta_curves[r] = d_ext
        delta_fit['Rate=%.3f' % r] = {
            'a': round(a, 6), 'p': round(p, 4),
            'measured_until_year': int(np.nanmax(t_axis[np.isfinite(d)])),
            'delta_at_measured_end_pp': round(float(d[np.isfinite(d)][-1]) * 100, 3),
            'delta_at_year25_pp': round(float(d_ext[-1]) * 100, 3),
        }

    # 2.5 / 3 次/天：SOH = SOH(1 次) − (c−1)·Δ
    tables = {}
    for c in MEASURED_CYCLES:
        tables[c] = {r: base[c][r][1] for r in MEASURED_RATES}
    for c in TARGET_CYCLES:
        tables[c] = {r: base[1.0][r][1] - (c - 1.0) * delta_curves[r]
                     for r in MEASURED_RATES}

    # 线性假设自校验：用 1/2 次推 1.5 次，与实际 1.5 次的偏差
    c15_check = {}
    for r in MEASURED_RATES:
        y15 = base[1.5][r][1]
        pred = base[1.0][r][1] - 0.5 * (base[1.0][r][1] - base[2.0][r][1])
        ok = np.isfinite(y15) & np.isfinite(pred)
        c15_check['Rate=%.3f' % r] = {
            'mean_pp': round(float(np.mean(np.abs(pred[ok] - y15[ok])) * 100), 3),
            'max_pp': round(float(np.max(np.abs(pred[ok] - y15[ok])) * 100), 3),
            'signed_max_pp': round(float(np.max((pred[ok] - y15[ok]) * 100)), 3),
            'n_years': int(ok.sum()),
        }

    if os.path.exists(OUT_DB):
        os.remove(OUT_DB)
    conn = sqlite3.connect(OUT_DB)

    meta_tables = {}
    for c in MEASURED_CYCLES + TARGET_CYCLES:
        anchors = tables[c]
        cols, kinds = {}, {}
        for r in GRID_RATES:
            vals, kind = interp_column(r, anchors)
            check_series(vals, '工作次数=%.3f' % c, r)
            cols['Rate=%.3f' % r] = vals
            kinds[round(r, 3)] = kind
            if kind == 'anchor':
                if not np.array_equal(vals, anchors[r], equal_nan=True):
                    raise ValueError(f'工作次数={c:.3f} Rate={r:.3f}: 锚点列与源数据不一致')

        # 循环档之间必须单调：次数越多 SOH 越低
        for j, r in enumerate(GRID_RATES):
            for prev_c in [cc for cc in meta_tables if cc < c]:
                prev = meta_tables[prev_c]['_vals'][j]
                cur = cols['Rate=%.3f' % r]
                n = min(len(prev), len(cur))
                if np.any(cur[:n] > prev[:n] + 1e-9):
                    raise ValueError(f'Rate={r:.3f}: 每天 {c:g} 次的 SOH 高于 {prev_c:g} 次')

        name = '工作次数=%.3f' % c
        df = pd.DataFrame({'时间': t_axis, **cols})
        df.to_sql(name, conn, if_exists='replace', index=False)
        meta_tables[c] = {
            '_vals': [cols['Rate=%.3f' % r] for r in GRID_RATES],
            'rows': int(len(df)),
            'rate_kinds': {
                'anchor': sorted([r for r, k in kinds.items() if k == 'anchor']),
                'interp_count': sum(1 for k in kinds.values() if k == 'interp'),
                'extrap_count': sum(1 for k in kinds.values() if k == 'extrap'),
            },
            'leave_middle_out': leave_middle_out(anchors),
            'generated_by_model': c in TARGET_CYCLES,
            'soh_at_year25': {r: (round(float(v[25]) * 100, 2) if len(v) > 25 and np.isfinite(v[25])
                                  else None)
                              for r, v in tables[c].items()},
        }
        print(f'  {name}: {len(df)} 行 × {len(GRID_RATES)} 倍率'
              + ('（方案D生成）' if c in TARGET_CYCLES else '') +
              f', 留中间误差 {meta_tables[c]["leave_middle_out"]}')

    conn.commit()
    conn.close()

    # ---- RTE 库（结构同 587：工作次数 × Rate=0.250/0.330/0.500）----
    rte_tables_meta = {}
    rte_src = {c: {r: src[(r, c)][2].copy() for r in MEASURED_RATES} for c in MEASURED_CYCLES}
    if os.path.exists(OUT_RTE):
        os.remove(OUT_RTE)
    rconn = sqlite3.connect(OUT_RTE)
    for c in MEASURED_CYCLES:
        df = pd.DataFrame({'时间': t_axis,
                           **{'Rate=%.3f' % r: rte_src[c][r] for r in MEASURED_RATES}})
        df.to_sql('工作次数=%.3f' % c, rconn, if_exists='replace', index=False)
        rte_tables_meta[c] = {'rows': int(np.isfinite(rte_src[c][MEASURED_RATES[0]]).sum()),
                              'generated_by_model': False}
        print(f'  RTE 工作次数={c:.3f}: {rte_tables_meta[c]["rows"]} 行 × 3 倍率')

    # 2.5/3：RTE(c) = RTE(1次) + (c−1)·(RTE(2次) − RTE(1次))，与 587 同口径
    r1, r2 = rte_src[1.0], rte_src[2.0]
    common = np.ones(len(t_axis), dtype=bool)
    for r in MEASURED_RATES:
        common &= np.isfinite(r1[r]) & np.isfinite(r2[r])
    common_t = t_axis[common]
    for c in TARGET_CYCLES:
        cols = {}
        for r in MEASURED_RATES:
            v1, v2 = r1[r][common], r2[r][common]
            cols['Rate=%.3f' % r] = v1 + (c - 1.0) * (v2 - v1)
            if np.any(np.diff(cols['Rate=%.3f' % r]) > 1e-12):
                raise ValueError(f'RTE 工作次数={c:g} Rate={r:.3f}: 非单调下降')
        df = pd.DataFrame({'时间': common_t, **cols})
        df.to_sql('工作次数=%.3f' % c, rconn, if_exists='replace', index=False)
        rte_tables_meta[c] = {'rows': int(len(df)), 'generated_by_model': True}
        print(f'  RTE 工作次数={c:.3f}: {len(df)} 行 × 3 倍率（线性组合）')
    rconn.commit()
    rconn.close()

    # _vals 只用于跨循环档的单调校验，写元数据前清掉
    for v in meta_tables.values():
        v.pop('_vals', None)

    meta = {
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'script': os.path.basename(__file__),
        'source': {
            'path': os.path.relpath(SRC_XLSX, PROJ),
            'sheet': SHEET,
            'sha256': sha256(SRC_XLSX),
        },
        'grid': {'lo': GRID_RANGE[0], 'hi': GRID_RANGE[1],
                 'step': GRID_STEP, 'n_rates': len(GRID_RATES)},
        'anchors': list(MEASURED_RATES),
        'measured_cycles': list(MEASURED_CYCLES),
        'target_cycles': list(TARGET_CYCLES),
        'method': {
            'rate': ('0.25/0.33/0.5 原样复制；0.25~0.5 相邻锚点线性插值；'
                     '0.10~0.25 用 0.25→0.33 斜率线性外推；相邻锚点缺值时留空。'),
            'cycles': ('1/1.5/2 用协议表原值；2.5/3 用方案D：'
                       'Δ(t)=SOH(1次)−SOH(2次) 取实测差值，实测段之后按 Δ=a·t^p 延伸，'
                       'SOH(c)=SOH(1次)−(c−1)·Δ。1/1.5/2 未经任何平滑。'),
        },
        'delta': delta_fit,
        'linear_in_c_check': c15_check,
        'tables': {('工作次数=%.3f' % c): v for c, v in meta_tables.items()},
        'rte_db': {'path': os.path.relpath(OUT_RTE, PROJ), 'sha256': sha256(OUT_RTE),
                   'tables': {('工作次数=%.3f' % c): v for c, v in rte_tables_meta.items()}},
        'notes': [
            '1/1.5/2 全部保留协议表原值，未做平滑。',
            '2 次/天在协议表里只到第 17~18 年；2.5/3 沿用 1 次/天的时间轴，'
            '超出实测段的 Δ 由幂律延伸（与 587 的做法一致）。',
            '0.25P × 3 次/天 正好 24 小时、零静置，按用户决定保留。',
            'RTE 未入库：314Pro 仍用 app.py 里的傅里叶模型，锚点与协议表一致。',
        ],
        'sha256': sha256(OUT_DB),
    }
    with open(META_PATH, 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    print(f'\n输出: {OUT_DB}')
    print(f'元数据: {META_PATH}')
    print('线性假设自校验（用 1/2 次推 1.5 次，与协议表实际 1.5 次的偏差）:')
    for k, v in c15_check.items():
        print(f'  {k}: 平均 {v["mean_pp"]} 个百分点, 最大 {v["max_pp"]}, 带符号最大 {v["signed_max_pp"]}')
    print('边际代价 Δ 的延伸:')
    for k, v in delta_fit.items():
        print(f'  {k}: 实测到第 {v["measured_until_year"]} 年, '
              f'Δ={v["delta_at_measured_end_pp"]} → 第 25 年 {v["delta_at_year25_pp"]} 个百分点')


if __name__ == '__main__':
    main()
