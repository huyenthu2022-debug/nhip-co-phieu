"""Tạm thời: thử tốc độ Dukascopy và tải dữ liệu M5 để backtest scalp."""
import lzma, struct, sys, time, urllib.request, concurrent.futures as cf
from datetime import date, timedelta
import pandas as pd
def get(url):
    t0 = time.time()
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20)
        b = r.read(); return r.status, len(b), round(time.time() - t0, 2), b
    except Exception as e:
        return str(e)[:80], 0, round(time.time() - t0, 2), None
for u in ["https://datafeed.dukascopy.com/datafeed/EURUSD/2024/00/03/BID_candles_min_1.bi5",
          "https://datafeed.dukascopy.com/datafeed/EURUSD/2024/00/03/10h_ticks.bi5",
          "https://datafeed.dukascopy.com/datafeed/LIGHTCMDUSD/2024/00/03/BID_candles_min_1.bi5",
          "https://query1.finance.yahoo.com/v8/finance/chart/EURUSD=X?interval=5m&range=60d"]:
    s = get(u); print(u, s[:3], flush=True)
SYMS = ["EURUSD", "GBPUSD", "USDJPY", "LIGHTCMDUSD"]
START, END = date(2021, 1, 1), date(2026, 11, 30)
def day(sym, d):
    url = f"https://datafeed.dukascopy.com/datafeed/{sym}/{d.year}/{d.month-1:02d}/{d.day:02d}/BID_candles_min_1.bi5"
    for _ in range(2):
        st, n, dt, raw = get(url)
        if raw is not None: break
    if not raw: return []
    try: b = lzma.decompress(raw)
    except Exception: return []
    base = pd.Timestamp(d).value // 10**9
    return [(base + t, o, h, l, c, v) for t, o, c, l, h, v in (struct.unpack(">5if", b[i:i + 24]) for i in range(0, len(b) - 23, 24))]
for sym in SYMS:
    t0 = time.time()
    days = [START + timedelta(n) for n in range((END - START).days + 1)]
    days = [d for d in days if d.weekday() != 5]
    rows, done = [], 0
    with cf.ThreadPoolExecutor(32) as ex:
        for r in ex.map(lambda d: day(sym, d), days):
            rows += r; done += 1
            if done % 200 == 0: print(sym, done, len(rows), round(time.time() - t0), flush=True)
    df = pd.DataFrame(rows, columns=["t", "open", "high", "low", "close", "volume"])
    df.index = pd.to_datetime(df.pop("t"), unit="s", utc=True)
    df = df.sort_index()
    m5 = df.resample("5min").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
    m5.to_csv(f"bt-data/{sym}_m5.csv.gz", compression="gzip")
    print(sym, len(df), len(m5), m5.index.min(), m5.index.max(), m5.close.median(), flush=True)
