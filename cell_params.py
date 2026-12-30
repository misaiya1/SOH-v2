# -*- coding: utf-8 -*-
"""
电芯参数表
==========
按 (电芯类型, 供应商) 取一套参数，供 app.py 的 587Ah-常规电芯分支使用。

键 = (cell_type, supplier)
    cell_type : 前端下拉框 What_typecell 的值，这里只登记 '587_nonLi'
    supplier  : 前端下拉框 What_gys 的值 —— 'HC'=海辰, 'RP'=瑞浦, 'YW'=亿纬, 'JK'=晶科自研

取值规则（见 get_cell_params）：
    1. 表里登记过该组合      -> 用登记的那套（仅覆盖列出的键，其余继承 DEFAULT_CONVENTIONAL）
    2. 587 但供应商没登记    -> 用 587_GENERIC（没有 Qmin，即结果卡显示"无此产品"）
    3. 其它电芯类型（314）   -> 用 DEFAULT_CONVENTIONAL

所有默认值都等于 2026-10-25 改造前 587/314 共用分支里的硬编码值，
因此"没填的项"行为与改造前完全一致。填一个键，只影响该组合。
"""

import sqlite3

import numpy as np
import pandas as pd
from scipy.interpolate import interp1d


# ---------------------------------------------------------------------------
# 587 海辰/瑞浦：倍率网格与实测锚点
#
# 供应商只给了 0.25 / 0.33 / 0.5 P 三条曲线。为了让 0.2~0.5P 都能查询，
# tools/build_587_rate_grid.py 按倍率线性插值（0.2~0.25 用 0.25→0.33 的斜率
# 线性外推）生成 0.005 步长的网格库 *_grid.db。网格列里：
#   - 0.25 / 0.33 / 0.5          = 供应商给定曲线（原样复制）
#   - 0.25 ~ 0.5 之间的其余倍率  = 插值，非实测
#   - 0.200 ~ 0.245             = 外推，非实测（按 0.25P 与 0.33P 连线延长）
# ---------------------------------------------------------------------------
GRID_RANGE_587 = (0.2, 0.5)
GRID_STEP_587 = 0.005
GRID_RATES_587 = [round(GRID_RANGE_587[0] + GRID_STEP_587 * i, 3)
                  for i in range(round((GRID_RANGE_587[1] - GRID_RANGE_587[0])
                                       / GRID_STEP_587) + 1)]
MEASURED_RATES_587 = (0.25, 0.33, 0.5)


# ---------------------------------------------------------------------------
# 314 超配（314_nonLi_pro）：倍率网格与实测锚点
#
# 数据源 = 01_技术协议_工况寿命表_长表_ZQ.xlsx 的 Sheet2，由
# tools/build_314pro_grid.py 生成 SOH_data_314pro_grid.db。
# 协议表只有 0.25 / 0.33 / 0.5P 三条曲线，网格向低倍率外推到 0.1P：
#   0.25~0.5 相邻锚点线性插值；0.1~0.25 用 0.25→0.33 的斜率线性外推。
# 库里的 SOH 是"当前容量/314 额定"（年 0 = 328/314 = 1.0446），
# 所以 p_chao = 1.0，输出时只在 >100% 处截断。
# ---------------------------------------------------------------------------
GRID_RANGE_314PRO = (0.1, 0.5)
GRID_STEP_314PRO = 0.005
GRID_RATES_314PRO = [round(GRID_RANGE_314PRO[0] + GRID_STEP_314PRO * i, 3)
                     for i in range(round((GRID_RANGE_314PRO[1] - GRID_RANGE_314PRO[0])
                                          / GRID_STEP_314PRO) + 1)]
MEASURED_RATES_314PRO = (0.25, 0.33, 0.5)


# ---------------------------------------------------------------------------
# 系统 SOH 修正（2026-11-13 起，替代原来的"统一扣固定百分点"）
#
#   SOH_sys = (SOH_curve - 累计扣除) × 校准系数
#     累计扣除：20 年一共扣 sub_20y 个百分点，按年数均匀（第 y 年扣 y/20 × sub_20y，
#               第 20 年及以后扣满）
#     校准系数：coef，无量纲
#   三个锚点倍率给定：0.25~0.5P 之间线性插值，0.25P 以下按 0.25P、0.5P 以上按 0.5P。
# ---------------------------------------------------------------------------
SOH_CORR_587 = {
    'rates': (0.25, 0.33, 0.5),
    'sub_20y': (0.4, 0.5, 0.7),                      # 20 年累计扣除，百分点
    'coef': (97.55 / 97, 97.9 / 96, 98.1 / 96),      # 0.25P / 0.33P / 0.5P
}
SOH_CORR_314 = {
    'rates': (0.25, 0.33, 0.5),
    'sub_20y': (0.55, 0.6, 0.65),
    'coef': (98 / 97, 98 / 96, 98 / 96),
}


# ---------------------------------------------------------------------------
# 默认参数（= 改造前 app.py:523-539 / 576-578 / 585 / 606 里的硬编码值）
# ---------------------------------------------------------------------------
DEFAULT_CONVENTIONAL = {
    # ---- 产品/成组参数：只影响 Etotal（系统能量）和结果卡展示 ----
    'voltage': '2.6V-3.65V',      # 展示用电压窗口，不参与计算
    'nominal_v': 3.2,             # 单体标称电压 V，参与 Etotal = Qmin*Numcell*nominal_v/1e6*Erate*TRrate
    'num_cell': 3328,             # 系统串联电芯数
    'q_min': None,                # 供应商最低容量 Ah；None = 该供应商无此产品
    'erate': [                    # 首年倍率 -> 能量系数；按"倍率严格大于下限"从大到小匹配
        (0.33, 0.975),            # firstrate > 0.33
        (0.25, 0.98),             # 0.25 < firstrate <= 0.33
        (0.0, 0.99),              # firstrate <= 0.25
    ],

    # ---- 循环老化 ----
    'cycle_db': 'SOHdatabase/SOH_data.db',   # 循环寿命库，相对启动目录(os.getcwd())
    'ea_cycle': 23.0,             # 循环阿伦尼乌斯活化能 kJ/mol（2026-11-16 统一为 23，314 常规/587 共用）
    'tref_cycle': 27.0,           # 循环参考温度 ℃

    # ---- 存储/运输老化 ----
    'storage_csv': '亿纬常规314Ah.csv',  # Storage_data/ 下的日历老化表，列名即温度(0degC...60degC)
    'soc_cunref': 0.5,            # 存储数据对应的基准 SOC（用于按 OCV 把 SOC 修到等效时间轴）
    'ocv_csv': 'neibu_file/OCVneg.csv',  # 负极 OCV-SOC 曲线，用来算 SOC 修正倍率

    # ---- 电芯->系统 修正 ----
    'p_chao': 1.0,                # 超配系数（314_pro 现为 1.0，超配已体现在库里的 SOH 基准上）
    'soh_base': 1.0,              # 模型内部初始 SOH（曲线的第 0 年值）；314_pro 用 328/314
    'soh_corr': SOH_CORR_314,     # 系统 SOH 修正（20 年均匀扣除 + 倍率校准系数），见上方说明
    'dsoh_yz': 0.02,              # 【已停用】仅当 soh_corr=None 时生效：第 1 年起扣固定 2 个百分点
    'dsoh_yz_by_year': None,      # 【已停用】仅当 soh_corr=None 时生效：587 的按年递减扣除

    # ---- 工况点限制（None = 不限制；587 海辰/瑞浦用实测工况集 + 插值网格） ----
    'allowed_rates': None,        # 允许的倍率，超出就近吸附（平局取较大）
    'allowed_cycles': None,       # 允许的每天循环次数，同上
    'max_cycles_per_rate': None,  # 每天循环次数的物理上限 = 该值 × P（一次循环占 2/P 小时）
    'extrapolated_cycles': (),    # 库内没有实测、由方案D外推得到的每天循环次数
    'rte_db': None,               # RTE 实测库；None = 用下面的傅里叶模型
    'rte_normalize_to_base': True,   # 实测 RTE 按 rte_base 归一（方案A）：与模型路径一样减 dRTE；
                                     # 设 False 才直接输出查表原值（2026-11-16 恢复默认归一）

    # ---- 插值标注 ----
    'measured_rates': None,       # 供应商给定曲线的倍率锚点；None = 不标注插值/外推
    'grid_range': None,           # 允许的倍率范围 (lo, hi)，用于判定外推；None = 不判定
    'rte_measured_rates': None,   # RTE 查表时就近映射到的实测倍率；None = 不映射
    'synthetic_cycles': (),       # 非实测的"每天循环次数"（如海辰 1.5 次/天是 1、2 次平均）

    # ---- RTE 模型 ----
    'rte_rate': [0.125, 0.25, 0.33, 0.5, 0.67, 1.0],       # RTE 实测点：倍率
    'rte_value': [0.9681, 0.954, 0.947, 0.944, 0.93441, 0.91688],  # RTE 实测点：对应 RTE(0~1)
    'rte_min_rate': 0.25,         # 插值倍率下限，低于它按 0.25 算（避免外插失控）
    'fourier': {                  # RTE 衰减形状函数的傅里叶+多项式+交叉项系数
        'a0': -12.69,
        'a1': -0.004103, 'b1': -0.02578,
        'a2': 0.007126, 'b2': 0.003279,
        'a3': -0.001115, 'b3': -0.003325,
        'a4': -0.001178, 'b4': 0.0002223,
        'a5': 0.0006998, 'b5': 0.0003467,
        'c0': 15.59, 'c1': -7.708, 'c2': 10.01,
        'd0': -0.3425, 'd1': -1.615, 'd2': 6.071, 'd3': 1.74, 'd4': -10.04,
        'w': 16.07,
    },
    'rte_offset': (0.4018, 0.2987),   # RTE 固定损耗项 (a*rate + b)/100，即 BMS/辅电开销
    'rte_base': [                     # RTE 首点基准：(倍率, RTE)；模型路径与实测归一化（方案A）共用
        (1.00, 0.917), (0.50, 0.940), (0.33, 0.945), (0.25, 0.950), (0.00, 0.950),
    ],
}


# 587 但供应商没登记（亿纬/晶科自研）：没有 Qmin，能量显示"无此产品"，
# 但 SOH/RTE 仍按默认曲线算 —— 与改造前 587+YW/JK 的行为一致。
_587_GENERIC = dict(DEFAULT_CONVENTIONAL, q_min=None, soh_corr=SOH_CORR_587)


# ---------------------------------------------------------------------------
# 314 超配（314_nonLi_pro）：2026-11-13 起与 314 常规 / 587 走同一条查表分支。
#
# 与改造前 314Pro 分支的差别：
#   1. 循环老化改为查 SOH_data_314pro_grid.db（协议表 Sheet2 的 9 条曲线），
#      不再用单条"瑞浦314-Pro循环.xlsx"+ 每圈混日历的写法；
#   2. 参考温度 28℃ → 25℃（协议表 Sheet2 的充放电过程温度）；
#   3. 超配系数 328/317 → 1.0，超配体现在库里的 SOH 基准（年 0 = 328/314）。
# 循环活化能沿用改造前的 23 kJ/mol。
# ---------------------------------------------------------------------------
_314PRO = dict(DEFAULT_CONVENTIONAL,
    voltage='2.8V-3.6V',
    nominal_v=3.2,
    num_cell=4992,
    q_min=328,                         # 只用于 Etotal，不受超配系数影响
    p_chao=1.0,                        # 超配已在库里的 SOH 基准上（年 0 = 328/314）
    soh_base=328 / 314,                # 模型内部初始 SOH = 104.46%
    cycle_db='SOHdatabase/SOH_data_314pro_grid.db',
    ea_cycle=23.0,                     # 沿用改造前的值（协议表无温度维度）
    tref_cycle=27.0,                   # 2026-11-16 与 314 常规统一为 27℃（协议表写 25±5℃，27 在范围内）
    storage_csv='瑞浦常规314Ah.csv',
    soc_cunref=0.3,
    ocv_csv='neibu_file/OCVneg.csv',
    allowed_rates=GRID_RATES_314PRO,
    allowed_cycles=[1.0, 1.5, 2.0, 2.5, 3.0],
    max_cycles_per_rate=12.0,          # 一次完整循环 2/P 小时，一天最多 12P 次
    extrapolated_cycles=(2.5, 3.0),    # 方案D 外推，见 tools/build_314pro_grid.py
    measured_rates=MEASURED_RATES_314PRO,
    grid_range=GRID_RANGE_314PRO,
    rte_db='SOHdatabase/SOH_data_314pro_rte.db',   # 协议表 Sheet2 的 RTE 列，工具同 SOH 库
    rte_measured_rates=MEASURED_RATES_314PRO,
    rte_normalize_to_base=True,        # 2026-11-16 恢复：查表值减 dRTE 归一到 rte_base
    rte_rate=[0.125, 0.25, 0.33, 0.5, 0.67, 1.0],
    rte_value=[0.9675, 0.96, 0.9552, 0.945, 0.932, 0.914],
    fourier={
        'a0': 1.678,
        'a1': -0.003185, 'b1': -0.003831,
        'a2': 0.002263, 'b2': 0.001563,
        'a3': -0.0009628, 'b3': -0.000824,
        'a4': 0.0003673, 'b4': -7.918e-05,
        'a5': -0.0001801, 'b5': -0.0001404,
        'c0': 1.678, 'c1': -4.679, 'c2': 3.617,
        'd0': -1.837, 'd1': -0.5354, 'd2': 4.485, 'd3': 0.2359, 'd4': -3.663,
        'w': 15.65,
    },
)


# ---------------------------------------------------------------------------
# 587Ah 各供应商参数
#
# 现状（2026-10-26）：
#   两家各有自己的循环库、日历老化表、RTE 库。
#   循环曲线只覆盖 0.25 / 0.33 / 0.5 P；其余倍率由
#   tools/build_587_rate_grid.py 线性插值/外推后写入 SOHdatabase/*_grid.db。
#   海辰技术协议只给了 1 / 2 次/天，1.5 次/天由两者逐点平均得到（非实测）；
#   瑞浦 xlsx 给了 1 / 1.5 / 2 次/天共 9 个工况。
# ---------------------------------------------------------------------------
CELL_PARAMS = {
    # 海辰 587Ah（604Ah 规格）
    ('587_nonLi', 'HC'): dict(_587_GENERIC,
        q_min=604,
        storage_csv='海辰常规587Ah.csv',   # 源: 02_海辰\海辰587电芯日历寿命.xlsx -> Calendar Degradation
        soc_cunref=0.27,                   # 该表测的是 27% SOC 存放
        cycle_db='SOHdatabase/SOH_data_587_HC_grid.db',  # 由 tools/build_587_rate_grid.py 生成
        rte_db='SOHdatabase/SOH_data_587_HC_rte.db',  # 同源 PDF 的 RTE 列（仍只有 0.25/0.33/0.5P）
        dsoh_yz_by_year=(0.017, 0.014, 0.011, 0.008, 0.005),
        allowed_rates=GRID_RATES_587,
        allowed_cycles=[1.0, 1.5, 2.0, 2.5, 3.0],
        measured_rates=MEASURED_RATES_587,
        grid_range=GRID_RANGE_587,
        rte_measured_rates=MEASURED_RATES_587,
        rte_normalize_to_base=True,        # 2026-11-16 恢复：查表值减 dRTE 归一到 rte_base
        synthetic_cycles=(1.5,),           # 海辰 1.5 次/天 = 1 与 2 次/天逐点平均，非实测
        # 2.5 / 3.0 次/天：方案D 外推（L1 + (c−1)Δ），见 tools/build_587_cycle_extrap.py
        max_cycles_per_rate=12.0,          # 一天 24h 全用于充放 -> c ≤ 12P
        extrapolated_cycles=(2.5, 3.0),
    ),

    # 瑞浦 588Ah
    ('587_nonLi', 'RP'): dict(_587_GENERIC,
        q_min=588,
        storage_csv='瑞浦常规588Ah.csv',   # 源: 03_瑞浦\瑞浦588Ah电芯日历寿命-2026.12.9.xlsx -> Calendar Degradation
        soc_cunref=0.27,                   # 该表测的是 27% SOC 存放
        cycle_db='SOHdatabase/SOH_data_587_RP_grid.db',  # 由 tools/build_587_rate_grid.py 生成
        rte_db='SOHdatabase/SOH_data_587_RP_rte.db',  # 同源 xlsx 的 RTE 列（仍只有 0.25/0.33/0.5P）
        dsoh_yz_by_year=(0.017, 0.014, 0.011, 0.008, 0.005),
        allowed_rates=GRID_RATES_587,
        allowed_cycles=[1.0, 1.5, 2.0, 2.5, 3.0],
        measured_rates=MEASURED_RATES_587,
        grid_range=GRID_RANGE_587,
        rte_measured_rates=MEASURED_RATES_587,
        rte_normalize_to_base=True,        # 2026-11-16 恢复：查表值减 dRTE 归一到 rte_base
        synthetic_cycles=(),               # 瑞浦 9 个工况都是供应商给的
        # 2.5 / 3.0 次/天：方案D 外推（L1 + (c−1)Δ），见 tools/build_587_cycle_extrap.py
        max_cycles_per_rate=12.0,          # 一天 24h 全用于充放 -> c ≤ 12P
        extrapolated_cycles=(2.5, 3.0),
    ),
}


def get_cell_params(cell_type, supplier):
    """返回该 (电芯类型, 供应商) 的完整参数字典；未登记的组合走默认值。"""
    if cell_type == '587_nonLi':
        return CELL_PARAMS.get((cell_type, supplier), _587_GENERIC)
    if cell_type == '314_nonLi_pro':
        return _314PRO          # 三个供应商共用同一套协议曲线
    return DEFAULT_CONVENTIONAL


def corr_param_at(rate, cfg, key):
    """按倍率取 SOH 修正参数（key = 'sub_20y' 或 'coef'）。

    0.25~0.5P 之间线性插值；0.25P 以下按 0.25P 的值取，0.5P 以上按 0.5P 的值取
    （即两端保持常数，不外推）。np.interp 默认就是这个行为。
    """
    xs = np.asarray(cfg['rates'], dtype=float)
    ys = np.asarray(cfg[key], dtype=float)
    return float(np.interp(float(rate), xs, ys))


def pick_erate(erate_table, firstrate):
    """按"倍率严格大于下限"从大到小匹配，返回能量系数 Erate。
    例：[(0.33,0.975),(0.25,0.98),(0.0,0.99)] + firstrate=0.5 -> 0.975
    """
    for floor, value in erate_table:
        if firstrate > floor:
            return value
    return erate_table[-1][1]


def snap_value(value, allowed):
    """把数值就近吸附到允许集合；正好在中间时取较大值（结果更保守）。

    浮点数下"正好中间"可能差 1e-17，所以用 1e-9 容差再取较大值，
    避免 0.29 / 0.415 这类中点被浮点误差随机分到小的一侧。
    """
    best = min(allowed, key=lambda a: abs(a - value))
    tied = [a for a in allowed
            if abs(abs(a - value) - abs(best - value)) < 1e-9]
    return max(tied)


def snap_list(values, allowed, label, unit):
    """返回 (吸附后的列表, {年序号(0基): '倍率 0.4P→0.33P'} 这样的说明)"""
    out, notes = [], {}
    for i, v in enumerate(values):
        nv = snap_value(v, allowed)
        out.append(nv)
        if abs(nv - v) > 1e-9:
            notes[i] = f'{label} {v:g}{unit}→{nv:g}{unit}'
    return out, notes


def format_snap_note(notes_by_year, total_years, unit='年'):
    """把 {年序号(0基): 说明} 汇总成一句话，连续年份合并成区间
    例：{0:'倍率 0.4P→0.33P', 1:'倍率 0.4P→0.33P'} -> '第1~2年 倍率 0.4P→0.33P'
    unit 用于区分"分析年"（默认）和 RTE 的"年份点"（0~N 共 N+1 个）。
    """
    if not notes_by_year:
        return ''
    groups = {}
    for i, text in notes_by_year.items():
        groups.setdefault(text, []).append(i)
    parts = []
    for text, idxs in groups.items():
        idxs = sorted(idxs)
        if idxs == list(range(len(idxs))):
            span = (f'全部{total_years}{unit}' if len(idxs) == total_years
                    else f'第1~{len(idxs)}{unit}')
        elif idxs == list(range(idxs[0], idxs[-1] + 1)):
            span = f'第{idxs[0] + 1}~{idxs[-1] + 1}{unit}'
        else:
            span = '、'.join(f'第{i + 1}{unit}' for i in idxs)
        parts.append(f'{span} {text}')
    return '；'.join(parts)


def lookup_rte(db_path, cycles, rate, year, fit_start=11.0, fit_end=20.0,
               min_points=5, degree=2):
    """从 RTE 实测库取某等效年、某工况的 RTE(0~1)；查不到返回 None

    外推口径与 SOH 一致（2026-10-29）：库内时间范围内线性插值；超出范围时以
    最后实测点为起点、沿 tail_fit 的斜率（默认二阶曲线的边界切线）直线延伸。
    这里 rate_temp 传 1.0 —— RTE 库的时间列本来就是"等效年"，不需要温度折算。
    """
    table = f'工作次数={cycles:.3f}'
    col = f'Rate={rate:.3f}'
    try:
        conn = sqlite3.connect(db_path)
        df = pd.read_sql_query(f'select 时间, "{col}" from "{table}"', conn)
    except Exception:
        return None
    finally:
        if 'conn' in locals():
            conn.close()
    if df.empty or col not in df.columns:
        return None
    x = df['时间'].values.astype(float)
    y = df[col].values.astype(float)
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 2:
        return None
    f_rte, _, _ = build_extrapolator(x[ok], y[ok], 1.0, fit_start, fit_end,
                                     min_points, degree)
    return float(f_rte(year))


def tail_fit(t, soh, fit_start=11.0, fit_end=20.0, min_points=5, degree=2):
    """外推斜率：对循环曲线末段做最小二乘，返回边界处的斜率（SOH/库内年，负值）。

    选点规则（2026-10-29）：取库内年 第 fit_start~fit_end 年的点；
    不足 min_points 个点时改用最后 min_points 个点。
    degree=2（2026-10-29 起）：拟合二阶曲线，取其在最后一个拟合点处的切线斜率
    （外推仍用直线，只有斜率随曲率调整）；degree=1 为旧的一阶拟合。
    返回 dict(slope, degree, start, end, n)，start/end 是实际参与拟合的年份。
    """
    t = np.asarray(t, dtype=float)
    soh = np.asarray(soh, dtype=float)
    m = (t >= fit_start) & (t <= fit_end)
    if m.sum() < min_points:
        m = np.zeros(len(t), dtype=bool)
        m[-min(min_points, len(t)):] = True
    deg = max(1, min(int(degree), int(m.sum()) - 1))
    coef = np.polyfit(t[m], soh[m], deg)
    k = float(np.polyval(np.polyder(coef), t[m][-1])) if deg > 1 else float(coef[0])
    return {'slope': k, 'degree': deg, 'start': float(t[m][0]), 'end': float(t[m][-1]),
            'n': int(m.sum())}


def build_extrapolator(t, soh, rate_temp, fit_start=11.0, fit_end=20.0, min_points=5,
                       degree=2):
    """构造 SOH(x) 及其反函数 x(SOH)，x = 库内时间 / rate_temp（现场等效年）。

    数据范围内线性插值；超出末段时以最后实测点为起点、沿 tail_fit 的
    拟合斜率延伸（替代原来"沿用最后两点连线"的外推）。
    返回 (f_soh, f_x, fit_info)。
    """
    t = np.asarray(t, dtype=float)
    soh = np.asarray(soh, dtype=float)
    order = np.argsort(t)
    t, soh = t[order], soh[order]
    x = t / rate_temp
    fit = tail_fit(t, soh, fit_start, fit_end, min_points, degree)
    b = fit['slope'] * rate_temp          # 每"现场等效年"的 SOH 变化
    x0, x1 = x[0], x[-1]
    y0, y1 = soh[0], soh[-1]
    y_inc, x_inc = soh[::-1], x[::-1]     # SOH 随年份递减，反查时需递增
    # 曲线可能有平台段（同一 SOH 连续占几年，如 314 超配协议表 1 次/天第 0、1 年都是 100%）。
    # 反查取平台段里 **最靠后** 的位置：年份推进时才能越过平台，否则每年都回到平台起点、
    # 模型原地不动（2026-11-13 加）。没有平台段的库（314 常规、587）下标完全不变。
    _starts = np.r_[0, np.flatnonzero(np.diff(y_inc) > 1e-12) + 1]
    y_key, x_key = y_inc[_starts], x_inc[_starts]

    def f_soh(xq):
        xq = np.asarray(xq, dtype=float)
        out = np.interp(xq, x, soh)
        out = np.where(xq > x1, y1 + b * (xq - x1), out)
        out = np.where(xq < x0, y0 + b * (xq - x0), out)
        return out

    def f_x(s):
        s = np.asarray(s, dtype=float)
        out = np.interp(s, y_key, x_key)
        out = np.where(s < y1, x1 + (s - y1) / b, out)
        out = np.where(s > y0, x0 + (s - y0) / b, out)
        return out

    return f_soh, f_x, fit


def as_arrays(params):
    """把列表型参数转成 np.array，避免每次调用都重新构造。"""
    return {
        'rte_rate': np.array(params['rte_rate'], dtype=float),
        'rte_value': np.array(params['rte_value'], dtype=float),
        'rte_base': np.array(params['rte_base'], dtype=float),
    }


def rate_data_source(rate, params):
    """判断倍率的数据来源：'' = 供应商锚点；'插值'；'外推'。

    未配置 measured_rates 的电芯（314、587+亿纬/晶科）一律返回 ''。
    """
    anchors = params.get('measured_rates')
    if not anchors:
        return ''
    if any(abs(rate - a) < 1e-9 for a in anchors):
        return ''
    return '外推' if rate < min(anchors) - 1e-9 else '插值'


def cycle_data_source(cycles, params):
    """判断"每天循环次数"的数据来源：'' = 实测/基准；否则返回说明文字。"""
    for c in (params.get('extrapolated_cycles') or ()):
        if abs(cycles - c) < 1e-9:
            return '方案D外推（1次/天基准 − (c−1)·边际代价Δ）'
    for c in (params.get('synthetic_cycles') or ()):
        if abs(cycles - c) < 1e-9:
            return '插值（1/2次/天平均）'
    return ''


def nearest_measured_rate(rate, rates):
    """就近取实测倍率；平局取较大（与 snap_value 的规则一致）。"""
    best = min(rates, key=lambda a: abs(a - rate))
    tied = [a for a in rates if abs(abs(a - rate) - abs(best - rate)) < 1e-9]
    return max(tied)
