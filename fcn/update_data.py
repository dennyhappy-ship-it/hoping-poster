"""每天更新 FCN 標的資料：股價、技術指標與近兩週新聞。

讀 fcn/base.json，向 Yahoo Finance 抓每檔標的近一年日線與新聞 RSS，
算出現價、均線、RSI、52 週高低點、週收盤走勢，寫回 base.json 與 data.js。
財務數據與分析師資料（st、fc、ex、hl）沿用 base.json 既有內容，不在這裡更新。
任何一檔抓取失敗就保留該檔舊資料；全部失敗則不改檔、以錯誤結束。
"""
import json
import sys
import time
import datetime as dt
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE / "base.json"
OUT = HERE / "data.js"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}


def get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                raise
            time.sleep(3 * (i + 1))


def r2(x):
    return round(float(x), 2)


def rsi14(closes):
    gains, losses = [], []
    for a, b in zip(closes[:-1], closes[1:]):
        d = b - a
        gains.append(max(d, 0))
        losses.append(max(-d, 0))
    if len(gains) < 15:
        return None
    ag = sum(gains[:14]) / 14
    al = sum(losses[:14]) / 14
    for g, l in zip(gains[14:], losses[14:]):
        ag = (ag * 13 + g) / 14
        al = (al * 13 + l) / 14
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


def close_on_or_before(days, closes, day):
    v = None
    for d, c in zip(days, closes):
        if d <= day:
            v = c
        else:
            break
    return v


def prices(tk):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(tk)}?range=1y&interval=1d"
    j = json.loads(get(url))
    res = j["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    rows = []
    for ts, c, h, l in zip(res["timestamp"], q["close"], q["high"], q["low"]):
        if c is None:
            continue
        day = dt.datetime.fromtimestamp(ts, dt.timezone(dt.timedelta(hours=-5))).date()
        rows.append((day, c, h if h is not None else c, l if l is not None else c))
    if len(rows) < 60:
        raise ValueError("資料筆數不足")
    days = [r[0] for r in rows]
    closes = [r[1] for r in rows]
    highs = [r[2] for r in rows]
    lows = [r[3] for r in rows]
    asof = days[-1]
    px = closes[-1]
    ma = lambda n: sum(closes[-n:]) / min(n, len(closes))  # noqa: E731
    hi_i = max(range(len(highs)), key=lambda i: highs[i])
    lo_i = min(range(len(lows)), key=lambda i: lows[i])
    c1 = close_on_or_before(days, closes, asof - dt.timedelta(days=30))
    c3 = close_on_or_before(days, closes, asof - dt.timedelta(days=91))
    weekly = []
    for i in range(51):
        d = asof - dt.timedelta(days=(50 - i) * 7)
        v = close_on_or_before(days, closes, d)
        weekly.append(round(v if v is not None else closes[0], 2))
    weekly[-1] = round(px, 2)
    return asof, {
        "px": r2(px),
        "prev": r2(closes[-2]),
        "hi52": r2(highs[hi_i]),
        "hiD": days[hi_i].isoformat(),
        "lo52": r2(lows[lo_i]),
        "loD": days[lo_i].isoformat(),
        "ma20": r2(ma(20)),
        "ma50": r2(ma(50)),
        "ma200": r2(ma(200)),
        "rsi": r2(rsi14(closes)),
        "c1m": r2((px / c1 - 1) * 100) if c1 else 0,
        "c3m": r2((px / c3 - 1) * 100) if c3 else 0,
        "lo20": r2(min(lows[-20:])),
        "hi20": r2(max(highs[-20:])),
        "w": weekly,
    }


def news(tk, today):
    url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={urllib.parse.quote(tk)}&region=US&lang=en-US"
    root = ET.fromstring(get(url))
    out = []
    cutoff = today - dt.timedelta(days=14)
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate")
        if not title or not link or not pub:
            continue
        try:
            d = parsedate_to_datetime(pub).date()
        except Exception:  # noqa: BLE001
            continue
        if d < cutoff:
            continue
        host = urllib.parse.urlparse(link).netloc.replace("www.", "")
        src = "Yahoo Finance" if "yahoo" in host else host
        out.append((d, [f"{d.month}/{d.day}", src, title, link]))
    out.sort(key=lambda x: x[0], reverse=True)
    return [x[1] for x in out[:3]]


def main():
    data = json.loads(BASE.read_text(encoding="utf-8"))
    ok, fail, latest = [], [], None
    today = dt.date.today()
    for tk, t in data["t"].items():
        try:
            asof, p = prices(tk)
            t.update(p)
            t.pop("tAsof", None)
            latest = max(latest, asof) if latest else asof
            ok.append(tk)
        except Exception as e:  # noqa: BLE001
            fail.append(f"{tk}（股價：{e}）")
            continue
        try:
            t["news"] = news(tk, today)
        except Exception as e:  # noqa: BLE001
            fail.append(f"{tk}（新聞：{e}）")
        time.sleep(1)
    print("成功：", ", ".join(ok) or "無")
    print("失敗：", "; ".join(fail) or "無")
    if not ok:
        sys.exit("所有標的都抓取失敗，不更新檔案。")
    data["asof"] = latest.isoformat()
    data["built"] = today.isoformat()
    BASE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    head = ("/* FCN 標的資料。股價、技術指標、新聞：Yahoo Finance，每個美股交易日自動更新；"
            f"財務與分析師：StockAnalysis（資料日期 {data.get('fasof', '')}）。 */\n")
    OUT.write_text(head + "window.FCN_DATA=" + json.dumps(data, ensure_ascii=False) + ";\n", encoding="utf-8")


if __name__ == "__main__":
    main()
