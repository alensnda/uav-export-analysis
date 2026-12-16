# -*- coding: utf-8 -*-
"""01 采集：载入海关导出原始文件 → 结构核验 → 与第三方报告对账 → 归一化落盘。

输出：
  data/processed/stage1_normalized.csv   归一化后的原始明细（两年合并）
  data/processed/source_meta.json        文件指纹、结构、对账结果

用法：
  python src/01_collect.py                  # 正式运行，要求 data/raw 下两份文件齐全
"""
from __future__ import annotations

import hashlib
from datetime import datetime

import pandas as pd

import config as C
import io_utils as IO

REQUIRED_COLS = ["数据年月", "贸易伙伴名称", "贸易方式名称", "美元"]


def file_fingerprint(path) -> dict:
    data = path.read_bytes()
    return {
        "path": str(path),
        "size_bytes": len(data),
        "md5": hashlib.md5(data).hexdigest(),
    }


def load_one_year(year: int) -> tuple[pd.DataFrame | None, dict | None]:
    """载入并归一化单年数据；文件缺失时返回 (None, None)。"""
    path = C.RAW_FILES[year]
    if not path.exists():
        IO.die(
            f"缺少 {year} 年原始文件：{C.RAW_FILES[year]}\n"
            f"  请到 https://stats.customs.gov.cn/ 导出 1-10 月数据（出口 / 美元 / 8806），"
            f"另存为 {C.RAW_FILES[year].name} 放入 data/raw/。"
        )

    df, encoding = IO.read_export_csv(path)
    missing = [c for c in REQUIRED_COLS if c not in df.columns]
    if missing:
        IO.die(f"{path.name} 缺少必需列 {missing}；实际列：{list(df.columns)}")

    # 年月拆分
    ym = df["数据年月"].astype(str).str.strip().str.extract(r"^(\d{4})\D{0,2}(\d{1,2})\D{0,2}$")
    if ym[0].isna().any():
        bad = df.loc[ym[0].isna(), "数据年月"].unique()[:5]
        IO.die(f"无法解析「数据年月」：{bad}")
    df["year"] = ym[0].astype(int)
    df["month"] = ym[1].astype(int)

    # 商品口径核验
    if "商品编码" in df.columns:
        codes = sorted(df["商品编码"].astype(str).str.strip().unique())
        if codes != [C.HS_CODE]:
            print(f"  [提示] 商品编码不止 {C.HS_CODE}：{codes[:8]}，仅保留 {C.HS_CODE}")
            df = df[df["商品编码"].astype(str).str.strip() == C.HS_CODE]

    df = df[df["year"].isin(C.YEARS) & df["month"].isin(C.MONTHS)]

    # 数值列
    df["value_usd"] = IO.to_number(df["美元"])
    bad_value = df["value_usd"].isna()
    if bad_value.any():
        print(f"  [提示] {int(bad_value.sum())} 行金额无法解析，已剔除")
        df = df[~bad_value]

    out = pd.DataFrame({
        "year": df["year"].astype(int),
        "month": df["month"].astype(int),
        "partner_code": df.get("贸易伙伴编码", pd.Series([""] * len(df))).astype(str).str.strip(),
        "partner_name": df["贸易伙伴名称"].astype(str).str.strip(),
        "mode_code": df.get("贸易方式编码", pd.Series([""] * len(df))).astype(str).str.strip(),
        "mode_name": df["贸易方式名称"].astype(str).str.strip(),
        "value_usd": df["value_usd"].astype(float),
    })

    meta = {
        "year": year,
        "encoding": encoding,
        "rows": int(len(out)),
        "months": sorted(out["month"].unique().tolist()),
        "partners": int(out["partner_name"].nunique()),
        "modes": int(out["mode_name"].nunique()),
        "value_usd_total": float(out["value_usd"].sum()),
        **file_fingerprint(path),
    }
    return out, meta


def reconcile(df: pd.DataFrame) -> list[dict]:
    """与 UIBE 监测报告披露值逐项对账。"""
    checks = []

    def add(name, csv_value, ref_value, unit="USD"):
        rel = abs(csv_value - ref_value) / ref_value if ref_value else float("inf")
        checks.append({
            "item": name,
            "csv": float(csv_value),
            "ref": float(ref_value),
            "rel_diff": float(rel),
            "pass": bool(rel <= C.RECON_TOL),
            "unit": unit,
        })
        flag = "通过" if rel <= C.RECON_TOL else "不一致"
        print(f"  {name:<22} CSV={csv_value:>16,.0f}  基准={ref_value:>16,.0f}  "
              f"偏差={rel * 100:>6.3f}%  {flag}")

    d26 = df[df["year"] == C.YEAR_CUR]
    add("1-10 月出口额", d26["value_usd"].sum(), C.UIBE_REF["export_total_2026"])
    add("10 月出口额", d26.loc[d26["month"] == 10, "value_usd"].sum(), C.UIBE_REF["export_oct_2026"])
    add("中国香港 1-10 月", d26.loc[d26["partner_name"] == "中国香港", "value_usd"].sum(), C.UIBE_REF["hk_2026"])
    add("德国 1-10 月", d26.loc[d26["partner_name"] == "德国", "value_usd"].sum(), C.UIBE_REF["de_2026"])

    # 同比率锚点（仅在两年数据齐全时核对）
    d25 = df[df["year"] == C.YEAR_PRE]
    if not d25.empty:
        def add_rate(name, cur_v, pre_v, ref):
            rate = cur_v / pre_v - 1 if pre_v else float("nan")
            diff = abs(rate - ref)
            checks.append({"item": name, "csv": float(rate), "ref": float(ref),
                           "rel_diff": float(diff), "pass": bool(diff <= C.YOY_TOL),
                           "unit": "比率"})
            flag = "通过" if diff <= C.YOY_TOL else "不一致"
            print(f"  {name:<22} CSV={rate * 100:>15.1f}%  基准={ref * 100:>15.1f}%  "
                  f"偏差={diff * 100:>6.2f}pp  {flag}")

        add_rate("出口额同比", float(d26["value_usd"].sum()),
                 float(d25["value_usd"].sum()), C.UIBE_REF_YOY["value"])

    return checks


def main() -> None:
    IO.section("01 采集：读取原始文件并核验结构")
    frames, metas = [], []
    for year in C.YEARS:
        print(f"\n[{year}]")
        df, meta = load_one_year(year)
        if df is None:
            continue
        frames.append(df)
        metas.append(meta)
        print(f"  行数={meta['rows']}  月份={meta['months']}  "
              f"伙伴={meta['partners']}  贸易方式={meta['modes']}  编码={meta['encoding']}")
        print(f"  金额合计={meta['value_usd_total']:,.0f} 美元")

    if not frames:
        IO.die("没有任何可用数据文件，无法继续。")

    stage1 = pd.concat(frames, ignore_index=True)

    IO.section("对账：与 UIBE 监测报告披露值比对")
    print("  [口径] 平台不公开 HS 8806 数量，全程按出口金额（美元）分析")
    meta_2026 = next((m for m in metas if m["year"] == C.YEAR_CUR), None)
    if meta_2026 is None:
        IO.die(f"缺少 {C.YEAR_CUR} 年数据，无法开展本期分析。")
    checks = reconcile(stage1)
    failed = [c for c in checks if not c["pass"]]

    # 贸易方式结构（用于报告论据）
    d26 = stage1[stage1["year"] == C.YEAR_CUR]
    by_mode = d26.groupby("mode_name")["value_usd"].sum().sort_values(ascending=False)
    general_share = float(by_mode.get("一般贸易", 0) / by_mode.sum()) if by_mode.sum() else float("nan")
    print(f"\n  一般贸易占比 = {general_share * 100:.2f}%（报告披露 99.8%）")

    IO.write_csv(stage1, C.STAGE1_FILE)
    years_loaded = sorted({m["year"] for m in metas}, reverse=True)
    source_meta = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "hs_code": C.HS_CODE,
        "hs_name": C.HS_NAME,
        "years_loaded": years_loaded,
        "period": " / ".join(f"{y}-01 ~ {y}-10" for y in years_loaded),
        "files": metas,
        "checks": checks,
        "checks_all_pass": not failed,
        "general_trade_share_2026": general_share,
        "stage1_rows": int(len(stage1)),
    }
    IO.write_json(source_meta, C.SOURCE_META)

    print(f"\n已写出：{C.STAGE1_FILE}")
    print(f"已写出：{C.SOURCE_META}")
    if failed:
        print(f"\n[注意] {len(failed)} 项对账未通过，请检查导出条件是否与基准一致后再继续。")
    else:
        print("\n[OK] 全部对账项通过（容差 0.1%）")


if __name__ == "__main__":
    main()
