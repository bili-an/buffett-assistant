"""financial-data 共享底层：网络抓取、磁盘缓存、日期与单位口径。

设计原则（与价值投资研究方法论对齐）：
1. 每个数字都要能追溯到来源 URL 与抓取时间，不允许"凭印象"。
2. 抓不到就显式报错或返回 None，绝不编造、绝不用旧期间数据顶替新期间。
3. 只依赖 Python 标准库（沙箱内 pandas / numpy 不可用，且不应因此降低可靠性）。

缓存策略：
- 默认 TTL 24 小时，年报数据可用 FD_CACHE_TTL_HOURS 调大。
- 缓存文件与 .meta.json 并存，meta 里记录 url / fetched_at / bytes。
- 强制刷新：传 force=True 或设置环境变量 FD_FORCE=1。
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import random
import time
import urllib.error
import urllib.request

USER_AGENT = "ValueResearch-Agent/1.0 (value-investing research; contact: research@example.com)"
DEFAULT_TTL_HOURS = float(os.environ.get("FD_CACHE_TTL_HOURS", "24"))


def cache_dir() -> str:
    """缓存目录：优先 FD_CACHE，否则当前工作目录下的 .fd_cache。"""
    d = os.environ.get("FD_CACHE") or os.path.join(os.getcwd(), ".fd_cache")
    os.makedirs(d, exist_ok=True)
    return d


def now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def today() -> _dt.date:
    return _dt.date.today()


# ---------------------------------------------------------------- HTTP

def http_get(url: str, headers: dict | None = None, timeout: int = 45,
             retries: int = 5, backoff: float = 1.7) -> bytes:
    """带重试的 GET。SEC EDGAR 与本沙箱出口都会偶发截断，重试是必需的。"""
    h = {
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
        # 强制不压缩：避免半包解压失败导致的"看起来成功、其实截断"
        "Accept-Encoding": "identity",
    }
    if headers:
        h.update(headers)

    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            if not data:
                raise IOError("empty response body")
            return data
        except Exception as e:  # noqa: BLE001 - 需要吞掉各类网络异常后重试
            last = e
            if i < retries - 1:
                time.sleep(backoff ** i * 0.6 + random.random() * 0.4)
    raise IOError(f"GET failed after {retries} tries | url={url} | last_error={last!r}")


def _cache_paths(key: str) -> tuple[str, str]:
    base = os.path.join(cache_dir(), key.replace("/", "__"))
    return base + ".json", base + ".meta.json"


def cached_json(key: str, url: str, ttl_hours: float | None = None,
                headers: dict | None = None, force: bool = False) -> tuple[object, dict]:
    """读缓存或抓取。返回 (payload, meta)。meta 含 url / fetched_at。"""
    ttl = DEFAULT_TTL_HOURS if ttl_hours is None else ttl_hours
    force = force or os.environ.get("FD_FORCE") == "1"
    jpath, mpath = _cache_paths(key)

    if not force and os.path.exists(jpath) and os.path.exists(mpath):
        age_h = (time.time() - os.path.getmtime(jpath)) / 3600.0
        if age_h <= ttl:
            try:
                with open(jpath, encoding="utf-8") as f:
                    payload = json.load(f)
                with open(mpath, encoding="utf-8") as f:
                    meta = json.load(f)
                meta["from_cache"] = True
                meta["age_hours"] = round(age_h, 2)
                return payload, meta
            except (json.JSONDecodeError, OSError):
                pass  # 缓存损坏则重新抓

    raw = http_get(url, headers=headers)
    payload = json.loads(raw.decode("utf-8", "replace"))
    meta = {"url": url, "fetched_at": now_iso(), "bytes": len(raw), "from_cache": False}
    try:
        with open(jpath, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        with open(mpath, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
    except OSError:
        pass  # 缓存写失败不影响本次结果
    return payload, meta


def cached_text(key: str, url: str, ttl_hours: float | None = None,
                headers: dict | None = None, encoding: str = "utf-8") -> tuple[str, dict]:
    """文本型数据（如 CSV）的缓存版本。"""
    ttl = DEFAULT_TTL_HOURS if ttl_hours is None else ttl_hours
    force = os.environ.get("FD_FORCE") == "1"
    jpath, mpath = _cache_paths(key)
    jpath = jpath.replace(".json", ".txt")

    if not force and os.path.exists(jpath) and os.path.exists(mpath):
        age_h = (time.time() - os.path.getmtime(jpath)) / 3600.0
        if age_h <= ttl:
            with open(jpath, encoding="utf-8") as f:
                txt = f.read()
            with open(mpath, encoding="utf-8") as f:
                meta = json.load(f)
            meta.update({"from_cache": True, "age_hours": round(age_h, 2)})
            return txt, meta

    raw = http_get(url, headers=headers)
    try:
        txt = raw.decode(encoding)
    except UnicodeDecodeError:
        txt = raw.decode("gb18030", "replace")
    meta = {"url": url, "fetched_at": now_iso(), "bytes": len(raw), "from_cache": False}
    try:
        with open(jpath, "w", encoding="utf-8") as f:
            f.write(txt)
        with open(mpath, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
    except OSError:
        pass
    return txt, meta


# ---------------------------------------------------------------- 日期与口径

def to_date(x) -> _dt.date | None:
    """接受 '2026-09-30 00:00:00' / '20260930' / '-20260930' / date 对象。"""
    if x is None:
        return None
    if isinstance(x, _dt.datetime):
        return x.date()
    if isinstance(x, _dt.date):
        return x
    s = str(x).strip().lstrip("-")
    if not s:
        return None
    s = s.split(" ")[0]
    if len(s) == 8 and s.isdigit():
        return _dt.date(int(s[:4]), int(s[4:6]), int(s[6:]))
    if len(s) >= 10:
        try:
            return _dt.date.fromisoformat(s[:10])
        except ValueError:
            return None
    return None


def period_label(d: _dt.date | None) -> str:
    """按报告期末判断报表类型。中国会计准则下财年=日历年。"""
    if d is None:
        return "?"
    m = d.month
    return {3: "Q1", 6: "H1", 9: "Q3", 12: "FY"}.get(m, f"M{m:02d}")


def days_between(a, b) -> int:
    da, db = to_date(a), to_date(b)
    if not da or not db:
        return 0
    return (db - da).days


def classify_duration(days: int) -> str:
    """把期间长度映射成报表类型，用于区分单季/半年/九个月/全年。"""
    if days <= 0:
        return "?"
    if 80 <= days <= 100:
        return "Q"
    if 170 <= days <= 195:
        return "H1"
    if 255 <= days <= 285:
        return "9M"
    if 340 <= days <= 380:
        return "FY"
    return f"{days}d"


# ---------------------------------------------------------------- 数值与格式化

def num(x, default=None):
    """安全转 float：None / '' / '-' / NaN 都返回 default。"""
    if x is None:
        return default
    if isinstance(x, (int, float)):
        return float(x) if x == x else default  # 排除 NaN
    s = str(x).strip().replace(",", "")
    if s in ("", "-", "--", "None", "null", "nan"):
        return default
    try:
        v = float(s)
        return v if v == v else default
    except ValueError:
        return default


def fmt_amount(x, ccy: str = "", digits: int = 2) -> str:
    """中文习惯的金额缩写：亿 / 万。用于人读输出。"""
    v = num(x)
    if v is None:
        return "未获取到"
    sign = "-" if v < 0 else ""
    a = abs(v)
    if a >= 1e8:
        s = f"{a / 1e8:,.{digits}f}亿"
    elif a >= 1e4:
        s = f"{a / 1e4:,.{digits}f}万"
    else:
        s = f"{a:,.{digits}f}"
    return f"{sign}{ccy}{s}"


def fmt_pct(x, digits: int = 2) -> str:
    v = num(x)
    return "未获取到" if v is None else f"{v:.{digits}f}%"


def safe_div(a, b, scale: float = 1.0, default=None):
    """带零除保护的除法；scale=100 表示输出百分比。"""
    na, nb = num(a), num(b)
    if na is None or nb in (None, 0):
        return default
    return na / nb * scale


def pct_change(new, old) -> float | None:
    """增长率（%）。旧值为 0 或负时不强行计算——负基数的增长率会误导。"""
    nn, oo = num(new), num(old)
    if nn is None or oo is None or oo == 0:
        return None
    return (nn - oo) / abs(oo) * 100.0


class Provenance:
    """把一个数据集的所有抓取来源汇总成可审计的元信息。"""

    def __init__(self, note: str = ""):
        self.note = note
        self.sources: list[dict] = []

    def add(self, label: str, meta: dict, url: str | None = None):
        self.sources.append({
            "label": label,
            "url": url or meta.get("url"),
            "fetched_at": meta.get("fetched_at"),
            "from_cache": meta.get("from_cache", False),
        })
        return self

    def as_dict(self) -> dict:
        return {"note": self.note, "generated_at": now_iso(), "sources": self.sources}
