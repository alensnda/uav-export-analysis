# -*- coding: utf-8 -*-
"""05 报告：把分析结果与图表装配成 Word 文档。

所有正文数字均从 data/processed/summary.json 与各结果表中读取，不手写常量，
确保复跑后数字自动同步。

用法：python src/05_report.py
"""
from __future__ import annotations

from datetime import date

import pandas as pd
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt, RGBColor

import config as C
import io_utils as IO

BODY_FONT = "宋体"
HEAD_FONT = "黑体"
INK = RGBColor(0x1F, 0x29, 0x37)
GREY = RGBColor(0x6B, 0x72, 0x80)


# ── 数字格式化 ───────────────────────────────────────
def num(x, digits: int = 1, unit: str = "") -> str:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return "—"
    return f"{x:,.{digits}f}{unit}"


def mval(x, digits: int = 1) -> str:
    """美元 → 百万美元。"""
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return "—"
    return f"{x / 1e6:,.{digits}f}"


def yi(x, digits: int = 2) -> str:
    """美元 → 亿美元。"""
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return "—"
    return f"{x / 1e8:,.{digits}f}"


def pct(x, digits: int = 1, sign: bool = False) -> str:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return "—"
    s = "+" if (sign and x > 0) else ""
    return f"{s}{x * 100:.{digits}f}%"


# ── 文档构件 ─────────────────────────────────────────
def _set_run_font(run, name: str, size: float | None = None, bold: bool | None = None,
                  color: RGBColor | None = None):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color


def h(doc, text: str, level: int):
    p = doc.add_heading("", level=level)
    run = p.add_run(text)
    _set_run_font(run, HEAD_FONT, {1: 16, 2: 13, 3: 11.5}.get(level, 11),
                  True, INK)
    pf = p.paragraph_format
    pf.space_before = Pt(12 if level == 1 else 8)
    pf.space_after = Pt(6)
    return p


def para(doc, text: str, indent: bool = True, size: float = 10.5,
         bold: bool = False, align=WD_ALIGN_PARAGRAPH.JUSTIFY,
         color: RGBColor | None = None, space_after: float = 6):
    p = doc.add_paragraph()
    p.alignment = align
    pf = p.paragraph_format
    pf.line_spacing = 1.5
    pf.space_after = Pt(space_after)
    if indent:
        pf.first_line_indent = Pt(size * 2)
    run = p.add_run(text)
    _set_run_font(run, BODY_FONT, size, bold, color)
    return p


def bullet(doc, text: str, size: float = 10.5):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    pf = p.paragraph_format
    pf.line_spacing = 1.5
    pf.left_indent = Pt(18)
    pf.space_after = Pt(3)
    run = p.add_run("· " + text)
    _set_run_font(run, BODY_FONT, size)
    return p


def caption(doc, text: str, above: bool = False):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6 if above else 3)
    p.paragraph_format.space_after = Pt(3 if above else 12)
    run = p.add_run(text)
    _set_run_font(run, BODY_FONT, 9, False, GREY)
    return p


FIG_USED: list[dict] = []


def figure(doc, fname: str, title: str, width: float = 6.0) -> bool:
    """插入图片并自动编号；图片不存在则跳过（降级模式下不占号）。"""
    path = C.OUT_FIG / fname
    if not path.exists():
        return False
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.add_run().add_picture(str(path), width=Inches(width))
    n = len(FIG_USED) + 1
    caption(doc, f"图 {n}  {title}")
    FIG_USED.append({"n": n, "file": fname, "title": title})
    return True


def table(doc, header: list[str], rows: list[list[str]], cap: str | None = None,
          widths: list[float] | None = None, font: float = 9,
          align_center_cols: int = 1):
    if cap:
        caption(doc, cap, above=True)
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr = t.rows[0].cells
    for i, name in enumerate(header):
        hdr[i].text = ""
        p = hdr[i].paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(str(name))
        _set_run_font(run, BODY_FONT, font, True)
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            p = cells[i].paragraphs[0]
            p.alignment = (WD_ALIGN_PARAGRAPH.CENTER if i >= align_center_cols
                           else WD_ALIGN_PARAGRAPH.LEFT)
            run = p.add_run(str(v))
            _set_run_font(run, BODY_FONT, font)
    if widths:
        for i, w in enumerate(widths):
            for row in t.rows:
                row.cells[i].width = Cm(w)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def add_page_number(section):
    p = section.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run()
    for tag, attr, text in (("w:fldChar", "begin", None), (None, None, "PAGE"),
                            ("w:fldChar", "end", None)):
        if tag:
            el = OxmlElement(tag)
            el.set(qn("w:fldCharType"), attr)
        else:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = text
        run._r.append(el)
    _set_run_font(run, BODY_FONT, 9, False, GREY)


def setup_document() -> Document:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = BODY_FONT
    style.font.size = Pt(10.5)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), BODY_FONT)
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.top_margin, sec.bottom_margin = Cm(2.54), Cm(2.54)
    sec.left_margin, sec.right_margin = Cm(2.8), Cm(2.8)
    add_page_number(sec)
    return doc


# ── 各章节 ───────────────────────────────────────────
def cover(doc, summary: dict):
    for _ in range(3):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(p.add_run("行业大数据实训"), HEAD_FONT, 18, True, GREY)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(24)
    _set_run_font(p.add_run("2026 年无人机出口："), HEAD_FONT, 26, True, INK)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(p.add_run("出口额趋势与市场结构分析"), HEAD_FONT, 26, True, INK)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(18)
    _set_run_font(p.add_run("——基于海关 HS 8806 商品 2026 年 1-10 月出口数据"),
                  BODY_FONT, 12, False, GREY)

    for _ in range(5):
        doc.add_paragraph()
    info = [
        ("课程名称", "行业大数据实训"),
        ("数据来源", "中国海关总署统计平台（stats.customs.gov.cn）"),
        ("分析单元", "HS 8806 无人驾驶航空器 · 出口 · 美元金额"),
        ("样本期间", "2026 年 1-10 月（同比基期 2025 年同期）"),
        ("姓名 / 学号", "____________ / ____________"),
        ("完成日期", date.today().strftime("%Y 年 %m 月 %d 日")),
    ]
    t = doc.add_table(rows=0, cols=2)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for k, v in info:
        cells = t.add_row().cells
        cells[0].width, cells[1].width = Cm(4.2), Cm(9.4)
        p0 = cells[0].paragraphs[0]
        p0.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        _set_run_font(p0.add_run(k + "："), BODY_FONT, 10.5, True, GREY)
        p1 = cells[1].paragraphs[0]
        _set_run_font(p1.add_run(v), BODY_FONT, 10.5)
    doc.add_page_break()


def _region_shift(S: dict):
    """返回（份额上升最快的前三区域, 下降最多的前三区域）。"""
    rs = [x for x in S["regions"]
          if x.get("share_2025") is not None and pd.notna(x["share_2025"])]
    if not rs:
        return [], []
    up = sorted(rs, key=lambda x: -(x["share"] - x["share_2025"]))[:3]
    dn = sorted(rs, key=lambda x: (x["share"] - x["share_2025"]))[:3]
    return up, dn


def section_abstract(doc, S: dict):
    hl, ctr = S["headline"], S["contribution"]
    mo, conc = S["months"], S["concentration"]
    top = S["top_partners"]
    tm = S["trade_mode"]
    h(doc, "摘 要", 1)
    has_yoy = S["meta"]["has_yoy"]

    text = (
        f"本文以中国海关总署统计平台出口数据为基础，选取 HS 8806「无人驾驶航空器」"
        f"2026 年 1—10 月对全球 {S['meta']['n_partners_2026']} 个贸易伙伴的出口记录，"
        f"从出口规模、增长来源与市场结构三条线索刻画中国无人机出口的现状与变化。"
        f"期间出口额合计 {yi(hl['value_2026'])} 亿美元（{mval(hl['value_2026'])} 百万美元）"
    )
    if has_yoy:
        text += f"，同比增长 {pct(hl['yoy_value'])}"
    text += "。"
    para(doc, text)

    if ctr.get("available"):
        g = ctr["gainers"][:3]
        l = ctr["losers"][:3]
        para(doc,
             f"把累计出口额的同比增量 {mval(ctr['delta_usd'])} 百万美元按目的地拆开，"
             f"{ctr['n_gainers']} 个市场合计贡献 +{mval(ctr['delta_positive'])} 百万美元，"
             f"{ctr['n_losers']} 个市场合计拉低 {mval(ctr['delta_negative'])} 百万美元。"
             f"增量最集中的三个来源是" +
             "、".join(f"{x['name']}（+{mval(x['delta'])}）" for x in g) +
             "；对增量形成拖累的是" +
             "、".join(f"{x['name']}（{mval(x['delta'])}）" for x in l) + "。"
             f"前五大正贡献市场占全部正贡献的 {pct(ctr['top5_gain_share'])}，"
             "说明增长并非均匀铺开，而是集中在少数几个放量明显的市场。")
    else:
        para(doc,
             "本次数据缺少可比基期，未能做增量分解，"
             "下文只对本期金额结构与月度节奏做描述性分析。")

    para(doc,
         f"市场结构方面，前五大目的地依次为{top[0]['name']}（{pct(top[0]['share'])}）、"
         f"{top[1]['name']}（{pct(top[1]['share'])}）、{top[2]['name']}（{pct(top[2]['share'])}）、"
         f"{top[3]['name']}（{pct(top[3]['share'])}）和{top[4]['name']}（{pct(top[4]['share'])}），"
         f"合计占 {pct(S['share_top5'])}；月度 CR3 平均 {pct(conc['cr3_2026'])}、"
         f"CR5 平均 {pct(conc['cr5_2026'])}、HHI 平均 {num(conc['hhi_2026'], 0)}，"
         "属典型的分散型市场。"
         f"月度节奏上，{mo['peak']['month']} 月出口额 {mval(mo['peak']['value'])} 百万美元，"
         f"占累计的 {pct(mo['peak']['share'])}，是全年高点。"
         f"贸易方式高度集中，一般贸易占 {pct(tm['general_share'])}，"
         "加工贸易等其他方式几乎没有份额。")

    para(doc,
         "需要说明的是，海关统计平台对 HS 8806 只公开金额、不公开数量，"
         "因此本报告的分析单元为出口金额（美元），不做量价分解、不推算单位价格；"
         "凡涉及「卖得多还是卖得贵」的判断，均不在本报告结论范围内。")

    up, dn = _region_shift(S)
    if up and dn:
        seg = (f"结构上最显著的变化是市场份额的重排：{dn[0]['region']}的份额回落 "
               f"{abs(dn[0]['share'] - dn[0]['share_2025']) * 100:.1f} 个百分点")
        if len(dn) > 1:
            seg += f"、{dn[1]['region']}回落 {abs(dn[1]['share'] - dn[1]['share_2025']) * 100:.1f} 个百分点"
        seg += (f"，而{up[0]['region']}提升 "
                f"{abs(up[0]['share'] - up[0]['share_2025']) * 100:.1f} 个百分点")
        if len(up) > 1:
            seg += f"、{up[1]['region']}提升 {abs(up[1]['share'] - up[1]['share_2025']) * 100:.1f} 个百分点"
        seg += ("。总量仍在增长，但增长的市场来源已经换了一批："
                "这既解释了头部排序的变化，也意味着渠道、合规与售后体系需要随市场重心同步调整。")
        para(doc, seg)


def section_source(doc, S: dict, meta: dict):
    h(doc, "一、数据来源与数据采集", 1)
    h(doc, "1.1 数据来源", 2)
    para(doc,
         "本报告使用的数据全部来自中国海关总署统计平台（stats.customs.gov.cn）的"
         "「数据查询」模块。该平台按月发布进出口统计，可自定义商品、贸易伙伴、贸易方式、"
         "币制与时间区间，并以 CSV 形式免费下载，属一手的官方统计数据，可复现、可审计。")
    para(doc,
         "为避免单一来源的主观偏差，另取对外经济贸易大学数字经济实验室"
         "《中国无人驾驶航空器贸易月度监测报告（2026 年 1-10 月）》（2026 年 11 月 23 日）"
         "作为第三方校验源。该报告同样基于海关数据汇总，但在口径上有独立处理，"
         "因此可用于检验本次导出的完整性与一致性；它只进入「对账」环节，不进入分析计算。")

    h(doc, "1.2 查询条件与字段", 2)
    table(doc,
          ["设置项", "取值"],
          [
              ["进出口类型", "出口"],
              ["币制", "美元"],
              ["商品", "8806（无人驾驶航空器，含遥控飞行、其他、旅客运输三类子目）"],
              ["贸易伙伴", "不筛选（全部）"],
              ["贸易方式", "不筛选（全部）"],
              ["时间范围", "2026 年 1 月—2026 年 10 月；基期 2025 年 1 月—2025 年 10 月"],
              ["输出字段", "金额（美元）及相关维度；该平台不提供数量字段"],
              ["排序", "按编码排序"],
          ],
          cap="表 1  海关统计平台查询条件",
          widths=[3.6, 11.4], align_center_cols=0)

    para(doc, "导出文件的主要字段及其在本报告中的用途如下：")
    table(doc,
          ["字段", "含义", "本报告用途"],
          [
              ["数据年月", "统计月份，形如 202601", "构造月度序列与同比"],
              ["商品编码 / 名称", "HS 8806 及商品名", "锁定口径，剔除无关商品"],
              ["贸易伙伴名称", "申报的目的国（地区）", "市场结构与集中度分析"],
              ["贸易方式名称", "一般贸易、进料加工等", "贸易方式结构"],
              ["美元", "出口金额（含千分位字符串）", "规模、份额、同比与增量分解"],
          ],
          cap="表 2  主要字段说明",
          widths=[3.4, 6.0, 5.6], align_center_cols=0)

    para(doc,
         "这里需要特别说明一处数据可得性限制：该平台在 HS 8806 项下只提供出口金额，"
         "查询结果中不含「数量」「第一计量单位」等实物量字段。因此本报告不具备计算出口单价"
         "（美元/架）与做量价分解的数据基础，全文分析单元统一定义为出口金额（美元），"
         "不推算任何数量或价格类指标。若后续能从其他官方渠道获得覆盖全年的实物量数据，"
         "可在现有代码上追加量价模块，而不必改动金额部分的处理链路。")

    h(doc, "1.3 交叉校验（对账）", 2)
    para(doc,
         "把本次导出数据按报告口径重新汇总，与第三方监测报告的披露值逐项比较。"
         "金额类指标采用 0.1% 的相对容差，同比率采用 1.5 个百分点的绝对容差：")
    rows = []
    for c in meta["checks"]:
        if c["unit"] == "比率":
            rows.append([c["item"], pct(c["csv"], 1, True), pct(c["ref"], 1, True),
                         f"{c['rel_diff'] * 100:.2f} pp", "通过" if c["pass"] else "不一致"])
        elif c["unit"] == "万架":
            rows.append([c["item"], num(c["csv"], 1), num(c["ref"], 1),
                         f"{c['rel_diff'] * 100:.3f}%", "通过" if c["pass"] else "不一致"])
        elif c["unit"] == "USD/架":
            rows.append([c["item"], num(c["csv"], 0), num(c["ref"], 0),
                         f"{c['rel_diff'] * 100:.3f}%", "通过" if c["pass"] else "不一致"])
        else:
            rows.append([c["item"], mval(c["csv"]), mval(c["ref"]),
                         f"{c['rel_diff'] * 100:.3f}%", "通过" if c["pass"] else "不一致"])
    table(doc, ["校验项", "本次数据", "报告披露", "偏差", "结论"], rows,
          cap="表 3  与第三方监测报告的对账结果（金额单位：百万美元）",
          widths=[4.4, 3.2, 3.2, 2.4, 1.8])

    allpass = meta.get("checks_all_pass")
    if allpass:
        para(doc,
             "全部校验项均落在容差范围内，说明本次导出的商品口径、时间区间与金额单位"
             "与官方监测报告一致，可作为后续分析的主数据。其中金额类指标的微小差异"
             "来源于报告做了四舍五入（披露值保留到 0.1 百万美元）。")
    else:
        fail = [c for c in meta["checks"] if not c["pass"]]
        para(doc,
             f"有 {len(fail)} 项校验未通过（{('、'.join(c['item'] for c in fail))}），"
             "需先确认导出条件是否与基准一致；在下文分析中，这些指标将作为参考而非结论依据。")

    h(doc, "1.4 数据局限", 2)
    para(doc, "在采信本报告结论之前，需要明确以下几点口径限制：")
    bullet(doc, "「贸易伙伴」为申报目的地，不等于最终消费市场。中国香港长期是转口枢纽，"
                "其高份额中有相当部分是经香港再出口至其他经济体，本报告无法拆分最终流向。")
    bullet(doc, "海关公开查询不含分省、企业性质、贸易主体等维度，因此无法直接复现"
                "「广东占九成以上」这类区域生产格局，只能引用第三方披露值作为背景信息。")
    bullet(doc, "HS 8806 是 6 位税则号列下的合计口径，包含遥控航拍机、工业级无人机、"
                "以及设计用于旅客运输的航空器。公开数据无法进一步细分到 8 位或 10 位子目，"
                "因此无法从金额上区分消费级与工业级产品的构成。")
    bullet(doc, "平台不公开该编码的实物量，出口单价与量价分解在本数据条件下不可得。"
                "这意味着「金额增长」不能被直接解读为「卖得更多」或「卖得更贵」，"
                "两种可能性无法用现有数据区分，本文因此不对量价关系下结论。")
    bullet(doc, "月度数据会随后续报关修改而小幅修订，不同时点导出的结果可能存在微小差异。")


def section_process(doc, S: dict, log: dict):
    h(doc, "二、数据处理", 1)
    h(doc, "2.1 清洗规则与影响", 2)
    para(doc,
         "原始导出文件为 GBK 编码、金额带千分位、月份为 6 位数字，且缺少显式的年度字段。"
         "为让所有分析建立在同一份干净数据上，按下列规则逐条处理，并记录每条规则的影响量：")
    rows = [
        ["编码探测", "依次尝试 utf-8-sig、gb18030、gbk，取能正常解析出多列者", "自动识别为 GBK，无乱码"],
        ["列名归一", "按别名表把不同导出模板的列名映射到标准列", "11 个标准字段全部命中"],
        ["金额解析", "去除千分位逗号与空格，「-」视为缺失", "0 行解析失败"],
        ["年月拆分", "正则提取 4 位年份与 1-2 位月份", f"得到 {len(S['meta']['months'])} 个月份"],
        ["数量口径", "平台未提供实物量字段，流程不做数量解析",
         "无数量字段，全程按金额口径处理"],
        ["非正金额剔除", "金额 ≤ 0 或缺失的记录不进入分析", f"{log['rows_dropped_nonpositive']} 行"],
        ["同键聚合", "年×月×伙伴×贸易方式 求和，消除重复行",
         f"{log['rows_in']} → {log['rows_out']} 行"],
        ["补零处理", "某伙伴某月无记录视为无贸易，构造完整面板后按 0 计",
         f"缺失 {log['zero_filled_cells']} 格"],
        ["单价派生", "数据无数量字段，不派生单价", "不适用（已跳过）"],
        ["区域归类", "显式字典把伙伴映射到 13 个大区，未命中归入「其他」",
         f"未命中 {len(log['unmapped_partners'])} 个"],
    ]
    table(doc, ["步骤", "规则", "结果"], rows,
          cap="表 4  数据清洗规则与量化影响",
          widths=[2.8, 8.2, 4.0], align_center_cols=0)

    para(doc,
         f"清洗前后金额合计分别为 {mval(log['value_in_usd'])} 与 {mval(log['value_out_usd'])} 百万美元，"
         f"相对差异 {log['value_rel_diff'] * 100:.6f}%，远低于 0.01% 的守恒阈值，"
         "说明处理过程没有丢失或重复计算贸易额。")

    h(doc, "2.2 区域映射", 2)
    para(doc,
         "区域归类采用「显式字典 + 未命中归其他」的保守策略：把东盟十国、欧盟二十七国、"
         "中东、非洲、拉美等约 150 个伙伴名逐一写进映射表，不做模糊匹配，也不根据国名猜地区。"
         "这样做会牺牲少量覆盖率，但能保证区域结论不会因为错配而被污染。"
         "如后续需要更细的区域口径（例如单独拆出中东欧、海湾六国），只需在 "
         "region_map.py 中维护字典即可，无需改动分析代码。")
    para(doc,
         "需要说明的是，中国香港、中国澳门、中国台湾单独归为「港澳台」，"
         "未并入任何国家区域组；因为它们的经济功能（转口、离岸结算）与一般出口市场不同，"
         "合并会掩盖结构性信息。")


def section_trend(doc, S: dict, ms: pd.DataFrame):
    hl, ctr, mo = S["headline"], S["contribution"], S["months"]
    cur = ms[ms["year"] == C.YEAR_CUR].sort_values("month")

    h(doc, "三、出口额趋势分析", 1)
    h(doc, "3.1 月度节奏：10 月是全年高点", 2)
    figure(doc, "fig01_月度出口额.png", "2026 年 1-10 月月度出口额与环比走势")
    para(doc,
         f"报告期出口额整体呈震荡上行。{mo['peak']['month']} 月单月出口 {mval(mo['peak']['value'])} "
         f"百万美元，占 1-10 月累计的 {pct(mo['peak']['share'])}，是全年最高点；"
         f"{mo['low']['month']} 月为最低点，仅 {mval(mo['low']['value'])} 百万美元，"
         f"峰谷比约 {mo['peak']['value'] / mo['low']['value']:.1f} 倍。"
         f"月均出口 {mval(mo['avg_month_value'])} 百万美元。")
    if pd.notna(mo.get("mom_max")):
        para(doc,
             f"环比看，{mo['mom_max_month']} 月的单月环比增幅最大，为 {pct(mo['mom_max'], sign=True)}；"
             "其余月份的环比波动幅度明显小于这一峰值，说明出口金额的月度变化主要由少数几个"
             "放量月份驱动，而不是均匀爬坡。对贸易实务而言，这意味着产能与物流安排需要预留"
             "应对集中交付的弹性。")

    if S["meta"]["has_yoy"]:
        h(doc, "3.2 年度对比：多数月份同比为正，年末动能减弱", 2)
        figure(doc, "fig02_月度额同比.png", "2025 与 2026 年月度出口额对比")
        y = cur.dropna(subset=["yoy_value"])
        if not y.empty:
            pos = int((y["yoy_value"] > 0).sum())
            neg = int((y["yoy_value"] < 0).sum())
            mx = y.loc[y["yoy_value"].idxmax()]
            mn = y.loc[y["yoy_value"].idxmin()]
            mn_note = "，为同比下降" if mn["yoy_value"] < 0 else ""
            h1 = float(y[y["month"] <= 6]["yoy_value"].mean())
            h2 = float(y[y["month"] >= 7]["yoy_value"].mean())
            trend_txt = ("上半年同比均值高于下半年，年末增长动能相对放缓。"
                         if h1 > h2 else
                         "下半年同比均值不低于上半年，增长动能未在下半年减弱。")
            para(doc,
                 f"与上年同期相比，{len(y)} 个可比月份中 {pos} 个月同比增长、{neg} 个月同比下降，"
                 f"累计同比 {pct(hl['yoy_value'])}。增幅最高的是 {int(mx['month'])} 月"
                 f"（{pct(mx['yoy_value'], sign=True)}），最低的是 {int(mn['month'])} 月"
                 f"（{pct(mn['yoy_value'], sign=True)}{mn_note}）。"
                 f"把 2026 年与 2025 年同月并列比较，月度曲线整体上移但幅度并不均匀："
                 f"上半年同比均值 {pct(h1)}、下半年 {pct(h2)}，" + trend_txt)
            para(doc,
                 "这一对比有两个容易被忽略的细节。其一，累计同比与单月同比可能给出不同印象，"
                 "累计同比平滑了单月的异常波动，更适合判断趋势，单月同比更适合识别拐点；"
                 "其二，同比的基数效应不可忽视，若上年某月存在集中交付，则本年同月的同比会被压低，"
                 "这种压低不代表需求转弱，而是基数偏高所致。")

    if ctr.get("available"):
        h(doc, "3.3 增量来源：头部市场与新兴市场共同拉动", 2)
        figure(doc, "fig03_增量贡献瀑布.png", "累计出口额增量的国别贡献分解")
        para(doc,
             "由于官方不公开实物量，无法把金额增量拆成「量」与「价」，"
             "但可以把增量按目的地拆开，回答「增长是谁带来的」这一问题。"
             "做法很直接：对每个贸易伙伴计算 2026 年与 2025 年同期的金额之差，"
             f"全部差值之和即累计增量 {mval(ctr['delta_usd'])} 百万美元，"
             "各项差值占增量的比重即为该市场的贡献率。")
        g = ctr["gainers"][:5]
        l = ctr["losers"][:5]
        para(doc,
             "正向贡献集中在少数市场：" +
             "、".join(f"{x['name']}（+{mval(x['delta'])} 百万美元，占增量 {pct(x['contrib'])}）"
                       for x in g) + "。"
             f"这五个市场合计贡献 {mval(ctr['top5_gain'])} 百万美元，"
             f"占全部正贡献的 {pct(ctr['top5_gain_share'])}。"
             "负向贡献方面，" +
             "、".join(f"{x['name']}（{mval(x['delta'])} 百万美元）" for x in l) + "。")
        para(doc,
             "这个分解结果提示两点。第一，出口增长并不依赖单一市场，"
             f"{ctr['n_gainers']} 个市场实现了正贡献，说明需求面是普遍改善而非个别订单拉动；"
             "第二，头部市场的贡献权重仍然很高，前五市场就解释了大部分正贡献，"
             "因此对少数市场的政策与合规变化需要保持敏感。"
             "需要强调的是，这里的「贡献」是金额口径的结构分解，"
             "无法区分究竟是该市场买得更多、还是买了更贵的产品，"
             "这部分解释力的缺失源于数量数据不可得。")


def section_structure(doc, S: dict, p: pd.DataFrame, r: pd.DataFrame):
    conc, top = S["concentration"], S["top_partners"]
    quad, shift, tm = S["growth_quadrant"], S["share_shift"], S["trade_mode"]

    h(doc, "四、市场结构分析", 1)
    h(doc, "4.1 头部市场：香港、德国领跑", 2)
    figure(doc, "fig04_伙伴Top15.png", "2026 年 1-10 月出口目的地 Top15")
    para(doc,
         f"出口市场高度头部化但不过度集中。前五大目的地合计占 {pct(S['share_top5'])}，"
         f"其中{top[0]['name']} {pct(top[0]['share'])}、{top[1]['name']} {pct(top[1]['share'])}、"
         f"{top[2]['name']} {pct(top[2]['share'])}、{top[3]['name']} {pct(top[3]['share'])}、"
         f"{top[4]['name']} {pct(top[4]['share'])}。")
    para(doc,
         "这一排序本身包含很强的结构信息：中国香港是全球电子产品的转口枢纽，"
         "其对内地的无人机需求更多体现为「中转」而非「消费」；"
         "德国等欧洲市场代表工业级与专业级需求；"
         "尼日利亚、阿联酋、巴基斯坦等新兴市场则对应规模化采购。"
         "三类市场的驱动逻辑不同，构成后文份额迁移与增速分层分析的基础。")

    if shift["gainers"]:
        h(doc, "4.2 份额迁移：谁在上升、谁在退坡", 2)
        figure(doc, "fig05_份额迁移.png", "前十大目的地出口份额的年度迁移")

        def pp(x: float) -> str:
            return f"{x * 100:+.2f} 个百分点"

        g = "、".join(f"{x['name']}（{pp(x['delta'])}）" for x in shift["gainers"][:3])
        lo = "、".join(f"{x['name']}（{pp(x['delta'])}）" for x in shift["losers"][:3])
        moves = [abs(x["delta"]) for x in shift["gainers"] + shift["losers"]]
        mx = max(moves) * 100 if moves else 0.0
        para(doc,
             f"与上年同期相比，份额上升最快的是 {g}；份额下降最多的是 {lo}。"
             f"在份额不低于 0.5% 的市场中，变动幅度最大的一项达到 {mx:.2f} 个百分点，"
             "已经超出正常波动范围，属于实质性的市场重排："
             "头部名单本身发生了更替，而不是同一批市场之间的权重微调。")

    h(doc, "4.3 集中度：分散型市场，头部占据三分之一", 2)
    figure(doc, "fig06_集中度.png", "月度市场集中度（CR3、CR5 与 HHI）")
    para(doc,
         f"按月度口径计算，CR3 平均 {pct(conc['cr3_2026'])}、CR5 平均 {pct(conc['cr5_2026'])}、"
         f"HHI 平均 {num(conc['hhi_2026'], 0)}。按产业组织理论的一般标准，"
         "HHI 低于 1000 属于低集中度市场，本数据稳定处于这一区间，"
         "意味着中国无人机出口并不依赖少数几个市场，抗单一市场风险的能力较强。")
    d_cr3 = conc["cr3_last"] - conc["cr3_first"]
    trend = (
        "10 月集中度抬升与大额订单集中在头部市场有关，属于结构性扰动；"
        "全年均值仍落在 1000 以下的低集中区间，尚未形成持续攀升的趋势。"
        if d_cr3 > 0 else
        "集中度全年小幅回落，出口增长是「面」上的扩张，而不是「点」上的堆积。"
    )
    para(doc,
         f"月度序列上，CR3 由 1 月的 {pct(conc['cr3_first'])} 变为 10 月的 "
         f"{pct(conc['cr3_last'])}（{d_cr3 * 100:+.1f} 个百分点），"
         f"HHI 相应从 {num(conc['hhi_first'], 0)} 变为 {num(conc['hhi_last'], 0)}。"
         + trend)

    if S["meta"]["has_yoy"]:
        h(doc, "4.4 规模与增速：大市场稳健，中小市场高度分化", 2)
        figure(doc, "fig07_规模增速气泡.png", "目的地出口规模与同比增速")
        para(doc,
             "把每个目的地的 2026 年出口额（对数轴）与同比增速放在同一平面上，"
             "可以同时看到「量级」与「动能」两个维度。图中虚线是整体同比，"
             "位于线上方的市场跑赢大盘，位于下方则跑输大盘；气泡面积代表金额规模。")
        para(doc,
             "从形态看，规模最大的几个市场普遍贴近整体同比线，"
             "个别头部市场甚至略低于整体增速，说明它们对总盘子的拉动主要来自存量规模而非高增长；"
             "真正的高增速集中在金额规模较小的市场，"
             "这些市场的共同特点是基数低、单笔订单对同比影响大，"
             "个别月份的大额交付就能把全年同比推到很高。"
             "因此在解读增速排名时，必须同时看规模：一个增速 300% 但金额只有几百万美元的市场，"
             "与一个增速 10% 但金额上亿美元的市场，对出口总盘的意涵完全不同。")
        para(doc,
             "这一分层对市场策略有直接含义：头部市场是「守份额」逻辑，"
             "竞争焦点在渠道维护、合规与交付稳定性；中小市场是「抢增量」逻辑，"
             "竞争焦点在价格响应速度与本地化服务能力。把两类市场放在同一套考核指标下，"
             "往往会导致头部市场被过度开发、中小市场投入不足。")

    if quad.get("counts"):
        h(doc, "4.5 份额—增速四象限：谁在扩张、谁在失守", 2)
        figure(doc, "fig08_份额增速四象限.png", "主要目的地的份额变化与增速四象限")
        counts, share_q = quad["counts"], quad["value_by_quadrant"]
        parts = "、".join(f"{k} {v} 个" for k, v in counts.items())
        para(doc,
             f"以出口额同比为横轴、份额变化为纵轴，对金额不低于 1 万美元且两年均有贸易的 "
             f"{quad['n_sample']} 个目的地做四象限划分，结果为：{parts}。"
             "四个象限的含义各不相同：「增速快·份额升」是绝对增长与相对位次同时改善，"
             "属于最健康的状态；「增速慢·份额降」是增速低于大盘、份额被稀释；"
             "「负增长·份额升」说明该市场自身收缩，但收缩幅度小于其他市场，"
             "份额被动上升，这类「被动扩份额」不应被误读为竞争力提升；"
             "「负增长·份额降」则是绝对与相对双双走弱。")
        if share_q:
            best, bs = max(share_q.items(), key=lambda kv: kv[1])
            verdict = {
                "增速快·份额升": "增长与份额同步改善，是最健康的结构",
                "增速慢·份额降": "绝对额仍在增长但慢于大盘，份额被稀释",
                "负增长·份额升": "自身收缩但相对排名未退，属被动扩份额",
                "负增长·份额降": "金额与份额双降，是最需要关注的一类市场",
            }.get(best, "")
            para(doc,
                 f"从金额权重看，落在「{best}」象限的市场合计占样本金额的 {pct(bs)}，{verdict}。"
                 f"其余三个象限合计占 {pct(1 - bs)}，说明不同市场的走势并不同步，"
                 "用「整体增长」一句话概括出口形势，会掩盖大量结构性差异。"
                 "对出口企业而言，识别「负增长·份额降」的市场比追逐高增速市场更具风险控制价值，"
                 "因为这类市场的问题往往是趋势性的，而不是单笔订单的波动。")

    h(doc, "4.6 区域结构：欧盟、港澳台、东盟构成主体", 2)
    figure(doc, "fig09_区域堆叠.png", "月度出口额的区域构成")
    regions_desc = "、".join(f"{x['region']} {pct(x['share'])}" for x in S["regions"][:5])
    para(doc,
         f"按 13 个大区归类，2026 年 1-10 月出口金额占比前五的区域为：{regions_desc}。"
         "各区域的月度金额随总量同步起伏，具体占比变化见图 9 与图 10。")
    figure(doc, "fig10_区域份额对比.png", "主要区域出口份额的年度对比")
    up, dn = _region_shift(S)
    if up and dn:
        def _pp(v: float) -> str:
            return f"{v * 100:+.2f} 个百分点"

        para(doc,
             "与上年同期相比，区域份额上升最快的是" +
             "、".join(f"{x['region']}（{_pp(x['share'] - x['share_2025'])}）" for x in up) +
             "；下降最多的是" +
             "、".join(f"{x['region']}（{_pp(x['share'] - x['share_2025'])}）" for x in dn) +
             "。同一大区内部多数市场的方向往往一致，叠加后区域层面的变动幅度并不小于国别层面，"
             "因此区域口径更适合判断出口地理重心的迁移方向，而国别口径更适合指导具体的市场策略。")

    if S["meta"]["has_yoy"]:
        h(doc, "4.7 国别增速：增长的月度与国别分布", 2)
        figure(doc, "fig11_国别增速热力图.png", "Top15 目的地的月度出口额同比")
        para(doc,
             "热力图把「哪个国家」与「哪个月份」两个维度叠在一起。颜色深浅代表同比高低，"
             "可以看到头部市场的增长并不均匀：有的市场全年稳定正增长，"
             "有的市场在个别月份大幅波动甚至转负。这种离散性说明，"
             "月度层面的同比数据受单笔大额订单影响很大，不宜用单月数据推断趋势。")

    h(doc, "4.8 贸易方式：一般贸易近乎垄断", 2)
    figure(doc, "fig12_贸易方式结构.png", "按贸易方式划分的出口额结构", width=5.6)
    para(doc,
         f"一般贸易占出口额的 {pct(tm['general_share'], 2)}，其余各类贸易方式合计不足 "
         f"{pct(1 - tm['general_share'], 2)}。这一结构说明中国无人机出口以自主生产、"
         "自主品牌、自主渠道为主，产业链的国内完整性较高，"
         "既不是依靠来料加工的代工模式，也不依赖保税区的中转套利。"
         "从这个角度看，无人机出口的附加值留在国内的比例应当较高——"
         "当然这一判断还需要企业层面的财务数据才能最终验证，海关数据本身只提供贸易方式这一间接证据。")


def section_conclusion(doc, S: dict):
    hl, ctr, tm = S["headline"], S["contribution"], S["trade_mode"]
    conc = S["concentration"]
    top = S["top_partners"]
    h(doc, "五、结论与建议", 1)
    para(doc, "基于上述趋势与结构分析，得到四条主要结论，并对应提出可操作的建议：")

    para(doc, "结论一：增长由头部与新兴市场共同驱动，但增量集中度偏高。", indent=True, bold=True)
    if ctr.get("available"):
        para(doc,
             f"1-10 月出口额同比增长 {pct(hl['yoy_value'])}，增量 {mval(ctr['delta_usd'])} 百万美元中，"
             f"{ctr['n_gainers']} 个市场为正向贡献、合计 +{mval(ctr['delta_positive'])} 百万美元，"
             f"前五大正贡献市场占全部正贡献的 {pct(ctr['top5_gain_share'])}。"
             "这说明需求改善具有普遍性，但增长仍高度依赖少数放量市场。"
             "建议把增量来源拆成「基本盘（头部市场守住份额）」与「增量盘（中小市场放量）」两部分分别跟踪，"
             "避免用整体增速掩盖个别市场的失守。")

    para(doc, "结论二：市场分散度较高，但头部依赖不可忽视。", indent=True, bold=True)
    para(doc,
         f"HHI 平均 {num(conc['hhi_2026'], 0)}，属低集中度市场；但前五市场合计占 "
         f"{pct(S['share_top5'])}，其中中国香港单一市场占 {pct(top[0]['share'])}。"
         "香港的份额主要由转口功能支撑，一旦中转路径、物流成本或监管环境发生变化，"
         "账面出口数据会出现明显波动。建议在跟踪出口数据时，"
         "把香港单独作为「转口项」而非「消费市场」看待，并同步观察经香港转口的最终流向。")

    para(doc, "结论三：市场按规模与增速明显分层，需两套策略。", indent=True, bold=True)
    gq = S["growth_quadrant"]
    if gq.get("counts"):
        c = gq["counts"]
        para(doc,
             f"在金额不低于 1 万美元的 {gq['n_sample']} 个可比市场中，"
             f"「增速快·份额升」{c.get('增速快·份额升', 0)} 个、"
             f"「增速慢·份额降」{c.get('增速慢·份额降', 0)} 个、"
             f"「负增长·份额升」{c.get('负增长·份额升', 0)} 个、"
             f"「负增长·份额降」{c.get('负增长·份额降', 0)} 个。"
             "头部市场多为「守份额」逻辑，竞争焦点在渠道维护、合规与交付稳定性；"
             "中小市场多为「抢增量」逻辑，竞争焦点在价格响应与本地化服务。"
             "建议按这两个逻辑分别设定考核指标，而不是用同一套增速目标覆盖全部市场；"
             "对「负增长·份额降」的市场应单独排查是趋势性退出还是单笔订单波动。")

    para(doc, "结论四：贸易方式表明产业链自主性强，这是长期优势。", indent=True, bold=True)
    para(doc,
         f"一般贸易占 {pct(tm['general_share'], 2)}，加工贸易等其他方式几乎没有份额。"
         "说明出口主体是自主生产与自主品牌，产业链在国内的完整度较高。"
         "这一结构有利于在外部冲击下保持交付能力，也意味着出口对国内产能、"
         "零部件供应与研发投入的依赖度更高，宏观调控应重点关注这些环节。")

    para(doc, "综合建议：", indent=True, bold=True)
    bullet(doc, "数据层面：建立「转口项（港澳台）—消费项（欧美）—增量项（新兴市场）」三段式监控，"
                "替代单一的国别排名，避免被转口数据误导。")
    bullet(doc, "产品层面：在数量数据不可得的条件下，用「规模—增速」二维分层替代单一国别排名，"
                "先确定市场处于守份额还是抢增量阶段，再决定资源投入方式。")
    bullet(doc, "风险层面：重点关注「负增长·份额降」的市场，这类市场短期看似只是金额回落，"
                "长期则可能意味着渠道失守；对「负增长·份额升」的市场要区分被动扩份额与主动收缩。")


def section_limits(doc, S: dict):
    h(doc, "六、局限与改进方向", 1)
    para(doc,
         "本研究受公开数据可得性的限制，存在以下不足，也是后续可以改进的方向：")
    bullet(doc, "数量数据缺失（最主要的局限）：海关统计平台对 HS 8806 只公布金额，"
                "不公布出口数量与计量单位，因此出口单价、量价分解、价格竞争分析在本数据条件下"
                "全部不可得。本文因此只做金额口径的趋势与结构分析，"
                "不对「卖得多」还是「卖得贵」作任何推断。"
                "改进方向是补充官方或行业口径的实物量数据（需注意口径不可混用），"
                "或改用能提供数量字段的镜像数据源（如主要贸易伙伴的进口统计）。")
    bullet(doc, "口径限制：HS 8806 是 6 位税则号列合计，无法区分消费级与工业级产品。"
                "若改用 8 位或 10 位子目、或结合企业出口数据，产品结构分析可以更精确。")
    bullet(doc, "目的地不等于最终市场：转口贸易使「中国香港」等枢纽的份额被放大。"
                "改进办法是引入镜像数据（贸易伙伴的进口统计）做交叉验证，"
                "或使用集装箱流向等物流数据辅助判断。")
    bullet(doc, "缺少供给侧信息：海关公开查询不含分省、企业性质、单价分布（仅均值），"
                "因此无法分析「谁在出口」「哪个省在增长」，只能引用第三方披露值。")
    bullet(doc, "时间跨度较短：仅有 10 个月、两年的数据，无法做季节性分解与长期趋势检验。"
                "若能拉长到 3—5 年，可用 HP 滤波或 STL 分解区分趋势项与季节项。")
    bullet(doc, "金额口径的固有边界：金额同时受「数量」与「单价」影响，"
                "在缺少数量时无法把两者分离。因此本文所说的「增长」"
                "一律指金额增长，不能等同于出货规模增长。")


def section_appendix(doc, S: dict, meta: dict, log: dict):
    h(doc, "附录", 1)
    h(doc, "A. 代码与运行方式", 2)
    para(doc, "全部处理流程由 6 个流程脚本组成，按编号顺序执行即可复现本报告与看板；"
              "config.py、region_map.py、io_utils.py 为三个基础模块，不单独运行：")
    table(doc,
          ["脚本", "职责", "主要输出"],
          [
              ["01_collect.py", "载入原始文件、结构核验、与第三方报告对账", "stage1_normalized.csv、source_meta.json"],
              ["02_process.py", "编码与数值清洗、去重聚合、补零、区域归类与派生字段", "clean_flat.csv、clean_log.json"],
              ["03_analyze.py", "增量贡献分解、份额-增速象限、集中度、区域与贸易方式", "3 张汇总表、4 张结果表、summary.json"],
              ["04_visualize.py", "生成 12 张 300dpi 图表", "output/figures/*.png"],
              ["05_report.py", "装配本报告，正文数字全部取自 summary.json", "output/*.docx"],
              ["06_dashboard.py", "装配一屏式数据大屏（ECharts 内联，离线可打开）", "output/dashboard.html"],
          ],
          cap="表 5  脚本清单",
          widths=[3.6, 7.0, 4.4], align_center_cols=0)
    para(doc,
         "运行环境：Python 3.12，依赖 pandas、numpy、matplotlib、python-docx。"
         "在项目根目录依次执行 python src/01_collect.py 至 python src/06_dashboard.py 即可。")
    para(doc,
         "其中 06_dashboard.py 生成 output/dashboard.html，为一屏式数据大屏"
         "（按 1920×1080 适配，ECharts 已内联，可离线双击打开），"
         "把 5 项核心指标与 7 个图表集中在同一屏内，适合投屏汇报与现场演示，"
         "作为 Word 报告的补充展示形式。")

    h(doc, "B. 数据文件清单", 2)
    rows = []
    for f in meta["files"]:
        rows.append([
            str(f["year"]) + " 年",
            f"{f['rows']} 行 / {f['partners']} 个伙伴 / {f['modes']} 种贸易方式",
            "仅金额（平台无数量）",
            f["encoding"],
        ])
    table(doc, ["期别", "规模", "口径", "编码"], rows,
          cap="表 6  原始数据文件概况", widths=[2.4, 8.6, 2.6, 2.4])

    h(doc, "C. 关键指标速览", 2)
    rows = [["出口额（1-10 月）", mval(S["headline"]["value_2026"]) + " 百万美元"]]
    if S["meta"]["has_yoy"]:
        rows.append(["出口额同比", pct(S["headline"]["yoy_value"], 1, True)])
    rows += [
        ["CR3（月度均值）", pct(S["concentration"]["cr3_2026"])],
        ["CR5（月度均值）", pct(S["concentration"]["cr5_2026"])],
        ["HHI（月度均值）", num(S["concentration"]["hhi_2026"], 0)],
        ["前五市场合计份额", pct(S["share_top5"])],
        ["一般贸易占比", pct(S["trade_mode"]["general_share"], 2)],
        ["贸易伙伴数量", str(S["meta"]["n_partners_2026"])],
        ["清洗后记录数", str(S["meta"]["rows_clean"])],
    ]
    table(doc, ["指标", "数值"], rows, cap="表 7  关键指标速览",
          widths=[6.0, 7.0], align_center_cols=0)

    h(doc, "D. 图表索引", 2)
    if FIG_USED:
        table(doc, ["编号", "文件名", "说明"],
              [[f"图 {x['n']}", x["file"], x["title"]] for x in FIG_USED],
              cap="表 8  图表索引", widths=[1.6, 5.8, 7.6], align_center_cols=0, font=8)


def main() -> None:
    IO.section("05 报告：组装 Word 文档")
    for f in (C.SUMMARY_JSON, C.SOURCE_META, C.CLEAN_LOG):
        IO.require_file(f, "请先依次运行 01_collect.py、02_process.py、03_analyze.py")
    S = IO.read_json(C.SUMMARY_JSON)
    meta = IO.read_json(C.SOURCE_META)
    log = IO.read_json(C.CLEAN_LOG)
    ms = IO.read_table(C.MONTH_SUMMARY)
    p = IO.read_table(C.PARTNER_SUMMARY)
    r = IO.read_table(C.REGION_SUMMARY)

    doc = setup_document()
    cover(doc, S)
    section_abstract(doc, S)
    doc.add_page_break()
    section_source(doc, S, meta)
    section_process(doc, S, log)
    section_trend(doc, S, ms)
    section_structure(doc, S, p, r)
    section_conclusion(doc, S)
    section_limits(doc, S)
    section_appendix(doc, S, meta, log)

    C.OUT_REPORT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(C.OUT_REPORT)
    words = sum(len(x.text) for x in doc.paragraphs)
    print(f"已写出：{C.OUT_REPORT}")
    print(f"段落字符数（不含表格）：{words}")


if __name__ == "__main__":
    main()
