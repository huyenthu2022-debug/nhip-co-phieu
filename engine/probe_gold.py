"""Tạm: kiểm tra độ trễ Yahoo GC=F và bước nhảy khi đổi hợp đồng."""
import json, time, urllib.request, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import pandas as pd
import gold
H = gold.HEADERS
def get(u):
    with urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=30) as r: return json.loads(r.read().decode())
now = time.time()
for iv, rg in (("1h", "5d"), ("15m", "2d")):
    j = get(f"https://query2.finance.yahoo.com/v8/finance/chart/GC=F?interval={iv}&range={rg}")["chart"]["result"][0]
    m = j["meta"]
    print(iv, {k: m.get(k) for k in ("symbol","exchangeName","fullExchangeName","exchangeDataDelayedBy","regularMarketTime","dataGranularity","currentTradingPeriod")})
    print("  now", pd.Timestamp(now, unit="s"), "rmt", pd.Timestamp(m["regularMarketTime"], unit="s"))
    q = j["indicators"]["quote"][0]
    for t, c, v in list(zip(j["timestamp"], q["close"], q["volume"]))[-5:]:
        print("  ", pd.Timestamp(t, unit="s"), c, v)
# bước nhảy hợp đồng: chênh GC=F - PAXG theo giờ
y = gold.clean(gold.yahoo("1h", "120d"))
b = gold.binance("1h", 3000)
d = (y["close"] - b["close"]).dropna()
dd = d.resample("1D").median().dropna()
print("Chênh GC=F - PAXG theo ngày (trung vị):")
print(dd.round(1).to_string())
j = d.diff().abs().sort_values(ascending=False).head(8)
print("Bước nhảy lớn nhất của chênh lệch theo giờ:"); print(j.round(1).to_string())
# nến 1h: khoảng trống open so với close trước lớn
g = (y["open"] - y["close"].shift()).abs().sort_values(ascending=False).head(8)
print("Khoảng trống open-close trước lớn nhất GC=F 1h:"); print(g.round(1).to_string())
