# -*- coding: utf-8 -*-
"""
把"Calendar Degradation"格式的日历寿命表转成 app.py 能读的 Storage_data/*.csv。

输入表结构（两家一致）：
    第 n  行: Battery Cell Name / Capacity / Initial or Shipping SOC
    第 n+2 行: Average Temperature (°C) | -10 | -5 | ...        <- 温度表头
    第 n+3 行: Month | SOH(%) | SOH(%) | ...                     <- 列名
    第 n+4 行起: 0 | 值 | 值 | ...                               <- 每月一行

输出格式（与 Storage_data 下现有文件一致）：
    列名 = "<温度>degC"，一行 = 存放 1 个月，值 = 容量保持率(0~1)

温度标签处理：
    单值（5）        -> 5
    区间（-10~0℃）   -> 取中点 -5
    注意 app.py 里解析列名的正则是 -?\\d+\\.?\\d*，带负号也能正确读出。
"""
import re

import pandas as pd


def parse_temp(label):
    """'5' -> 5.0；'-10~0℃' -> -5.0（区间取中点）"""
    s = str(label)
    nums = re.findall(r'-?\d+\.?\d*', s)
    if not nums:
        raise ValueError(f'无法解析温度列名: {label!r}')
    if '~' in s or '～' in s:
        return (float(nums[0]) + float(nums[1])) / 2
    return float(nums[0])


def convert(src, dst):
    raw = pd.read_excel(src, sheet_name='Calendar Degradation', header=None)

    # 定位温度表头行（第 1 列含 'Average Temperature'）
    hdr = None
    for i in range(min(10, len(raw))):
        if 'Average Temperature' in str(raw.iat[i, 1]):
            hdr = i
            break
    if hdr is None:
        raise ValueError(f'{src}: 找不到 Average Temperature 行')

    labels = raw.iloc[hdr, 2:].tolist()
    data = raw.iloc[hdr + 2:, 1:].apply(pd.to_numeric, errors='coerce').reset_index(drop=True)

    # 只保留有数据的温度列 + 丢掉全空月份行
    keep = [j for j in range(len(labels))
            if data.iloc[:, j + 1].notna().any()]  # +1: 第 1 列是 Month
    months = data.iloc[:, 0]
    valid = months.notna()

    cols = {}
    for j in keep:
        t = parse_temp(labels[j])
        cols[f'{t:g}degC'] = data.iloc[valid.index[valid], j + 1].values

    out = pd.DataFrame(cols)
    out.to_csv(dst, index=False, float_format='%.9g')

    print(f'{src}\n  -> {dst}')
    print(f'  温度列: {list(out.columns)}')
    print(f'  月份行数: {len(out)}（Month {int(months[valid].min())}~{int(months[valid].max())}）')
    print(f'  首行: {out.iloc[0].round(4).tolist()}')
    print(f'  末行: {out.iloc[-1].round(4).tolist()}')
    return out


JOBS = [
    (r'D:\02_Jinko\03_FlaskProject\老化测试数据\G3_587Ah\02_海辰\海辰587电芯日历寿命.xlsx',
     r'D:\02_Jinko\03_FlaskProject\flaskProject\Storage_data\海辰常规587Ah.csv'),
    (r'D:\02_Jinko\03_FlaskProject\老化测试数据\G3_587Ah\03_瑞浦\瑞浦588Ah电芯日历寿命-2026.12.9.xlsx',
     r'D:\02_Jinko\03_FlaskProject\flaskProject\Storage_data\瑞浦常规588Ah.csv'),
]

if __name__ == '__main__':
    for src, dst in JOBS:
        convert(src, dst)
        print()
