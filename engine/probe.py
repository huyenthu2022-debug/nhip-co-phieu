"""Tạm thời: tải nến phút Dukascopy (chỉ số, dầu, DXY) + lợi suất FRED, gộp M5, lưu làm artifact."""
import lzma, struct, urllib.request, io, time, os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import pandas as pd

SYMS = ["USA500IDXUSD", "USATECHIDXUSD", "LIGHTCMDUSD", "DOLLARIDXUSD"]
os.makedirs("out", exist_ok=True)

def get(url, tries=4):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
                return r.read()
        except Exception as e:
            if getattr(e, "code", None) == 404:
                return b""
            time.sleep(1 + k)
    return None

def day(sym, d):
    b = get(f"https://datafeed.dukascopy.com/datafeed/{sym}/{d.year}/{d.month-1:02d}/{d.day:02d}/BID_candles_min_1.bi5")
    if not b:
        return []
    raw = lzma.decompress(b)
    base = pd.Timestamp(d, tz="UTC")
    return [(base + pd.Timedelta(seconds=t), o, c, l, h, v) for t, o, c, l, h, v in struct.iter_unpack(">5if", raw)]

days = [date(2021, 1, 1) + timedelta(i) for i in range((date(2026, 12, 3) - date(2021, 1, 1)).days)]
days = [d for d in days if d.weekday() != 5]
for sym in SYMS:
    t0 = time.time()
    with ThreadPoolExecutor(24) as ex:
        rows = [r for part in ex.map(lambda d: day(sym, d), days) for r in part]
    df = pd.DataFrame(rows, columns=["t", "open", "close", "low", "high", "volume"]).set_index("t").sort_index()
    m5 = df.resample("5min").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
    m5.to_pickle(f"out/{sym}.pkl")
    print(sym, len(df), "phút", len(m5), "M5", m5.index[:1].tolist(), m5.index[-1:].tolist(), m5.close.iloc[-1], f"{time.time()-t0:.0f}s", flush=True)
for s in ("DGS10", "DFII10"):
    b = get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={s}")
    open(f"out/{s}.csv", "wb").write(b or b"")
    print(s, len(b or b""))
