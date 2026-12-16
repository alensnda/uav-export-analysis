# -*- coding: utf-8 -*-
"""全局配置：路径定位、业务常量、对账基准、配色。

设计约束：不写死项目绝对路径，全部由 __file__ 反推项目根，便于整目录搬移。
"""
from __future__ import annotations

import os
from pathlib import Path

# ── 路径 ─────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parents[1]
# 允许用 UAV_RAW_DIR 临时指向其他数据目录（仅用于链路自测，不影响正式运行）
DATA_RAW = Path(os.environ.get("UAV_RAW_DIR") or (PROJECT_ROOT / "data" / "raw"))
DATA_PROCESSED = PROJECT_ROOT / "data" / "processed"
SRC_DIR = PROJECT_ROOT / "src"
OUT_FIG = PROJECT_ROOT / "output" / "figures"
OUT_TAB = PROJECT_ROOT / "output" / "tables"
OUT_REPORT = PROJECT_ROOT / "output" / "无人机出口趋势与市场结构分析报告.docx"

for _p in (DATA_RAW, DATA_PROCESSED, OUT_FIG, OUT_TAB):
    _p.mkdir(parents=True, exist_ok=True)

# 各期原始文件（用户从海关总署平台导出的原始文件，只读不改）
RAW_FILES = {
    2026: DATA_RAW / "export_2026_01_10.csv",
    2025: DATA_RAW / "export_2025_01_10.csv",
}

# 中间产物
STAGE1_FILE = DATA_PROCESSED / "stage1_normalized.csv"
CLEAN_FLAT = DATA_PROCESSED / "clean_flat.csv"
CLEAN_LOG = DATA_PROCESSED / "clean_log.json"
MONTH_SUMMARY = DATA_PROCESSED / "month_summary.csv"
PARTNER_SUMMARY = DATA_PROCESSED / "partner_summary.csv"
REGION_SUMMARY = DATA_PROCESSED / "region_summary.csv"
SOURCE_META = DATA_PROCESSED / "source_meta.json"
SUMMARY_JSON = DATA_PROCESSED / "summary.json"

# ── 业务常量 ─────────────────────────────────────────
HS_CODE = "8806"
HS_NAME = "无人驾驶航空器"
YEAR_CUR = 2026
YEAR_PRE = 2025
YEARS = (YEAR_CUR, YEAR_PRE)
MONTHS = tuple(range(1, 11))          # 1-10 月
TOP_N = 15                            # 图表中的 TopN
TOP_N_SHARE = 10                      # 份额迁移图使用的 TopN
SMALL_SAMPLE_USD = 10_000             # 小样本判定门槛（金额低于此值不进入部分图表）

# ── 第三方校验基准（对外经贸大学数字经济实验室 2026-11-23 监测报告）──
# 仅用于对账，不直接进入分析计算。数值取自报告表 1。
UIBE_REF = {
    "export_total_2026": 2809.3e6,     # 1-10 月出口额（美元）
    "export_oct_2026": 366.3e6,        # 10 月出口额
    "hk_2026": 468.4e6,                # 中国香港 1-10 月
    "de_2026": 275.0e6,                # 德国 1-10 月
}
UIBE_REF_YOY = {"value": 0.140}        # 1-10 月出口额同比
YOY_TOL = 0.015                        # 同比率容差 1.5 个百分点
RECON_TOL = 0.001                      # 对账相对容差 0.1%
CONSERVE_TOL = 0.0001                  # 清洗守恒容差 0.01%

# ── 配色 ─────────────────────────────────────────────
C_PRIMARY = "#2F6BFF"
C_ACCENT = "#FF6B35"
C_DARK = "#1F2937"
C_GREY = "#9AA3AE"
C_LIGHT = "#D7DCE3"
C_BG = "#FFFFFF"
C_GRID = "#E5E8EC"
PALETTE = [
    "#2F6BFF", "#FF6B35", "#1F2937", "#00A6A6", "#8C6BE0",
    "#F2B705", "#5B8C5A", "#C44569", "#4A7C9B", "#A0A0A0",
    "#E07A5F", "#3D405B",
]

def ensure_dirs() -> None:
    """补齐所有输出目录（供各脚本重复调用）。"""
    for p in (DATA_RAW, DATA_PROCESSED, OUT_FIG, OUT_TAB):
        p.mkdir(parents=True, exist_ok=True)


def setup_matplotlib():
    """统一 matplotlib 中文字体与基础样式，返回 pyplot。"""
    import matplotlib
    from matplotlib import font_manager, rcParams

    matplotlib.use("Agg")
    wanted = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Source Han Sans SC"]
    available = {f.name for f in font_manager.fontManager.ttflist}
    picked = [f for f in wanted if f in available] or ["SimHei"]
    rcParams["font.sans-serif"] = picked + ["DejaVu Sans"]
    rcParams["axes.unicode_minus"] = False
    rcParams["figure.dpi"] = 110
    rcParams["savefig.dpi"] = 300
    rcParams["savefig.bbox"] = "tight"
    rcParams["figure.facecolor"] = C_BG
    rcParams["axes.facecolor"] = C_BG
    rcParams["axes.edgecolor"] = C_GREY
    rcParams["axes.labelcolor"] = C_DARK
    rcParams["axes.titlecolor"] = C_DARK
    rcParams["xtick.color"] = C_DARK
    rcParams["ytick.color"] = C_DARK
    rcParams["grid.color"] = C_GRID
    rcParams["axes.grid"] = False
    rcParams["axes.spines.top"] = False
    rcParams["axes.spines.right"] = False
    rcParams["legend.frameon"] = False
    import matplotlib.pyplot as plt

    return plt
