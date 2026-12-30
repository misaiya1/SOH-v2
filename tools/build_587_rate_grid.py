# -*- coding: utf-8 -*-
"""
生成 587 海辰/瑞浦的倍率网格循环库（0.200 ~ 0.500，步长 0.005）。

输入（只读，不改动）:
    SOHdatabase/SOH_data_587_HC.db
    SOHdatabase/SOH_data_587_RP.db

输出:
    SOHdatabase/SOH_data_587_HC_grid.db
    SOHdatabase/SOH_data_587_RP_grid.db
    SOHdatabase/SOH_data_587_grid_meta.json   （方法、校验结果、sha256）

插值规则（逐时间点、逐"工作次数"表独立处理）:
    0.25 / 0.33 / 0.5      原样复制（供应商给定曲线，逐点不变）
    0.25 < rate < 0.5      相邻两条锚点曲线线性插值
    0.200 <= rate < 0.25   用 0.25 与 0.33 两点连线线性外推
    相邻锚点任一缺值时       该点留空（app.py 插值前会剔除空值）

为什么用线性:
    只有 3 个倍率锚点。用 0.25+0.5 推 0.33 的"留中间"误差为
    海辰 ≤0.45、瑞浦 ≤0.20 个百分点，线性是最中性、可审计的选择。

注意:
    海辰的 1.5 次/天表在源库里本身就是 1、2 次/天的逐点平均（见 build_cycle_db.py），
    本次不改这一点；app.py 会把海辰 1.5 次/天标注为"插值（1/2次/天平均）"。
"""
import hashlib
import json
import os
import sqlite3
import sys
from datetime import datetime

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
SOHDB = os.path.join(PROJ, 'SOHdatabase')

sys.path.insert(0, PROJ)
from cell_params import (GRID_RANGE_587, GRID_RATES_587,  # noqa: E402
                         MEASURED_RATES_587)

SOURCES = {
    'HC': os.path.join(SOHDB, 'SOH_data_587_HC.db'),
    'RP': os.path.join(SOHDB, 'SOH_data_587_RP.db'),
}
OUTPUTS = {
    'HC': os.path.join(SOHDB, 'SOH_data_587_HC_grid.db'),
    'RP': os.path.join(SOHDB, 'SOH_data_587_RP_grid.db'),
}
META_PATH = os.path.join(SOHDB, 'SOH_data_587_grid_meta.json')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def read_table(conn, table):
    df = pd.read_sql_query(f'select * from "{table}" order by 时间', conn)
    return df


def interp_column(rate, anchors):
    """按倍率插值/外推一条曲线；anchors = {rate: np.array}。

    返回 (values, kind)，kind 为 anchor / interp / extrap。
    """
    for a, vals in anchors.items():
        if abs(rate - a) < 1e-9:
            return vals.copy(), 'anchor'

    rates = sorted(anchors)
    if rate < rates[0]:
        lo, hi = rates[0], rates[1]          # 0.2~0.25: 0.25→0.33 斜率外推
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


def leave_middle_out(anchors):
    """用 0.25 与 0.5 推 0.33，返回误差（百分点）统计。"""
    if not all(r in anchors for r in (0.25, 0.33, 0.5)):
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


def check_series(vals, table, rate):
    finite = np.isfinite(vals)
    if finite.sum() < 2:
        raise ValueError(f'{table} Rate={rate:.3f}: 有效点不足')
    # 只允许末尾缺数据
    first_nan = int(np.argmax(~finite)) if (~finite).any() else len(vals)
    if not (finite[:first_nan].all() and (~finite[first_nan:]).all()):
        raise ValueError(f'{table} Rate={rate:.3f}: 年数网格中间有空洞')
    if np.any(np.diff(vals[:first_nan]) > 1e-9):
        raise ValueError(f'{table} Rate={rate:.3f}: SOH 非单调下降')
    if np.nanmax(vals) > 1.0 + 1e-9 or np.nanmin(vals) < 0.0:
        raise ValueError(f'{table} Rate={rate:.3f}: SOH 越界 [0,1]')


def build_one(name, src_path, out_path):
    src = sqlite3.connect(src_path)
    tables = [r[0] for r in src.execute(
        "select name from sqlite_master where type='table'") if r[0] != 'sqlite_sequence']
    tables.sort(key=lambda t: float(t.split('=')[1]))

    if os.path.exists(out_path):
        os.remove(out_path)
    out = sqlite3.connect(out_path)

    validation = {}
    anchors_ok = True
    for table in tables:
        df = read_table(src, table)
        times = df['时间'].values.astype(float)
        anchors = {}
        for r in MEASURED_RATES_587:
            col = f'Rate={r:.3f}'
            if col not in df.columns:
                raise ValueError(f'{src_path} {table}: 缺少锚点列 {col}')
            anchors[r] = df[col].values.astype(float)

        cols = {'时间': times}
        kinds = {}
        for r in GRID_RATES_587:
            vals, kind = interp_column(r, anchors)
            check_series(vals, table, r)
            cols[f'Rate={r:.3f}'] = vals
            kinds[round(r, 3)] = kind
            if kind == 'anchor':
                # 锚点必须与原库逐点一致
                same = np.array_equal(vals, anchors[r], equal_nan=True)
                anchors_ok = anchors_ok and same
                if not same:
                    raise ValueError(f'{table} Rate={r:.3f}: 锚点列与源库不一致')

        pd.DataFrame(cols).to_sql(table, out, if_exists='replace', index=False)
        validation[table] = {
            'rows': len(times),
            'leave_middle_out': leave_middle_out(anchors),
            'anchor_columns_identical': True,
            'rate_kinds': {
                'anchor': sorted([r for r, k in kinds.items() if k == 'anchor']),
                'interp_count': sum(1 for k in kinds.values() if k == 'interp'),
                'extrap_count': sum(1 for k in kinds.values() if k == 'extrap'),
            },
        }
        print(f'  {table}: {len(times)} 行, {len(GRID_RATES_587)} 倍率列, '
              f'锚点 {validation[table]["rate_kinds"]["anchor"]}, '
              f'插值 {validation[table]["rate_kinds"]["interp_count"]}, '
              f'外推 {validation[table]["rate_kinds"]["extrap_count"]}, '
              f'留中间误差 {validation[table]["leave_middle_out"]}')

    out.commit()
    out.close()
    src.close()
    return validation, anchors_ok


def main():
    print(f'网格: {GRID_RANGE_587[0]:.3f} ~ {GRID_RANGE_587[1]:.3f}, '
          f'步长 0.005, 共 {len(GRID_RATES_587)} 个倍率')
    meta = {
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'script': os.path.basename(__file__),
        'grid': {'lo': GRID_RANGE_587[0], 'hi': GRID_RANGE_587[1],
                 'step': 0.005, 'n_rates': len(GRID_RATES_587)},
        'anchors': list(MEASURED_RATES_587),
        'method': ('逐时间点、逐"工作次数"表独立处理：0.25/0.33/0.5 原样复制；'
                   '0.25~0.5 相邻锚点线性插值；0.2~0.25 用 0.25→0.33 斜率线性外推；'
                   '相邻锚点缺值时留空。'),
        'sources': {}, 'outputs': {}, 'validation': {},
        'notes': [
            '海辰 1.5 次/天表在源库中由 1、2 次/天逐点平均得到，非实测；app.py 会据此标注。',
            '瑞浦 9 个工况（0.25/0.33/0.5P × 1/1.5/2 次/天）均为供应商给定。',
            'RTE 库未改动；app.py 查 RTE 时按最近实测倍率 0.25/0.33/0.5 取值。',
        ],
    }

    for name in ('HC', 'RP'):
        src, dst = SOURCES[name], OUTPUTS[name]
        if not os.path.exists(src):
            raise FileNotFoundError(src)
        print(f'== {name}: {os.path.basename(src)} -> {os.path.basename(dst)}')
        validation, anchors_ok = build_one(name, src, dst)
        meta['sources'][name] = {'path': os.path.relpath(src, PROJ), 'sha256': sha256(src)}
        meta['outputs'][name] = {'path': os.path.relpath(dst, PROJ), 'sha256': sha256(dst)}
        meta['validation'][name] = validation
        if not anchors_ok:
            raise RuntimeError(f'{name}: 锚点列未逐点保持一致')

    with open(META_PATH, 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(f'\n元数据: {META_PATH}')


if __name__ == '__main__':
    main()
