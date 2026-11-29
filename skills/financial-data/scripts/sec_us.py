"""美股一手数据：SEC EDGAR XBRL（companyconcept）。

为什么用 companyconcept 而不是 companyfacts：
companyfacts 单公司全量约 5–15MB，本沙箱出口会在传输中途截断（实测 10MB 只拿到 69KB）。
companyconcept 按标签返回（几 KB 到几十 KB），可逐标签重试、逐标签缓存，可靠性高得多。

用法：
    from sec_us import build
    data = build("AAPL")        # ticker 或 10 位 CIK 均可

所有数字都来自公司向 SEC 申报的 XBRL 事实，附带 accession number 与申报日期。
"""
from __future__ import annotations

import datetime as _dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fdcommon import (  # noqa: E402
    Provenance, cached_json, classify_duration, now_iso, num, to_date,
)

SEC_BASE = "https://data.sec.gov"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
TTL_LONG = 24 * 7  # 历史财报基本不变，缓存一周

# 标准科目 -> (候选 us-gaap 标签, 类型, 单位)
LINES: dict[str, tuple[list[str], str, str]] = {
    "revenue": (["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
                 "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet",
                 "SalesRevenueGoodsNet"], "flow", "USD"),
    "cost_of_revenue": (["CostOfRevenue", "CostOfGoodsAndServicesSold"], "flow", "USD"),
    "gross_profit": (["GrossProfit"], "flow", "USD"),
    "rnd": (["ResearchAndDevelopmentExpense"], "flow", "USD"),
    "sga": (["SellingGeneralAndAdministrativeExpense"], "flow", "USD"),
    "operating_income": (["OperatingIncomeLoss"], "flow", "USD"),
    "pretax_income": ([
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    ], "flow", "USD"),
    "tax_expense": (["IncomeTaxExpenseBenefit"], "flow", "USD"),
    "net_income": (["NetIncomeLoss", "ProfitLoss"], "flow", "USD"),
    "net_income_common": (["NetIncomeLossAvailableToCommonStockholdersBasic"], "flow", "USD"),
    "interest_expense": (["InterestExpense", "InterestExpenseNonoperating",
                          "InterestIncomeExpenseNet"], "flow", "USD"),
    "da": (["DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
            "DepreciationAndAmortization"], "flow", "USD"),
    "cfo": (["NetCashProvidedByUsedInOperatingActivities",
             "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"], "flow", "USD"),
    "capex": (["PaymentsToAcquirePropertyPlantAndEquipment",
               "PaymentsToAcquireProductiveAssets"], "flow", "USD"),
    "sbc": (["ShareBasedCompensation"], "flow", "USD"),
    "buyback": (["PaymentsForRepurchaseOfCommonStock"], "flow", "USD"),
    "dividends_paid": (["PaymentsOfDividendsCommonStock", "PaymentsOfDividends"], "flow", "USD"),
    "assets": (["Assets"], "instant", "USD"),
    "liabilities": (["Liabilities"], "instant", "USD"),
    "equity": (["StockholdersEquity"], "instant", "USD"),
    "current_assets": (["AssetsCurrent"], "instant", "USD"),
    "current_liabilities": (["LiabilitiesCurrent"], "instant", "USD"),
    "cash": (["CashAndCashEquivalentsAtCarryingValue"], "instant", "USD"),
    "short_investments": (["ShortTermInvestments", "MarketableSecuritiesCurrent"], "instant", "USD"),
    "receivables": (["AccountsReceivableNetCurrent", "ReceivablesNetCurrent"], "instant", "USD"),
    "inventory": (["InventoryNet"], "instant", "USD"),
    "goodwill": (["Goodwill"], "instant", "USD"),
    "intangible": (["FiniteLivedIntangibleAssetsNet",
                    "IntangibleAssetsNetExcludingGoodwill"], "instant", "USD"),
    "long_term_debt": (["LongTermDebtNoncurrent", "LongTermDebt"], "instant", "USD"),
    "short_term_debt": (["LongTermDebtCurrent", "DebtCurrent", "ShortTermBorrowings",
                         "CommercialPaper"], "instant", "USD"),
    "shares_outstanding": (["CommonStockSharesOutstanding", "CommonStockSharesIssued"],
                           "instant", "shares"),
    "eps_diluted": (["EarningsPerShareDiluted"], "flow", "USD/shares"),
}

_cache_tags: dict[int, dict] = {}


def cik_for(ticker: str) -> tuple[int, str, dict]:
    """ticker -> (cik, 公司名, meta)。也接受纯数字 CIK。"""
    t = str(ticker).strip().upper()
    if t.isdigit():
        c = int(t)
        return c, f"CIK{c}", {"url": TICKERS_URL}
    obj, meta = cached_json("sec/company_tickers", TICKERS_URL, ttl_hours=TTL_LONG)
    for _, row in obj.items():
        if str(row.get("ticker", "")).upper() == t:
            return int(row["cik_str"]), row.get("title", ""), meta
    raise KeyError(f"未找到 ticker={ticker}。SEC 只收录美股上市主体，A股/港股请用 cn_a 模块。")


def concept(cik: int, tag: str, taxonomy: str = "us-gaap",
            ttl_hours: float = TTL_LONG) -> tuple[dict | None, dict]:
    """取单个 XBRL 标签的全部历史事实。失败返回 (None, meta含error)，绝不静默返回空。"""
    url = f"{SEC_BASE}/api/xbrl/companyconcept/CIK{cik:010d}/{taxonomy}/{tag}.json"
    key = f"sec/{cik}/{taxonomy}/{tag}"
    if key in _cache_tags:
        return _cache_tags[key]
    try:
        obj, meta = cached_json(key, url, ttl_hours=ttl_hours)
        _cache_tags[key] = (obj, meta)
        return obj, meta
    except Exception as e:  # noqa: BLE001
        res = (None, {"url": url, "error": str(e), "fetched_at": now_iso()})
        _cache_tags[key] = res
        return res


def _rows(obj: dict | None, unit: str) -> list[dict]:
    """把 companyconcept 的 units 摊平成行，并标注期间长度。"""
    if not obj:
        return []
    units = obj.get("units") or {}
    if unit not in units:
        # 单位不符时取第一个可用单位（例如某些标签用 EUR / EUR-shares）
        if not units:
            return []
        unit = next(iter(units))
    out = []
    for r in units[unit]:
        d = {
            "start": to_date(r.get("start")),
            "end": to_date(r.get("end")),
            "val": num(r.get("val")),
            "filed": str(r.get("filed") or ""),
            "fy": r.get("fy"),
            "fp": r.get("fp"),
            "form": r.get("form"),
            "accn": r.get("accn"),
        }
        if d["end"] is None or d["val"] is None:
            continue
        d["days"] = (d["end"] - d["start"]).days if d["start"] else 0
        d["kind"] = classify_duration(d["days"]) if d["start"] else "instant"
        out.append(d)
    return out


def _first_available(cik: int, tags: list[str], unit: str) -> tuple[list[dict], str | None, dict]:
    """按优先级尝试候选标签，返回第一个有数据的。"""
    last_meta: dict = {}
    for tag in tags:
        obj, meta = concept(cik, tag)
        last_meta = meta
        rows = _rows(obj, unit)
        if rows:
            return rows, tag, meta
    return [], None, last_meta


def fiscal_year_ends(cik: int) -> list[_dt.date]:
    """用净利润的年度事实反推财年末日期序列（升序）。"""
    for tag in ("NetIncomeLoss", "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"):
        obj, _ = concept(cik, tag)
        rows = [r for r in _rows(obj, "USD") if r["kind"] == "FY"]
        if rows:
            return sorted({r["end"] for r in rows})
    return []


def annual(cik: int, line: str) -> tuple[dict, str | None, dict]:
    """取某标准科目的年度序列：{财年末ISO日期: {...}}，每个日期取最新申报的一份。"""
    tags, kind, unit = LINES[line]
    rows, used_tag, meta = _first_available(cik, tags, unit)
    if not rows:
        return {}, None, meta

    if kind == "flow":
        rows = [r for r in rows if r["kind"] == "FY"]
    else:
        # 存量科目：优先取财年末当天的值，避免拿到季度末的无意义快照
        fy_ends = set(fiscal_year_ends(cik))
        ends = [r for r in rows if r["end"] in fy_ends]
        rows = ends or rows

    best: dict[str, dict] = {}
    for r in rows:
        k = r["end"].isoformat()
        prev = best.get(k)
        if prev is None or (r["filed"] or "") >= (prev.get("filed") or ""):
            best[k] = r
    return best, used_tag, meta


def ttm(cik: int, line: str) -> tuple[float | None, dict]:
    """最近十二个月。优先用四个连续单季相加；退化为 最新累计 + 上年全年 - 上年同期累计。"""
    tags, kind, unit = LINES[line]
    rows, used_tag, meta = _first_available(cik, tags, unit)
    if not rows:
        return None, {"line": line, "method": "unavailable", "tag_tried": tags}

    if kind == "instant":
        ann, tag2, m2 = annual(cik, line)
        if not ann:
            return None, {"line": line, "method": "unavailable"}
        last = max(ann)
        return ann[last]["val"], {"line": line, "method": "latest_instant",
                                  "as_of": last, "tag": tag2, "filed": ann[last].get("filed")}

    # 路径 A：四个连续单季
    q = sorted([r for r in rows if r["kind"] == "Q"], key=lambda r: r["end"])
    dedup: dict[_dt.date, dict] = {}
    for r in q:
        if r["end"] not in dedup or (r["filed"] or "") >= (dedup[r["end"]].get("filed") or ""):
            dedup[r["end"]] = r
    q = sorted(dedup.values(), key=lambda r: r["end"])
    if len(q) >= 4:
        last4 = q[-4:]
        gaps = [(last4[i + 1]["end"] - last4[i]["end"]).days for i in range(3)]
        if all(80 <= g <= 100 for g in gaps):
            return sum(x["val"] for x in last4), {
                "line": line, "method": "sum_of_4_quarters", "tag": used_tag,
                "periods": [x["end"].isoformat() for x in last4],
                "filed": last4[-1].get("filed"),
            }

    # 路径 B：累计法
    cum = {r["end"]: r for r in rows if r["kind"] in ("H1", "9M", "FY")}
    if not cum:
        return None, {"line": line, "method": "unavailable"}
    latest = max(cum)
    if latest.month == 12:
        return cum[latest]["val"], {"line": line, "method": "fiscal_year", "tag": used_tag,
                                    "as_of": latest.isoformat()}
    try:
        prior_same = _dt.date(latest.year - 1, latest.month, latest.day)
    except ValueError:
        prior_same = _dt.date(latest.year - 1, latest.month, 28)
    prior_fy = _dt.date(latest.year - 1, 12, 31)
    # 财年末不一定是 12-31，取最近的可用财年末
    fy_ends = [d for d in cum if d.year == latest.year - 1]
    if fy_ends:
        prior_fy = max(fy_ends)
    if prior_same in cum and prior_fy in cum:
        v = cum[prior_fy]["val"] + cum[latest]["val"] - cum[prior_same]["val"]
        return v, {"line": line, "method": "cumulative_rollforward", "tag": used_tag,
                   "as_of": latest.isoformat(), "filed": cum[latest].get("filed")}
    return None, {"line": line, "method": "unavailable", "reason": "缺少上年同期数据"}


def build(ticker: str) -> dict:
    """组装一份可直接用于估值的美股数据集（年度序列 + TTM + 出处）。"""
    cik, name, tick_meta = cik_for(ticker)
    prov = Provenance(f"SEC EDGAR XBRL | {name} (CIK{cik:010d})")
    prov.add("company_tickers", tick_meta)

    lines: dict[str, dict] = {}
    missing: list[str] = []
    for line in LINES:
        ann, used_tag, meta = annual(cik, line)
        if not ann:
            missing.append(line)
            continue
        prov.add(f"{line}<-{used_tag}", meta)
        lines[line] = {
            "tag": used_tag,
            "annual": {k: {"val": v["val"], "filed": v.get("filed"),
                           "accn": v.get("accn"), "form": v.get("form")}
                       for k, v in sorted(ann.items())},
        }

    ttm_out = {}
    for line in ("revenue", "net_income", "cfo", "capex", "da", "sbc"):
        v, info = ttm(cik, line)
        if v is not None:
            ttm_out[line] = {"val": v, **info}

    return {
        "market": "US",
        "ticker": str(ticker).upper(),
        "cik": cik,
        "name": name,
        "currency": "USD",
        "fiscal_year_ends": [d.isoformat() for d in fiscal_year_ends(cik)],
        "lines": lines,
        "ttm": ttm_out,
        "missing_lines": missing,
        "provenance": prov.as_dict(),
        "generated_at": now_iso(),
    }


def series(data: dict, line: str) -> dict[str, float]:
    d = data["lines"].get(line)
    return {} if not d else {k: v["val"] for k, v in d["annual"].items()}


if __name__ == "__main__":
    t = sys.argv[1] if len(sys.argv) > 1 else "AAPL"
    d = build(t)
    print(f"{d['name']} ({d['ticker']}) CIK{d['cik']} | 财年末: {d['fiscal_year_ends'][-3:]}")
    print(f"科目覆盖: {len(d['lines'])}/{len(LINES)}，缺失: {d['missing_lines']}")
    for line in ("revenue", "net_income", "cfo", "capex"):
        s = series(d, line)
        if s:
            ks = list(s)[-5:]
            print(f"  {line:12s} " + "  ".join(f"{k}={s[k] / 1e9:,.1f}B" for k in ks))
    for k, v in d["ttm"].items():
        print(f"  TTM {k:12s} = {v['val'] / 1e9:,.2f}B  [{v['method']}]")
