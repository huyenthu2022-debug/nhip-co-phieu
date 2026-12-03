"""Tải nến M5 vàng cho backtest vốn nhỏ: PAXG/USDT (Binance, từ 2021) và XAU_USD (OANDA, nếu có OANDA_TOKEN)."""
import io, json, os, sys, zipfile, urllib.request
from datetime import date, datetime, timezone
import pandas as pd

OUT = "research/data"
os.makedirs(OUT, exist_ok=True)


def get(url, headers=None):
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {"User-Agent": "Mozilla/5.0"}), timeout=60) as r:
        return r.read()


def api(t0, t1):
    start, end, rows = int(t0.timestamp() * 1000), int(t1.timestamp() * 1000), []
    while start < end:
        k = json.loads(get(f"https://data-api.binance.vision/api/v3/klines?symbol=PAXGUSDT&interval=5m&limit=1000&startTime={start}&endTime={end}"))
        if not k:
            break
        rows += [r[:6] for r in k]
        start = k[-1][0] + 1
    return pd.DataFrame(rows)


def binance():
    frames = []
    y, m = 2021, 1
    today = date.today()
    while (y, m) < (today.year, today.month):
        url = f"https://data.binance.vision/data/spot/monthly/klines/PAXGUSDT/5m/PAXGUSDT-5m-{y}-{m:02d}.zip"
        try:
            z = zipfile.ZipFile(io.BytesIO(get(url)))
            df = pd.read_csv(z.open(z.namelist()[0]), header=None, usecols=range(6))
            frames.append(df)
        except Exception as e:
            print("thiếu", url, e, "→ lấy qua API", file=sys.stderr)
            frames.append(api(datetime(y, m, 1, tzinfo=timezone.utc), datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=timezone.utc)))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    frames.append(api(datetime(today.year, today.month, 1, tzinfo=timezone.utc), datetime.now(timezone.utc)))
    df = pd.concat(frames, ignore_index=True)
    df.columns = ["t", "open", "high", "low", "close", "volume"]
    t = df["t"].astype("int64")
    t = t.where(t < 1e14, t // 1000)  # 2025+ dùng micro giây
    df["t"] = (t // 1000).astype("int64")
    df = df.drop_duplicates("t").sort_values("t")
    df.to_csv(f"{OUT}/paxg_m5.csv.gz", index=False)
    print("PAXG", len(df), pd.to_datetime(df.t.iloc[0], unit="s"), pd.to_datetime(df.t.iloc[-1], unit="s"))


def oanda():
    tok = os.environ.get("OANDA_TOKEN", "").strip()
    if not tok:
        print("không có OANDA_TOKEN, bỏ qua")
        return
    host = "api-fxtrade.oanda.com" if os.environ.get("OANDA_ENV", "").lower() == "live" else "api-fxpractice.oanda.com"
    h = {"Authorization": f"Bearer {tok}", "Accept-Datetime-Format": "UNIX"}
    rows, frm = [], datetime(2021, 1, 1, tzinfo=timezone.utc).timestamp()
    now = datetime.now(timezone.utc).timestamp()
    while frm < now:
        for price in ("BA",):
            url = f"https://{host}/v3/instruments/XAU_USD/candles?granularity=M5&count=5000&price={price}&from={frm}"
            k = json.loads(get(url, h))["candles"]
        if not k:
            break
        for c in k:
            b, a = c["bid"], c["ask"]
            rows.append([int(float(c["time"])), float(b["o"]), float(b["h"]), float(b["l"]), float(b["c"]),
                         float(a["o"]) - float(b["o"]), float(a["c"]) - float(b["c"]), c.get("volume", 0), c["complete"]])
        nxt = float(k[-1]["time"]) + 1
        if nxt <= frm:
            break
        frm = nxt
    df = pd.DataFrame(rows, columns=["t", "open", "high", "low", "close", "spread_o", "spread_c", "volume", "complete"])
    df = df[df.complete].drop(columns="complete").drop_duplicates("t").sort_values("t")
    df.to_csv(f"{OUT}/oanda_xau_m5.csv.gz", index=False)
    print("OANDA", len(df), pd.to_datetime(df.t.iloc[0], unit="s"), pd.to_datetime(df.t.iloc[-1], unit="s"))


if __name__ == "__main__":
    try:
        oanda()
    except Exception as e:
        print("OANDA lỗi:", e, file=sys.stderr)
    binance()
