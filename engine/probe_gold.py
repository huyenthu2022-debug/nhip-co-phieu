import json, urllib.request, time
H = {"User-Agent": "Mozilla/5.0"}
def get(u):
    with urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=20) as r: return r.read().decode()
for i in range(3):
    for u in ("https://api.gold-api.com/price/XAU", "https://data-api.binance.vision/api/v3/ticker/price?symbol=PAXGUSDT",
              "https://query2.finance.yahoo.com/v8/finance/chart/XAUUSD=X?interval=1m&range=1d",
              "https://query2.finance.yahoo.com/v8/finance/chart/GC=F?interval=1m&range=1d"):
        try:
            t = get(u)
            if "yahoo" in u:
                m = json.loads(t)["chart"]["result"][0]["meta"]; t = {k: m.get(k) for k in ("symbol", "regularMarketPrice", "regularMarketTime")}
            print(time.strftime("%H:%M:%S"), u.split("/")[2], str(t)[:300])
        except Exception as e:
            print(u, "LỖI", e)
    time.sleep(20)
