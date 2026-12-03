"""Tạm thời: tải nến M1 Dukascopy (giá bid) cho vài mã, gộp thành M5 để backtest scalp. Sẽ khôi phục probe gốc sau."""
import lzma, struct, sys, urllib.request, concurrent.futures as cf
from datetime import date, timedelta
import pandas as pd
SYMS = sys.argv[1].split(",") if len(sys.argv) > 1 else ["EURUSD", "GBPUSD", "USDJPY", "LIGHTCMDUSD"]
START, END = date(2021, 1, 1), date(2026, 11, 30)
def day(sym, d):
    url = f"https://datafeed.dukascopy.com/datafeed/{sym}/{d.year}/{d.month-1:02d}/{d.day:02d}/BID_candles_min_1.bi5"
    for _ in range(3):
        try:
            raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30).read()
            break
        except Exception:
            raw = None
    if not raw:
        return []
    try:
        b = lzma.decompress(raw)
    except Exception:
        return []
    out = []
    base = pd.Timestamp(d).value // 10**9
    for i in range(0, len(b) - 23, 24):
        t, o, c, l, h, v = struct.unpack(">5if", b[i:i + 24])
        out.append((base + t, o, h, l, c, v))
    return out
for sym in SYMS:
    days = [START + timedelta(n) for n in range((END - START).days + 1)]
    days = [d for d in days if d.weekday() != 5]
    rows = []
    with cf.ThreadPoolExecutor(16) as ex:
        for r in ex.map(lambda d: day(sym, d), days):
            rows += r
    df = pd.DataFrame(rows, columns=["t", "open", "high", "low", "close", "volume"])
    df = df[df.volume > 0]
    df.index = pd.to_datetime(df.pop("t"), unit="s", utc=True)
    df = df.sort_index()
    m5 = df.resample("5min").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
    m5.to_csv(f"bt-data/{sym}_m5.csv.gz", compression="gzip")
    print(sym, len(df), len(m5), m5.index.min(), m5.index.max(), m5.close.median())
