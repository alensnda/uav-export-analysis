# -*- coding: utf-8 -*-
"""03 分析：增量贡献分解、份额-增速象限、市场集中度、区域与贸易方式结构。

输出（data/processed 与 output/tables）：
  month_summary.csv / partner_summary.csv / region_summary.csv
  contribution.csv / growth_quadrant.csv / concentration.csv / trade_mode.csv / share_shift_top.csv
  summary.json   报告与看板的唯一数字来源

用法：python src/03_analyze.py
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

import config as C
import io_utils as IO
import region_map as RM

CUR, PRE = C.YEAR_CUR, C.YEAR_PRE
_GQ_KEYS = ("增速快·份额升", "增速慢·份额降", "负增长·份额升", "负增长·份额降")


def _safe_ratio(a, b):
    if b is None or b == 0 or pd.isna(b):
        return float("nan")
    return float(a) / float(b)


def _yoy(cur, pre):
    if pre is None or pd.isna(pre) or pre == 0 or pd.isna(cur):
        return float("nan")
    return float(cur) / float(pre) - 1


def month_table(df: pd.DataFrame) -> pd.DataFrame:
    g = (df.groupby(["year", "month"], as_index=False)
           .agg(value_usd=("value_usd", "sum")))
    rows = []
    for _, r in g.iterrows():
        pre = g[(g["year"] == PRE) & (g["month"] == r["month"])]
        pre_v = float(pre["value_usd"].iloc[0]) if len(pre) else None
        rows.append({
            "year": int(r["year"]), "month": int(r["month"]),
            "value_usd": float(r["value_usd"]),
            "yoy_value": _yoy(r["value_usd"], pre_v),
        })
    out = pd.DataFrame(rows).sort_values(["year", "month"]).reset_index(drop=True)
    cur = out[out["year"] == CUR].sort_values("month").copy()
    cur["mom_value"] = cur["value_usd"].pct_change()
    out = out.merge(cur[["month", "mom_value"]], on="month", how="left")
    return out


def partner_table(df: pd.DataFrame) -> pd.DataFrame:
    # 分年聚合
    by_year = (df.groupby(["partner_name", "region", "year"], as_index=False)
                 .agg(value=("value_usd", "sum")))
    pivot_v = by_year.pivot_table(index="partner_name", columns="year", values="value", aggfunc="sum")
    pivot_v = pivot_v.reindex(columns=[CUR, PRE])
    region_of = by_year.drop_duplicates("partner_name").set_index("partner_name")["region"]

    out = pd.DataFrame(index=pivot_v.index)
    out["region"] = region_of.reindex(out.index)
    out["value_2026"] = pivot_v[CUR].fillna(0.0)
    out["value_2025"] = pivot_v[PRE]
    total_26 = out["value_2026"].sum()
    total_25 = out["value_2025"].sum() if out["value_2025"].notna().any() else np.nan
    out["share_2026"] = out["value_2026"] / total_26
    out["share_2025"] = out["value_2025"] / total_25 if total_25 and not pd.isna(total_25) else np.nan
    out["delta_share"] = out["share_2026"] - out["share_2025"]
    out["yoy_value"] = [_yoy(a, b) for a, b in zip(out["value_2026"], out["value_2025"])]
    out["rank_2026"] = out["value_2026"].rank(ascending=False, method="min").astype(int)
    out["rank_2025"] = out["value_2025"].rank(ascending=False, method="min")
    return out.reset_index().rename(columns={"index": "partner_name"})


def region_table(df: pd.DataFrame) -> pd.DataFrame:
    by_year = (df.groupby(["region", "year"], as_index=False)
                 .agg(value=("value_usd", "sum"),
                      partners=("partner_name", "nunique")))
    pv = by_year.pivot_table(index="region", columns="year", values="value", aggfunc="sum").reindex(columns=[CUR, PRE])
    out = pd.DataFrame(index=pv.index)
    out["value_2026"] = pv[CUR]
    out["value_2025"] = pv[PRE]
    out["share_2026"] = out["value_2026"] / out["value_2026"].sum()
    tot25 = out["value_2025"].sum(min_count=1)
    out["share_2025"] = out["value_2025"] / tot25 if pd.notna(tot25) and tot25 else np.nan
    out["delta_share"] = out["share_2026"] - out["share_2025"]
    out["yoy_value"] = [_yoy(a, b) for a, b in zip(out["value_2026"], out["value_2025"])]
    out = out.sort_values("value_2026", ascending=False)
    return out.reset_index()


def concentration(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (year, month), g in df.groupby(["year", "month"]):
        s = g.groupby("partner_name")["value_usd"].sum().sort_values(ascending=False)
        share = s / s.sum()
        rows.append({
            "year": int(year), "month": int(month),
            "cr3": float(share.head(3).sum()),
            "cr5": float(share.head(5).sum()),
            "cr10": float(share.head(10).sum()),
            "hhi": float((share ** 2).sum() * 10000),
            "n_partners": int(len(s)),
        })
    return pd.DataFrame(rows).sort_values(["year", "month"]).reset_index(drop=True)


def contribution(p: pd.DataFrame) -> dict:
    """增量贡献分解（金额口径）：ΔEx = Σ_i (Ex_i,26 − Ex_i,25)。"""
    if p["value_2025"].isna().all():
        return {"available": False, "reason": "缺少 2025 年同期数据"}
    d = p[["partner_name", "region", "value_2026", "value_2025"]].copy()
    d["value_2025"] = d["value_2025"].fillna(0.0)
    d["delta"] = d["value_2026"] - d["value_2025"]
    total = float(d["delta"].sum())
    if total == 0:
        return {"available": False, "reason": "增量为零"}
    d["contrib"] = d["delta"] / total
    d = d.sort_values("delta", ascending=False).reset_index(drop=True)
    gain = d[d["delta"] > 0].sort_values("delta", ascending=False)
    lose = d[d["delta"] < 0].sort_values("delta")
    pos = float(gain["delta"].sum())
    neg = float(lose["delta"].sum())
    top5_pos = float(gain.head(5)["delta"].sum())
    return {
        "available": True,
        "table": d,
        "delta_usd": total,
        "delta_positive": pos,
        "delta_negative": neg,
        "n_gainers": int(len(gain)),
        "n_losers": int(len(lose)),
        "top5_gain": top5_pos,
        "top5_gain_share": float(top5_pos / pos) if pos else float("nan"),
        "top5_gain_share_of_delta": float(top5_pos / total) if total else float("nan"),
        "gainers": [{"name": str(x["partner_name"]), "region": str(x["region"]),
                     "delta": float(x["delta"]), "contrib": float(x["contrib"]),
                     "yoy": float(_yoy(x["value_2026"], x["value_2025"]))}
                    for _, x in gain.head(5).iterrows()],
        "losers": [{"name": str(x["partner_name"]), "region": str(x["region"]),
                    "delta": float(x["delta"]), "contrib": float(x["contrib"]),
                    "yoy": float(_yoy(x["value_2026"], x["value_2025"]))}
                   for _, x in lose.head(5).iterrows()],
    }


def growth_quadrant(p: pd.DataFrame) -> pd.DataFrame:
    """份额变化 × 同比增速的四象限（金额口径，无数量依赖）。"""
    q = p[(p["value_2026"] >= C.SMALL_SAMPLE_USD) & p["yoy_value"].notna()
          & p["share_2025"].notna()].copy()
    if q.empty:
        return pd.DataFrame()
    q["yoy_pct"] = q["yoy_value"] * 100
    q["delta_pp"] = q["delta_share"] * 100

    def label(r):
        if r["yoy_pct"] >= 0 and r["delta_pp"] >= 0:
            return "增速快·份额升"
        if r["yoy_pct"] >= 0 and r["delta_pp"] < 0:
            return "增速慢·份额降"
        if r["yoy_pct"] < 0 and r["delta_pp"] >= 0:
            return "负增长·份额升"
        return "负增长·份额降"

    q["quadrant"] = q.apply(label, axis=1)
    cols = ["partner_name", "region", "value_2026", "share_2026", "delta_share",
            "delta_pp", "yoy_pct", "quadrant"]
    return q[cols].sort_values("value_2026", ascending=False).reset_index(drop=True)


def main() -> None:
    IO.section("03 分析：增量贡献、份额-增速象限、集中度与结构")
    # 先清理条件性产物，避免上一轮（数据更全时）生成的表被本轮误用
    for stale in ("contribution.csv", "growth_quadrant.csv"):
        p = C.OUT_TAB / stale
        if p.exists():
            p.unlink()
    stale_shift = C.CLEAN_FLAT.parent / "share_shift_top.csv"
    if stale_shift.exists():
        stale_shift.unlink()

    df = IO.read_table(C.CLEAN_FLAT)
    years = sorted(df["year"].unique(), reverse=True)
    has_pre = PRE in years
    print(f"数据年份={years}  具备同比={'是' if has_pre else '否'}")

    m = month_table(df)
    p = partner_table(df)
    r = region_table(df)
    con = concentration(df)
    contrib = contribution(p) if has_pre else {"available": False, "reason": "缺少 2025 年同期数据"}
    gq = growth_quadrant(p) if has_pre else pd.DataFrame()
    mode = (df.groupby(["mode_name", "year"], as_index=False)["value_usd"]
              .sum().pivot_table(index="mode_name", columns="year", values="value_usd", aggfunc="sum")
              .reindex(columns=[CUR, PRE]).fillna(0.0).sort_values(CUR, ascending=False))
    mode["share_2026"] = mode[CUR] / mode[CUR].sum()
    mode = mode.reset_index()

    shift = p[["partner_name", "region", "share_2026", "share_2025", "delta_share",
               "value_2026", "value_2025"]].copy() if has_pre else pd.DataFrame()
    if not shift.empty:
        # 只保留两期中至少一期份额超过 0.5% 的市场，避免长尾噪声主导「涨跌榜」
        shift = shift[(shift["share_2025"] >= 0.005) | (shift["share_2026"] >= 0.005)]
        shift = shift.sort_values("delta_share", ascending=False).reset_index(drop=True)

    # ── 落表 ──
    IO.write_csv(m, C.MONTH_SUMMARY)
    IO.write_csv(p, C.PARTNER_SUMMARY)
    IO.write_csv(r, C.REGION_SUMMARY)
    IO.write_csv(con, C.OUT_TAB / "concentration.csv")
    IO.write_csv(mode, C.OUT_TAB / "trade_mode.csv")
    if contrib.get("available"):
        IO.write_csv(contrib["table"], C.OUT_TAB / "contribution.csv")
    if not gq.empty:
        IO.write_csv(gq, C.OUT_TAB / "growth_quadrant.csv")
    if not shift.empty:
        IO.write_csv(shift.head(8), C.CLEAN_FLAT.parent / "share_shift_top.csv")

    # ── 关键读数 ──
    cur = df[df["year"] == CUR]
    v26 = float(cur["value_usd"].sum())
    pre_df = df[df["year"] == PRE]
    v25 = float(pre_df["value_usd"].sum()) if has_pre else float("nan")
    yoy_v = (v26 / v25 - 1) if has_pre and v25 else float("nan")
    cur_m = m[m["year"] == CUR].sort_values("month")
    peak = cur_m.loc[cur_m["value_usd"].idxmax()]
    low = cur_m.loc[cur_m["value_usd"].idxmin()]
    top10 = p.nlargest(10, "value_2026")
    con26 = con[con["year"] == CUR].sort_values("month")

    summary = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "meta": {
            "title": "2026 年无人机出口：出口额趋势与市场结构分析",
            "hs_code": C.HS_CODE,
            "hs_name": C.HS_NAME,
            "years": years,
            "months": list(C.MONTHS),
            "has_yoy": has_pre,
            "n_partners_2026": int(cur["partner_name"].nunique()),
            "n_modes_2026": int(cur["mode_name"].nunique()),
            "n_regions_2026": int(cur["region"].nunique()),
            "rows_clean": int(len(df)),
        },
        "headline": {
            "value_2026": v26,
            "yoy_value": yoy_v,
            "value_2025": v25,
        },
        "contribution": {k: v for k, v in contrib.items() if k != "table"},
        "growth_quadrant": {
            "counts": ({k: int((gq["quadrant"] == k).sum()) for k in _GQ_KEYS}
                       if not gq.empty else {}),
            "value_by_quadrant": ({k: float(gq.loc[gq["quadrant"] == k, "value_2026"].sum()
                                            / gq["value_2026"].sum()) for k in _GQ_KEYS}
                                  if not gq.empty else {}),
            "leaders": {
                k: [{"name": str(x["partner_name"]), "yoy_pct": float(x["yoy_pct"]),
                     "delta_pp": float(x["delta_pp"]), "value": float(x["value_2026"])}
                    for _, x in gq[gq["quadrant"] == k].nlargest(3, "value_2026").iterrows()]
                for k in _GQ_KEYS
            } if not gq.empty else {},
            "n_sample": int(len(gq)),
        },
        "months": {
            "peak": {"month": int(peak["month"]), "value": float(peak["value_usd"]),
                     "share": float(peak["value_usd"] / v26)},
            "low": {"month": int(low["month"]), "value": float(low["value_usd"])},
            "oct_value": float(cur_m.loc[cur_m["month"] == 10, "value_usd"].iloc[0]),
            "avg_month_value": float(cur_m["value_usd"].mean()),
            "mom_max": float(cur_m["mom_value"].max(skipna=True)),
            "mom_max_month": int(cur_m.loc[cur_m["mom_value"].idxmax(), "month"])
            if cur_m["mom_value"].notna().any() else None,
        },
        "concentration": {
            "cr3_2026": float(con26["cr3"].mean()),
            "cr5_2026": float(con26["cr5"].mean()),
            "hhi_2026": float(con26["hhi"].mean()),
            "cr3_first": float(con26["cr3"].iloc[0]),
            "cr3_last": float(con26["cr3"].iloc[-1]),
            "hhi_first": float(con26["hhi"].iloc[0]),
            "hhi_last": float(con26["hhi"].iloc[-1]),
            "cr3_2025": float(con[con["year"] == PRE]["cr3"].mean()) if has_pre else float("nan"),
            "cr5_2025": float(con[con["year"] == PRE]["cr5"].mean()) if has_pre else float("nan"),
            "hhi_2025": float(con[con["year"] == PRE]["hhi"].mean()) if has_pre else float("nan"),
        },
        "top_partners": [
            {"rank": int(i + 1), "name": str(row["partner_name"]), "region": str(row["region"]),
             "value": float(row["value_2026"]), "share": float(row["share_2026"]),
             "yoy": float(row["yoy_value"]) if pd.notna(row["yoy_value"]) else None}
            for i, (_, row) in enumerate(top10.iterrows())
        ],
        "share_top5": float(p["share_2026"].nlargest(5).sum()),
        "share_shift": {
            "gainers": [{"name": str(x["partner_name"]), "delta": float(x["delta_share"]),
                         "share_2026": float(x["share_2026"]), "share_2025": float(x["share_2025"])}
                        for _, x in shift.head(5).iterrows()] if not shift.empty else [],
            "losers": [{"name": str(x["partner_name"]), "delta": float(x["delta_share"]),
                        "share_2026": float(x["share_2026"]), "share_2025": float(x["share_2025"])}
                       for _, x in shift.tail(5).iloc[::-1].iterrows()] if not shift.empty else [],
        },
        "regions": [
            {"region": str(x["region"]), "value": float(x["value_2026"]),
             "share": float(x["share_2026"]),
             "yoy": float(x["yoy_value"]) if pd.notna(x["yoy_value"]) else None,
             "share_2025": float(x["share_2025"]) if pd.notna(x["share_2025"]) else None}
            for _, x in r.head(len(RM.REGION_ORDER)).iterrows()
        ],
        "trade_mode": {
            "general_share": float(mode.loc[mode["mode_name"] == "一般贸易", "share_2026"].sum()),
            "n_modes": int(len(mode)),
            "top": [{"mode": str(x["mode_name"]), "value": float(x[CUR]), "share": float(x["share_2026"])}
                    for _, x in mode.head(4).iterrows()],
        },
        "data_quality": {
            "value_total": float(df["value_usd"].sum()),
            "small_sample_rows": int(df["is_small_sample"].sum()),
            "regions_covered": int(df["region"].nunique()),
        },
    }
    IO.write_json(summary, C.SUMMARY_JSON)

    # ── 控制台简报 ──
    print(f"\n2026 年 1-10 月出口额 = {v26:,.0f} 美元"
          f"（{IO.fmt_money(v26)}）")
    if has_pre:
        print(f"  同比：{IO.fmt_pct(yoy_v, signed=True)}")
    if contrib.get("available"):
        print(f"  增量 {contrib['delta_usd'] / 1e6:+.1f} M$："
              f"{contrib['n_gainers']} 个市场正贡献 +{contrib['delta_positive'] / 1e6:.1f} M$，"
              f"{contrib['n_losers']} 个市场负贡献 {contrib['delta_negative'] / 1e6:.1f} M$")
        print("  增量 Top3 来源：" + "、".join(
            f"{x['name']}(+{x['delta'] / 1e6:.1f} M$, 占增量 {x['contrib'] * 100:.0f}%)"
            for x in contrib["gainers"][:3]))
    print(f"  月度峰值：{int(peak['month'])} 月 {IO.fmt_money(peak['value_usd'])}"
          f"（占累计 {IO.fmt_pct(peak['value_usd'] / v26)}）")
    print(f"  集中度（月度均值）：CR3 {IO.fmt_pct(summary['concentration']['cr3_2026'])} / "
          f"CR5 {IO.fmt_pct(summary['concentration']['cr5_2026'])} / "
          f"HHI {summary['concentration']['hhi_2026']:.0f}")
    print(f"  Top5 国家份额合计 {IO.fmt_pct(summary['share_top5'])}："
          + "、".join(f"{x['name']}({x['share'] * 100:.1f}%)" for x in summary["top_partners"][:5]))
    if summary["growth_quadrant"]["counts"]:
        print(f"  份额-增速象限样本 {summary['growth_quadrant']['n_sample']} 个市场：" + "、".join(
            f"{k} {v}" for k, v in summary["growth_quadrant"]["counts"].items()))
    print(f"\n已写出：{C.SUMMARY_JSON}")
    print(f"已写出：{C.MONTH_SUMMARY} / {C.PARTNER_SUMMARY} / {C.REGION_SUMMARY}")


if __name__ == "__main__":
    main()
