# -*- coding: utf-8 -*-
"""02 处理：类型转换 → 去重聚合 → 异常处理 → 补零核查 → 区域归类。

输出：
  data/processed/clean_flat.csv   清洗后明细（年×月×伙伴×贸易方式）
  data/processed/clean_log.json   清洗日志（行数变化、金额守恒、补零统计）

用法：python src/02_process.py
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

import config as C
import io_utils as IO
import region_map as RM


def main() -> None:
    IO.section("02 处理：清洗、派生字段、区域归类")
    raw = IO.read_table(C.STAGE1_FILE)
    n_in = len(raw)
    value_in = float(raw["value_usd"].sum())
    print(f"读入 {n_in} 行，金额合计 {value_in:,.0f} 美元")

    df = raw.copy()
    df["partner_name"] = df["partner_name"].astype(str).str.strip()
    df["mode_name"] = df["mode_name"].astype(str).str.strip()

    # 1) 剔除区域合计类伙伴，避免与国别重复计数
    agg_rows = df["partner_name"].isin(RM.AGGREGATE_PARTNERS)
    if agg_rows.any():
        print(f"  剔除区域合计类记录 {int(agg_rows.sum())} 行")
    df = df[~agg_rows]

    # 2) 剔除金额非正记录（无贸易或数据异常）
    bad = df["value_usd"].isna() | (df["value_usd"] <= 0)
    dropped_value = float(df.loc[bad, "value_usd"].fillna(0).sum())
    n_bad = int(bad.sum())
    df = df[~bad]
    print(f"  剔除金额非正记录 {n_bad} 行（金额 {dropped_value:,.0f} 美元）")

    # 3) 同键聚合（不同批次导出可能存在重复行）
    keys = ["year", "month", "partner_name", "mode_name"]
    n_before_agg = len(df)
    df = (df.groupby(keys, as_index=False)
            .agg(partner_code=("partner_code", "first"),
                 value_usd=("value_usd", "sum")))
    print(f"  同键聚合：{n_before_agg} → {len(df)} 行")

    # 4) 区域归类
    df["region"] = df["partner_name"].map(RM.region_of)
    unmapped = RM.unmapped_regions(df["partner_name"].unique())
    if unmapped:
        print(f"  [审计] {len(unmapped)} 个伙伴名未显式映射（已归入「其他」）：{unmapped[:10]}")

    # 5) 派生字段
    df["ym"] = df["year"].astype(str) + "-" + df["month"].astype(str).str.zfill(2)
    df["is_small_sample"] = df["value_usd"] < C.SMALL_SAMPLE_USD

    # 6) 补零核查：按年×伙伴×月构造完整面板，统计缺失格子
    years = sorted(df["year"].unique())
    partners = df["partner_name"].unique()
    full = pd.MultiIndex.from_product(
        [years, partners, list(C.MONTHS)], names=["year", "partner_name", "month"]
    )
    present = pd.MultiIndex.from_frame(df[["year", "partner_name", "month"]])
    n_missing_cells = len(full.difference(present))
    df["was_zero_filled"] = False
    print(f"  补零核查：完整面板 {len(full)} 格，实际有贸易 {len(present)} 格，"
          f"缺失 {n_missing_cells} 格（视为无贸易，分析时按 0 计）")

    # 7) 守恒校验
    value_out = float(df["value_usd"].sum())
    rel = abs(value_out - value_in) / value_in if value_in else 0.0
    print(f"\n  清洗后 {len(df)} 行，金额合计 {value_out:,.0f} 美元，"
          f"相对差异 {rel * 100:.6f}%")
    if rel > C.CONSERVE_TOL:
        IO.die(f"清洗前后金额差异 {rel * 100:.4f}% 超过容差 {C.CONSERVE_TOL * 100}%")

    cols = ["year", "month", "ym", "partner_code", "partner_name", "region",
            "mode_name", "value_usd", "is_small_sample"]
    clean = df[cols].sort_values(["year", "month", "value_usd"],
                                 ascending=[True, True, False])
    IO.write_csv(clean, C.CLEAN_FLAT)

    log = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "rows_in": n_in,
        "rows_out": int(len(clean)),
        "rows_dropped_nonpositive": n_bad,
        "value_dropped_usd": dropped_value,
        "value_in_usd": value_in,
        "value_out_usd": value_out,
        "value_rel_diff": rel,
        "zero_filled_cells": int(n_missing_cells),
        "unmapped_partners": unmapped,
        "regions": sorted(clean["region"].unique().tolist()),
        "rows_by_year": {int(k): int(v) for k, v in clean["year"].value_counts().items()},
    }
    IO.write_json(log, C.CLEAN_LOG)
    print(f"\n已写出：{C.CLEAN_FLAT}")
    print(f"已写出：{C.CLEAN_LOG}")


if __name__ == "__main__":
    main()
