# -*- coding: utf-8 -*-
"""06 看板：把 summary.json 与结果表装配成单文件全屏数据大屏（ECharts 与主视觉图内联，离线可用）。

产出：output/dashboard.html
用法：python src/06_dashboard.py
"""
from __future__ import annotations

import base64
import io
import json
import math
from datetime import datetime

import pandas as pd

import config as C
import io_utils as IO

ASSETS = C.PROJECT_ROOT / "src" / "assets" / "echarts.min.js"
HERO = C.PROJECT_ROOT / "src" / "assets" / "drone-hero.jpg"
OUT_HTML = C.PROJECT_ROOT / "output" / "dashboard.html"

QUAD_ORDER = ["增速快·份额升", "增速慢·份额降", "负增长·份额升", "负增长·份额降"]


def _num(v, digits: int = 2):
    """NaN / inf → None，其余转 float 并保留位数，保证嵌入 JSON 合法。"""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, digits)


def _clip_range(values, lo_cap: float | None = None,
                hi_cap: float | None = None, q: float = 0.02) -> dict:
    """展示用裁剪区间：先取分位，再用硬界限收紧，避免小基数市场的极端同比把坐标轴压扁。"""
    s = pd.Series([v for v in values if v is not None], dtype="float64")
    if s.empty:
        return {"lo": None, "hi": None}
    lo = float(s.quantile(q))
    hi = float(s.quantile(1 - q))
    if lo_cap is not None:
        lo = max(lo, lo_cap)
    if hi_cap is not None:
        hi = min(hi, hi_cap)
    return {"lo": _num(lo, 1), "hi": _num(hi, 1)}


def _col(df: pd.DataFrame, name: str, default=None):
    return df[name] if name in df.columns else pd.Series([default] * len(df))


def hero_data_uri(path, max_w: int = 1920, quality: int = 72) -> str:
    """把主视觉图压成 JPEG 并转 base64，避免 HTML 体积失控。"""
    from PIL import Image

    im = Image.open(path).convert("RGB")
    if im.width > max_w:
        im = im.resize((max_w, int(im.height * max_w / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def region_month(df: pd.DataFrame) -> dict:
    """区域 × 月度金额（百万美元）。全量大区、按 2026 总额降序，口径与 fig09 一致（不做合并）。

    区域口径取自 02 落盘的 region 列，不新增字段。
    """
    cur = df[df["year"] == C.YEAR_CUR]
    months = sorted(cur["month"].unique().tolist())
    order = cur.groupby("region")["value_usd"].sum().sort_values(ascending=False)
    series = []
    for rg in order.index.tolist():
        s = (cur[cur["region"] == rg].groupby("month")["value_usd"].sum()
             .reindex(months).fillna(0.0))
        series.append({"name": str(rg), "data": [_num(v / 1e6, 1) for v in s]})
    return {"months": months, "series": series}


def heatmap(df: pd.DataFrame, top_n: int = 15) -> dict:
    """头部市场的月度同比热力图（%），仅用金额与去年同月金额计算；Top15 与 fig11 一致。"""
    g = df.groupby(["partner_name", "year", "month"])["value_usd"].sum().reset_index()
    p26 = g[g["year"] == C.YEAR_CUR].pivot_table(
        index="partner_name", columns="month", values="value_usd", aggfunc="sum")
    p25 = g[g["year"] == C.YEAR_PRE].pivot_table(
        index="partner_name", columns="month", values="value_usd", aggfunc="sum")
    if p26.empty or p25.empty:
        return {"partners": [], "months": [], "data": [], "vmin": 0, "vmax": 0}
    top = p26.sum(axis=1).nlargest(top_n).index.tolist()
    months = sorted(p26.columns.tolist())
    cells, vals = [], []
    for yi, name in enumerate(top):
        for xi, m in enumerate(months):
            a = p26.loc[name, m] if m in p26.columns else None
            b = p25.loc[name, m] if (name in p25.index and m in p25.columns) else None
            if a is None or pd.isna(a) or b is None or pd.isna(b) or not b:
                continue
            v = _num((a / b - 1) * 100, 1)
            if v is None:
                continue
            cells.append([xi, yi, v])
            vals.append(v)
    s = pd.Series(vals, dtype="float64")
    # 着色谱对称且设上限：小基数市场的极端同比会把色阶压扁，超出部分按端点着色
    w = min(max(float(s.abs().quantile(0.90)), 50.0), 250.0)
    return {"partners": [str(x) for x in top], "months": months, "data": cells,
            "vmin": _num(-w, 1), "vmax": _num(w, 1), "clip": w}


def region_contrib(r: pd.DataFrame) -> dict:
    """各大区对年度增量的贡献（百万美元），由 region_summary 既有的 2026/2025 金额相减得到。"""
    if "value_2025" not in r.columns or r["value_2025"].isna().all():
        return {"names": [], "delta": []}
    d = r.dropna(subset=["value_2025"]).copy()
    d["delta_m"] = (d["value_2026"] - d["value_2025"]) / 1e6
    d = d.sort_values("delta_m", ascending=False)
    return {"names": [str(x) for x in d["region"]],
            "delta": [_num(v, 1) for v in d["delta_m"]]}


def cumulative(monthly: dict) -> dict:
    """累计出口额与累计同比（百万美元、%）。"""
    def run(values):
        out, acc = [], 0.0
        for v in values:
            acc += (v or 0.0)
            out.append(_num(acc, 1))
        return out

    cur = run(monthly["cur"])
    pre = run(monthly["pre"]) if monthly["pre"] else []
    yoy = []
    for i, v in enumerate(cur):
        base = pre[i] if i < len(pre) and pre[i] else None
        yoy.append(_num((v / base - 1) * 100, 1) if base else None)
    return {"months": monthly["months"], "cur": cur, "pre": pre, "yoy": yoy}


def lorenz(df, top_n=60) -> dict:
    """目的地金额降序的累计覆盖曲线（%）。尾部市场不画，改为文字备注合计占比。"""
    cur = df[df["year"] == C.YEAR_CUR]
    s = cur.groupby("partner_name")["value_usd"].sum().sort_values(ascending=False)
    total = float(s.sum()) or 1.0
    n = int(len(s))
    head = s.head(top_n)
    cum = (head.cumsum() / total * 100).tolist()
    return {
        "n": n,
        "ranks": list(range(1, len(head) + 1)),
        "cum": [_num(v, 1) for v in cum],
        "top10": _num(float(s.head(10).sum()) / total * 100, 1),
        "top20": _num(float(s.head(20).sum()) / total * 100, 1),
        "top50": _num(float(s.head(50).sum()) / total * 100, 1),
        "tail_n": max(0, n - top_n),
        "tail_share": _num(max(0.0, 100 - (cum[-1] if cum else 0)), 1),
    }


def tiers(df) -> dict:
    """按金额分位四等分：每档市场数≈n/4，对比市场数与金额占比。"""
    cur = df[df["year"] == C.YEAR_CUR]
    s = cur.groupby("partner_name")["value_usd"].sum().sort_values(ascending=False)
    total = float(s.sum()) or 1.0
    n = int(len(s))
    k = max(1, math.ceil(n / 4))
    labels, counts, shares = [], [], []
    for i, name in enumerate(["头部 25%", "中上 25%", "中下 25%", "尾部 25%"]):
        part = s.iloc[i * k:(i + 1) * k]
        if part.empty:
            continue
        labels.append(name)
        counts.append(int(len(part)))
        shares.append(_num(float(part.sum()) / total * 100, 2))
    return {"labels": labels, "counts": counts, "shares": shares, "n": n}


def churn(df) -> dict:
    """2025→2026 市场进出：新增 / 存量 / 流失 的市场数与金额（百万美元）。"""
    cur = df[df["year"] == C.YEAR_CUR].groupby("partner_name")["value_usd"].sum()
    pre = df[df["year"] == C.YEAR_PRE].groupby("partner_name")["value_usd"].sum()
    if pre.empty:
        return {"labels": [], "counts": [], "cur_m": [], "pre_m": []}
    new = cur.index.difference(pre.index)
    lost = pre.index.difference(cur.index)
    keep = cur.index.intersection(pre.index)
    return {
        "labels": ["新增", "存量", "流失"],
        "counts": [int(len(new)), int(len(keep)), int(len(lost))],
        "cur_m": [_num(float(cur.reindex(new).fillna(0).sum()) / 1e6, 1),
                  _num(float(cur.loc[keep].sum()) / 1e6, 1), 0.0],
        "pre_m": [0.0,
                  _num(float(pre.loc[keep].sum()) / 1e6, 1),
                  _num(float(pre.reindex(lost).fillna(0).sum()) / 1e6, 1)],
    }


def first_seen(df) -> dict:
    """2026 新增市场（2025 无记录）在当年首次出现的月份分布。"""
    cur = df[df["year"] == C.YEAR_CUR]
    pre = df[df["year"] == C.YEAR_PRE]
    months = sorted(cur["month"].unique().tolist())
    if pre.empty:
        return {"months": months, "counts": [0] * len(months), "n_new": 0}
    new = set(cur["partner_name"]) - set(pre["partner_name"])
    sub = cur[cur["partner_name"].isin(new)]
    first = sub.groupby("partner_name")["month"].min()
    return {"months": months,
            "counts": [int((first == m).sum()) for m in months],
            "n_new": int(len(new))}


def market_series(df, months) -> dict:
    """每个市场的月度金额（百万美元），用于选中市场时在月度图上叠加曲线。"""
    cur = df[df["year"] == C.YEAR_CUR]
    if cur.empty:
        return {}
    m = (cur.groupby(["partner_name", "month"])["value_usd"].sum()
         .unstack(fill_value=0.0).reindex(columns=months, fill_value=0.0))
    return {str(k): [_num(v / 1e6, 1) for v in row] for k, row in m.iterrows()}


def market_rows(p: pd.DataFrame, gq: pd.DataFrame) -> list:
    """全量市场清单：金额、份额、同比、份额变化、增量与象限，供搜索、选中卡与表格使用。"""
    q = {}
    if not gq.empty:
        for _, x in gq.iterrows():
            q[str(x["partner_name"])] = (str(x["quadrant"]), _num(x["delta_pp"], 2),
                                         _num(x["yoy_pct"], 1))
    has_pre = "value_2025" in p.columns
    out = []
    for _, x in p.iterrows():
        name = str(x["partner_name"])
        v26 = float(x["value_2026"]) if pd.notna(x["value_2026"]) else 0.0
        if v26 <= 0:            # 仅 2025 有记录的市场不计入 2026 目的市场
            continue
        v25 = (float(x["value_2025"]) if has_pre and pd.notna(x["value_2025"]) else None)
        quad, dpp, yy = q.get(name, (None, None, None))
        out.append({
            "n": name,
            "r": str(x["region"]),
            "v": _num(v26 / 1e6, 1),
            "s": _num(float(x["share_2026"]) * 100, 2) if pd.notna(x["share_2026"]) else None,
            "y": yy,
            "d": dpp,
            "dm": _num((v26 - v25) / 1e6, 1) if v25 is not None else None,
            "q": quad,
        })
    out.sort(key=lambda z: -(z["v"] or 0))
    return out


def build_payload() -> dict:
    S = IO.read_json(C.SUMMARY_JSON)
    ms = IO.read_table(C.MONTH_SUMMARY)
    p = IO.read_table(C.PARTNER_SUMMARY)
    r = IO.read_table(C.REGION_SUMMARY)
    con = IO.read_table(C.OUT_TAB / "concentration.csv")
    mode = IO.read_table(C.OUT_TAB / "trade_mode.csv")
    contrib = IO.read_table(C.OUT_TAB / "contribution.csv")
    gq = IO.read_table(C.OUT_TAB / "growth_quadrant.csv")

    cur = ms[ms["year"] == C.YEAR_CUR].sort_values("month")
    pre = ms[ms["year"] == C.YEAR_PRE].sort_values("month")
    months = cur["month"].astype(int).tolist()

    monthly = {
        "months": months,
        "cur": [_num(v / 1e6, 1) for v in cur["value_usd"]],
        "pre": [_num(v / 1e6, 1) for v in pre["value_usd"]] if not pre.empty else [],
        "yoy": [_num(v * 100, 1) for v in _col(cur, "yoy_value")],
    }

    if not contrib.empty:
        c = contrib.copy()
        c["delta_m"] = c["delta"] / 1e6
        gain = c[c["delta_m"] > 0].nlargest(6, "delta_m")
        lose = c[c["delta_m"] < 0].nsmallest(4, "delta_m")
        sel = pd.concat([lose, gain]).sort_values("delta_m")
        contribution = {
            "names": sel["partner_name"].tolist(),
            "values": [_num(v, 1) for v in sel["delta_m"]],
            "colors": ["#FF7A45" if v < 0 else "#37C2FF" for v in sel["delta_m"]],
            "gainers": int((c["delta_m"] > 0).sum()),
            "losers": int((c["delta_m"] < 0).sum()),
            "pos_sum": _num(c.loc[c["delta_m"] > 0, "delta_m"].sum(), 1),
            "neg_sum": _num(c.loc[c["delta_m"] < 0, "delta_m"].sum(), 1),
        }
    else:
        contribution = {"names": [], "values": [], "colors": [], "gainers": 0,
                        "losers": 0, "pos_sum": 0, "neg_sum": 0}

    top = p.nlargest(10, "value_2026")
    top10 = {
        "names": top["partner_name"].tolist(),
        "values": [_num(v / 1e6, 1) for v in top["value_2026"]],
        "shares": [_num(v * 100, 2) for v in top["share_2026"]],
        "yoy": [_num(v * 100, 1) for v in _col(top, "yoy_value")],
        "regions": top["region"].tolist(),
    }

    pts = []
    if not gq.empty:
        vmax = float(gq["value_2026"].max()) or 1.0
        for _, x in gq.iterrows():
            pts.append({
                "name": str(x["partner_name"]),
                "region": str(x["region"]),
                "x": _num(x["yoy_pct"], 1),
                "y": _num(x["delta_pp"], 2),
                "v": _num(x["value_2026"] / 1e6, 1),
                "size": int(6 + 20 * math.sqrt(max(float(x["value_2026"]), 0) / vmax)),
                "quad": str(x["quadrant"]),
            })
    quad = {"points": pts, "order": QUAD_ORDER,
            "counts": S["growth_quadrant"]["counts"],
            "xclip": _clip_range([p["x"] for p in pts], lo_cap=-100, hi_cap=250)}

    regions = {
        "names": r["region"].tolist(),
        "cur": [_num(v * 100, 2) for v in r["share_2026"]],
        "pre": [_num(v * 100, 2) if pd.notna(v) else None for v in _col(r, "share_2025")],
        "value": [_num(v / 1e6, 1) for v in r["value_2026"]],
    }

    c26 = con[con["year"] == C.YEAR_CUR].sort_values("month")
    concentration = {
        "months": c26["month"].astype(int).tolist(),
        "cr3": [_num(v * 100, 1) for v in c26["cr3"]],
        "cr5": [_num(v * 100, 1) for v in c26["cr5"]],
        "hhi": [_num(v, 0) for v in c26["hhi"]],
    }

    modes_df = mode.head(4)
    modes = {
        "items": [{"name": str(x["mode_name"]),
                   "share": _num(float(x["share_2026"]) * 100, 2)}
                  for _, x in modes_df.iterrows()],
        "others_share": _num(max(0.0, 100 - float(modes_df["share_2026"].sum() * 100)), 2),
        "n_modes": int(S["trade_mode"]["n_modes"]),
    }

    hl = S["headline"]
    flat = IO.read_table(C.CLEAN_FLAT)
    return {
        "meta": {
            "title": "2026 无人机出口市场结构全景",
            "subtitle": f"HS {S['meta']['hs_code']} {S['meta']['hs_name']} · 出口 · 美元金额口径",
            "generated_at": S["generated_at"],
            "has_yoy": S["meta"]["has_yoy"],
            "n_partners": S["meta"]["n_partners_2026"],
            "n_modes": S["meta"]["n_modes_2026"],
            "n_regions": S["meta"]["n_regions_2026"],
            "rows_clean": S["meta"]["rows_clean"],
        },
        "kpi": {
            "value_yi": _num(hl["value_2026"] / 1e8, 2),
            "yoy": _num(hl["yoy_value"] * 100, 1) if hl["yoy_value"] is not None else None,
            "delta_m": _num(S["contribution"].get("delta_usd", 0) / 1e6, 1),
            "top5": _num(S["share_top5"] * 100, 1),
            "cr3": _num(S["concentration"]["cr3_2026"] * 100, 1),
            "cr5": _num(S["concentration"]["cr5_2026"] * 100, 1),
            "hhi": _num(S["concentration"]["hhi_2026"], 0),
            "peak_month": S["months"]["peak"]["month"],
            "peak_value": _num(S["months"]["peak"]["value"] / 1e6, 1),
            "avg_month": _num(S["months"]["avg_month_value"] / 1e6, 1),
            "general_share": _num(S["trade_mode"]["general_share"] * 100, 2),
        },
        "monthly": monthly,
        "contribution": contribution,
        "top10": top10,
        "quadrant": quad,
        "regions": regions,
        "concentration": concentration,
        "modes": modes,
        "region_month": region_month(flat),
        "region_contrib": region_contrib(r),
        "heatmap": heatmap(flat),
        "cumulative": cumulative(monthly),
        "lorenz": lorenz(flat),
        "tiers": tiers(flat),
        "churn": churn(flat),
        "first_seen": first_seen(flat),
        "markets": market_rows(p, gq),
        "series_by_market": market_series(flat, months),
    }


HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' fill='%2304101C'/%3E%3Crect x='6' y='14' width='20' height='2' fill='%2337C2FF'/%3E%3Ccircle cx='16' cy='18' r='4' fill='%2337C2FF'/%3E%3C/svg%3E">
<style>
  :root{
    --bg0:#04101C; --bg1:#082540; --bg2:#0B2E4E;
    --panel:rgba(12,40,66,.66); --edge:rgba(74,146,204,.26); --edge2:rgba(74,146,204,.12);
    --txt:#E2EFF9; --sub:#7FA3C0; --dim:#54718A;
    --cyan:#37C2FF; --blue:#2E7BE0; --orange:#FF7A45; --mint:#2ED3B7; --steel:#5C7893;
    --grid:#12314C;
  }
  *{box-sizing:border-box;}
  html,body{margin:0; height:100%;}
  body{
    background:var(--bg0); color:var(--txt); overflow:hidden;
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;
    -webkit-font-smoothing:antialiased;
  }
  .screen{position:relative; height:100vh; display:grid;
          grid-template-rows:76px auto 34px minmax(0,1fr) 30px; overflow:hidden;}
  /* 背景：深蓝渐变 + 无人机航拍图（低透明度） */
  .screen::before{
    content:""; position:absolute; inset:0; z-index:0;
    background:url(__HERO__) center 34%/cover no-repeat;
    opacity:.30; filter:saturate(.78) brightness(.9);
  }
  .screen::after{
    content:""; position:absolute; inset:0; z-index:0;
    background:
      radial-gradient(120% 85% at 50% -10%, rgba(23,74,120,.62) 0%, rgba(6,22,38,.78) 52%, rgba(4,16,28,.94) 100%),
      linear-gradient(180deg, rgba(4,17,29,.55) 0%, rgba(4,17,29,.20) 34%, rgba(4,17,29,.72) 100%);
  }

  /* ── 顶部主标题栏 ── */
  .top{position:relative; z-index:2; display:grid;
       grid-template-columns:1fr auto 1fr; align-items:center;
       padding:0 26px; background:rgba(8,33,56,.72);
       border-bottom:1px solid rgba(74,146,204,.28); overflow:hidden;}
  .top::before{
    content:""; position:absolute; inset:0; z-index:0;
    background:url(__HERO__) center 52%/cover no-repeat;
    opacity:.42; filter:saturate(.85) contrast(1.05);
  }
  .top::after{
    content:""; position:absolute; inset:0; z-index:0;
    background:linear-gradient(90deg, rgba(7,28,48,.96) 0%, rgba(8,34,57,.52) 40%,
                                rgba(8,34,57,.44) 62%, rgba(7,28,48,.94) 100%);
  }
  .top > *{position:relative; z-index:1;}
  .top .brand{display:flex; align-items:center; gap:10px; color:#A8C3D8; font-size:11.5px;
              letter-spacing:.16em; text-shadow:0 1px 6px rgba(2,12,22,.6);}
  .top .brand i{display:block; width:18px; height:2px; background:var(--cyan); opacity:.9;}
  .top h1{
    margin:0; font-size:24px; font-weight:600; letter-spacing:.14em; text-align:center;
    color:#F0F7FD; text-shadow:0 0 18px rgba(55,194,255,.30);
  }
  .top h1 small{display:block; margin-top:5px; font-size:10.5px; font-weight:400;
                letter-spacing:.22em; color:#6E93B2;}
  .top .clock{text-align:right; color:#A8C3D8; font-size:11.5px; letter-spacing:.1em; line-height:1.7;
              text-shadow:0 1px 6px rgba(2,12,22,.6);}
  .top .clock b{color:var(--cyan); font-weight:500;}

  /* ── KPI 条 ── */
  .kpis{position:relative; z-index:2; display:grid; grid-template-columns:repeat(5,1fr);
        gap:10px; padding:10px 26px 0;}
  .kpi{
    position:relative; padding:10px 14px 11px; border:1px solid var(--edge2);
    background:linear-gradient(180deg, rgba(20,58,92,.55), rgba(10,34,56,.28));
    text-align:center;
  }
  .kpi::before{content:""; position:absolute; left:0; top:0; width:2px; height:100%;
               background:var(--cyan); opacity:.65;}
  .kpi.o::before{background:var(--orange);}
  .kpi.m::before{background:var(--mint);}
  .kpi .k{color:var(--sub); font-size:10.5px; letter-spacing:.12em;}
  .kpi .v{margin-top:5px; font-size:26px; font-weight:600; letter-spacing:.02em;
          color:#EAF6FF; font-variant-numeric:tabular-nums; line-height:1.05;}
  .kpi .v small{font-size:11px; font-weight:400; color:var(--sub); margin-left:4px;
                letter-spacing:.04em;}
  .kpi .n{margin-top:4px; color:var(--dim); font-size:10px; letter-spacing:.05em;}

  /* ── 标签栏 ── */
  .tabs{position:relative; z-index:2; display:flex; align-items:stretch; gap:2px;
        padding:0 26px; border-bottom:1px solid rgba(74,146,204,.16);}
  .tab{
    appearance:none; border:none; background:transparent; cursor:pointer;
    padding:0 18px; height:34px; font-family:inherit; font-size:11.5px;
    letter-spacing:.14em; color:#6E93B2; position:relative;
    transition:color .15s ease;
  }
  .tab:hover{color:#B7D4E8;}
  .tab.on{color:#EAF6FF;}
  .tab.on::after{
    content:""; position:absolute; left:14px; right:14px; bottom:-1px; height:2px;
    background:linear-gradient(90deg, rgba(55,194,255,.15), var(--cyan), rgba(55,194,255,.15));
  }
  .tab em{
    font-style:normal; margin-left:6px; padding:1px 5px; font-size:9.5px;
    color:#8FB4D2; border:1px solid rgba(74,146,204,.3); letter-spacing:.04em;
  }
  .tabs .tip{margin-left:auto; align-self:center; color:var(--dim); font-size:10px;
             letter-spacing:.06em; padding-right:2px;}

  .page{position:relative; z-index:2; min-height:0; display:none;}
  .page.on{display:block;}

  /* ── 图表网格 ── */
  .board{position:relative; z-index:2; display:grid; gap:10px; height:100%;
         grid-template-columns:1.06fr 1fr 1fr; grid-template-rows:1fr 1fr;
         padding:10px 26px 6px; min-height:0;}
  .board2{position:relative; z-index:2; display:grid; gap:10px; height:100%;
          grid-template-columns:1fr 1fr; grid-template-rows:1fr 1fr;
          padding:10px 26px 6px; min-height:0;}
  .cell{position:relative; min-height:0; min-width:0; display:flex; flex-direction:column;
        background:var(--panel); border:1px solid var(--edge2);
        box-shadow:inset 0 0 30px rgba(12,52,88,.30);}
  .cell::before,.cell::after{
    content:""; position:absolute; width:9px; height:9px; border:1px solid rgba(70,166,232,.55);
  }
  .cell::before{left:-1px; top:-1px; border-right:none; border-bottom:none;}
  .cell::after{right:-1px; bottom:-1px; border-left:none; border-top:none;}
  .cell-h{display:flex; align-items:baseline; gap:8px; padding:9px 12px 0;}
  .cell-h h2{margin:0; font-size:12.5px; font-weight:600; letter-spacing:.1em; color:#D6E8F6;}
  .cell-h span{color:var(--dim); font-size:10px; letter-spacing:.06em;}
  .cell-b{position:relative; flex:1; min-height:0; padding:2px 6px 6px;}
  .chart{width:100%; height:100%;}

  .cell.slim{display:grid; grid-template-rows:1fr 1fr;}
  .cell.slim .sub{min-height:0; display:flex; flex-direction:column; min-width:0;}
  .cell.slim .sub + .sub{border-top:1px solid rgba(74,146,204,.16);}

  /* ── 底部条 ── */
  .foot{position:relative; z-index:2; display:flex; align-items:center; gap:26px;
        padding:0 26px; font-size:10.5px; letter-spacing:.06em; color:var(--dim);
        background:linear-gradient(0deg, rgba(8,33,56,.92), rgba(8,33,56,.45));
        border-top:1px solid rgba(74,146,204,.22);}
  .foot .sep{width:1px; height:12px; background:rgba(74,146,204,.3);}
  .foot .hl{color:#8FB4D2;}

  /* ── 工具条：搜索市场 / 导出 ── */
  .tools{margin-left:auto; align-self:center; display:flex; align-items:center; gap:6px;
         padding-right:2px;}
  .tools input{
    width:126px; height:23px; padding:0 8px; font-family:inherit; font-size:10.5px;
    letter-spacing:.05em; color:var(--txt); background:rgba(10,34,56,.86); outline:none;
    border:1px solid rgba(74,146,204,.34);
  }
  .tools input::placeholder{color:var(--dim);}
  .tools input:focus{border-color:var(--cyan);}
  .tools button{
    appearance:none; cursor:pointer; height:23px; padding:0 9px; font-family:inherit;
    font-size:10px; letter-spacing:.08em; color:#9FC2DA; background:rgba(10,34,56,.86);
    border:1px solid rgba(74,146,204,.34); transition:color .15s, border-color .15s;
  }
  .tools button:hover{color:#EAF6FF; border-color:var(--cyan);}
  .tools button.sel{display:none; color:#04101C; background:var(--cyan); border-color:var(--cyan);}
  .tools button.sel.on{display:inline-block;}

  /* ── 选中市场信息（贴在标签栏内，不遮挡图表） ── */
  .selcard{
    display:none; align-items:center; gap:10px; align-self:center;
    margin-left:14px; padding-left:14px; white-space:nowrap; letter-spacing:.04em;
    border-left:1px solid rgba(74,146,204,.3); font-size:10px; color:#8FB4D2;
  }
  .selcard.on{display:flex;}
  .selcard .who{display:flex; align-items:baseline; gap:5px;}
  .selcard .who b{font-size:11.5px; font-weight:600; color:#EAF6FF;}
  .selcard .who i{font-style:normal; font-size:9px; color:var(--dim);}
  .selcard .kv{font-size:9px; color:var(--dim);}
  .selcard .kv b{margin-left:4px; font-size:11px; font-weight:600; color:#D6E8F6;
                 font-variant-numeric:tabular-nums;}
  .selcard .tag{font-size:9px; color:#8FB4D2; padding-left:10px;
                border-left:1px solid rgba(74,146,204,.2);}
  .selcard .x{cursor:pointer; color:#6E93B2; font-size:11px; padding-left:4px;}
  .selcard .x:hover{color:var(--cyan);}

  /* ── 图 / 表切换 ── */
  .sub{position:relative;}
  .tbtn{
    position:absolute; right:7px; top:6px; z-index:3; appearance:none; cursor:pointer;
    height:16px; padding:0 6px; font-family:inherit; font-size:9px; letter-spacing:.06em;
    color:#6E93B2; background:rgba(8,30,50,.72); border:1px solid rgba(74,146,204,.28);
  }
  .tbtn:hover{color:var(--cyan); border-color:var(--cyan);}
  .tbtn.on{color:#04101C; background:var(--cyan); border-color:var(--cyan);}
  .tbl{
    position:absolute; inset:4px 6px 6px; display:none; overflow:auto;
    font-variant-numeric:tabular-nums;
  }
  .tbl.on{display:block;}
  .tbl table{width:100%; border-collapse:collapse; font-size:9.5px; color:#C6DCEE;}
  .tbl th{
    position:sticky; top:0; z-index:1; padding:4px 6px; text-align:right; font-weight:500;
    white-space:nowrap; cursor:pointer; color:#8FB4D2; letter-spacing:.04em;
    background:#0B2740; border-bottom:1px solid rgba(74,146,204,.3);
  }
  .tbl th:first-child,.tbl td:first-child{text-align:left;}
  .tbl td{padding:3px 6px; text-align:right; white-space:nowrap;
          border-bottom:1px solid rgba(74,146,204,.10);}
  .tbl tbody tr:hover td{background:rgba(55,194,255,.10);}
  .tbl th .ar{color:var(--dim); font-size:8px; margin-left:2px;}
  .cell-b.tblon .chart{display:none;}

  @media (max-width:1180px){
    body{overflow:auto;}
    .screen{position:static; width:auto; height:auto; transform:none;
            min-height:100vh; grid-template-rows:auto auto auto auto auto;}
    .top{grid-template-columns:1fr; gap:6px; padding:14px 16px; text-align:center;}
    .top .clock{text-align:center;}
    .kpis{grid-template-columns:repeat(2,1fr); padding:10px 16px 0;}
    .tabs{padding:0 16px; overflow-x:auto;}
    .tools{margin-left:0; padding-right:0;}
    .board,.board2{grid-template-columns:1fr; grid-template-rows:none; padding:10px 16px; height:auto;}
    .cell{height:320px;}
    .foot{padding:10px 16px; flex-wrap:wrap;}
  }
</style>
</head>
<body>
<div class="screen">

  <header class="top">
    <div class="brand"><i></i>中国海关统计 · HS 8806 无人驾驶航空器</div>
    <h1>2026 无人机出口市场结构全景<small>1–10 月 · 金额口径 · 不含数量</small></h1>
    <div class="clock" id="clock"></div>
  </header>

  <div class="kpis" id="kpis"></div>

  <nav class="tabs" id="tabs" role="tablist" aria-label="图表分组">
    <button class="tab on" role="tab" data-p="overview" id="tab-overview"
            aria-selected="true" aria-controls="page-overview">概览<em>7 图</em></button>
    <button class="tab" role="tab" data-p="region" id="tab-region"
            aria-selected="false" aria-controls="page-region">区域与增速<em>4 图</em></button>
    <button class="tab" role="tab" data-p="profile" id="tab-profile"
            aria-selected="false" aria-controls="page-profile">市场画像<em>4 图</em></button>
    <div class="selcard" id="selcard" role="status" aria-live="polite"></div>
    <div class="tools">
      <input id="q" list="mkt-list" placeholder="搜索市场，如 德国" aria-label="搜索市场">
      <datalist id="mkt-list"></datalist>
      <button type="button" class="sel" id="btn-clear" title="清除选中市场">清除</button>
      <button type="button" id="btn-png" title="导出当前页图片">导出图</button>
      <button type="button" id="btn-csv" title="导出全部数据 CSV">导出数</button>
    </div>
  </nav>

  <main class="page on" id="page-overview" role="tabpanel" aria-labelledby="tab-overview">
  <div class="board">
    <section class="cell">
      <div class="cell-h"><h2>月度出口额与同比</h2><span id="h-month"></span></div>
      <div class="cell-b"><div id="c_month" class="chart"></div></div>
    </section>

    <section class="cell">
      <div class="cell-h"><h2>增量贡献分解</h2><span id="h-ctr"></span></div>
      <div class="cell-b"><div id="c_ctr" class="chart"></div></div>
    </section>

    <section class="cell">
      <div class="cell-h"><h2>Top10 目的地</h2><span id="h-top"></span></div>
      <div class="cell-b"><div id="c_top" class="chart"></div></div>
    </section>

    <section class="cell">
      <div class="cell-h"><h2>区域份额 2026 / 2025</h2></div>
      <div class="cell-b"><div id="c_region" class="chart"></div></div>
    </section>

    <section class="cell">
      <div class="cell-h"><h2>累计出口额与累计同比</h2><span id="h-cum">累计口径</span></div>
      <div class="cell-b"><div id="c_cum" class="chart"></div></div>
    </section>

    <section class="cell slim">
      <div class="sub">
        <div class="cell-h"><h2>贸易方式</h2><span id="h-mode"></span></div>
        <div class="cell-b"><div id="c_mode" class="chart"></div></div>
      </div>
      <div class="sub">
        <div class="cell-h"><h2>月度集中度</h2><span>CR3 / CR5 / HHI</span></div>
        <div class="cell-b"><div id="c_con" class="chart"></div></div>
      </div>
    </section>
  </div>
  </main>

  <main class="page" id="page-region" role="tabpanel" aria-labelledby="tab-region">
    <div class="board2">
      <section class="cell">
        <div class="cell-h"><h2>区域月度堆叠</h2></div>
        <div class="cell-b"><div id="c_regm" class="chart"></div></div>
      </section>

      <section class="cell">
        <div class="cell-h"><h2>区域增量贡献</h2><span id="h-reg2">按增量分解</span></div>
        <div class="cell-b"><div id="c_regcmp" class="chart"></div></div>
      </section>

      <section class="cell">
        <div class="cell-h"><h2>国别同比热力图</h2><span id="h-heat">对应 fig11</span></div>
        <div class="cell-b"><div id="c_heat" class="chart"></div></div>
      </section>

      <section class="cell">
        <div class="cell-h"><h2>份额—增速四象限</h2><span id="h-quad">横轴 同比% / 纵轴 份额 pp</span></div>
        <div class="cell-b"><div id="c_quad" class="chart"></div></div>
      </section>
    </div>
  </main>

  <main class="page" id="page-profile" role="tabpanel" aria-labelledby="tab-profile">
    <div class="board2">
      <section class="cell">
        <div class="cell-h"><h2>市场长尾曲线</h2><span id="h-lor"></span></div>
        <div class="cell-b"><div id="c_lor" class="chart"></div></div>
      </section>

      <section class="cell">
        <div class="cell-h"><h2>市场分层（分位四档）</h2><span id="h-tier"></span></div>
        <div class="cell-b"><div id="c_tier" class="chart"></div></div>
      </section>

      <section class="cell">
        <div class="cell-h"><h2>市场进出</h2><span id="h-churn"></span></div>
        <div class="cell-b"><div id="c_churn" class="chart"></div></div>
      </section>

      <section class="cell">
        <div class="cell-h"><h2>新增市场首次出现月份</h2><span id="h-first"></span></div>
        <div class="cell-b"><div id="c_first" class="chart"></div></div>
      </section>
    </div>
  </main>

  <footer class="foot">
    <span class="hl">数据来源</span>
    <span>海关总署统计数据在线查询平台 · HS 8806 · 出口 · 美元</span>
    <span class="sep"></span>
    <span class="hl">口径</span>
    <span>平台不公开数量，全部指标为金额口径，不做量价分解</span>
    <span class="sep"></span>
    <span class="hl">校验</span>
    <span>与 UIBE 监测报告逐项对账</span>
    <span style="flex:1"></span>
    <span id="foot-stamp"></span>
  </footer>
</div>

<script>__ECHARTS__</script>
<script>
const DATA = __DATA__;
const TXT = "#E2EFF9", SUB = "#7FA3C0", DIM = "#54718A", GRIDL = "#12314C", EDGE = "#1B4165";
const CYAN = "#37C2FF", BLUE = "#2E7BE0", ORANGE = "#FF7A45", MINT = "#2ED3B7", STEEL = "#5C7893";
const QUAD_COLOR = {
  "增速快·份额升": CYAN,
  "增速慢·份额降": ORANGE,
  "负增长·份额升": MINT,
  "负增长·份额降": STEEL
};
const charts = {};
let sel = null;            // 当前选中的市场名，空表示未选中
const drawnSel = {};       // 每张图最近一次绘制时用的选中值，用于按需重绘
function init(id){
  const el = document.getElementById(id);
  // 已有实例时复用：setOption(...,true) 已是全量替换，避免反复销毁导致的重播动画与点击丢失
  if (charts[id] && !charts[id].isDisposed()) return charts[id];
  const c = echarts.init(el, null, {renderer:"canvas"});
  // 统一开启无障碍描述：ECharts 会把图表摘要写入容器 aria-label
  const setOption = c.setOption.bind(c);
  c.setOption = (opt, notMerge) =>
    setOption(Object.assign({aria:{enabled:true}}, opt), notMerge);
  charts[id] = c;
  return c;
}
const fmt1 = v => (v === null || v === undefined) ? "—" : v.toFixed(1);
const fmt2 = v => (v === null || v === undefined) ? "—" : v.toFixed(2);
const sign = v => (v === null || v === undefined) ? "—" : (v > 0 ? "+" : "") + v.toFixed(1);
const axLabel = {color:SUB, fontSize:9.5};
const splitLine = {lineStyle:{color:GRIDL, type:"dashed"}};
const tip = {backgroundColor:"rgba(6,22,38,.94)", borderColor:"rgba(74,146,204,.45)",
             borderWidth:1, textStyle:{color:TXT, fontSize:11}, padding:[7,10]};

/* ── 头部信息与 KPI ── */
document.title = DATA.meta.title;
const K = DATA.kpi;
document.getElementById("clock").innerHTML =
  "数据截止 2026-10-31<br><b>" + DATA.meta.generated_at.replace("T", " ").slice(0, 16) + "</b> · 生成";
document.getElementById("foot-stamp").textContent =
  "目的地 " + DATA.meta.n_partners + " 个 · 区域 " + DATA.meta.n_regions + " 个";

const kpis = [
  ["出口额 1–10 月", K.value_yi.toFixed(2), "亿美元", "月均 " + fmt1(K.avg_month) + " 百万美元"],
  ["出口额同比", (K.yoy > 0 ? "+" : "") + fmt1(K.yoy), "%", "增量 " + (K.delta_m > 0 ? "+" : "") + fmt1(K.delta_m) + " 百万美元"],
  ["峰值月份", K.peak_month + " 月", "", fmt1(K.peak_value) + " 百万美元"],
  ["前五市场合计", fmt1(K.top5), "%", "CR3 " + fmt1(K.cr3) + " · CR5 " + fmt1(K.cr5)],
  ["HHI 均值", Math.round(K.hhi), "", "<1000 为低集中度"]
];
document.getElementById("kpis").innerHTML = kpis.map((k, i) =>
  '<div class="kpi ' + (i === 1 ? "o" : i === 4 ? "m" : "") + '">' +
  '<div class="k">' + k[0] + '</div>' +
  '<div class="v">' + k[1] + '<small>' + k[2] + '</small></div>' +
  '<div class="n">' + k[3] + '</div></div>').join("");

document.getElementById("h-month").textContent =
  "峰值 " + K.peak_month + " 月 " + fmt1(K.peak_value) + " M$";
document.getElementById("h-ctr").textContent =
  "正 " + DATA.contribution.gainers + " / 负 " + DATA.contribution.losers + " 个市场";
document.getElementById("h-top").textContent = "按出口额";
document.getElementById("h-quad").textContent =
  DATA.quadrant.points.length + " 个市场 · 横轴同比% / 纵轴份额 pp";
document.getElementById("h-mode").textContent = DATA.meta.n_modes + " 种方式";

/* ── 01 月度 ── */
function drawMonth(){
  const c = init("c_month");
  const M = DATA.monthly;
  const series = [{
    name:"2026", type:"bar", data:M.cur, barWidth:"40%",
    itemStyle:{color:BLUE},
    label:{show:true, position:"top", fontSize:8.5, color:DIM, formatter:p => p.value}
  }];
  if (M.pre.length) {
    series.push({name:"2025", type:"bar", data:M.pre, barWidth:"40%",
                 itemStyle:{color:"#1B3E63"}});
  }
  series.push({
    name:"同比", type:"line", yAxisIndex:1, data:M.yoy, smooth:.3,
    symbol:"circle", symbolSize:4, lineStyle:{width:1.4, color:ORANGE},
    itemStyle:{color:ORANGE}
  });
  const mkt = sel ? DATA.series_by_market[sel] : null;
  if (mkt) {
    series.push({
      name:sel, type:"line", data:mkt, smooth:.25, symbol:"circle", symbolSize:3,
      lineStyle:{width:1.5, color:MINT, type:"dashed"}, itemStyle:{color:MINT}
    });
  }
  c.setOption({
    grid:{left:40, right:40, top:26, bottom:22},
    tooltip:Object.assign({trigger:"axis", valueFormatter:v => v === null ? "—" : v}, tip),
    legend:{top:0, left:0, itemWidth:8, itemHeight:5, itemGap:10,
            textStyle:{color:SUB, fontSize:9.5},
            data:["2026","2025","同比"].concat(mkt ? [sel] : [])},
    xAxis:{type:"category", data:M.months.map(x => x + "月"),
           axisLine:{lineStyle:{color:EDGE}}, axisTick:{show:false}, axisLabel:axLabel},
    yAxis:[
      {type:"value", splitLine:splitLine, axisLabel:axLabel},
      {type:"value", splitLine:{show:false},
       axisLabel:Object.assign({formatter:"{value}%"}, axLabel)}
    ],
    series:series
  }, true);
  drawnSel["c_month"] = sel;
}

/* ── 02 增量贡献 ── */
function drawCtr(){
  const c = init("c_ctr");
  const d = DATA.contribution;
  const has = !!sel && d.names.indexOf(sel) >= 0;   // 选中市场不在本图时不整体压暗
  c.setOption({
    grid:{left:76, right:52, top:12, bottom:18},
    tooltip:Object.assign({trigger:"axis", axisPointer:{type:"shadow"},
      valueFormatter:v => (v > 0 ? "+" : "") + v + " M$"}, tip),
    xAxis:{type:"value", splitLine:splitLine, axisLabel:axLabel, axisLine:{show:false}},
    yAxis:{type:"category", data:d.names, axisLine:{lineStyle:{color:EDGE}},
           axisTick:{show:false}, axisLabel:Object.assign({fontSize:10}, {color:TXT})},
    series:[{
      type:"bar", barWidth:"52%",
      data:d.values.map((v,i) => {
        const on = sel === d.names[i], dim = has && !on;
        return {
          value:v,
          itemStyle:{color:d.colors[i], opacity: dim ? .34 : 1,
                     borderColor: on ? "#FFFFFF" : "transparent", borderWidth: on ? 1.5 : 0},
          label:{show:true, position: v >= 0 ? "right" : "left", fontSize:9,
                 color: v >= 0 ? CYAN : ORANGE,
                 formatter: (v > 0 ? "+" : "") + v.toFixed(0)}
        };
      })
    }]
  }, true);
  c.off("click");
  c.on("click", p => toggleSel(p.name));
  drawnSel["c_ctr"] = sel;
}

/* ── 03 Top10 ── */
function drawTop(){
  const c = init("c_top");
  const t = DATA.top10;
  const names = t.names.slice().reverse();
  const vals = t.values.slice().reverse();
  const yoy = t.yoy.slice().reverse();
  const has = !!sel && names.indexOf(sel) >= 0;
  c.setOption({
    grid:{left:72, right:96, top:12, bottom:18},
    tooltip:Object.assign({trigger:"axis", axisPointer:{type:"shadow"}}, tip),
    xAxis:{type:"value", splitLine:splitLine, axisLabel:axLabel, axisLine:{show:false}},
    yAxis:{type:"category", data:names, axisLine:{lineStyle:{color:EDGE}},
           axisTick:{show:false}, axisLabel:{color:TXT, fontSize:10}},
    series:[{
      type:"bar", barWidth:"52%",
      data:vals.map((v,i) => {
        const on = sel === names[i], dim = has && !on;
        return {
          value:v,
          itemStyle:{color: (yoy[i] !== null && yoy[i] < 0) ? "#3D5772" : CYAN,
                     opacity: dim ? .34 : 1,
                     borderColor: on ? "#FFFFFF" : "transparent", borderWidth: on ? 1.5 : 0},
          label:{show:true, position:"right", fontSize:9,
                 formatter: (yoy[i] === null ? "" :
                   "{a|" + v.toFixed(0) + "} {b|" + (yoy[i] > 999 ? ">999%" :
                     yoy[i] < -999 ? "<-999%" : sign(yoy[i]) + "%") + "}"),
                 rich:{a:{color:SUB, fontSize:9}, b:{color:ORANGE, fontSize:8.5}}}
        };
      })
    }]
  }, true);
  c.off("click");
  c.on("click", p => toggleSel(p.name));
  drawnSel["c_top"] = sel;
}

/* ── 04 区域 ── */
function drawRegion(){
  const c = init("c_region");
  const r = DATA.regions;
  const idx = r.names.map((n,i) => i).filter(i => r.names[i] !== "其他").slice(0, 9);
  c.setOption({
    grid:{left:38, right:16, top:24, bottom:44},
    tooltip:Object.assign({trigger:"axis", axisPointer:{type:"shadow"},
      valueFormatter:v => fmt2(v) + "%"}, tip),
    legend:{top:0, right:0, itemWidth:8, itemHeight:5,
            textStyle:{color:SUB, fontSize:9.5}, data:["2026","2025"]},
    xAxis:{type:"category", data:idx.map(i => r.names[i]),
           axisLine:{lineStyle:{color:EDGE}}, axisTick:{show:false},
           axisLabel:Object.assign({interval:0, rotate:32, fontSize:9}, {color:SUB})},
    yAxis:{type:"value", splitLine:splitLine,
           axisLabel:Object.assign({formatter:"{value}%"}, axLabel)},
    series:[
      {name:"2026", type:"bar", data:idx.map(i => r.cur[i]),
       itemStyle:{color:BLUE}, barWidth:"38%"},
      {name:"2025", type:"bar", data:idx.map(i => r.pre[i]),
       itemStyle:{color:"#1B3E63"}, barWidth:"38%"}
    ]
  }, true);
}

/* ── 05 四象限 ── */
function drawQuad(){
  const c = init("c_quad");
  const Q = DATA.quadrant;
  const has = !!sel && Q.points.some(p => p.name === sel);
  const CL = Q.xclip || {lo:null, hi:null};
  const clip = v => (v === null || CL.lo === null) ? v
                     : Math.max(CL.lo, Math.min(CL.hi, v));
  const groups = Q.order.map(k => ({
    name:k, type:"scatter",
    data:Q.points.filter(p => p.quad === k).map(p => {
      const on = sel === p.name, dim = has && !on;
      return {
        value:[clip(p.x), p.y], raw:p.x, name:p.name, v:p.v, region:p.region,
        symbolSize:p.size,
        itemStyle: dim ? {opacity:.14}
                        : (on ? {opacity:1, borderColor:"#FFFFFF", borderWidth:1.8} : undefined)
      };
    }),
    itemStyle:{color:QUAD_COLOR[k], opacity: has ? .55 : .72,
               borderColor:"rgba(6,22,38,.8)", borderWidth:.6},
    emphasis:{focus:"series"}
  }));
  c.setOption({
    grid:{left:44, right:20, top:48, bottom:32},
    tooltip:Object.assign({trigger:"item", formatter:p =>
      p.data.name + "（" + p.data.region + "）<br/>同比 " + sign(p.data.raw) +
      "%　份额 " + (p.data.value[1] > 0 ? "+" : "") + p.data.value[1].toFixed(2) +
      " pp<br/>金额 " + fmt1(p.data.v) + " M$"}, tip),
    legend:{orient:"vertical", left:8, top:40, itemWidth:8, itemHeight:8, itemGap:8,
            textStyle:{color:SUB, fontSize:8.5}},
    xAxis:{type:"value", splitLine:splitLine,
           axisLabel:Object.assign({formatter:"{value}%"}, axLabel), axisLine:{show:false}},
    yAxis:{type:"value", splitLine:splitLine,
           axisLabel:axLabel, axisLine:{show:false}},
    series:groups.concat([
      {type:"line", markLine:{silent:true, symbol:"none",
        lineStyle:{color:"rgba(120,160,190,.45)", type:"dashed", width:1},
        data:[{xAxis:0}, {yAxis:0}], label:{show:false}}, data:[]}
    ])
  }, true);
  c.off("click");
  c.on("click", p => { if (p.data && p.data.name) toggleSel(p.data.name); });
  drawnSel["c_quad"] = sel;
}

/* ── 06 贸易方式（对数） ── */
function drawMode(){
  const c = init("c_mode");
  const items = DATA.modes.items.slice();
  if (DATA.modes.others_share > 0.005) {
    items.push({name:"其余合计", share:DATA.modes.others_share});
  }
  const rows = items.slice().reverse();
  c.setOption({
    grid:{left:82, right:46, top:10, bottom:16},
    tooltip:Object.assign({trigger:"axis", valueFormatter:v => fmt2(v) + "%"}, tip),
    xAxis:{type:"log", min:0.005, splitLine:splitLine,
           axisLabel:{color:SUB, fontSize:9}, axisLine:{show:false}},
    yAxis:{type:"category", data:rows.map(x => x.name),
           axisLine:{lineStyle:{color:EDGE}}, axisTick:{show:false},
           axisLabel:{color:TXT, fontSize:9.5}},
    series:[{
      type:"bar", barWidth:"48%",
      data:rows.map((x,i) => ({value:x.share,
        itemStyle:{color:i === rows.length - 1 ? CYAN : STEEL},
        label:{show:true, position:"right", fontSize:8.5, color:SUB,
               formatter:x.share.toFixed(2) + "%"}}))
    }]
  }, true);
}

/* ── 07 集中度 ── */
function drawCon(){
  const c = init("c_con");
  const k = DATA.concentration;
  c.setOption({
    grid:{left:34, right:34, top:20, bottom:18},
    tooltip:Object.assign({trigger:"axis"}, tip),
    legend:{top:0, left:0, itemWidth:7, itemHeight:5, itemGap:8,
            textStyle:{color:SUB, fontSize:9}, data:["CR3","CR5"]},
    xAxis:{type:"category", data:k.months.map(x => x + "月"),
           axisLine:{lineStyle:{color:EDGE}}, axisTick:{show:false},
           axisLabel:{color:SUB, fontSize:9}},
    yAxis:[
      {type:"value", splitLine:splitLine,
       axisLabel:Object.assign({formatter:"{value}%"}, axLabel)},
      {type:"value", splitLine:{show:false}, axisLabel:axLabel}
    ],
    series:[
      {name:"CR3", type:"line", data:k.cr3, smooth:.3, symbol:"circle", symbolSize:3,
       lineStyle:{width:1.4, color:CYAN}, itemStyle:{color:CYAN}},
      {name:"CR5", type:"line", data:k.cr5, smooth:.3, symbol:"circle", symbolSize:3,
       lineStyle:{width:1.4, color:ORANGE}, itemStyle:{color:ORANGE}},
      {name:"HHI", type:"bar", yAxisIndex:1, data:k.hhi, barWidth:"26%",
       itemStyle:{color:"rgba(46,123,224,.28)"}}
    ]
  }, true);
}

drawMonth(); drawCtr(); drawTop(); drawRegion(); drawCum(); drawMode(); drawCon();

/* ── 标签页：区域与增速（懒初始化，避免隐藏容器尺寸为 0）── */
const PALETTE = [CYAN, ORANGE, MINT, BLUE, "#8E7CC3", "#F2C14E", "#6FA8DC", STEEL,
                 "#9C6B4F", "#4FA3A5", "#C2688A", "#7FA85A", "#B98A3E"];

function drawRegionMonth(){
  const c = init("c_regm");
  const d = DATA.region_month;
  const series = d.series.map((s, i) => ({
    name: s.name, type: "line", stack: "total", smooth: .25,
    symbol: "none", lineStyle:{width:.6, color:PALETTE[i % PALETTE.length]},
    areaStyle:{opacity:.55, color:PALETTE[i % PALETTE.length]},
    itemStyle:{color:PALETTE[i % PALETTE.length]},
    emphasis:{focus:"series"}, data:s.data
  }));
  c.setOption({
    grid:{left:42, right:14, top:36, bottom:22},
    tooltip:Object.assign({trigger:"axis", axisPointer:{type:"line"}}, tip),
    legend:{top:0, left:0, itemWidth:7, itemHeight:5, itemGap:8, width:"96%",
            textStyle:{color:SUB, fontSize:9}},
    xAxis:{type:"category", boundaryGap:false, data:d.months.map(x => x + "月"),
           axisLine:{lineStyle:{color:EDGE}}, axisTick:{show:false}, axisLabel:axLabel},
    yAxis:{type:"value", splitLine:splitLine, axisLabel:axLabel},
    series:series
  }, true);
}

function drawRegionContrib(){
  const c = init("c_regcmp");
  const d = DATA.region_contrib;
  if (!d.names.length) return;
  const names = d.names.slice().reverse();
  const vals = d.delta.slice().reverse();
  c.setOption({
    grid:{left:88, right:56, top:12, bottom:20},
    tooltip:Object.assign({trigger:"axis", axisPointer:{type:"shadow"},
      valueFormatter:v => (v > 0 ? "+" : "") + fmt1(v) + " M$"}, tip),
    xAxis:{type:"value", splitLine:splitLine, axisLabel:axLabel, axisLine:{show:false}},
    yAxis:{type:"category", data:names, axisLine:{lineStyle:{color:EDGE}},
           axisTick:{show:false}, axisLabel:{color:TXT, fontSize:9.5}},
    series:[{
      type:"bar", barWidth:"54%",
      data:vals.map(v => ({value:v,
        itemStyle:{color: v >= 0 ? CYAN : ORANGE},
        label:{show:true, position: v >= 0 ? "right" : "left", fontSize:8.5,
               color: v >= 0 ? CYAN : ORANGE,
               formatter: (v > 0 ? "+" : "") + v.toFixed(1)}}))
    }]
  }, true);
}

function drawHeat(){
  const c = init("c_heat");
  const h = DATA.heatmap;
  if (!h.data.length) return;
  const partners = h.partners.slice().reverse();
  const has = !!sel && h.partners.indexOf(sel) >= 0;
  const rows = h.data.map(d => {
    const on = sel === h.partners[d[1]], dim = has && !on;
    return {
      value:[d[0], h.partners.length - 1 - d[1], d[2]],
      itemStyle: dim ? {opacity:.16}
                      : (on ? {opacity:1, borderColor:"#FFFFFF", borderWidth:.9} : undefined)
    };
  });
  const rowNames = h.partners.slice().reverse();
  c.setOption({
    grid:{left:78, right:56, top:10, bottom:44},
    tooltip:Object.assign({trigger:"item",
      formatter:p => partners[p.value[1]] + " · " + h.months[p.value[0]] + " 月<br/>同比 " +
                     sign(p.value[2]) + "%"}, tip),
    xAxis:{type:"category", data:h.months.map(x => x + "月"),
           axisLine:{lineStyle:{color:EDGE}}, axisTick:{show:false},
           axisLabel:{color:SUB, fontSize:9}, splitArea:{show:false}},
    yAxis:{type:"category", data:partners, axisLine:{lineStyle:{color:EDGE}},
           axisTick:{show:false}, axisLabel:{color:TXT, fontSize:8.5}},
    visualMap:{
      min:h.vmin, max:h.vmax, calculable:false, orient:"vertical",
      right:2, top:"center", itemWidth:9, itemHeight:96,
      text:["≥ +" + h.clip + "%", "≤ -" + h.clip + "%"],
      textStyle:{color:SUB, fontSize:8.5, formatter:v => v + "%"},
      inRange:{color:["#FF4D4D", "#9E3C46", "#2E4A63", "#1B7FA8", "#3ED8FF"]}
    },
    series:[{
      type:"heatmap", data:rows,
      itemStyle:{borderColor:"rgba(6,22,38,.55)", borderWidth:.6},
      emphasis:{itemStyle:{borderColor:CYAN, borderWidth:1}}
    }]
  }, true);
  c.off("click");
  c.on("click", p => { if (p.value) toggleSel(rowNames[p.value[1]]); });
  drawnSel["c_heat"] = sel;
}

function drawCum(){
  const c = init("c_cum");
  const d = DATA.cumulative;
  c.setOption({
    grid:{left:46, right:44, top:26, bottom:22},
    tooltip:Object.assign({trigger:"axis"}, tip),
    legend:{top:0, left:0, itemWidth:8, itemHeight:5, itemGap:10,
            textStyle:{color:SUB, fontSize:9.5}, data:["2026 累计","2025 累计","累计同比"]},
    xAxis:{type:"category", data:d.months.map(x => x + "月"),
           axisLine:{lineStyle:{color:EDGE}}, axisTick:{show:false}, axisLabel:axLabel},
    yAxis:[
      {type:"value", splitLine:splitLine, axisLabel:axLabel},
      {type:"value", splitLine:{show:false},
       axisLabel:Object.assign({formatter:"{value}%"}, axLabel)}
    ],
    series:[
      {name:"2026 累计", type:"line", data:d.cur, smooth:.25, symbol:"circle", symbolSize:4,
       lineStyle:{width:1.8, color:CYAN}, itemStyle:{color:CYAN},
       areaStyle:{opacity:.14, color:CYAN}},
      {name:"2025 累计", type:"line", data:d.pre, smooth:.25, symbol:"none",
       lineStyle:{width:1.4, color:"#3E6B8C", type:"dashed"}, itemStyle:{color:"#3E6B8C"}},
      {name:"累计同比", type:"line", yAxisIndex:1, data:d.yoy, smooth:.25,
       symbol:"none", lineStyle:{width:1.3, color:ORANGE}, itemStyle:{color:ORANGE}}
    ]
  }, true);
}

document.getElementById("h-reg2").textContent = "增量 M$";
document.getElementById("h-heat").textContent =
  DATA.heatmap.partners.length + " 市场 × " +
  DATA.heatmap.months.length + " 个月 · 色阶 ±" + DATA.heatmap.clip + "%";
document.getElementById("h-cum").textContent = "派生口径 · 1–10 月累计";

/* —— 第三页：市场画像 —— */
function drawLorenz(){
  const c = init("c_lor");
  const d = DATA.lorenz;
  const marks = [[10, d.top10], [20, d.top20], [50, d.top50]];
  c.setOption({
    grid:{left:42, right:18, top:30, bottom:34},
    tooltip:Object.assign({trigger:"axis", axisPointer:{type:"line"},
      formatter: p => `前 ${p[0].axisValue} 个市场<br/>累计覆盖 ${p[0].data}%`}, tip),
    xAxis:{type:"category", boundaryGap:false, data:d.ranks,
           name:"市场名次", nameTextStyle:{color:DIM, fontSize:9},
           axisLine:{lineStyle:{color:EDGE}}, axisTick:{show:false}, axisLabel:axLabel},
    yAxis:{type:"value", max:105, interval:20, splitLine:splitLine,
           axisLabel:Object.assign({}, axLabel, {
             formatter: v => v > 100 ? "" : v + "%"})},
    series:[{
      type:"line", step:"end", symbol:"none", smooth:false,
      lineStyle:{width:1.6, color:CYAN},
      areaStyle:{opacity:.18, color:CYAN},
      data:d.cum,
      markPoint:{symbolSize:34, label:{color:"#04101C", fontSize:9, fontWeight:"bold"},
        data:marks.map(([x, v]) => ({name:"覆盖"+v+"%", value:v, xAxis:x-1, yAxis:v,
          itemStyle:{color:MINT}}))}
    }]
  }, true);
  document.getElementById("h-lor").textContent =
    d.n + " 个市场 · 尾部 " + d.tail_n + " 个合计 " + d.tail_share + "%";
}

function drawTiers(){
  const c = init("c_tier");
  const d = DATA.tiers;
  c.setOption({
    grid:{left:38, right:46, top:34, bottom:26},
    tooltip:Object.assign({trigger:"axis", axisPointer:{type:"shadow"}}, tip),
    legend:{top:0, right:52, itemWidth:8, itemHeight:8, textStyle:{color:SUB, fontSize:9}},
    xAxis:{type:"category", data:d.labels, axisLine:{lineStyle:{color:EDGE}},
           axisTick:{show:false}, axisLabel:axLabel},
    yAxis:[
      {type:"value", name:"市场数", nameTextStyle:{color:DIM, fontSize:9},
       splitLine:splitLine, axisLabel:axLabel},
      {type:"value", name:"", max:115, splitLine:{show:false},
       axisLabel:Object.assign({}, axLabel, {formatter:"{value}%"})}
    ],
    series:[
      {name:"市场数", type:"bar", barWidth:26, itemStyle:{color:BLUE},
       data:d.counts.map(v => ({value:v, label:{show:true, position:"top",
         color:SUB, fontSize:9}}))},
      {name:"金额占比", type:"line", yAxisIndex:1, symbol:"circle", symbolSize:6,
       lineStyle:{width:1.8, color:ORANGE}, itemStyle:{color:ORANGE},
       data:d.shares.map(v => ({value:v, label:{show:true, position:"top",
         color:ORANGE, fontSize:9, formatter:"{c}%"}}))}
    ]
  }, true);
  document.getElementById("h-tier").textContent = "每档约 " + d.counts[0] + " 个市场";
}

function drawChurn(){
  const c = init("c_churn");
  const d = DATA.churn;
  if (!d.labels.length) return;
  /* 三类金额相差三个数量级（2803.9 / 5.4 / 0.8），同轴柱形会让小的两根消失，
     故柱高用市场数，金额放进柱顶标签与 tooltip */
  const amt = [d.cur_m[0], d.cur_m[1], d.pre_m[2]];
  const colors = [MINT, CYAN, "#5C7893"];
  c.setOption({
    grid:{left:46, right:20, top:36, bottom:26},
    tooltip:Object.assign({trigger:"axis", axisPointer:{type:"shadow"},
      formatter: p => {
        const i = p[0].dataIndex;
        return p[0].axisValue + "<br/>市场数 " + d.counts[i] + " 个<br/>金额 " +
               amt[i].toFixed(1) + " M$";
      }}, tip),
    xAxis:{type:"category", data:d.labels, axisLine:{lineStyle:{color:EDGE}},
           axisTick:{show:false}, axisLabel:axLabel},
    yAxis:{type:"value", name:"市场数", nameTextStyle:{color:DIM, fontSize:9},
           minInterval:1, splitLine:splitLine, axisLabel:axLabel},
    series:[{
      type:"bar", barWidth:34,
      data:d.counts.map((v, i) => ({
        value:v, itemStyle:{color:colors[i], borderRadius:[2,2,0,0]},
        label:{show:true, position:"top", color:SUB, fontSize:9,
               formatter:v + " 个 · " + amt[i].toFixed(1) + " M$"}}))
    }]
  }, true);
  document.getElementById("h-churn").textContent =
    "新增 " + d.counts[0] + " · 流失 " + d.counts[2] + " · 存量 " + d.counts[1];
}

function drawFirstSeen(){
  const c = init("c_first");
  const d = DATA.first_seen;
  c.setOption({
    grid:{left:38, right:16, top:26, bottom:26},
    tooltip:Object.assign({trigger:"axis", axisPointer:{type:"shadow"}}, tip),
    xAxis:{type:"category", data:d.months.map(x => x + "月"),
           axisLine:{lineStyle:{color:EDGE}}, axisTick:{show:false}, axisLabel:axLabel},
    yAxis:{type:"value", name:"新增市场数", nameTextStyle:{color:DIM, fontSize:9},
           minInterval:1, splitLine:splitLine, axisLabel:axLabel},
    series:[{
      type:"bar", barWidth:"46%",
      itemStyle:{color:params => params.value ? MINT : "transparent",
                 borderRadius:[2,2,0,0]},
      data:d.counts.map(v => ({value:v, label:{show:v>0, position:"top",
        color:MINT, fontSize:9}}))
    }]
  }, true);
  document.getElementById("h-first").textContent = "共 " + d.n_new + " 个新市场";
}

const regionDrawOnce = () => {
  drawRegionMonth(); drawRegionContrib(); drawHeat(); drawQuad();
};
let regionReady = false;

const profileDrawOnce = () => {
  drawLorenz(); drawTiers(); drawChurn(); drawFirstSeen();
};
let profileReady = false;

/* 单一 resize 入口：切换标签、ResizeObserver、窗口缩放都只标记脏，同一帧内合并执行一次 */
let resizePending = false;
function resizeAll(){
  if (resizePending) return;
  resizePending = true;
  requestAnimationFrame(() => {
    resizePending = false;
    Object.entries(charts).forEach(([id, c]) => {
      const el = document.getElementById(id);
      if (el && el.clientWidth > 0 && el.clientHeight > 0) c.resize();
    });
  });
}

function showPage(key){
  document.querySelectorAll(".page").forEach(p => {
    p.classList.toggle("on", p.id === "page-" + key);
  });
  document.querySelectorAll(".tab").forEach(t => {
    const on = t.dataset.p === key;
    t.classList.toggle("on", on);
    t.setAttribute("aria-selected", on ? "true" : "false");
  });
  if (key === "region" && !regionReady) {
    regionReady = true;
    regionDrawOnce();
  }
  if (key === "profile" && !profileReady) {
    profileReady = true;
    profileDrawOnce();
  }
  syncSelection();
  resizeAll();
}
document.querySelectorAll(".tab").forEach(t => {
  t.addEventListener("click", () => showPage(t.dataset.p));
});

/* ══ 联动高亮：选中一个市场，相关图表同步响应 ══ */
const MARKET = {};
DATA.markets.forEach(m => { MARKET[m.n] = m; });
const QUAD_NAMES = new Set(DATA.quadrant.points.map(p => p.name));

function syncSelection(){
  const jobs = [["c_month", drawMonth], ["c_ctr", drawCtr], ["c_top", drawTop],
                ["c_quad", drawQuad], ["c_heat", drawHeat]];
  jobs.forEach(([id, fn]) => {
    const el = document.getElementById(id);
    if (!el || el.clientWidth === 0 || el.clientHeight === 0) return;  // 隐藏页/表格态跳过
    if (drawnSel[id] === sel) return;
    fn();
  });
}

function paintSelCard(){
  const card = document.getElementById("selcard");
  if (!sel){ card.className = "selcard"; card.innerHTML = ""; return; }
  const m = MARKET[sel] || {n:sel, r:"", v:null, s:null, y:null, d:null, dm:null, q:null};
  card.innerHTML =
    '<span class="who"><b>' + m.n + '</b><i>' + (m.r || "") + '</i></span>' +
    '<span class="kv">金额<b>' + (m.v === null ? "—" : m.v.toFixed(1) + " M$") + '</b></span>' +
    '<span class="kv">份额<b>' + (m.s === null ? "—" : m.s.toFixed(2) + "%") + '</b></span>' +
    '<span class="kv">同比<b>' +
      (m.y === null ? "无基期" : (m.y > 999 ? ">999%" : m.y < -999 ? "<-999%"
        : (m.y > 0 ? "+" : "") + m.y.toFixed(1) + "%")) + '</b></span>' +
    '<span class="kv">份额变化<b>' +
      (m.d === null ? "—" : (m.d > 0 ? "+" : "") + m.d.toFixed(2) + " pp") + '</b></span>' +
    '<span class="tag">' + (m.q || "—") +
      (m.dm === null ? "" : " · 增量 " + (m.dm > 0 ? "+" : "") + m.dm.toFixed(1) + " M$") +
    '</span>' +
    '<span class="x" id="sel-x" title="清除选中">✕</span>';
  card.className = "selcard on";
  document.getElementById("sel-x").onclick = () => setSel(null);
}

function setSel(name, jump){
  sel = name || null;
  document.getElementById("btn-clear").classList.toggle("on", !!sel);
  document.getElementById("q").value = sel || "";
  paintSelCard();
  if (jump && sel && (QUAD_NAMES.has(sel) || DATA.heatmap.partners.indexOf(sel) >= 0)
      && !document.getElementById("page-region").classList.contains("on")) {
    showPage("region");
  }
  syncSelection();
}
function toggleSel(name){ setSel(name === sel ? null : name); }

/* 搜索定位：输入或从候选中选择，回车取第一条模糊匹配 */
const qEl = document.getElementById("q");
document.getElementById("mkt-list").innerHTML =
  DATA.markets.map(m => '<option value="' + m.n + '">' + m.r + '</option>').join("");
function pickFromQuery(){
  const v = qEl.value.trim();
  if (!v) return;
  if (MARKET[v]) return setSel(v, true);
  const hit = DATA.markets.filter(m => m.n.indexOf(v) >= 0)[0];
  if (hit) setSel(hit.n, true);
}
qEl.addEventListener("change", pickFromQuery);
qEl.addEventListener("keydown", e => { if (e.key === "Enter") pickFromQuery(); });
document.getElementById("btn-clear").onclick = () => setSel(null);

/* ══ 图 / 表切换：每格右上角按钮，表格支持点表头排序 ══ */
const TABLE_SPECS = {
  c_month(){
    const M = DATA.monthly;
    return {cols:["月份","2026 M$","2025 M$","同比 %"],
            rows:M.months.map((m,i) => [m + "月", M.cur[i], M.pre.length ? M.pre[i] : null, M.yoy[i]])};
  },
  c_ctr(){
    const d = DATA.contribution;
    return {cols:["市场","增量 M$"], rows:d.names.map((n,i) => [n, d.values[i]]).reverse()};
  },
  c_top(){
    const t = DATA.top10;
    return {cols:["市场","大区","金额 M$","份额 %","同比 %"],
            rows:t.names.map((n,i) => [n, t.regions[i], t.values[i], t.shares[i], t.yoy[i]])};
  },
  c_region(){
    const r = DATA.regions;
    return {cols:["大区","2026 %","2025 %","金额 M$"],
            rows:r.names.map((n,i) => [n, r.cur[i], r.pre[i], r.value[i]])};
  },
  c_cum(){
    const d = DATA.cumulative;
    return {cols:["月份","2026 累计","2025 累计","累计同比 %"],
            rows:d.months.map((m,i) => [m + "月", d.cur[i], d.pre.length ? d.pre[i] : null, d.yoy[i]])};
  },
  c_mode(){
    const items = DATA.modes.items.slice();
    if (DATA.modes.others_share > 0.005) items.push({name:"其余合计", share:DATA.modes.others_share});
    return {cols:["贸易方式","份额 %"], rows:items.map(x => [x.name, x.share])};
  },
  c_con(){
    const k = DATA.concentration;
    return {cols:["月份","CR3 %","CR5 %","HHI"],
            rows:k.months.map((m,i) => [m + "月", k.cr3[i], k.cr5[i], k.hhi[i]])};
  },
  c_regm(){
    const d = DATA.region_month;
    return {cols:["大区"].concat(d.months.map(m => m + "月")),
            rows:d.series.map(s => [s.name].concat(s.data))};
  },
  c_regcmp(){
    const d = DATA.region_contrib;
    return {cols:["大区","增量 M$"], rows:d.names.map((n,i) => [n, d.delta[i]])};
  },
  c_heat(){
    const h = DATA.heatmap, map = {};
    h.data.forEach(d => { map[d[1] + "_" + d[0]] = d[2]; });
    return {cols:["市场"].concat(h.months.map(m => m + "月")),
            rows:h.partners.map((n,y) => [n].concat(h.months.map((m,x) => {
              const v = map[y + "_" + x];
              return v === undefined ? null : v;
            })))};
  },
  c_quad(){
    const q = DATA.quadrant.points.slice().sort((a,b) => b.v - a.v);
    return {cols:["市场","大区","同比 %","份额变化 pp","金额 M$","象限"],
            rows:q.map(p => [p.name, p.region, p.x, p.y, p.v, p.quad])};
  },
  c_lor(){
    const d = DATA.lorenz;
    return {cols:["名次","累计覆盖 %"], rows:d.ranks.map((r,i) => [r, d.cum[i]])};
  },
  c_tier(){
    const d = DATA.tiers;
    return {cols:["分层","市场数","金额占比 %"],
            rows:d.labels.map((n,i) => [n, d.counts[i], d.shares[i]])};
  },
  c_churn(){
    const d = DATA.churn, amt = [d.cur_m[0], d.cur_m[1], d.pre_m[2]];
    return {cols:["类别","市场数","金额 M$"], rows:d.labels.map((n,i) => [n, d.counts[i], amt[i]])};
  },
  c_first(){
    const d = DATA.first_seen;
    return {cols:["月份","新增市场数"], rows:d.months.map((m,i) => [m + "月", d.counts[i]])};
  }
};

function renderTable(box, id){
  const spec = TABLE_SPECS[id] && TABLE_SPECS[id]();
  if (!spec){
    box.innerHTML = '<div style="padding:10px;font-size:10px;color:#54718A">该图无对应表格</div>';
    return;
  }
  let si = -1, desc = true;
  const paint = () => {
    const rows = spec.rows.slice();
    if (si >= 0) rows.sort((a,b) => {
      const x = a[si], y = b[si];
      if (typeof x === "number" && typeof y === "number") return desc ? y - x : x - y;
      const sx = x == null ? "" : String(x), sy = y == null ? "" : String(y);
      return desc ? sy.localeCompare(sx, "zh") : sx.localeCompare(sy, "zh");
    });
    box.innerHTML = "<table><thead><tr>" + spec.cols.map((c,i) =>
      '<th data-i="' + i + '">' + c +
      (i === si ? '<span class="ar">' + (desc ? "▼" : "▲") + "</span>" : "") +
      "</th>").join("") + "</tr></thead><tbody>" +
      rows.map(r => "<tr>" + r.map(c => "<td>" + (c == null ? "—" : c) + "</td>").join("") + "</tr>").join("") +
      "</tbody></table>";
    box.querySelectorAll("th").forEach(th => {
      th.onclick = () => {
        const i = +th.dataset.i;
        if (i === si) desc = !desc; else { si = i; desc = true; }
        paint();
      };
    });
  };
  paint();
}

document.querySelectorAll(".chart").forEach(el => {
  const holder = el.closest(".sub") || el.closest(".cell");
  const shell = el.closest(".cell-b");
  if (!holder || !shell) return;
  const tbl = document.createElement("div");
  tbl.className = "tbl";
  shell.appendChild(tbl);
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "tbtn";
  btn.textContent = "表";
  btn.title = "切换 图 / 表";
  btn.onclick = () => {
    const on = !tbl.classList.contains("on");
    if (on && !tbl.dataset.built){ renderTable(tbl, el.id); tbl.dataset.built = "1"; }
    tbl.classList.toggle("on", on);
    shell.classList.toggle("tblon", on);
    btn.classList.toggle("on", on);
    btn.textContent = on ? "图" : "表";
    if (!on) syncSelection();
  };
  holder.appendChild(btn);
});

/* ══ 导出：当前页 PNG / 全部数据 CSV ══ */
function downloadURL(url, name){
  const a = document.createElement("a");
  a.href = url; a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
}
function loadImg(src){
  return new Promise((res, rej) => {
    const im = new Image();
    im.onload = () => res(im);
    im.onerror = rej;
    im.src = src;
  });
}

async function exportPNG(){
  const page = document.querySelector(".page.on");
  const tab = document.querySelector(".tab.on");
  const tabName = (tab.textContent || "").replace(/[0-9\s]*图\s*$/, "").trim();
  const box = page.getBoundingClientRect();
  const S = 2;
  const cv = document.createElement("canvas");
  cv.width = Math.round(box.width * S);
  cv.height = Math.round(box.height * S);
  const ctx = cv.getContext("2d");
  ctx.scale(S, S);
  ctx.fillStyle = "#04101C";
  ctx.fillRect(0, 0, box.width, box.height);
  const items = [...page.querySelectorAll(".chart")].map(el => ({
    el, holder: el.closest(".sub") || el.closest(".cell"), chart: charts[el.id]
  })).filter(x => x.chart && x.el.clientWidth > 0 && x.el.clientHeight > 0);
  const seen = new Set();
  items.forEach(x => {
    if (seen.has(x.holder)) return;
    seen.add(x.holder);
    const r = x.holder.getBoundingClientRect();
    const px = r.left - box.left, py = r.top - box.top;
    ctx.fillStyle = "rgba(11,39,64,.94)";
    ctx.fillRect(px, py, r.width, r.height);
    ctx.strokeStyle = "rgba(74,146,204,.30)";
    ctx.lineWidth = 1;
    ctx.strokeRect(px + .5, py + .5, r.width - 1, r.height - 1);
    const h2 = x.holder.querySelector(".cell-h h2");
    const sp = x.holder.querySelector(".cell-h span");
    ctx.textBaseline = "top";
    ctx.textAlign = "left";
    if (h2){
      ctx.fillStyle = "#D6E8F6";
      ctx.font = '600 12px "Microsoft YaHei", sans-serif';
      ctx.fillText(h2.textContent, px + 12, py + 8);
      if (sp && sp.textContent){
        const w = ctx.measureText(h2.textContent).width;
        ctx.fillStyle = "#54718A";
        ctx.font = '10px "Microsoft YaHei", sans-serif';
        ctx.fillText(sp.textContent, px + 12 + w + 8, py + 9);
      }
    }
  });
  for (const x of items){
    const r = x.el.getBoundingClientRect();
    const im = await loadImg(x.chart.getDataURL({pixelRatio: 2, backgroundColor: "transparent"}));
    ctx.drawImage(im, r.left - box.left, r.top - box.top, r.width, r.height);
  }
  ctx.fillStyle = "#54718A";
  ctx.font = '10px "Microsoft YaHei", sans-serif';
  ctx.fillText("数据来源：海关总署统计平台 · HS 8806 · 金额口径 · 2026 年 1–10 月", 12, box.height - 16);
  downloadURL(cv.toDataURL("image/png"), "无人机出口大屏_" + tabName + ".png");
}

const csvCell = v => {
  const s = (v === null || v === undefined) ? "" : String(v);
  return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
};
function buildCSV(){
  const L = [];
  const seg = (title, head, rows) => {
    L.push("# " + title);
    L.push(head.map(csvCell).join(","));
    rows.forEach(r => L.push(r.map(csvCell).join(",")));
    L.push("");
  };
  const M = DATA.monthly, C = DATA.cumulative, K = DATA.concentration, H = DATA.heatmap;
  seg("月度金额（百万美元）与同比", ["月份","2026","2025","同比%"],
      M.months.map((m,i) => [m + "月", M.cur[i], M.pre.length ? M.pre[i] : "", M.yoy[i]]));
  seg("累计出口额与累计同比", ["月份","2026累计","2025累计","累计同比%"],
      C.months.map((m,i) => [m + "月", C.cur[i], C.pre.length ? C.pre[i] : "", C.yoy[i]]));
  seg("市场全量", ["市场","大区","金额M$","份额%","同比%","份额变化pp","增量M$","象限"],
      DATA.markets.map(m => [m.n, m.r, m.v, m.s, m.y, m.d, m.dm, m.q]));
  seg("区域份额", ["大区","2026%","2025%","金额M$"],
      DATA.regions.names.map((n,i) => [n, DATA.regions.cur[i], DATA.regions.pre[i], DATA.regions.value[i]]));
  const rm = DATA.region_month;
  seg("区域月度金额（百万美元）", ["大区"].concat(rm.months.map(m => m + "月")),
      rm.series.map(s => [s.name].concat(s.data)));
  seg("集中度", ["月份","CR3%","CR5%","HHI"],
      K.months.map((m,i) => [m + "月", K.cr3[i], K.cr5[i], K.hhi[i]]));
  seg("贸易方式", ["方式","份额%"], DATA.modes.items.map(x => [x.name, x.share]));
  const map = {};
  H.data.forEach(d => { map[d[1] + "_" + d[0]] = d[2]; });
  seg("国别月度同比%", ["市场"].concat(H.months.map(m => m + "月")),
      H.partners.map((n,y) => [n].concat(H.months.map((m,x) => {
        const v = map[y + "_" + x];
        return v === undefined ? "" : v;
      }))));
  seg("四象限样本", ["市场","大区","同比%","份额变化pp","金额M$","象限"],
      DATA.quadrant.points.map(p => [p.name, p.region, p.x, p.y, p.v, p.quad]));
  seg("市场长尾", ["名次","累计覆盖%"], DATA.lorenz.ranks.map((r,i) => [r, DATA.lorenz.cum[i]]));
  seg("市场分层", ["分层","市场数","金额占比%"],
      DATA.tiers.labels.map((n,i) => [n, DATA.tiers.counts[i], DATA.tiers.shares[i]]));
  const ch = DATA.churn, amt = [ch.cur_m[0], ch.cur_m[1], ch.pre_m[2]];
  seg("市场进出", ["类别","市场数","金额M$"], ch.labels.map((n,i) => [n, ch.counts[i], amt[i]]));
  seg("新增市场首次出现月份", ["月份","新增市场数"],
      DATA.first_seen.months.map((m,i) => [m + "月", DATA.first_seen.counts[i]]));
  return L.join("\r\n");
}

document.getElementById("btn-png").onclick = () => {
  const b = document.getElementById("btn-png");
  b.disabled = true;
  b.textContent = "导出中";
  exportPNG().catch(e => console.error(e)).finally(() => {
    b.disabled = false;
    b.textContent = "导出图";
  });
};
document.getElementById("btn-csv").onclick = () => {
  const blob = new Blob(["\ufeff" + buildCSV()], {type:"text/csv;charset=utf-8"});
  const url = URL.createObjectURL(blob);
  downloadURL(url, "无人机出口_全部数据.csv");
  setTimeout(() => URL.revokeObjectURL(url), 2000);
};

const ro = new ResizeObserver(resizeAll);
document.querySelectorAll(".chart").forEach(el => ro.observe(el));
window.addEventListener("resize", resizeAll);
</script>
</body>
</html>
"""


def main() -> None:
    IO.section("06 大屏：装配交互式 HTML")
    if not ASSETS.exists():
        IO.die(f"缺少 ECharts 资源：{ASSETS}\n"
               "  请下载 echarts.min.js 放到 src/assets/ 后再运行本步骤。")
    if not HERO.exists():
        IO.die(f"缺少主视觉图：{HERO}")

    payload = build_payload()
    data_js = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    html = (HTML
            .replace("__TITLE__", payload["meta"]["title"])
            .replace("__HERO__", hero_data_uri(HERO))
            .replace("__ECHARTS__", ASSETS.read_text(encoding="utf-8"))
            .replace("__DATA__", data_js))
    OUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUT_HTML.write_text(html, encoding="utf-8")

    size_mb = OUT_HTML.stat().st_size / 1024 / 1024
    print(f"  面板 7 个：月度 / 增量 / Top10 / 区域 / 累计 / 贸易方式 / 集中度")
    print(f"  数据点：月度 {len(payload['monthly']['months'])} 个、"
          f"目的地 {len(payload['top10']['names'])} 个、"
          f"四象限 {len(payload['quadrant']['points'])} 个、"
          f"区域 {len(payload['regions']['names'])} 个")
    print(f"  主视觉图已压缩内联，整体 {size_mb:.2f} MB（可离线双击打开）")
    print(f"\n已写出：{OUT_HTML}")
    print(f"生成时间：{datetime.now().isoformat(timespec='seconds')}")


if __name__ == "__main__":
    main()
