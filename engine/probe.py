"""Tạm thời: tải nến giờ Dukascopy (chỉ số, dầu) 2021–2026, lưu làm artifact."""
import lzma, struct, sys, urllib.request, time, os
from concurrent.futures import ThreadPoolExecutor
import pandas as pd

SYMS = ["LIGHTCMDUSD", "USATECHIDXUSD", "USA500IDXUSD"]
os.makedirs("out", exist_ok=True)

def get(url):
    for k in range(10):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
                return r.read()
        except Exception as e:
            if getattr(e, "code", None) == 404:
                return b""
            time.sleep(3 + 3 * k)
    return None

def month(a):
    sym, y, m = a
    b = get(f"https://datafeed.dukascopy.com/datafeed/{sym}/{y}/{m-1:02d}/BID_candles_hour_1.bi5")
    if not b:
        print("trống", sym, y, m, None if b is None else 0, flush=True)
        return []
    base = pd.Timestamp(year=y, month=m, day=1, tz="UTC")
    return [(base + pd.Timedelta(seconds=t), o, c, l, h, v) for t, o, c, l, h, v in struct.iter_unpack(">5if", lzma.decompress(b))]

for sym in SYMS:
    t0 = time.time()
    jobs = [(sym, y, m) for y in range(2021, 2027) for m in range(1, 13) if (y, m) <= (2026, 11)]
    if sym == "USA500IDXUSD":
        jobs = [(sym, 2023, 5), (sym, 2024, 8), (sym, 2026, 1)]
    with ThreadPoolExecutor(2) as ex:
        parts = dict(zip(jobs, ex.map(month, jobs)))
    for _ in range(3):  # tải lại tháng lỗi
        for jb in [jb for jb, p in parts.items() if not p]:
            time.sleep(20)
            parts[jb] = month(jb)
    rows = [r for p in parts.values() for r in p]
    df = pd.DataFrame(rows, columns=["t", "open", "close", "low", "high", "volume"]).set_index("t").sort_index()
    df = df[df.volume > 0]
    df.to_pickle(f"out/{sym}.pkl")
    import base64, gzip
    blob = base64.b64encode(gzip.compress(df.round(0).astype("int64").to_csv().encode())).decode()
    for q in range(0, len(blob), 4000):
        print(f"DATA {sym} {q // 4000:05d} {blob[q:q + 4000]}")
    print(sym, len(df), df.index[:1].tolist(), df.index[-1:].tolist(), df.close.iloc[-1], f"{time.time()-t0:.0f}s", flush=True)
