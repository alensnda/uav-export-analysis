# -*- coding: utf-8 -*-
"""04 可视化：12 张图，全部 matplotlib 静态 PNG（300dpi），中文字体统一。

全部图表采用金额口径（美元），不依赖数量字段。
缺少 2025 年基期时，同比类图表自动跳过并打印原因。

用法：python src/04_visualize.py
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from matplotlib.ticker import FuncFormatter, PercentFormatter

import config as C
import io_utils as IO
import region_map as RM

plt = C.setup_matplotlib()

FIG_INDEX: list[dict] = []


def save(fig, name: str, title: str, note: str = "") -> None:
    path = C.OUT_FIG / name
    fig.savefig(path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    size_kb = path.stat().st_size / 1024
    FIG_INDEX.append({"file": name, "title": title, "note": note, "size_kb": round(size_kb, 1)})
    print(f"  [OK] {name}  {size_kb:.0f} KB")


def skip(name: str, reason: str) -> None:
    print(f"  [跳过] {name}：{reason}")


def spread_labels(values, min_gap: float) -> np.ndarray:
    """把一组 y 值按最小间距摊开，避免文字互相压盖。"""
    vals = np.asarray(values, dtype=float)
    out = vals.copy()
    order = np.argsort(vals)
    for k in range(1, len(order)):
        prev, cur = order[k - 1], order[k]
        if out[cur] - out[prev] < min_gap:
            out[cur] = out[prev] + min_gap
    return out


def money_axis(ax, axis="y", unit="M"):
    if unit == "M":
        fmt = FuncFormatter(lambda x, _: f"{x / 1e6:,.0f}")
    else:
        fmt = FuncFormatter(lambda x, _: f"{x / 1e8:,.1f}")
    if axis == "y":
        ax.yaxis.set_major_formatter(fmt)
    else:
        ax.xaxis.set_major_formatter(fmt)


def finish(ax, title: str, ylabel: str = "", xlabel: str = ""):
    ax.set_title(title, fontsize=13, fontweight="bold", loc="left", pad=12)
    if ylabel:
        ax.set_ylabel(ylabel, fontsize=10)
    if xlabel:
        ax.set_xlabel(xlabel, fontsize=10)
    ax.grid(axis="y", color=C.C_GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def fig01(ms: pd.DataFrame) -> None:
    cur = ms[ms["year"] == C.YEAR_CUR].sort_values("month")
    if cur.empty:
        return skip("fig01", "无本期数据")
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 7.2), sharex=True,
                                   gridspec_kw={"height_ratios": [1.6, 1]})
    x = cur["month"].to_numpy()
    ax1.bar(x, cur["value_usd"], width=0.58, color=C.C_PRIMARY, alpha=0.88,
            label="出口额（百万美元）")
    ax1.set_ylim(0, cur["value_usd"].max() * 1.16)
    money_axis(ax1)
    finish(ax1, "月度出口额与环比：10 月为全年高点", "出口额（百万美元）")
    for xi, v in zip(x, cur["value_usd"]):
        ax1.text(xi, v, f"{v / 1e6:.0f}", ha="center", va="bottom", fontsize=8,
                 color=C.C_DARK)
    ax1.legend(loc="upper left", fontsize=9)

    mom = cur["value_usd"].pct_change() * 100
    ax2.bar(x, mom, width=0.5,
            color=[C.C_ACCENT if pd.notna(v) and v >= 0 else C.C_GREY for v in mom])
    ax2.axhline(0, color=C.C_DARK, linewidth=0.9)
    finish(ax2, "", "出口额环比（%）", "月份")
    for xi, v in zip(x, mom):
        if pd.notna(v):
            ax2.text(xi, v, f"{v:+.0f}", ha="center",
                     va="bottom" if v >= 0 else "top", fontsize=8)
    ax2.set_xticks(x)
    ax2.set_xticklabels([f"{m}月" for m in x])
    fig.tight_layout()
    save(fig, "fig01_月度出口额.png", "2026 年 1-10 月月度出口额与环比走势",
         "上半图为月度金额，下半图为环比增速。")


def fig02(ms: pd.DataFrame) -> None:
    if not (ms["year"] == C.YEAR_PRE).any():
        return skip("fig02", "缺少 2025 年同期数据")
    fig, ax = plt.subplots(figsize=(9.8, 5.4))
    w = 0.38
    for i, (year, color, label) in enumerate(
            ((C.YEAR_PRE, C.C_LIGHT, f"{C.YEAR_PRE} 年"),
             (C.YEAR_CUR, C.C_PRIMARY, f"{C.YEAR_CUR} 年"))):
        d = ms[ms["year"] == year].sort_values("month")
        if d.empty:
            continue
        ax.bar(d["month"] + (i - 0.5) * w, d["value_usd"], width=w, color=color,
               label=label)
    money_axis(ax)
    ax.set_xticks(list(C.MONTHS))
    ax.set_xticklabels([f"{m}月" for m in C.MONTHS])
    finish(ax, "月度出口额年度对比：2026 年多数月份高于上年", "出口额（百万美元）", "月份")
    ax.legend(loc="upper left", fontsize=9)
    cur = ms[ms["year"] == C.YEAR_CUR].set_index("month")
    for m in C.MONTHS:
        if m not in cur.index or pd.isna(cur.loc[m, "yoy_value"]):
            continue
        ax.annotate(f"{cur.loc[m, 'yoy_value'] * 100:+.0f}%",
                    (m, cur.loc[m, "value_usd"]), textcoords="offset points",
                    xytext=(0, 6), ha="center", fontsize=7.5, color=C.C_ACCENT)
    fig.tight_layout()
    save(fig, "fig02_月度额同比.png", "2025 与 2026 年月度出口额对比",
         "柱顶标注为 2026 年对上年同期的同比增速。")


def fig03(S: dict) -> None:
    c = S.get("contribution", {})
    if not c.get("available"):
        return skip("fig03", "缺少 2025 年同期数据")
    gain = [(x["name"], x["delta"] / 1e6) for x in c["gainers"][:8]]
    lose = [(x["name"], x["delta"] / 1e6) for x in c["losers"][:5]]
    items = sorted(gain + lose, key=lambda kv: kv[1])
    if not items:
        return skip("fig03", "无可用的贡献样本")

    fig, ax = plt.subplots(figsize=(9.8, 6.6))
    y = np.arange(len(items))
    vals = [v for _, v in items]
    ax.barh(y, vals, height=0.62,
            color=[C.C_ACCENT if v < 0 else C.C_PRIMARY for v in vals], alpha=0.9)
    ax.axvline(0, color=C.C_DARK, linewidth=1)
    vmax = max(abs(v) for v in vals) if vals else 1.0
    for yi, v in zip(y, vals):
        if abs(v) < 0.5:      # 变化量过小时不标注，避免与刻度文字重叠
            continue
        ax.annotate(f"{v:+,.1f}", (v, yi), textcoords="offset points",
                    xytext=(5 if v >= 0 else -5, 0), ha="left" if v >= 0 else "right",
                    va="center", fontsize=8.5, color=C.C_DARK)
    ax.set_xlim(min(0, min(vals) * 1.25), max(0, max(vals) * 1.18) + vmax * 0.05)
    ax.set_yticks(y)
    ax.set_yticklabels([n for n, _ in items], fontsize=9.5)

    finish(ax, f"增量贡献分解：累计增量 {c['delta_usd'] / 1e6:,.0f} 百万美元",
           "对累计出口额增量的贡献（百万美元）")
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color=C.C_GRID, linewidth=0.8)
    ax.text(0.015, 0.98,
            f"正贡献 {c['n_gainers']} 个市场合计 +{c['delta_positive'] / 1e6:,.0f}\n"
            f"负贡献 {c['n_losers']} 个市场合计 {c['delta_negative'] / 1e6:,.0f}\n"
            f"前五正贡献市场占全部正贡献 {c['top5_gain_share'] * 100:.0f}%",
            transform=ax.transAxes, ha="left", va="top", fontsize=9,
            bbox=dict(boxstyle="round,pad=0.5", facecolor="#F5F7FA", edgecolor=C.C_GRID))
    fig.tight_layout()
    save(fig, "fig03_增量贡献瀑布.png", "累计出口额增量的国别贡献分解",
         "蓝条为正向贡献、橙条为负向贡献，仅列示贡献最大的市场。")


def fig04(p: pd.DataFrame, top_n: int = C.TOP_N) -> None:
    d = p.nlargest(top_n, "value_2026").iloc[::-1]
    if d.empty:
        return skip("fig04", "无伙伴数据")
    fig, ax = plt.subplots(figsize=(9.6, 7.2))
    y = np.arange(len(d))
    ax.barh(y, d["value_2026"], color=C.C_PRIMARY, alpha=0.9, height=0.62)
    money_axis(ax, "x")
    if d["value_2025"].notna().any():
        ax.scatter(d["value_2025"], y, color=C.C_ACCENT, zorder=3, s=42,
                   label="2025 年同期")
        ax.legend(loc="lower right", fontsize=9)
    for yi, (v, s) in enumerate(zip(d["value_2026"], d["share_2026"])):
        ax.text(v, yi, f"  {v / 1e6:,.0f}（{s * 100:.1f}%）", va="center", fontsize=8,
                color=C.C_DARK)
    ax.set_yticks(y)
    ax.set_yticklabels(d["partner_name"], fontsize=9.5)
    finish(ax, f"2026 年 1-10 月出口目的地 Top{top_n}", "出口额（百万美元）")
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color=C.C_GRID, linewidth=0.8)
    fig.tight_layout()
    save(fig, "fig04_伙伴Top15.png", f"出口目的地 Top{top_n} 金额与份额",
         "头部市场集中于中国香港、德国等转口与工业需求地。")


def fig05(p: pd.DataFrame, top_n: int = C.TOP_N_SHARE) -> None:
    if p["share_2025"].isna().all():
        return skip("fig05", "缺少 2025 年同期数据")
    d = p.nlargest(top_n, "value_2026")[["partner_name", "share_2025", "share_2026"]].copy()
    d = d[d["share_2025"].notna()].reset_index(drop=True)
    if d.empty:
        return skip("fig05", "基期份额缺失")

    left = (d["share_2025"] * 100).to_numpy()
    right = (d["share_2026"] * 100).to_numpy()
    fig, ax = plt.subplots(figsize=(8.8, 7.6))
    lo, hi = min(left.min(), right.min()), max(left.max(), right.max())
    pad = max((hi - lo) * 0.14, 0.4)
    ax.set_ylim(lo - pad, hi + pad)
    gap = (hi - lo + 2 * pad) / 18
    ly, ry = spread_labels(left, gap), spread_labels(right, gap)

    for i, row in d.iterrows():
        color = C.C_PRIMARY if row["share_2026"] >= row["share_2025"] else C.C_GREY
        ax.plot([0, 1], [left[i], right[i]], color=color, linewidth=1.8, alpha=0.9, zorder=2)
        ax.scatter([0, 1], [left[i], right[i]], color=color, s=26, zorder=3)
        # 标签引线，避免摊开后的文字与实际位置脱节
        ax.plot([-0.055, 0], [ly[i], left[i]], color=color, linewidth=0.6, alpha=0.55, zorder=1)
        ax.plot([1, 1.055], [right[i], ry[i]], color=color, linewidth=0.6, alpha=0.55, zorder=1)
        ax.text(-0.075, ly[i], f"{row['partner_name']} {left[i]:.1f}%",
                ha="right", va="center", fontsize=8.5)
        ax.text(1.075, ry[i], f"{right[i]:.1f}%", ha="left", va="center", fontsize=8.5)

    ax.set_xlim(-0.62, 1.32)
    ax.set_xticks([0, 1])
    ax.set_xticklabels(["2025 年 1-10 月", "2026 年 1-10 月"], fontsize=10)
    ax.set_ylabel("出口份额（%）", fontsize=10)
    ax.set_title(f"前 {len(d)} 大目的地的份额迁移", fontsize=13, fontweight="bold", loc="left", pad=12)
    ax.grid(axis="y", color=C.C_GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    fig.tight_layout()
    save(fig, "fig05_份额迁移.png", "头部目的地份额的年度迁移（斜率图）",
         "蓝线为份额上升，灰线为份额下降。")


def fig06(con: pd.DataFrame) -> None:
    d = con[con["year"] == C.YEAR_CUR].sort_values("month")
    if d.empty:
        return skip("fig06", "无集中度数据")
    fig, ax = plt.subplots(figsize=(9.6, 5.4))
    ax.plot(d["month"], d["cr3"] * 100, color=C.C_PRIMARY, marker="o", linewidth=2.2, label="CR3")
    ax.plot(d["month"], d["cr5"] * 100, color=C.C_ACCENT, marker="s", linewidth=2.2, label="CR5")
    ax.set_ylabel("集中度（%）", fontsize=10)
    ax.set_ylim(0, max(d["cr5"].max() * 130, 10))
    ax2 = ax.twinx()
    ax2.plot(d["month"], d["hhi"], color=C.C_DARK, marker="^", linewidth=1.6,
             linestyle="--", label="HHI（右轴）")
    ax2.set_ylabel("HHI（0-10000）", fontsize=10)
    ax2.spines["top"].set_visible(False)
    ax.set_xticks(list(C.MONTHS))
    ax.set_xticklabels([f"{m}月" for m in C.MONTHS])
    finish(ax, "月度市场集中度：CR3/CR5 与 HHI", "集中度（%）", "月份")
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="lower right", fontsize=9)
    fig.tight_layout()
    save(fig, "fig06_集中度.png", "月度市场集中度（CR3、CR5、HHI）",
         "HHI 远低于 1000，市场整体分散，但头部三国占据约三分之一。")


def fig07(p: pd.DataFrame) -> None:
    d = p[(p["value_2026"] >= C.SMALL_SAMPLE_USD) & p["yoy_value"].notna()].copy()
    if d.empty:
        return skip("fig07", "缺少 2025 年同期数据")
    fig, ax = plt.subplots(figsize=(10, 6.4))
    sizes = np.sqrt(d["value_2026"] / d["value_2026"].max()) * 1200
    ax.scatter(d["value_2026"], d["yoy_value"] * 100, s=sizes, alpha=0.55,
               color=C.C_PRIMARY, edgecolor="white", linewidth=0.8)
    ax.set_xscale("log")
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v / 1e6:,.0f}"))
    overall = p["value_2026"].sum() / p["value_2025"].sum() - 1
    ax.axhline(overall * 100, color=C.C_ACCENT, linestyle="--", linewidth=1.4,
               label=f"整体同比 {overall * 100:+.1f}%")
    ax.axhline(0, color=C.C_DARK, linewidth=0.9)
    for _, r in d.nlargest(10, "value_2026").iterrows():
        ax.annotate(r["partner_name"], (r["value_2026"], r["yoy_value"] * 100),
                    textcoords="offset points", xytext=(6, 4), fontsize=8.5, color=C.C_DARK)
    finish(ax, "规模与增速：大市场稳健，中小市场高度分化",
           "出口额同比（%）", "2026 年 1-10 月出口额（百万美元，对数轴）")
    ax.legend(loc="upper right", fontsize=9)
    fig.tight_layout()
    save(fig, "fig07_规模增速气泡.png", "目的地出口规模与同比增速",
         "气泡面积代表出口额；虚线为整体同比，线上方为跑赢大盘。")


def fig08(gq: pd.DataFrame) -> None:
    if gq is None or gq.empty:
        return skip("fig08", "缺少 2025 年同期数据")
    d = gq.copy()
    fig, ax = plt.subplots(figsize=(9.8, 6.8))
    x = d["yoy_pct"]
    y = d["delta_pp"]
    sizes = np.sqrt(d["value_2026"] / d["value_2026"].max()) * 1100
    colors = {"增速快·份额升": C.C_PRIMARY, "增速慢·份额降": C.C_ACCENT,
              "负增长·份额升": "#00A6A6", "负增长·份额降": C.C_GREY}
    for k, c in colors.items():
        m = d["quadrant"] == k
        if m.any():
            ax.scatter(x[m], y[m], s=sizes[m], color=c, alpha=0.6,
                       label=f"{k}（{int(m.sum())}）", edgecolor="white", linewidth=0.7)
    ax.axhline(0, color=C.C_DARK, linewidth=1)
    ax.axvline(0, color=C.C_DARK, linewidth=1)
    lim_x = min(250.0, float(np.nanpercentile(np.abs(x), 97)) * 1.15) or 250.0
    lim_y = np.nanpercentile(np.abs(y), 97) * 1.15 or 1
    ax.set_xlim(-lim_x, lim_x)
    ax.set_ylim(-lim_y, lim_y)
    for _, r in d.nlargest(9, "value_2026").iterrows():
        ax.annotate(r["partner_name"], (r["yoy_pct"], r["delta_pp"]),
                    textcoords="offset points", xytext=(7, 6), fontsize=8.5,
                    bbox=dict(boxstyle="round,pad=0.18", fc="white", ec="none", alpha=0.72))
    ax.set_xlabel("出口额同比（%）", fontsize=10)
    ax.set_ylabel("份额变化（百分点）", fontsize=10)
    ax.set_title("份额—增速四象限：谁在扩张、谁在失守", fontsize=13, fontweight="bold",
                 loc="left", pad=12)
    ax.grid(color=C.C_GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.legend(loc="upper left", fontsize=9, scatterpoints=1)
    fig.tight_layout()
    save(fig, "fig08_份额增速四象限.png", "主要目的地的份额变化与增速四象限",
         "横轴为金额同比、纵轴为份额变化，气泡大小代表出口额。")


def fig09(df: pd.DataFrame) -> None:
    cur = df[df["year"] == C.YEAR_CUR]
    if cur.empty:
        return skip("fig09", "无本期数据")
    piv = (cur.pivot_table(index="month", columns="region", values="value_usd", aggfunc="sum")
              .reindex(list(C.MONTHS)).fillna(0.0))
    order = piv.sum().sort_values(ascending=False).index.tolist()
    piv = piv[order]
    fig, ax = plt.subplots(figsize=(10, 5.8))
    colors = C.PALETTE * 3
    ax.stackplot(piv.index, [piv[c].to_numpy() / 1e6 for c in order],
                 labels=order, colors=colors[:len(order)], alpha=0.9)
    money_axis(ax)
    ax.set_xticks(list(C.MONTHS))
    ax.set_xticklabels([f"{m}月" for m in C.MONTHS])
    ax.set_xlim(min(C.MONTHS), max(C.MONTHS))
    finish(ax, "月度出口额的区域结构（堆叠）", "出口额（百万美元）", "月份")
    ax.legend(loc="upper left", fontsize=8, ncol=2)
    fig.tight_layout()
    save(fig, "fig09_区域堆叠.png", "月度出口额的区域构成",
         "港澳台、欧盟、东盟为前三大区域，结构在月度间基本稳定。")


def fig10(r: pd.DataFrame) -> None:
    if r["share_2025"].isna().all():
        return skip("fig10", "缺少 2025 年同期数据")
    d = r.dropna(subset=["share_2025"]).head(12).iloc[::-1]
    if d.empty:
        return skip("fig10", "无区域对比数据")
    fig, ax = plt.subplots(figsize=(9.6, 6.4))
    y = np.arange(len(d))
    h = 0.36
    ax.barh(y + h / 2, d["share_2026"] * 100, height=h, color=C.C_PRIMARY, label="2026 年")
    ax.barh(y - h / 2, d["share_2025"] * 100, height=h, color=C.C_LIGHT, label="2025 年")
    for yi, v in zip(y + h / 2, d["share_2026"] * 100):
        ax.text(v, yi, f" {v:.1f}%", va="center", fontsize=8)
    ax.set_yticks(y)
    ax.set_yticklabels(d["region"], fontsize=9.5)
    ax.xaxis.set_major_formatter(PercentFormatter(decimals=0))
    finish(ax, "区域份额对比：2025 与 2026 年", "份额（%）")
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color=C.C_GRID, linewidth=0.8)
    ax.legend(loc="lower right", fontsize=9)
    fig.tight_layout()
    save(fig, "fig10_区域份额对比.png", "主要区域出口份额的年度对比",
         "各区域份额变动温和，欧盟与东盟的相对位次是观察重点。")


def fig11(df: pd.DataFrame, top_n: int = C.TOP_N) -> None:
    cur = df[df["year"] == C.YEAR_CUR]
    pre = df[df["year"] == C.YEAR_PRE]
    if cur.empty or pre.empty:
        return skip("fig11", "缺少 2025 年同期数据")
    top = cur.groupby("partner_name")["value_usd"].sum().nlargest(top_n).index.tolist()
    a = cur[cur["partner_name"].isin(top)].pivot_table(
        index="partner_name", columns="month", values="value_usd", aggfunc="sum").reindex(
        index=top, columns=list(C.MONTHS))
    b = pre[pre["partner_name"].isin(top)].pivot_table(
        index="partner_name", columns="month", values="value_usd", aggfunc="sum").reindex(
        index=top, columns=list(C.MONTHS))
    yoy = (a / b - 1).replace([np.inf, -np.inf], np.nan)
    if yoy.notna().sum().sum() < 10:
        return skip("fig11", "同比样本不足")
    fig, ax = plt.subplots(figsize=(10, 7))
    data = yoy.to_numpy(dtype=float) * 100
    vmax = min(250.0, float(np.nanpercentile(np.abs(data), 95)))
    vmax = vmax if np.isfinite(vmax) and vmax > 0 else 100.0
    im = ax.imshow(np.clip(data, -vmax, vmax), aspect="auto", cmap="RdYlGn",
                   vmin=-vmax, vmax=vmax)
    ax.set_xticks(range(len(C.MONTHS)))
    ax.set_xticklabels([f"{m}月" for m in C.MONTHS], fontsize=9)
    ax.set_yticks(range(len(top)))
    ax.set_yticklabels(top, fontsize=9.5)
    for i in range(len(top)):
        for j in range(len(C.MONTHS)):
            v = data[i, j]
            if np.isfinite(v):
                ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=7,
                        color="#1F2937")
            else:
                ax.text(j, i, "—", ha="center", va="center", fontsize=7, color=C.C_GREY)
    ax.set_title(f"Top{top_n} 目的地的月度出口额同比（%）", fontsize=13, fontweight="bold",
                 loc="left", pad=12)
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
    cb.set_label("同比（%）", fontsize=9)
    ax.set_xticks(np.arange(-.5, len(C.MONTHS), 1), minor=True)
    ax.set_yticks(np.arange(-.5, len(top), 1), minor=True)
    ax.grid(which="minor", color="white", linewidth=1.2)
    ax.tick_params(which="minor", length=0)
    fig.tight_layout()
    save(fig, "fig11_国别增速热力图.png", f"Top{top_n} 目的地月度出口额同比热力图",
         "绿色为同比增长、红色为同比下降；空白表示基期无贸易。")


def fig12(mode: pd.DataFrame) -> None:
    d = mode.sort_values(mode.columns[1], ascending=True)
    col = C.YEAR_CUR if C.YEAR_CUR in mode.columns else mode.columns[1]
    fig, ax = plt.subplots(figsize=(9.2, 4.6))
    y = np.arange(len(d))
    ax.barh(y, d[col] / 1e6, color=C.C_PRIMARY, height=0.6)
    money_axis(ax, "x")
    for yi, (v, s) in enumerate(zip(d[col], d["share_2026"])):
        ax.text(v / 1e6, yi, f" {v / 1e6:,.0f}（{s * 100:.2f}%）", va="center", fontsize=8.5)
    ax.set_yticks(y)
    ax.set_yticklabels(d["mode_name"], fontsize=9.5)
    finish(ax, "贸易方式结构：一般贸易近乎垄断", "出口额（百万美元）")
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color=C.C_GRID, linewidth=0.8)
    fig.tight_layout()
    save(fig, "fig12_贸易方式结构.png", "按贸易方式划分的出口额结构",
         "一般贸易占比接近 100%，说明出口以自主生产、自主品牌方式为主。")


def fig13(df: pd.DataFrame, top_n: int = 60) -> None:
    """目的地长尾：累计覆盖曲线，尾部合并为一句注释。"""
    cur = df[df["year"] == C.YEAR_CUR]
    if cur.empty:
        return skip("fig13", "无本期数据")
    s = cur.groupby("partner_name")["value_usd"].sum().sort_values(ascending=False)
    total = float(s.sum()) or 1.0
    n = int(len(s))
    head = s.head(top_n)
    cum = (head.cumsum() / total * 100).to_numpy()
    fig, ax = plt.subplots(figsize=(9.6, 5.4))
    xs = np.arange(1, len(head) + 1)
    ax.step(xs, cum, where="post", color=C.C_PRIMARY, linewidth=2, label="累计覆盖")
    ax.fill_between(xs, cum, step="post", color=C.C_PRIMARY, alpha=0.12)
    for k, c in ((10, C.C_ACCENT), (20, "#00A6A6"), (50, C.C_DARK)):
        if n >= k:
            v = float(s.head(k).sum() / total * 100)
            ax.scatter([k], [v], s=46, color=c, zorder=5)
            ax.annotate(f"前 {k} 名 {v:.1f}%", (k, v), textcoords="offset points",
                        xytext=(9, -13), fontsize=9)
    tail = 100 - (cum[-1] if len(cum) else 0)
    ax.set_xlim(1, len(head))
    ax.set_ylim(0, 104)
    finish(ax, f"目的地长尾：前 20 名覆盖 {s.head(20).sum() / total * 100:.1f}% 的金额",
           "累计覆盖（%）", "目的地名次")
    ax.legend(loc="lower right", fontsize=9)
    fig.tight_layout()
    save(fig, "fig13_市场长尾曲线.png", "目的地金额的累计覆盖曲线",
         f"共 {n} 个市场；第 {top_n} 名之后 {n - top_n} 个市场合计仅 {tail:.1f}%。")


def fig14(df: pd.DataFrame) -> None:
    """市场分层：按金额分位四等分，对比市场数与金额占比。"""
    cur = df[df["year"] == C.YEAR_CUR]
    if cur.empty:
        return skip("fig14", "无本期数据")
    s = cur.groupby("partner_name")["value_usd"].sum().sort_values(ascending=False)
    total = float(s.sum()) or 1.0
    n = int(len(s))
    k = max(1, int(np.ceil(n / 4)))
    labels, counts, shares = [], [], []
    for i, name in enumerate(["头部 25%", "中上 25%", "中下 25%", "尾部 25%"]):
        part = s.iloc[i * k:(i + 1) * k]
        if part.empty:
            continue
        labels.append(name)
        counts.append(int(len(part)))
        shares.append(float(part.sum() / total * 100))
    fig, ax = plt.subplots(figsize=(9.4, 5.2))
    x = np.arange(len(labels))
    ax.bar(x, counts, width=0.55, color=C.C_LIGHT, label="市场数")
    ax.set_ylabel("市场数（个）", fontsize=10)
    ax.set_ylim(0, max(counts) * 1.22)
    ax2 = ax.twinx()
    ax2.plot(x, shares, color=C.C_ACCENT, marker="o", linewidth=2, label="金额占比")
    for xi, v in zip(x, shares):
        ax2.annotate(f"{v:.2f}%", (xi, v), textcoords="offset points", xytext=(0, 9),
                     ha="center", fontsize=9, color=C.C_ACCENT)
    ax2.set_ylabel("金额占比（%）", fontsize=10)
    ax2.set_ylim(0, max(shares) * 1.25)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=10)
    ax.grid(axis="y", color=C.C_GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper right", fontsize=9)
    ax.set_title(f"市场分层：四档各约 {k} 个市场，金额高度集中", fontsize=13,
                 fontweight="bold", loc="left", pad=12)
    fig.tight_layout()
    save(fig, "fig14_市场分层.png", "按分位数四等分的市场分层",
         f"每档约 {k} 个市场；头部 25% 占据 {shares[0]:.2f}% 的金额。")


def fig15(df: pd.DataFrame) -> None:
    """市场进出：新增 / 存量 / 流失 的市场数与金额。"""
    cur = df[df["year"] == C.YEAR_CUR].groupby("partner_name")["value_usd"].sum()
    pre = df[df["year"] == C.YEAR_PRE].groupby("partner_name")["value_usd"].sum()
    if pre.empty:
        return skip("fig15", "缺少 2025 年同期数据")
    new = cur.index.difference(pre.index)
    lost = pre.index.difference(cur.index)
    keep = cur.index.intersection(pre.index)
    labels = ["新增", "存量", "流失"]
    counts = [len(new), len(keep), len(lost)]
    amts = [float(cur.reindex(new).fillna(0).sum()) / 1e6,
            float(cur.loc[keep].sum()) / 1e6,
            float(pre.reindex(lost).fillna(0).sum()) / 1e6]
    colors = ["#00A6A6", C.C_PRIMARY, C.C_GREY]
    fig, ax = plt.subplots(figsize=(8.6, 4.8))
    x = np.arange(len(labels))
    ax.bar(x, counts, width=0.5, color=colors)
    for xi, c, a in zip(x, counts, amts):
        ax.annotate(f"{c} 个 · {a:,.1f} M$", (xi, c), textcoords="offset points",
                    xytext=(0, 5), ha="center", fontsize=9)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=10)
    ax.set_ylabel("市场数（个）", fontsize=10)
    ax.set_ylim(0, max(counts) * 1.2)
    finish(ax, f"市场进出：新增 {len(new)} 个市场只带来 {amts[0]:,.1f} M$", "市场数（个）")
    ax.grid(axis="x", visible=False)
    fig.tight_layout()
    save(fig, "fig15_市场进出.png", "2025 至 2026 年的市场新增与流失",
         f"2026 年 {len(cur)} 个市场 = 存量 {len(keep)} + 新增 {len(new)}；"
         f"流失 {len(lost)} 个，带走 {amts[2]:,.1f} M$。")


def fig16(df: pd.DataFrame) -> None:
    """新增市场在 2026 年的首次出现月份分布。"""
    cur = df[df["year"] == C.YEAR_CUR]
    pre = df[df["year"] == C.YEAR_PRE]
    if cur.empty or pre.empty:
        return skip("fig16", "缺少 2025 年同期数据")
    new = set(cur["partner_name"]) - set(pre["partner_name"])
    sub = cur[cur["partner_name"].isin(new)]
    first = sub.groupby("partner_name")["month"].min()
    months = list(C.MONTHS)
    counts = [int((first == m).sum()) for m in months]
    fig, ax = plt.subplots(figsize=(8.8, 4.6))
    x = np.arange(len(months))
    ax.bar(x, counts, width=0.5, color="#00A6A6")
    for xi, v in zip(x, counts):
        if v:
            ax.annotate(str(v), (xi, v), textcoords="offset points", xytext=(0, 4),
                        ha="center", fontsize=9)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{m}月" for m in months], fontsize=9.5)
    ax.set_ylabel("新增市场数（个）", fontsize=10)
    ax.set_ylim(0, max(counts) * 1.25 if max(counts) else 1)
    finish(ax, f"新增市场首次出现月份：全年 {len(new)} 个", "新增市场数（个）")
    ax.grid(axis="x", visible=False)
    fig.tight_layout()
    save(fig, "fig16_新增市场月份.png", "2026 年新增市场的首次出现月份",
         "仅统计本期有、基期无贸易的市场；1 月与 3 月为新增高峰。")


def main() -> None:
    IO.section("04 可视化：生成图表")
    ms = IO.read_table(C.MONTH_SUMMARY)
    p = IO.read_table(C.PARTNER_SUMMARY)
    r = IO.read_table(C.REGION_SUMMARY)
    df = IO.read_table(C.CLEAN_FLAT)
    con = IO.read_table(C.OUT_TAB / "concentration.csv")
    mode = IO.read_table(C.OUT_TAB / "trade_mode.csv")
    summary = IO.read_json(C.SUMMARY_JSON)
    gq_path = C.OUT_TAB / "growth_quadrant.csv"
    gq = IO.read_table(gq_path) if gq_path.exists() else pd.DataFrame()

    # 清掉上一轮遗留的图，避免报告误用旧图（文件改名后尤其重要）
    for old in C.OUT_FIG.glob("*.png"):
        old.unlink()

    fig01(ms)
    fig02(ms)
    fig03(summary)
    fig04(p)
    fig05(p)
    fig06(con)
    fig07(p)
    fig08(gq)
    fig09(df)
    fig10(r)
    fig11(df)
    fig12(mode)
    fig13(df)
    fig14(df)
    fig15(df)
    fig16(df)

    IO.write_json(FIG_INDEX, C.OUT_FIG / "figure_index.json")
    print(f"\n共生成 {len(FIG_INDEX)} 张图，索引：{C.OUT_FIG / 'figure_index.json'}")


if __name__ == "__main__":
    main()
