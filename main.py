"""MarketLens: market data + news + simple outlook scoring server.
Data: Yahoo Finance (NSE .NS / BSE .BO, delayed), Google News RSS, Reddit RSS (best effort).
The outlook score is a transparent heuristic, NOT a guaranteed forecast."""
import os, time, math, zlib, struct, functools
import concurrent.futures as cf
from urllib.parse import quote
import feedparser, pandas as pd, yfinance as yf
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

BASE = os.path.dirname(os.path.abspath(__file__))
app = FastAPI(title="MarketLens")
vs = SentimentIntensityAnalyzer()
_c = {}

def cached(key, ttl, fn):
    v = _c.get(key)
    if v and time.time() - v[0] < ttl:
        return v[1]
    r = fn()
    _c[key] = (time.time(), r)
    return r

UNIVERSE = {
 "RELIANCE":"Reliance Industries","TCS":"Tata Consultancy Services","HDFCBANK":"HDFC Bank","INFY":"Infosys",
 "ICICIBANK":"ICICI Bank","SBIN":"State Bank of India","BHARTIARTL":"Bharti Airtel","ITC":"ITC",
 "LT":"Larsen & Toubro","KOTAKBANK":"Kotak Mahindra Bank","AXISBANK":"Axis Bank","HINDUNILVR":"Hindustan Unilever",
 "BAJFINANCE":"Bajaj Finance","MARUTI":"Maruti Suzuki","SUNPHARMA":"Sun Pharma","NTPC":"NTPC","ONGC":"ONGC",
 "WIPRO":"Wipro","HCLTECH":"HCL Technologies","ASIANPAINT":"Asian Paints","TITAN":"Titan Company",
 "ULTRACEMCO":"UltraTech Cement","POWERGRID":"Power Grid","COALINDIA":"Coal India","ADANIENT":"Adani Enterprises",
 "JSWSTEEL":"JSW Steel","TECHM":"Tech Mahindra","TATASTEEL":"Tata Steel","NESTLEIND":"Nestle India","CIPLA":"Cipla",
}

def fetch_news(q, n=12):
    url = f"https://news.google.com/rss/search?q={quote(q)}+when:2d&hl=en-IN&gl=IN&ceid=IN:en"
    try:
        f = feedparser.parse(url)
    except Exception:
        return []
    out = []
    for e in f.entries[:n]:
        src = ""
        try: src = e.source.title
        except Exception: pass
        out.append({"title": e.title, "source": src or "News", "link": e.link,
                    "published": e.get("published", ""),
                    "sentiment": round(vs.polarity_scores(e.title)["compound"], 2)})
    return out

def tech(df):
    if df is None or "Close" not in df: return None
    c = df["Close"].dropna()
    if len(c) < 60: return None
    last = float(c.iloc[-1])
    sma20 = float(c.rolling(20).mean().iloc[-1]); sma50 = float(c.rolling(50).mean().iloc[-1])
    d = c.diff(); g = d.clip(lower=0).rolling(14).mean().iloc[-1]; l = (-d.clip(upper=0)).rolling(14).mean().iloc[-1]
    rsi = 100.0 if l == 0 else float(100 - 100 / (1 + g / l))
    mom20 = float(c.iloc[-1] / c.iloc[-21] - 1)
    vol = float(c.pct_change().tail(30).std())
    s, f = 0.0, []
    if last > sma20: s += .4; f.append("Price is above its 20-day average (short-term strength)")
    else: s -= .4; f.append("Price is below its 20-day average (short-term weakness)")
    if sma20 > sma50: s += .4; f.append("20-day average is above 50-day average (uptrend)")
    else: s -= .4; f.append("20-day average is below 50-day average (downtrend)")
    if rsi > 70: s -= .4; f.append(f"RSI {rsi:.0f}: overbought, a pullback is more likely")
    elif rsi < 30: s += .4; f.append(f"RSI {rsi:.0f}: oversold, a bounce is more likely")
    else: f.append(f"RSI {rsi:.0f}: neutral")
    s += max(-.6, min(.6, mom20 * 5))
    f.append(f"Last 20 trading days: {mom20*100:+.1f}%")
    return {"score": s, "rsi": round(rsi), "mom20": round(mom20*100, 1), "vol": round(vol*100, 2), "factors": f}

def build(sym, name, t, news):
    sent = sum(n["sentiment"] for n in news) / len(news) if news else 0.0
    total = t["score"] + 0.8 * sent
    prob = 1 / (1 + math.exp(-1.2 * total))
    prob = min(max(prob, .2), .8)
    f = list(t["factors"])
    f.append(f"News mood across {len(news)} recent headlines: {sent:+.2f} (-1 negative, +1 positive)" if news else "No recent headlines found")
    return {"symbol": sym, "name": name, "prob": round(prob * 100), "sentiment": round(sent, 2),
            "rsi": t["rsi"], "mom20": t["mom20"], "volatility": t["vol"], "factors": f, "news": news}

@app.get("/api/search")
def search(q: str):
    try: res = yf.Search(q, max_results=15).quotes
    except Exception: res = []
    out = [{"symbol": r["symbol"], "name": r.get("shortname") or r.get("longname") or "", "ex": r.get("exchDisp", "")}
           for r in res if r.get("symbol", "").endswith((".NS", ".BO"))]
    if not out:
        ql = q.lower()
        out = [{"symbol": k + ".NS", "name": v, "ex": "NSE"} for k, v in UNIVERSE.items() if ql in k.lower() or ql in v.lower()]
    return out

RNG = {"1D": ("1d", "5m"), "5D": ("5d", "15m"), "1M": ("1mo", "1d"), "6M": ("6mo", "1d"), "1Y": ("1y", "1d"), "5Y": ("5y", "1wk")}

@app.get("/api/history/{sym}")
def history(sym: str, r: str = "1M"):
    p, i = RNG.get(r, RNG["1M"]); intra = i not in ("1d", "1wk")
    def run():
        df = yf.Ticker(sym).history(period=p, interval=i, auto_adjust=False)
        out, seen = [], set()
        for ts, row in df.iterrows():
            if pd.isna(row["Close"]): continue
            t = int(ts.timestamp()) + 19800 if intra else ts.strftime("%Y-%m-%d")
            if t in seen: continue
            seen.add(t)
            out.append({"time": t, "open": round(float(row["Open"]), 2), "high": round(float(row["High"]), 2),
                        "low": round(float(row["Low"]), 2), "close": round(float(row["Close"]), 2)})
        if not out: raise HTTPException(404, "No price data for this symbol")
        return out
    return cached(("h", sym, r), 30 if intra else 300, run)

@app.get("/api/quote/{sym}")
def quote_(sym: str):
    def run():
        fi = yf.Ticker(sym).fast_info
        def g(k):
            try: return float(fi[k])
            except Exception: return None
        last, prev = g("last_price"), g("previous_close")
        if last is None: raise HTTPException(404, "No quote for this symbol")
        return {"symbol": sym, "price": last, "prev": prev,
                "change_pct": (last - prev) / prev * 100 if prev else None,
                "day_high": g("day_high"), "day_low": g("day_low"), "year_high": g("year_high"), "year_low": g("year_low")}
    return cached(("q", sym), 10, run)

@app.get("/api/analyze/{sym}")
def analyze(sym: str):
    def run():
        t = tech(yf.Ticker(sym).history(period="1y", auto_adjust=True))
        if not t: raise HTTPException(404, "Not enough price history to analyse")
        name = sym.split(".")[0]
        try: name = yf.Ticker(sym).info.get("shortName") or name
        except Exception: pass
        return build(sym, name, t, fetch_news(name + " share", 12))
    return cached(("a", sym), 600, run)

def compute_top():
    syms = [s + ".NS" for s in UNIVERSE]
    df = yf.download(syms, period="1y", group_by="ticker", progress=False, threads=True, auto_adjust=True)
    rows = []
    for s in syms:
        try: t = tech(df[s].dropna(how="all"))
        except Exception: continue
        if t: rows.append((s, t))
    rows.sort(key=lambda r: r[1]["score"], reverse=True)
    top = rows[:10]
    with cf.ThreadPoolExecutor(8) as ex:
        news = list(ex.map(lambda r: fetch_news(UNIVERSE[r[0][:-3]] + " share", 8), top))
    out = [build(s, UNIVERSE[s[:-3]], t, n) for (s, t), n in zip(top, news)]
    for o in out: o["news"] = o["news"][:3]
    out.sort(key=lambda x: x["prob"], reverse=True)
    return out[:5]

@app.get("/api/top5")
def top5():
    return cached("top5", 900, compute_top)

@app.get("/api/news/market")
def market_news():
    def run():
        items = fetch_news("Sensex Nifty stock market India", 15) + fetch_news("BSE NSE stocks today", 10)
        try:
            f = feedparser.parse("https://www.reddit.com/r/IndianStockMarket/.rss", agent="MarketLens/1.0")
            items += [{"title": e.title, "source": "Reddit r/IndianStockMarket", "link": e.link, "published": e.get("published", ""),
                       "sentiment": round(vs.polarity_scores(e.title)["compound"], 2)} for e in f.entries[:8]]
        except Exception: pass
        seen, out = set(), []
        for i in items:
            if i["title"] not in seen: seen.add(i["title"]); out.append(i)
        return out
    return cached("mnews", 300, run)

@functools.lru_cache(maxsize=4)
def png(size):
    bars = [(.22, .55), (.42, .40), (.62, .25)]; rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            px = (11, 13, 16)
            for bx, top in bars:
                if bx * size <= x < (bx + .14) * size and top * size <= y < .75 * size: px = (34, 209, 139)
            row += bytes(px)
        rows.append(bytes(row))
    def ch(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(b"".join(rows))) + ch(b"IEND", b"")

@app.get("/icon-{size}.png")
def icon(size: int):
    return Response(png(512 if size >= 512 else 192), media_type="image/png")

@app.get("/")
def index(): return FileResponse(os.path.join(BASE, "index.html"))
@app.get("/manifest.json")
def manifest(): return FileResponse(os.path.join(BASE, "manifest.json"), media_type="application/manifest+json")
@app.get("/sw.js")
def sw(): return FileResponse(os.path.join(BASE, "sw.js"), media_type="application/javascript")
