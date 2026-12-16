# -*- coding: utf-8 -*-
"""通用 IO 与格式工具：编码探测、列名归一、千分位数值解析、落盘。

海关总署导出文件的不确定性集中在两处：编码（GBK/UTF-8）与列名（不同导出模板略有差异）。
本模块把这两件事收敛掉，让后续脚本只面对干净的列名。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ENCODINGS = ("utf-8-sig", "gb18030", "utf-8", "gbk")

# 目标列名 → 可能的原始列名（按优先级）
ALIASES = {
    "数据年月": ["数据年月", "年月", "月份", "时间", "数据日期"],
    "商品编码": ["商品编码", "HS编码", "商品编号"],
    "商品名称": ["商品名称", "商品"],
    "贸易伙伴编码": ["贸易伙伴编码", "伙伴编码", "国家编码", "贸易伙伴代码"],
    "贸易伙伴名称": ["贸易伙伴名称", "伙伴名称", "贸易伙伴", "国家名称", "国家"],
    "贸易方式编码": ["贸易方式编码", "方式编码"],
    "贸易方式名称": ["贸易方式名称", "贸易方式"],
    "美元": ["美元", "金额", "美元值", "美元金额", "出口额", "出口金额", "贸易额"],
    "第一数量": ["第一数量", "数量", "第一数最", "数量1", "第一数量(单位)"],
    "第一计量单位": ["第一计量单位", "计量单位", "单位", "第一单位"],
    "第二数量": ["第二数量", "第二数最", "数量2"],
    "第二计量单位": ["第二计量单位", "第二单位"],
    "人民币": ["人民币"],
}


def die(msg: str) -> None:
    """以可读信息终止脚本，避免抛出裸 Traceback。"""
    print(f"\n[中断] {msg}\n", file=sys.stderr)
    raise SystemExit(1)


def require_file(path: Path, hint: str = "") -> Path:
    if not Path(path).exists():
        die(f"缺少文件：{path}\n{hint}")
    return Path(path)


def _clean_header(name: str) -> str:
    return (
        str(name)
        .replace("\ufeff", "")
        .replace("\u3000", "")
        .replace(" ", "")
        .replace("\n", "")
        .strip()
    )


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """把原始列名映射到标准列名，未识别的列原样保留。"""
    cleaned = {c: _clean_header(c) for c in df.columns}
    df = df.rename(columns=cleaned)

    mapping = {}
    for target, candidates in ALIASES.items():
        if target in df.columns:
            continue
        for cand in candidates:
            if cand in df.columns and cand not in mapping:
                mapping[cand] = target
                break
    return df.rename(columns=mapping)


def read_export_csv(path: Path) -> tuple[pd.DataFrame, str]:
    """读取海关导出 CSV，返回 (DataFrame, 实际编码)。

    先用少量行探测编码，避免大文件重复解析。
    """
    path = Path(path)
    last_err = None
    for enc in ENCODINGS:
        try:
            probe = pd.read_csv(path, encoding=enc, dtype=str, nrows=8)
            if probe.shape[1] <= 1:
                raise ValueError("列数不足，疑似编码错误")
            df = pd.read_csv(path, encoding=enc, dtype=str, keep_default_na=False)
            return normalize_columns(df), enc
        except (UnicodeDecodeError, ValueError) as exc:
            last_err = exc
            continue
    die(f"无法识别文件编码或格式：{path}\n最后一次错误：{last_err}")
    raise AssertionError  # 仅为满足类型检查


def to_number(series: pd.Series) -> pd.Series:
    """解析可能带千分位、空格、'-' 占位的数值列。"""
    s = series.astype(str).str.strip()
    s = s.str.replace(",", "", regex=False).str.replace("，", "", regex=False)
    s = s.str.replace(" ", "", regex=False).str.replace("\u3000", "", regex=False)
    s = s.replace({"": None, "-": None, "—": None, "--": None, "nan": None, "None": None, "null": None})
    return pd.to_numeric(s, errors="coerce")


def write_csv(df: pd.DataFrame, path: Path, index: bool = False) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=index, encoding="utf-8-sig")
    return path


def _json_default(o):
    """兼容 numpy / pandas 标量，避免 json 序列化报错。"""
    import numpy as np

    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, pd.Timestamp):
        return o.isoformat()
    raise TypeError(f"无法序列化的类型：{type(o)}")


def write_json(obj, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, indent=2, default=_json_default)
    path.write_text(text, encoding="utf-8")
    return path


def read_json(path: Path):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8"))


def read_table(path: Path) -> pd.DataFrame:
    return pd.read_csv(require_file(path), encoding="utf-8-sig")


# ── 报告数字格式化 ──────────────────────────────────
def fmt_money(usd: float, digits: int = 2) -> str:
    """美元 → 「x.xx 亿美元」或「x.xx 万美元」，自动选单位。"""
    usd = float(usd)
    if abs(usd) >= 1e8:
        return f"{usd / 1e8:.{digits}f} 亿美元"
    if abs(usd) >= 1e4:
        return f"{usd / 1e4:.{digits}f} 万美元"
    return f"{usd:,.0f} 美元"


def fmt_pct(x: float, digits: int = 1, signed: bool = False) -> str:
    if x is None or pd.isna(x):
        return "—"
    sign = "+" if (signed and x > 0) else ""
    return f"{sign}{x * 100:.{digits}f}%"


def section(title: str) -> None:
    """命令行分节标题，统一日志观感。"""
    print(f"\n{'=' * 62}\n{title}\n{'=' * 62}")
