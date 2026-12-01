"""So các nguồn giá vàng miễn phí với OANDA XAUUSD (nến H1 01:00–02:00 UTC ngày 01/12/2026 đóng 3590.845, giá bid)."""
import json, lzma, struct, urllib.request
from datetime import datetime, timezone
REF_T, REF = datetime(2026, 12, 1, 1, tzinfo=timezone.utc), 3590.845
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"}
def get(u, raw=False):
    with urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=25) as r:
        b = r.read()
    return b if raw else json.loads(b.decode())
ts = int(REF_T.timestamp())
def show(name, rows):  # rows: list of (unix_sec_open, close)
    d = dict(rows)
    near = [(datetime.fromtimestamp(t, timezone.utc).strftime("%H:%M"), round(c, 2), round(c - REF if t == ts else 0, 2)) for t, c in rows if ts - 3*3600 <= t <= ts + 3*3600]
    c = d.get(ts)
    print(f"{name:28s} close 01:00 = {c}  lệch = {None if c is None else round(c - REF, 2)}   quanh đó: {near}")
def yahoo(sym):
    j = get(f"https://query2.finance.yahoo.com/v8/finance/chart/{sym}?interval=1h&range=5d")["chart"]["result"][0]
    return list(zip(j["timestamp"], j["indicators"]["quote"][0]["close"]))
tests = {
    "Yahoo XAUUSD=X": lambda: yahoo("XAUUSD%3DX"),
    "Yahoo GC=F (tương lai)": lambda: yahoo("GC%3DF"),
    "Binance PAXGUSDT": lambda: [(k[0]//1000, float(k[4])) for k in get("https://data-api.binance.vision/api/v3/klines?symbol=PAXGUSDT&interval=1h&limit=48")],
    "Binance Futures XAUUSDT": lambda: [(k[0]//1000, float(k[4])) for k in get("https://fapi.binance.com/fapi/v1/klines?symbol=XAUUSDT&interval=1h&limit=48")],
    "Bybit XAUUSDT perp": lambda: [(int(k[0])//1000, float(k[4])) for k in get("https://api.bybit.com/v5/market/kline?category=linear&symbol=XAUUSDT&interval=60&limit=48")["result"]["list"]][::-1],
    "OKX XAUT-USDT": lambda: [(int(k[0])//1000, float(k[4])) for k in get("https://www.okx.com/api/v5/market/candles?instId=XAUT-USDT&bar=1H&limit=48")["data"]][::-1],
    "Bitget XAUUSDT perp": lambda: [(int(k[0])//1000, float(k[4])) for k in get("https://api.bitget.com/api/v2/mix/market/candles?symbol=XAUUSDT&productType=USDT-FUTURES&granularity=1H&limit=48")["data"]],
    "gold-api.com (giá hiện tại)": lambda: print("   gold-api now:", get("https://api.gold-api.com/price/XAU")) or [],
}
def duka():
    rows = []
    for h in range(22, 24 + 4):
        t = datetime(2026, 11, 30, tzinfo=timezone.utc).timestamp() + h * 3600
        dt = datetime.fromtimestamp(t, timezone.utc)
        u = f"https://datafeed.dukascopy.com/datafeed/XAUUSD/{dt.year}/{dt.month-1:02d}/{dt.day:02d}/{dt.hour:02d}h_ticks.bi5"
        b = get(u, raw=True)
        if not b: continue
        data = lzma.decompress(b)
        n = len(data) // 20
        last = struct.unpack(">IIIff", data[(n-1)*20:n*20])
        rows.append((int(t), last[2] / 1000))  # bid, điểm giá 0.001
    return rows
tests["Dukascopy XAUUSD (bid)"] = duka
for k, f in tests.items():
    try:
        r = f()
        if r: show(k, r)
    except Exception as e:
        print(f"{k:28s} LỖI {e}")
print("Tham chiếu OANDA bid nến 01:00 UTC đóng:", REF)
for sym in ("PAXGUSDT",):
    try: print("PAXG hiện tại:", get(f"https://data-api.binance.vision/api/v3/ticker/price?symbol={sym}"))
    except Exception as e: print(e)
