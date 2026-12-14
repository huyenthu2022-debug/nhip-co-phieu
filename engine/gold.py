"""Tín hiệu mua/bán vàng XAUUSD theo 3 khung: ghi web/data/gold.json.

    python engine/gold.py          # dữ liệu thật (Yahoo GC=F + giá giao ngay gold-api.com)
    python engine/gold.py --demo   # dữ liệu mô phỏng, không cần mạng

Nguồn: nến 1 giờ (2 năm) và 15 phút (60 ngày) của vàng tương lai COMEX (GC=F, Yahoo), dời theo
chênh lệch với giá giao ngay hiện tại để mức giá khớp XAUUSD; dự phòng là PAXG/USDT (Binance).

Quy tắc, chỉ dùng nến đã đóng của khung lớn (không nhìn trước tương lai):
  H4  xu hướng:   Tăng khi giá > EMA50 > EMA200, Giảm khi ngược lại, còn lại đứng ngoài.
  H1  xem xét:    Vùng MUA khi EMA20 > EMA50, giá còn trên EMA50 và đã hồi chạm EMA20 trong 3 nến H1
                  gần nhất (RSI < 70). Vùng BÁN ngược lại.
  M15 điểm vào:   VÀO NGAY ở giá đóng cửa nến quét thanh khoản (không chờ giá chạy), một trong hai kiểu:
    A. Quét đáy 20 nến: trong vùng H1 cùng chiều H4, nến M15 (hiện tại hoặc ngay trước) chọc thủng đáy thấp
       nhất của 20 nến trước, nến hiện tại đóng cửa quay lại trên mức đó và là nến tăng, RSI M15 <= 50: MUA.
    B. Quét 2–3 đáy + phân kỳ RSI: có một đáy xoay chiều (thấp nhất 3 nến mỗi bên, trong 24 giờ, cách ít nhất
       5 nến) chưa bị phá; nến quét chọc xuống dưới nó không quá 0,6 ATR rồi đóng cửa quay lên trên, là nến tăng,
       RSI ở nến quét cao hơn RSI ở đáy cũ (phân kỳ tăng), cùng chiều H4: MUA. Có thêm đáy cũ ngang bằng nữa thì
       gọi là 3 đáy. BÁN ngược lại với đỉnh.
  Bỏ nến mở từ 21h đến trước 3h giờ VN. Dừng lỗ sau râu nến quét thêm 0,1 ATR M15, tối thiểu 10 giá; bỏ lệnh
  nếu dừng lỗ cần rộng hơn 15 giá (10 và 15 giá tính ở mức vàng 3.850, tự co giãn theo giá).
  Tới 1R dời dừng lỗ về giá vào; từ 3R kéo dừng lỗ luôn cách mức lãi cao nhất 1,5R; chốt hết ở 8R.

Kiểm định 2 năm nến M15 PAXG/USDT, tính cả phí chênh lệch 0,35 giá mỗi lệnh: 232 lệnh (10 lệnh/tháng),
thắng 28%, hoà 29%, thua 43%, lệnh thắng trung bình +3,4R, +0,49R mỗi lệnh, hệ số lợi nhuận 2,09,
sụt giảm lớn nhất 11,5R, 8/9 quý có lãi. Riêng kiểu B (2–3 đáy + phân kỳ): 101 lệnh, +0,61R, hệ số 2,49.
"""
import argparse
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from indicators import atr, ema, macd_hist, rsi  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "web" / "data" / "gold.json"
VN_TZ = timezone(timedelta(hours=7))
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"}
BE_R = 1.0                     # tới 1R: dời dừng lỗ về giá vào
TRAIL_START, TRAIL_GAP = 3.0, 1.5  # tới 3R: kéo dừng lỗ theo giá, luôn cách đỉnh lãi 1,5R
TP_R = 8.0                     # chốt toàn bộ khi đạt tối đa 8R
SWEEP_LOOK, SWEEP_RECENT, SL_BUF_ATR = 20, 1, 0.1   # đáy/đỉnh 20 nến M15; nến quét: hiện tại hoặc ngay trước
REF_PRICE, MIN_RISK_USD, MAX_RISK_USD = 3850.0, 10.0, 15.0  # dừng lỗ 10–15 giá ở mức 3.850, co giãn theo giá
RSI_MAX = 50                       # lọc chất lượng: MUA khi RSI M15 <= 50 (giá vừa hồi thật), BÁN khi >= 50
SKIP_HOURS_VN = {21, 22, 23, 0, 1, 2}  # bỏ nến M15 mở từ 21h đến trước 3h sáng giờ VN (Mỹ mở cửa, cuối phiên Mỹ)
PIV_K, PIV_WIN, PIV_TOL_ATR, PIV_GAP = 3, 96, 0.6, 5  # đáy/đỉnh xoay chiều: 3 nến mỗi bên, trong 96 nến, quét sâu tối đa 0,6 ATR
CHART = {"m15": 400, "h1": 360, "h4": 300}
OHLC = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}


def _get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=30) as r:
        return json.loads(r.read().decode())


# ---------- Dữ liệu ----------

def spot_price():
    # gold-api.com trả giá XAU giao ngay khớp với OANDA/sàn (11/12/2026: 3.647 đúng bằng OANDA), kèm thời điểm cập nhật;
    # đôi khi trả giá cũ, nên chỉ dùng khi giá mới (≤ 15 phút) và không lệch PAXG quá 3%.
    # PAXG/USDT (Binance) là dự phòng: có lúc lệch XAUUSD tới 15 giá (11/12/2026 rẻ hơn OANDA ~15 giá khi giá giảm mạnh).
    paxg = None
    try:
        paxg = float(_get("https://data-api.binance.vision/api/v3/ticker/price?symbol=PAXGUSDT")["price"])
    except Exception as e:
        print(f"PAXG lỗi: {e}", file=sys.stderr)
    try:
        j = _get("https://api.gold-api.com/price/XAU")
        px, upd = float(j["price"]), pd.Timestamp(j["updatedAt"])
        fresh = pd.Timestamp.now(tz="UTC") - upd <= pd.Timedelta(minutes=15)
        if fresh and (paxg is None or abs(px / paxg - 1) < 0.03):
            return px, "gold-api.com (XAU giao ngay)"
        print(f"gold-api.com bỏ qua: giá {px} cập nhật {upd}", file=sys.stderr)
    except Exception as e:
        print(f"gold-api.com lỗi: {e}", file=sys.stderr)
    if paxg is None:
        raise RuntimeError("không lấy được giá giao ngay")
    return paxg, "PAXG/USDT"


def yahoo(interval, rng):
    j = _get(f"https://query2.finance.yahoo.com/v8/finance/chart/GC=F?interval={interval}&range={rng}")
    r = j["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    df = pd.DataFrame({k: q[k] for k in ("open", "high", "low", "close", "volume")},
                      index=pd.to_datetime(r["timestamp"], unit="s", utc=True))
    df = df.dropna(subset=["open", "high", "low", "close"]).astype(float)
    # Yahoo trả giá COMEX trễ khoảng 10 phút và thêm một nến "hiện tại" lệch mốc (vd. 08:21) ở cuối: bỏ nến đó,
    # và nhớ thời điểm dữ liệu thật sự tới đâu để không coi nến chưa đủ dữ liệu là đã đóng.
    step = pd.Timedelta(interval.replace("m", "min"))
    if len(df) and df.index[-1] != df.index[-1].floor(step):
        df = df.iloc[:-1]
    t = r["meta"].get("regularMarketTime")
    df.attrs["data_time"] = pd.Timestamp(t, unit="s", tz="UTC") if t else None
    return df


def binance(interval, n):
    rows, end = [], None
    while len(rows) < n:
        url = f"https://data-api.binance.vision/api/v3/klines?symbol=PAXGUSDT&interval={interval}&limit=1000"
        if end:
            url += f"&endTime={end}"
        k = _get(url)
        if not k:
            break
        rows = k + rows
        end = k[0][0] - 1
    df = pd.DataFrame([[float(x) for x in r[1:6]] for r in rows], columns=["open", "high", "low", "close", "volume"],
                      index=pd.to_datetime([r[0] for r in rows], unit="ms", utc=True))
    df = df[~df.index.duplicated()].sort_index()
    return df[df.index.dayofweek < 5]  # vàng giao ngay nghỉ cuối tuần, bỏ nến thứ 7


def clean(df):
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df[df.index.second == 0]  # Yahoo đôi khi thêm một nến "hiện tại" lệch mốc


def shift_to_spot(df, spot, basis=None):
    basis = spot - df["close"].iloc[-1] if basis is None else basis
    if abs(basis) < 0.05 * spot:  # chỉ dời khi chênh lệch hợp lý (phí lưu kho hợp đồng tương lai)
        df = df.copy()
        for k in ("open", "high", "low", "close"):
            df[k] = df[k] + basis
    return df, basis


def oanda(granularity, count=5000):
    """Nến XAU_USD giá BID của OANDA (giống chart OANDA:XAUUSD trên TradingView). Cần secret OANDA_TOKEN
    (token API của tài khoản demo/practice miễn phí; đặt OANDA_ENV=live nếu là tài khoản thật)."""
    host = "api-fxtrade.oanda.com" if os.environ.get("OANDA_ENV", "").lower() == "live" else "api-fxpractice.oanda.com"
    url = f"https://{host}/v3/instruments/XAU_USD/candles?granularity={granularity}&count={count}&price=B"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {os.environ['OANDA_TOKEN'].strip()}",
                                               "Accept-Datetime-Format": "UNIX"})
    with urllib.request.urlopen(req, timeout=30) as r:
        k = json.loads(r.read().decode())["candles"]
    df = pd.DataFrame([[float(c["bid"][x]) for x in "ohlc"] + [float(c.get("volume", 0))] for c in k],
                      columns=["open", "high", "low", "close", "volume"],
                      index=pd.to_datetime([float(c["time"]) for c in k], unit="s", utc=True))
    return df[~df.index.duplicated(keep="last")].sort_index()


BASIS_KEEP = pd.Timedelta(hours=2)


def smooth_basis(raw, hist, now):
    """Chênh lệch giao ngay − GC=F dùng để dời giá: trung vị các lần đo trong 2 giờ gần nhất (cùng hợp đồng).
    Một lần đo lệch vài giá vì GC=F của Yahoo trễ 10 phút; lấy trung vị để mức giá không nhảy mỗi lượt 5 phút.
    Bỏ lịch sử khi chênh lệch đổi đột ngột > 8 giá (đổi hợp đồng tương lai)."""
    hist = [(t, b) for t, b in (hist or []) if now - pd.Timestamp(t) <= BASIS_KEEP]
    if hist and abs(raw - float(np.median([b for _, b in hist]))) > 8:
        hist = []
    hist.append((now.isoformat(), float(raw)))
    return float(np.median([b for _, b in hist])), hist[-30:]


def fetch_real(basis_hist=None):
    if os.environ.get("OANDA_TOKEN", "").strip():
        try:
            h1, m15 = oanda("H1"), oanda("M15")
            last = float(m15["close"].iloc[-1])
            return h1, m15, {"source": "OANDA XAU_USD (giá bid, như chart OANDA)", "spot_source": "OANDA", "spot": last, "basis": 0.0}
        except Exception as e:
            print(f"OANDA lỗi: {e}, dùng nguồn dự phòng", file=sys.stderr)
    spot, spot_src = spot_price()
    data_time = None
    try:
        h1, m15, src = yahoo("1h", "730d"), yahoo("15m", "60d"), "COMEX GC=F (Yahoo), dời theo giá giao ngay"
        ts = [x for x in (h1.attrs.get("data_time"), m15.attrs.get("data_time")) if x is not None]
        data_time = min(ts).isoformat() if ts else None
    except Exception as e:
        print(f"Yahoo lỗi: {e}, dùng PAXG", file=sys.stderr)
        h1, m15, src = binance("1h", 9000), binance("15m", 6000), "PAXG/USDT (Binance)"
    h1, m15 = clean(h1), clean(m15)
    basis, hist = smooth_basis(spot - float(m15["close"].iloc[-1]), basis_hist, pd.Timestamp.now(tz="UTC"))
    h1, _ = shift_to_spot(h1, spot, basis)
    m15, basis = shift_to_spot(m15, spot, basis)
    return h1, m15, {"source": src, "spot_source": spot_src, "spot": spot, "basis": round(float(basis), 2), "data_time": data_time,
                     "basis_hist": hist}


def demo():
    rng = np.random.default_rng(7)
    idx = pd.date_range(end=pd.Timestamp.now(tz="UTC").floor("15min"), periods=48000, freq="15min")
    idx = idx[idx.dayofweek < 5]
    n = len(idx)
    drift = np.repeat(rng.choice([-0.0001, 0.00002, 0.00012], size=n // 800 + 1), 800)[:n]
    c = 3000 * np.exp(np.cumsum(drift + rng.normal(0, 0.0012, n)))
    o = np.r_[c[0], c[:-1]]
    sp = np.abs(rng.normal(0, 0.0009, n)) * c
    m15 = pd.DataFrame({"open": o, "high": np.maximum(o, c) + sp, "low": np.minimum(o, c) - sp, "close": c,
                        "volume": rng.integers(100, 900, n).astype(float)}, index=idx)
    h1 = m15.resample("1h").agg(OHLC).dropna()
    return h1, m15.tail(5600), {"source": "MÔ PHỎNG", "spot_source": "MÔ PHỎNG", "spot": float(c[-1]), "basis": 0}


# ---------- Chỉ báo và tín hiệu ----------

def add_ind(df):
    df = df.copy()
    c = df["close"]
    df["ema20"], df["ema50"], df["ema200"] = ema(c, 20), ema(c, 50), ema(c, 200)
    df["rsi"], df["macdh"], df["atr"] = rsi(c), macd_hist(c), atr(df)
    return df


def trend_of(row):
    if row["close"] > row["ema50"] > row["ema200"]:
        return "Tăng"
    if row["close"] < row["ema50"] < row["ema200"]:
        return "Giảm"
    return "Đi ngang"


def h1_zones(h1):
    """Vùng xem xét trên H1: 'MUA', 'BÁN' hoặc ''."""
    c, e20, e50 = h1["close"], h1["ema20"], h1["ema50"]
    touch_dn = (h1["low"] <= e20).rolling(3).max().astype(bool)
    touch_up = (h1["high"] >= e20).rolling(3).max().astype(bool)
    buy = (e20 > e50) & (c > e50) & touch_dn & (h1["rsi"] < 70)
    sell = (e20 < e50) & (c < e50) & touch_up & (h1["rsi"] > 30)
    return pd.Series(np.where(buy, "MUA", np.where(sell, "BÁN", "")), index=h1.index)


def closed_on(series, period, target_index):
    """Gắn giá trị của nến khung lớn ĐÃ ĐÓNG gần nhất vào từng nến khung nhỏ."""
    s = series.copy()
    s.index = s.index + period  # chỉ biết giá trị khi nến khung lớn đóng
    return s.reindex(target_index, method="ffill")


def add_sweep(m15):
    """Mức thanh khoản (đáy/đỉnh 20 nến trước) và râu nến quét, dùng cho tín hiệu và dừng lỗ."""
    k = SWEEP_RECENT + 1
    m15["liq_lo"] = m15["low"].shift(k).rolling(SWEEP_LOOK).min()
    m15["liq_hi"] = m15["high"].shift(k).rolling(SWEEP_LOOK).max()
    m15["wick_lo"] = m15["low"].rolling(k).min()
    m15["wick_hi"] = m15["high"].rolling(k).max()
    return m15


def patterns(m15):
    """Quét 2–3 đáy/đỉnh: nến hiện tại (hoặc trước) chọc thủng một đáy xoay chiều còn nguyên không quá PIV_TOL_ATR,
    nến hiện tại đóng cửa quay lại và cùng màu chiều lệnh. Trả về chiều (1/-1/0), râu quét, mức đáy/đỉnh bị quét,
    số đáy (2 hoặc 3), có phân kỳ RSI hay không, và đáy/đỉnh còn nguyên gần giá nhất ở nến cuối (để theo dõi)."""
    H, L, C, O = (m15[k].to_numpy() for k in ("high", "low", "close", "open"))
    R, A = m15["rsi"].to_numpy(), m15["atr"].to_numpy()
    K, W, gap = PIV_K, PIV_WIN, PIV_GAP
    n = len(m15)
    side, wick, lvl = np.zeros(n, int), np.full(n, np.nan), np.full(n, np.nan)
    cnt, div = np.zeros(n, int), np.zeros(n, bool)
    lows, highs = [], []  # (vị trí, giá, RSI) của đáy/đỉnh xoay chiều đã xác nhận
    for i in range(2 * K + 1, n):
        j = i - K  # nến i mới xác nhận được xoay chiều tại j (cần K nến mỗi bên)
        if L[j] == L[j - K:j + K + 1].min():
            lows.append((j, L[j], R[j]))
        if H[j] == H[j - K:j + K + 1].max():
            highs.append((j, H[j], R[j]))
        lows = [p for p in lows if i - p[0] <= W]
        highs = [p for p in highs if i - p[0] <= W]
        tol = PIV_TOL_ATR * A[i]
        wl, wh = min(L[i], L[i - 1]), max(H[i], H[i - 1])
        rl, rh = min(R[i], R[i - 1]), max(R[i], R[i - 1])
        if C[i] > O[i]:
            cand = [p for p in lows if i - p[0] >= gap and L[p[0] + 1:i - 1].min(initial=np.inf) > p[1]
                    and wl < p[1] <= wl + tol and C[i] > p[1]]
            if cand:
                p1 = min(cand, key=lambda p: p[1])
                peers = [q for q in lows if q[0] < p1[0] and abs(q[1] - p1[1]) <= tol
                         and L[q[0] + 1:i - 1].min(initial=np.inf) >= p1[1] - tol and q[1] > wl]
                side[i], wick[i], lvl[i], cnt[i], div[i] = 1, wl, p1[1], 3 if peers else 2, rl > p1[2]
                continue
        if C[i] < O[i]:
            cand = [p for p in highs if i - p[0] >= gap and H[p[0] + 1:i - 1].max(initial=-np.inf) < p[1]
                    and wh > p[1] >= wh - tol and C[i] < p[1]]
            if cand:
                p1 = max(cand, key=lambda p: p[1])
                peers = [q for q in highs if q[0] < p1[0] and abs(q[1] - p1[1]) <= tol
                         and H[q[0] + 1:i - 1].max(initial=-np.inf) <= p1[1] + tol and q[1] < wh]
                side[i], wick[i], lvl[i], cnt[i], div[i] = -1, wh, p1[1], 3 if peers else 2, rh < p1[2]
    last = C[-1] if n else np.nan
    lo_ok = [p[1] for p in lows if L[p[0] + 1:].min(initial=np.inf) > p[1] and p[1] < last]
    hi_ok = [p[1] for p in highs if H[p[0] + 1:].max(initial=-np.inf) < p[1] and p[1] > last]
    watch = {"lo": max(lo_ok) if lo_ok else None, "hi": min(hi_ok) if hi_ok else None}
    return side, wick, lvl, cnt, div, watch


def setups(m15, h4tr, zone):
    """Tín hiệu M15: kiểu A (quét đáy/đỉnh 20 nến, ưu tiên) hoặc kiểu B (quét 2–3 đáy/đỉnh + phân kỳ RSI).
    Trả về chiều, râu quét, mức bị quét, tên kiểu, khoảng dừng lỗ; đã bỏ tín hiệu cần dừng lỗ rộng hơn 15 giá."""
    c, o, rs, at = (m15[k].to_numpy() for k in ("close", "open", "rsi", "atr"))
    llo, lhi, wlo, whi = (m15[k].to_numpy() for k in ("liq_lo", "liq_hi", "wick_lo", "wick_hi"))
    hour_ok = ~pd.Series((m15.index + pd.Timedelta(hours=7)).hour).isin(SKIP_HOURS_VN).to_numpy()
    t4, z = np.asarray(h4tr), np.asarray(zone)
    with np.errstate(invalid="ignore"):
        ab = (t4 == "Tăng") & (z == "MUA") & (wlo < llo) & (c > llo) & (c > o) & (rs <= RSI_MAX) & hour_ok
        as_ = (t4 == "Giảm") & (z == "BÁN") & (whi > lhi) & (c < lhi) & (c < o) & (rs >= 100 - RSI_MAX) & hour_ok
    ps, pw, pl, pc, pdv, watch = patterns(m15)
    tsign = np.where(t4 == "Tăng", 1, np.where(t4 == "Giảm", -1, 0))
    pb = (ps != 0) & pdv & (ps == tsign) & hour_ok
    side = np.where(ab, 1, np.where(as_, -1, np.where(pb, ps, 0)))
    wick = np.where(ab, wlo, np.where(as_, whi, pw))
    lvl = np.where(ab, llo, np.where(as_, lhi, pl))
    kind = np.where(ab, "Quét đáy 20 nến", np.where(as_, "Quét đỉnh 20 nến", np.where(
        ps > 0, np.where(pc == 3, "Quét 3 đáy + phân kỳ RSI", "Quét 2 đáy + phân kỳ RSI"),
        np.where(pc == 3, "Quét 3 đỉnh + phân kỳ RSI", "Quét 2 đỉnh + phân kỳ RSI"))))
    scale = c / REF_PRICE
    with np.errstate(invalid="ignore"):
        risk = np.maximum(side * (c - wick) + SL_BUF_ATR * at, MIN_RISK_USD * scale)
        side = np.where((side != 0) & (risk <= MAX_RISK_USD * scale), side, 0)
    return side, wick, lvl, kind, risk, watch


def backtest(m15, side, lvl, kind, risk, start=200):
    """Một lệnh mỗi lúc, vào ngay ở giá đóng cửa nến quét; quản lý từ nến sau (dừng lỗ xét trước mục tiêu).
    Kết quả theo R: dừng lỗ = -1R; về giá vào = 0R; dừng lỗ đã kéo theo lãi = +R tương ứng; đạt tối đa = +8R."""
    hi, lo, cl = (m15[k].to_numpy() for k in ("high", "low", "close"))
    t = m15.index
    trades, pos = [], None
    for i in range(start, len(m15)):
        if pos is not None:
            d = pos["d"]
            fav = d * ((hi[i] if d == 1 else lo[i]) - pos["entry"]) / pos["risk"]
            res = None
            if (lo[i] <= pos["sl"]) if d == 1 else (hi[i] >= pos["sl"]):
                r = d * (pos["sl"] - pos["entry"]) / pos["risk"]
                res = r, ("Dừng lỗ" if r < 0 else "Hoà vốn" if r == 0 else "Chạm SL đã kéo theo lãi"), pos["sl"]
            elif fav >= TP_R:
                res = TP_R, f"Đạt tối đa 1:{TP_R:g}", pos["tp"]
            else:
                pos["mx"] = max(pos["mx"], fav)
                if fav >= BE_R and d * (pos["entry"] - pos["sl"]) > 0:
                    pos["sl"], pos["t1"] = pos["entry"], True
                if pos["mx"] >= TRAIL_START:
                    nsl = pos["entry"] + d * (pos["mx"] - TRAIL_GAP) * pos["risk"]
                    if d * (nsl - pos["sl"]) > 0:
                        pos["sl"] = nsl
            if res:
                trades.append({**{k: pos[k] for k in ("side", "entry", "be", "trail", "tp", "liq", "kind", "t_in")}, "sl": pos["sl0"],
                               "t_out": t[i], "exit": float(res[2]), "r": round(float(res[0]), 2) + 0.0, "reason": res[1]})
                pos = None
            continue
        if side[i]:
            d, e, rk = int(side[i]), float(cl[i]), float(risk[i])
            pos = {"d": d, "side": "MUA" if d == 1 else "BÁN", "entry": e, "risk": rk, "sl": e - d * rk, "sl0": e - d * rk,
                   "be": e + d * BE_R * rk, "trail": e + d * TRAIL_START * rk, "tp": e + d * TP_R * rk,
                   "liq": float(lvl[i]), "kind": str(kind[i]), "t_in": t[i], "mx": 0.0, "t1": False}
    return trades, pos


# ---------- Hệ 2: phá đỉnh/đáy 20 nến H1 theo xu hướng H4 ----------
# Nến H1 đóng cửa trên đỉnh cao nhất 20 nến H1 trước đó khi H4 tăng: MUA (BÁN ngược lại). Không lọc EMA.
# Dừng lỗ 2,5 ATR H1 đặt sau mức phá vỡ. Trần SL 25 giá (ở vàng 3.600, co giãn theo giá) và không bao giờ quá 30 giá.
#   - SL ≤ trần: vào ngay giá đóng cửa.
#   - SL > trần: giữ nguyên mức SL cấu trúc, đặt LỆNH CHỜ (limit) cách SL đúng bằng trần, hiệu lực 3 giờ sau khi nến tín hiệu đóng cửa (từ 02/12/2026; trước đó 4 rồi 12 giờ);
#     huỷ nếu giá chạm mức SL trước khi khớp.
# Mỗi tín hiệu vào 2 lệnh bằng nhau (vd. 2 × 0,01 lot):
#   - Lệnh 1 chốt cố định ở 1:2,5.
#   - Lệnh 2 tới 1:1 dời SL về giá vào, từ 1:4 kéo SL cách mức lãi cao nhất 1,5R, chốt hẳn ở 1:8.
# Tối đa 3 tín hiệu cùng lúc (từ 02/12/2026, trước là 2): tín hiệu nhồi phải cùng chiều, mọi tín hiệu đang giữ đã hoà vốn, SL nhồi không vượt giá vào tín hiệu đầu.
# Lọc khung D (từ 02/12/2026): chỉ MUA khi EMA20 D > EMA50 D, chỉ BÁN khi EMA20 D < EMA50 D.
# Bỏ chốt 1:8 của lệnh 2 (02/12/2026), kiểm định M5: 2021–2024 +41R (hệ số 1,48); 2024–2026 +109R (2,81), so với +40R / +106R khi chốt 1:8.
# Kiểm định trên nến M5 (sau phí): 2021–2024 +40R (hệ số 1,46, sụt 10R) so với +27R khi không lọc; 2024–2026 +106R (2,76) so với +110R (2,57).
# Kiểm định cũ (trước lọc D, sau phí, R tính trung bình 2 lệnh): 2021–2024 (vàng đi ngang) 228 tín hiệu, +37R, hệ số 1,35, sụt 8R;
# 2024–2026 (vàng tăng mạnh) 178 tín hiệu, +124R, hệ số 2,83, sụt 11R. Bản cũ (PR #9) ở 2021–2024: −81R.
BO_LOOK, BO_ATR = 20, 2.5
# Lọc độ dốc H4 cho Hệ 2 (từ 14/12/2026): MUA chỉ khi EMA50 H4 không thấp hơn 6 nến H4 trước (BÁN: không cao hơn),
# tức xu hướng H4 còn đang đi tới, không phải vừa lật nhãn khi EMA50 còn quay ngược. Kiểm định PAXG M30 2021–2026 cùng Hệ 3
# (phí 0,35): +362R, hệ số 2,52, sụt 416$, tháng tệ nhất −253$ so với +358R, 2,36, 525$, −297$; 12 tháng gần nhất +109R (2,93)
# so với +107R (2,69). Các biến thể 3/6/10 nến, ngưỡng −0,1/0/0,05 ATR đều cho sụt 416–465$. Hệ 3 dùng lọc này thì kém hơn nên không dùng.
BO_SLOPE_N, BO_SLOPE_MIN = 6, 0.0
BO_MAX_RISK, BO_CAP_REF, BO_HARD_CAP = 25.0, 3600.0, 30.0  # trần SL 25 giá ở vàng 3.600, tối đa tuyệt đối 30 giá
BO_WAIT = 3                  # lệnh chờ hiệu lực 3 giờ sau khi nến tín hiệu đóng cửa, tính theo giờ (02/12/2026; M5 nhồi 3: +193R, sụt 9,2R so với +174R, 12,2R khi 12 giờ)
BO_TP1_R, BO_TP_R = 2.5, None  # lệnh 1 chốt 1:2,5; lệnh 2 không chốt cố định, chỉ thoát khi chạm SL đã kéo (từ 02/12/2026, trước là 1:8)
BO_TRAIL_START = 4.0          # lệnh 2 bắt đầu kéo SL từ 1:4 (Hệ 1 vẫn 3R)
BO_MAX_POS = 3                # M5 2021–2026: +56R/+118R so với +48R/+100R khi tối đa 2, sụt lớn nhất không đổi

# ---------- Hệ 3 (từ 02/12/2026): phá đỉnh/đáy 80 nến M30, chạy song song và độc lập với Hệ 2 ----------
# Cùng cách vào/thoát như Hệ 2 (SL 2,5 ATR M30, trần 25 giá, lệnh chờ 3 giờ, 2 lệnh: lệnh 1 chốt 1:2,5, lệnh 2 kéo SL),
# thêm điều kiện: H1 cùng chiều (EMA20 H1 so với EMA50 H1) và xu hướng D đủ mạnh (EMA20 D cách EMA50 D ≥ 1 ATR ngày).
# Tối đa 3 tín hiệu M30 cùng lúc (từ 03/12/2026, trước là 2; code bot 2021–2026 cùng Hệ 2: +333R, sụt 13,7R so với +316R, 12,7R); lệnh 2 kéo SL từ 1:5.
# Kiểm định M5 2021–2026 chạy cùng Hệ 2 (TK 1.000$, 0,01 lot): 8,7 tín hiệu/tháng, +306R, hệ số 2,24, sụt lớn nhất 13,7R
# (Hệ 2 một mình: 5,6/tháng, +193R, 2,19, 9,2R). Lãi tập trung nhiều vào năm 2025.
# Từ 03/12/2026 Hệ 3 vào cả khi H4 đi ngang (vẫn cần H1 cùng chiều và D đủ mạnh): M5 2021–2026 cùng Hệ 2: +350R, sụt 535$
# so với +324R, 560$; thêm khoảng 0,3 tín hiệu/tháng.
M30_LOOK, M30_MAX_POS, M30_TRAIL_START, M30_D_MIN = 80, 3, 5.0, 1.0
BOOKS = {
    "bo": {"tf": pd.Timedelta(hours=1), "tfn": "H1", "look": BO_LOOK, "max_pos": BO_MAX_POS, "trail": BO_TRAIL_START,
           "pfx": "BO", "tag": "Hệ 2", "h1f": False, "flat_h4": False, "dmin": None, "shift": pd.Timedelta(0), "slope": BO_SLOPE_MIN},
    "m30": {"tf": pd.Timedelta(minutes=30), "tfn": "M30", "look": M30_LOOK, "max_pos": M30_MAX_POS, "trail": M30_TRAIL_START,
            "pfx": "M3", "tag": "Hệ 3 · M30", "h1f": True, "flat_h4": True, "dmin": M30_D_MIN, "shift": pd.Timedelta(minutes=29),
            "slope": None},
}


def bo_cap(close):
    return np.minimum(BO_MAX_RISK * np.asarray(close, dtype=float) / BO_CAP_REF, BO_HARD_CAP)


def bo_dtrend(h1, index=None, gap=False):
    """Xu hướng khung D đã đóng (tính từ nến H1) gắn vào index (mặc định index của h1): 1 khi EMA20 D > EMA50 D, −1 khi ngược lại.
    gap=True trả thêm khoảng cách EMA20 − EMA50 của D tính bằng ATR(14) ngày."""
    index = h1.index if index is None else index
    D = pd.Timedelta(days=1)
    d1 = h1.resample("1D").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    e20, e50 = d1["close"].ewm(span=20, adjust=False).mean(), d1["close"].ewm(span=50, adjust=False).mean()
    tr = closed_on(pd.Series(np.where(e20 > e50, 1, -1), index=d1.index), D, index).fillna(0).to_numpy()
    if not gap:
        return tr
    g = closed_on((e20 - e50) / atr(d1), D, index).to_numpy()
    return tr, g


def bo_h1trend(h1, index):
    """Chiều H1 đã đóng (EMA20 H1 trên/dưới EMA50 H1) gắn vào index."""
    return closed_on(pd.Series(np.where(h1["ema20"] > h1["ema50"], 1, -1), index=h1.index), pd.Timedelta(hours=1), index).fillna(0).to_numpy()


def bo_h4slope(h4, index):
    """Độ dốc EMA50 H4 đã đóng: EMA50 hiện tại trừ EMA50 cách BO_SLOPE_N nến, tính bằng ATR H4, gắn vào index."""
    s = (h4["ema50"] - h4["ema50"].shift(BO_SLOPE_N)) / h4["atr"]
    return closed_on(s, pd.Timedelta(hours=4), index).to_numpy()


def bo_setups(fr, h4tr_fr, C=None, h1=None, h4=None):
    """fr: nến khung tín hiệu (H1 cho Hệ 2, M30 cho Hệ 3). Trả về (chiều tín hiệu, SL theo ATR chưa cắt trần, trần SL, đỉnh N, đáy N).
    Lọc khung D (từ 02/12/2026): MUA chỉ khi EMA20 D > EMA50 D, BÁN chỉ khi EMA20 D < EMA50 D.
    Hệ 3 thêm: H1 cùng chiều và EMA20 D cách EMA50 D ≥ dmin ATR ngày."""
    C = C or BOOKS["bo"]
    h1 = fr if h1 is None else h1
    idx = fr.index + C["shift"]
    dhi = fr["high"].rolling(C["look"]).max().shift(1)
    dlo = fr["low"].rolling(C["look"]).min().shift(1)
    dtr, dgap = bo_dtrend(h1, idx, gap=True)
    t4 = np.asarray(h4tr_fr)
    flat = (t4 == "Đi ngang") if C.get("flat_h4") else np.zeros(len(t4), bool)  # Hệ 3: H4 đi ngang vẫn vào theo D + H1
    up = (fr["close"] > dhi).to_numpy() & ((t4 == "Tăng") | flat) & (dtr == 1)
    dn = (fr["close"] < dlo).to_numpy() & ((t4 == "Giảm") | flat) & (dtr == -1)
    if C["h1f"]:
        t1 = bo_h1trend(h1, idx)
        up, dn = up & (t1 == 1), dn & (t1 == -1)
    if C["dmin"] is not None:
        with np.errstate(invalid="ignore"):
            up, dn = up & (dgap >= C["dmin"]), dn & (dgap <= -C["dmin"])
    if C.get("slope") is not None and h4 is not None:
        sl = bo_h4slope(h4, idx)
        with np.errstate(invalid="ignore"):
            up, dn = up & (sl >= C["slope"]), dn & (sl <= -C["slope"])
    side = np.where(up, 1, np.where(dn, -1, 0))
    return side, BO_ATR * fr["atr"].to_numpy(), bo_cap(fr["close"].to_numpy()), dhi, dlo


def _bo_close(pos, t, px, r_rest, why):
    """Đóng phần còn lại của tín hiệu. r = trung bình 2 lệnh."""
    half = pos["half"]
    r = (0.5 * BO_TP1_R + 0.5 * r_rest) if half else r_rest
    if half:
        reason = f"Lệnh 1 chốt 1:{BO_TP1_R:g}, lệnh 2 {why[0].lower() + why[1:]}".replace("2.5", "2,5")
    else:
        reason = why if r_rest < 0 else f"{why} (cả 2 lệnh)"
    return {**{k: pos[k] for k in ("side", "entry", "be", "trail", "tp1", "tp", "tpr", "t_in", "t_sig", "kind")}, "sl": pos["sl0"],
            "t_out": t, "exit": float(px), "r": round(float(r), 2) + 0.0, "r1": BO_TP1_R if half else round(float(r_rest), 2) + 0.0,
            "r2": round(float(r_rest), 2) + 0.0, "reason": reason}


def bo_backtest(h1, side, risk, cap, start=500, cancelled=None, i_closed=None, C=None):
    cancelled = cancelled or {}
    C = C or BOOKS["bo"]
    max_pos, trail_start = C["max_pos"], C["trail"]
    """Quản lý trên nến H1 (SL xét trước). Trả (tín hiệu đã đóng, tín hiệu đang mở, lệnh chờ, lệnh chờ đã huỷ).
    cancelled: {id: thời điểm (UTC) đã báo huỷ lên điện thoại}; các lệnh này không bao giờ được tính là khớp về sau,
    và chỉ giữ chỗ (chặn tín hiệu mới) tới thời điểm đã báo huỷ để không sinh tín hiệu "quá khứ" chưa từng báo.
    i_closed: vị trí nến H1 đã đóng gần nhất; nến cuối còn dở dang thì chưa được tính là hết hạn."""
    i_closed = len(h1) - 1 if i_closed is None else i_closed
    H1 = C["tf"]  # độ dài 1 nến khung tín hiệu
    hi, lo, cl = (h1[k].to_numpy() for k in ("high", "low", "close"))
    t = h1.index
    trades, opens, pend, dropped = [], [], None, []

    def can_add(d, e, rk):
        if len(opens) >= max_pos or not all(p["d"] * (p["sl"] - p["entry"]) >= 0 for p in opens):
            return False
        if opens:  # lệnh nhồi an toàn: cùng chiều lệnh đầu, SL không vượt qua giá vào lệnh đầu
            p0 = opens[0]
            return d == p0["d"] and d * ((e - d * rk) - p0["entry"]) >= 0
        return True

    def add(d, e, rk, i, t_sig, kind):
        opens.append({"d": d, "side": "MUA" if d == 1 else "BÁN", "entry": e, "risk": rk, "sl": e - d * rk, "sl0": e - d * rk,
                      "be": e + d * BE_R * rk, "trail": e + d * trail_start * rk, "tp1": e + d * BO_TP1_R * rk,
                      "tp": e + d * BO_TP_R * rk if BO_TP_R else None, "tpr": BO_TP_R, "t_in": t[i], "t_sig": t_sig, "kind": kind,
                      "mx": 0.0, "t1": False, "half": False, "i_in": i})

    for i in range(start, len(h1)):
        if pend and t[i] >= pend["t_exp"]:  # hết hạn theo giờ: nến mở từ lúc hết hạn không được khớp
            dropped.append({**pend, "t_end": t[i], "why": "hết hạn"})
            pend = None
        elif pend and pend["id"] in cancelled and t[i] + H1 > cancelled[pend["id"]]:
            dropped.append({**pend, "t_end": cancelled[pend["id"]], "why": "đã báo huỷ"})
            pend = None
        if pend:
            d, lim, slp = pend["d"], pend["limit"], pend["sl"]
            # lệnh chờ đã báo huỷ: không bao giờ khớp
            if pend["id"] not in cancelled and (lo[i] <= lim if d == 1 else hi[i] >= lim) and len(opens) < max_pos and \
                    all(p["d"] * (p["sl"] - p["entry"]) >= 0 for p in opens):
                if can_add(d, lim, abs(lim - slp)):
                    add(d, lim, abs(lim - slp), i, pend["t_sig"], "Lệnh chờ")
                else:
                    dropped.append({**pend, "t_end": t[i], "why": "không đủ điều kiện nhồi"})
                pend = None
            elif lo[i] <= slp if d == 1 else hi[i] >= slp:
                dropped.append({**pend, "t_end": t[i], "why": "giá chạm mức SL trước"})
                pend = None
            elif t[i] + H1 >= pend["t_exp"] and i <= i_closed:  # nến cuối của thời hạn đã đóng mà chưa khớp
                dropped.append({**pend, "t_end": t[i] + H1, "why": "hết hạn"})
                pend = None
        keep = []
        for pos in opens:
            d = pos["d"]
            # nến vừa khớp lệnh chờ: đỉnh (MUA) / đáy (BÁN) của nến có thể đã xảy ra TRƯỚC lúc khớp, nên chỉ tính
            # lãi tới giá đóng cửa; không thì bot báo "đã chạy 1:1, dời SL" / "lệnh 1 chốt" khi giá chưa hề tới.
            px = cl[i] if pos["i_in"] == i else (hi[i] if d == 1 else lo[i])
            fav = d * (px - pos["entry"]) / pos["risk"]
            if (lo[i] <= pos["sl"]) if d == 1 else (hi[i] >= pos["sl"]):
                r = d * (pos["sl"] - pos["entry"]) / pos["risk"]
                trades.append(_bo_close(pos, t[i], pos["sl"], r, "Dừng lỗ" if r < 0 else "Hoà vốn" if r == 0 else "Chạm SL đã kéo theo lãi"))
                continue
            if not pos["half"] and fav >= BO_TP1_R:
                pos["half"], pos["t_half"] = True, t[i]
            if pos["half"] and BO_TP_R and fav >= BO_TP_R:
                trades.append(_bo_close(pos, t[i], pos["tp"], BO_TP_R, f"Chốt 1:{BO_TP_R:g}"))
                continue
            pos["mx"] = max(pos["mx"], fav)
            if fav >= BE_R and d * (pos["entry"] - pos["sl"]) > 0:
                pos["sl"], pos["t1"] = pos["entry"], True
            if pos["mx"] >= trail_start:
                nsl = pos["entry"] + d * (pos["mx"] - TRAIL_GAP) * pos["risk"]
                if d * (nsl - pos["sl"]) > 0:
                    pos["sl"] = nsl
            keep.append(pos)
        opens[:] = keep
        if side[i] and not pend and np.isfinite(risk[i]) and risk[i] > 0 and len(opens) < max_pos and \
                all(p["d"] * (p["sl"] - p["entry"]) >= 0 for p in opens):
            d, e, rk, cp = int(side[i]), float(cl[i]), float(risk[i]), float(cap[i])
            if rk <= cp:
                if can_add(d, e, rk):
                    add(d, e, rk, i, t[i], "Vào ngay")
            else:
                slp = e - d * rk
                pend = {"d": d, "side": "MUA" if d == 1 else "BÁN", "limit": slp + d * cp, "sl": slp, "risk": cp,
                        "t_sig": t[i], "t_exp": t[i] + H1 + pd.Timedelta(hours=BO_WAIT), "close": e,  # nến tín hiệu đóng lúc t_sig + 1 nến
                        "id": f"{C['pfx']}P-{'MUA' if d == 1 else 'BÁN'}-{int(t[i].timestamp())}", "trail_r": trail_start}
    trades.sort(key=lambda x: x["t_out"])
    return trades, opens, pend, dropped


def _bo_pend_out(p):
    d = 1 if p["side"] == "MUA" else -1
    lim, rk = p["limit"], p["risk"]
    return {"side": p["side"], "limit": r2(lim), "sl": r2(p["sl"]), "risk": r2(rk), "be": r2(lim + d * BE_R * rk),
            "tp1": r2(lim + d * BO_TP1_R * rk), "trail": r2(lim + d * p.get("trail_r", BO_TRAIL_START) * rk), "tp": r2(lim + d * BO_TP_R * rk) if BO_TP_R else None,
            "close": r2(p["close"]), "t_sig": iso(p["t_sig"]), "t_exp": iso(p["t_exp"]),
            "id": p["id"]}


def bo_build(h1, h4tr_all, now, cancelled=None, C=None, h1_ref=None, h4=None):
    """h1: nến khung tín hiệu của hệ (H1 cho Hệ 2, M30 cho Hệ 3); h1_ref: nến H1 dài (cho xu hướng D, H1)."""
    C = C or BOOKS["bo"]
    H1, H4, tfn, look, maxp = C["tf"], pd.Timedelta(hours=4), C["tfn"], C["look"], C["max_pos"]
    href = h1 if h1_ref is None else h1_ref
    h4tr_h1 = closed_on(h4tr_all, H4, h1.index + C["shift"]).fillna("Đi ngang")
    h4tr_h1.index = h1.index
    side, risk, cap, dhi, dlo = bo_setups(h1, h4tr_h1, C, href, h4)
    i_h = last_closed(h1, H1, now)
    side[i_h + 1:] = 0  # nến chưa đóng thì chưa có tín hiệu
    trades, poss, pend, dropped = bo_backtest(h1, side, risk, cap, cancelled=cancelled, i_closed=i_h, C=C)
    last = h1.iloc[i_h]
    opens = [{**trade_out({**p, "sl": p["sl0"]}), "be_hit": bool(p["t1"]), "half": bool(p["half"]),
              "trailing": bool(p["mx"] >= C["trail"]), "sl_now": r2(p["sl"]),
              "id": f"{C['pfx']}-{p['side']}-{int(p['t_in'].timestamp())}"} for p in poss]
    open_pos = opens[0] if opens else None
    fresh = opens[-1] if poss and poss[-1]["t_in"] >= h1.index[max(i_h - 1, 0)] else None
    pending = _bo_pend_out(pend) if pend else None
    t4 = h4tr_h1.iloc[i_h]
    dtr_all, dgap_all = bo_dtrend(href, h1.index + C["shift"], gap=True)
    dnow, gnow = int(dtr_all[i_h]), dgap_all[i_h]
    if pending:
        status = (f"Lệnh chờ {pending['side']} LIMIT {pending['limit']} (SL {pending['sl']}, {pending['risk']} giá), "
                  f"hiệu lực tới {pending['t_exp'][11:16]}.")
    else:
        status = ""
    if opens:
        status += (" " if status else "") + "Đang giữ " + " và ".join(f"tín hiệu {o['side']} từ {o['entry']}" for o in opens) + "."
        if len(opens) < maxp and not pending:
            status += (" Có thể nhồi thêm 1 tín hiệu cùng chiều nếu SL mới không vượt qua giá vào tín hiệu đầu." if all(o["be_hit"] for o in opens)
                       else " Tín hiệu nhồi chỉ vào khi mọi tín hiệu đang giữ đã dời SL về giá vào.")
    elif not pending:
        want = 1 if t4 == "Tăng" else -1 if t4 == "Giảm" else (dnow if C.get("flat_h4") else 0)
        lab = t4.lower() if t4 != "Đi ngang" or not want else f"đi ngang, D {'tăng' if want == 1 else 'giảm'}"  # Hệ 3: H4 ngang thì theo D
        h1now = int(bo_h1trend(href, h1.index + C["shift"])[i_h]) if C["h1f"] else want
        if want and dnow != want:  # chỉ xảy ra khi H4 có xu hướng
            status = f"H4 {t4.lower()} nhưng khung D {'tăng' if dnow == 1 else 'giảm'} (EMA20/EMA50): đứng ngoài, chờ 2 khung cùng chiều."
        elif want and C["dmin"] is not None and not (want * gnow >= C["dmin"]):
            status = (f"H4 {lab}, xu hướng D {'tăng' if want == 1 else 'giảm'} nhưng chưa đủ mạnh (EMA20 cách EMA50 {abs(gnow):.1f} ATR ngày, "
                      f"cần ≥ {C['dmin']:g}): đứng ngoài.")
        elif want and C.get("slope") is not None and h4 is not None and not (want * bo_h4slope(h4, h1.index + C["shift"])[i_h] >= C["slope"]):
            status = f"H4 {lab} nhưng EMA50 H4 chưa {'dốc lên' if want == 1 else 'dốc xuống'} (so với {BO_SLOPE_N} nến H4 trước): đứng ngoài."
        elif want and h1now != want:
            status = f"H4 {lab}, D cùng chiều nhưng H1 đang ngược chiều (EMA20/EMA50 H1): chờ H1 cùng chiều."
        elif want == 1:
            status = f"H4 {lab}: chờ nến {tfn} đóng cửa trên đỉnh {look} nến {r2(h1['high'].iloc[i_h - look + 1:i_h + 1].max())} để MUA."
        elif want == -1:
            status = f"H4 {lab}: chờ nến {tfn} đóng cửa dưới đáy {look} nến {r2(h1['low'].iloc[i_h - look + 1:i_h + 1].min())} để BÁN."
        else:
            status = "H4 đi ngang: đứng ngoài."
    recent_drop = [{**_bo_pend_out(p), "why": p["why"], "t_end": iso(p["t_end"])} for p in dropped[-3:]]
    return {"name": f"Phá đỉnh/đáy {look} nến {tfn} theo H4", "tag": C["tag"], "tfn": tfn, "look": look,
            "status": status, "trend": t4, "open": open_pos, "opens": opens, "fresh": fresh,
            "pending": pending, "dropped": recent_drop, "max_pos": maxp,
            "stats": stats(trades), "trades": [trade_out(x) for x in trades[-30:]][::-1],
            "atr_h1": r2(last["atr"]), "risk_now": r2(min(BO_ATR * last["atr"], float(bo_cap(last["close"])))),
            "cap_now": r2(float(bo_cap(last["close"]))), "trail_r": C["trail"], "atr_k": BO_ATR, "tp_r": BO_TP_R, "tp1_r": BO_TP1_R, "d_trend": dnow,
            "d_gap": r2(gnow), "d_min": C["dmin"], "wait": BO_WAIT}


def stats(trades):
    if not trades:
        return {"n": 0}
    r = np.array([x["r"] for x in trades])
    gain, loss = r[r > 0].sum(), -r[r < 0].sum()
    eq = np.cumsum(r)
    dd = float((np.maximum.accumulate(np.r_[0, eq])[1:] - eq).max())
    return {"n": len(r), "win": round(float((r > 0).mean() * 100), 1),
            "be_pct": round(float((r == 0).mean() * 100), 1), "loss_pct": round(float((r < 0).mean() * 100), 1), "avg_r": round(float(r.mean()), 2),
            "total_r": round(float(r.sum()), 1), "pf": round(float(gain / loss), 2) if loss else None,
            "max_dd_r": round(dd, 1), "from": iso(trades[0]["t_in"])}


# ---------- Xuất dữ liệu ----------

def iso(ts):
    return pd.Timestamp(ts).tz_convert(VN_TZ).strftime("%Y-%m-%dT%H:%M")


def r2(x):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), 2)


def bars(df, n):
    d = df.tail(n)
    return {"t": [int(x.timestamp()) for x in d.index],
            "o": [r2(x) for x in d["open"]], "h": [r2(x) for x in d["high"]],
            "l": [r2(x) for x in d["low"]], "c": [r2(x) for x in d["close"]],
            "ema20": [r2(x) for x in d["ema20"]], "ema50": [r2(x) for x in d["ema50"]],
            "ema200": [r2(x) for x in d["ema200"]]}


def trade_out(x):
    o = {k: r2(x[k]) for k in ("entry", "sl", "be", "tp1", "tp") if k in x}
    if x.get("trail") is not None:
        o["trail"] = r2(x["trail"])
    o.update(side=x["side"], t_in=iso(x["t_in"]))
    if x.get("tpr") is not None:
        o["tpr"] = x["tpr"]
    if x.get("t_sig") is not None:
        o["t_sig"] = iso(x["t_sig"])
    if x.get("liq") is not None:
        o["liq"] = r2(x["liq"])
    if x.get("kind"):
        o["kind"] = x["kind"]
    if "t_out" in x:
        o.update(t_out=iso(x["t_out"]), exit=r2(x["exit"]), r=x["r"], reason=x["reason"])
        if "r1" in x:
            o.update(r1=x["r1"], r2=x["r2"])
    return o


def last_closed(df, period, now):
    """Vị trí nến đã đóng gần nhất (nến cuối có thể còn dở dang)."""
    return len(df) - 1 if now - df.index[-1] >= period else len(df) - 2


DATA_LAG_MAX = pd.Timedelta(minutes=15)


def data_now(meta, now):
    """Thời điểm dữ liệu đã có đủ tới đâu. Yahoo trễ ~10 phút: lúc 09:01 nến H1 08:00 mới có dữ liệu tới ~08:51,
    nếu coi là đã đóng thì tín hiệu tính trên nến thiếu 10 phút cuối (báo rồi lại mất). Khi thị trường nghỉ
    (giá không cập nhật quá 15 phút) thì dùng đồng hồ trừ 15 phút để nến cuối phiên vẫn được đóng."""
    t = meta.get("data_time")
    if not t:
        return now
    return max(min(now, pd.Timestamp(t)), now - DATA_LAG_MAX)


def build(h1_raw, m15_raw, meta, cancelled=None):
    now = data_now(meta, pd.Timestamp.now(tz="UTC"))
    H1, H4, M15 = pd.Timedelta(hours=1), pd.Timedelta(hours=4), pd.Timedelta(minutes=15)
    m15 = add_ind(m15_raw)
    h1 = add_ind(h1_raw)
    m15 = add_sweep(m15)
    h4 = add_ind(h1_raw.resample("4h", origin="epoch").agg(OHLC).dropna())
    d1 = h1_raw.resample("1D").agg(OHLC).dropna()
    h4tr_all, zone_all = h4.apply(trend_of, axis=1), h1_zones(h1)
    h4tr = closed_on(h4tr_all, H4, m15.index).fillna("Đi ngang")
    zone = closed_on(zone_all, H1, m15.index).fillna("")
    side, wick, lvl, kind, risk, watch = setups(m15, h4tr, zone)
    i_m = last_closed(m15, M15, now)
    side[i_m + 1:] = 0  # nến M15 chưa đóng thì chưa có tín hiệu
    trades, pos = backtest(m15, side, lvl, kind, risk)

    last = m15.iloc[-1]
    prev_day = d1["close"].iloc[-2] if len(d1) > 1 else last["close"]
    open_pos = None
    if pos:
        d = pos["d"]
        open_pos = {**trade_out({**pos, "sl": pos["sl0"]}), "be_hit": bool(pos["t1"]), "trailing": bool(pos["mx"] >= TRAIL_START),
                    "sl_now": r2(pos["sl"]), "id": f"{pos['side']}-{int(pos['t_in'].timestamp())}",
                    "r_now": round(float(d * (last["close"] - pos["entry"]) / pos["risk"]), 2)}
    # Lệnh mới vào trong 4 nến M15 đã đóng gần nhất
    fresh = open_pos if pos and pos["t_in"] >= m15.index[max(i_m - 3, 0)] else None

    i_h4, i_h1 = last_closed(h4, H4, now), last_closed(h1, H1, now)
    t4, z1 = trend_of(h4.iloc[i_h4]), zone_all.iloc[i_h1]
    lm = m15.iloc[i_m]
    m15_state = "Tăng" if lm["close"] > lm["ema20"] > lm["ema50"] else "Giảm" if lm["close"] < lm["ema20"] < lm["ema50"] else "Đi ngang"
    piv = {"lo": r2(watch["lo"]), "hi": r2(watch["hi"])}
    off = "Ngoài giờ vào lệnh (21h–3h giờ VN). " if (now + pd.Timedelta(hours=7)).hour in SKIP_HOURS_VN else ""
    if open_pos:
        status = f"Đang giữ lệnh {open_pos['side']} từ {open_pos['entry']} ({open_pos['kind']})."
    elif t4 == "Đi ngang":
        status = "H4 đi ngang: đứng ngoài, chờ xu hướng rõ."
    else:
        up = t4 == "Tăng"
        w, pv = ("đáy", piv["lo"]) if up else ("đỉnh", piv["hi"])
        parts = []
        if z1 == ("MUA" if up else "BÁN"):
            parts.append(f"quét {w} 20 nến {lm['liq_lo' if up else 'liq_hi']:.2f}")
        if pv is not None and not (parts and abs(pv - lm['liq_lo' if up else 'liq_hi']) < 0.01):
            parts.append(f"quét {w} cũ {pv:.2f} có phân kỳ RSI")
        status = off + (f"H4 {t4.lower()}: chờ M15 " + " hoặc ".join(parts) + f" rồi đóng cửa quay lại để {'MUA' if up else 'BÁN'} ngay."
                        if parts else f"H4 {t4.lower()}: chưa có {w} nào để chờ quét.")
    s = stats(trades)
    bo = bo_build(h1, h4tr_all, now, cancelled, h4=h4)
    m30 = add_ind(m15_raw.resample("30min", origin="epoch").agg(OHLC).dropna())
    b3 = bo_build(m30, h4tr_all, now, cancelled, BOOKS["m30"], h1_ref=h1)
    return {
        "generated_at": datetime.now(VN_TZ).strftime("%Y-%m-%dT%H:%M"),
        "symbol": "XAUUSD", "demo": meta["source"] == "MÔ PHỎNG", **meta,
        "price": r2(last["close"]), "day_chg": r2(last["close"] / prev_day * 100 - 100),
        "rsi_m15": r2(lm["rsi"]), "rsi_h1": r2(h1["rsi"].iloc[i_h1]), "atr_m15": r2(lm["atr"]),
        "liq": {"lo": r2(lm["liq_lo"]), "hi": r2(lm["liq_hi"])}, "tf": {"H4": t4, "H1": z1 or "Chưa có vùng", "M15": m15_state}, "status": status,
        "piv": piv, "fresh": fresh, "open": open_pos, "stats": s,
        "rr": {"be": BE_R, "trail": TRAIL_START, "gap": TRAIL_GAP, "tp": TP_R, "min_risk": MIN_RISK_USD, "max_risk": MAX_RISK_USD},
        "trades": [trade_out(x) for x in trades[-30:]][::-1],
        "bo": bo, "m30": b3,
        "m15": bars(m15, CHART["m15"]), "h1": bars(h1, CHART["h1"]), "h4": bars(h4, CHART["h4"]),
    }


# ---------- Telegram (tuỳ chọn) ----------

def _send(text):
    """Gửi một tin tới mọi kênh đã cấu hình (biến môi trường / GitHub secrets). Trả True nếu ít nhất một kênh nhận.
    NTFY_TOPIC: app ntfy (Android/iPhone), đăng ký đúng tên chủ đề này. DISCORD_WEBHOOK_URL: kênh Discord.
    TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID: bot Telegram."""
    ok = False
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if topic:
        try:
            req = urllib.request.Request(f"https://ntfy.sh/{urllib.parse.quote(topic)}", data=text.encode(), method="POST",
                                         headers={"Title": "Nhip Vang XAUUSD",
                                                  "Priority": "high", "Tags": "moneybag"})
            urllib.request.urlopen(req, timeout=20)
            ok = True
        except Exception as e:
            print(f"ntfy lỗi: {e}", file=sys.stderr)
    hook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if hook:
        try:
            req = urllib.request.Request(hook, data=json.dumps({"content": text}).encode(), method="POST",
                                         headers={"Content-Type": "application/json", **HEADERS})
            urllib.request.urlopen(req, timeout=20)
            ok = True
        except Exception as e:
            print(f"Discord lỗi: {e}", file=sys.stderr)
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if tok and chat:
        try:
            body = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
            urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data=body, timeout=20)
            ok = True
        except Exception as e:
            print(f"Telegram lỗi: {e}", file=sys.stderr)
    return ok


def telegram(data, prev):
    """Báo lệnh qua ntfy / Discord / Telegram (kênh nào có secret thì gửi kênh đó)."""
    if data["demo"] or not any(os.environ.get(k) for k in ("NTFY_TOPIC", "DISCORD_WEBHOOK_URL", "TELEGRAM_BOT_TOKEN")):
        return
    sent = set(data.get("tg_sent", []))
    anchor = dict(data.get("anchor", {}))  # id tín hiệu / lệnh chờ -> giá vào (LIMIT) đúng như đã báo lên điện thoại
    msgs = []
    he1 = os.environ.get("TELEGRAM_HE1", "0") == "1"  # mặc định chỉ báo Hệ 2; đặt biến TELEGRAM_HE1=1 để báo cả Hệ 1
    f = data["fresh"]
    if he1 and f and f["id"] not in sent:
        icon = "🟢" if f["side"] == "MUA" else "🔴"
        msgs.append((f["id"], f"{icon} XAUUSD {f['side']} {f['entry']} (vào ngay) · {f.get('kind')} tại {f.get('liq')}\n"
                     f"Dừng lỗ: {f['sl']}\nTới {f['be']} (1:1): dời SL về giá vào\nTới {f.get('trail')} (1:{TRAIL_START:g}): kéo SL cách {TRAIL_GAP:g}R\n"
                     f"Chốt tối đa (1:{TP_R:g}): {f['tp']}\nH4 {data['tf']['H4']}. Không phải khuyến nghị đầu tư."))
    foot = "Giá có thể lệch vài giá so với sàn của bạn: đặt theo khoảng cách trong ngoặc tính từ giá bạn khớp.\nKhông phải khuyến nghị đầu tư."
    now_vn = datetime.now(VN_TZ).replace(tzinfo=None)
    for bkey, C in BOOKS.items():
        b = data.get(bkey) or {}
        TG, TFN, TRS = C["tag"], C["tfn"], C["trail"]
        bo_opens = b.get("opens") or ([b["open"]] if b.get("open") else [])
        tp1r, tpr = b.get("tp1_r", BO_TP1_R), b.get("tp_r", BO_TP_R)

        def plan(side, e, sl, rk, TRS=TRS):
            sg, tg = ("+", "−") if side == "BÁN" else ("−", "+")  # hướng SL / hướng lãi so với giá vào
            d = 1 if side == "MUA" else -1
            return (f"Vào 2 lệnh bằng nhau (vd. 2 × 0,01 lot), cùng dừng lỗ {r2(sl)} (giá vào {sg}{rk:.1f})\n"
                    f"• Lệnh 1: chốt {r2(e + d * tp1r * rk)} (1:{tp1r:g}, giá vào {tg}{tp1r * rk:.1f})\n"
                    + (f"• Lệnh 2: chốt {r2(e + d * tpr * rk)} (1:{tpr:g}, giá vào {tg}{tpr * rk:.1f}), kéo SL theo giá\n" if tpr else
                     "• Lệnh 2: KHÔNG đặt TP, giữ tới khi chạm SL đã kéo theo giá (ôm sóng dài)\n")
                    + f"Tới {r2(e + d * BE_R * rk)} (1:1, giá vào {tg}{rk:.1f}): dời SL cả 2 lệnh về giá vào\n"
                    f"Từ {r2(e + d * TRS * rk)} (1:{TRS:g}): kéo SL lệnh 2 cách mức lãi cao nhất {TRAIL_GAP:g}R\n")

        pd_ = b.get("pending")
        if pd_ and pd_["id"] not in sent and now_vn < datetime.fromisoformat(pd_["t_exp"]):
            icon = "🟢" if pd_["side"] == "MUA" else "🔴"
            msgs.append((pd_["id"], f"⏳{icon} [{TG} · LỆNH CHỜ] XAUUSD {pd_['side']} LIMIT {pd_['limit']}\n"
                         f"Nến {TFN} phá {'đỉnh' if pd_['side'] == 'MUA' else 'đáy'} tại {pd_['close']} nhưng SL theo ATR quá xa, nên chờ giá hồi về {pd_['limit']} "
                         f"để SL chỉ {pd_['risk']} giá.\n" + plan(pd_["side"], pd_["limit"], pd_["sl"], pd_["risk"])
                         + f"⌛ Huỷ lệnh chờ nếu chưa khớp trước {pd_['t_exp'][11:16]} {pd_['t_exp'][8:10]}/{pd_['t_exp'][5:7]}, "
                         f"hoặc giá chạm {pd_['sl']} trước.\nKhông phải khuyến nghị đầu tư.", (pd_["id"], pd_["limit"])))
        for x in b.get("dropped") or []:  # lệnh chờ đã báo mà không khớp: báo huỷ
            if x["id"] in sent and f"{x['id']}-x" not in sent:
                msgs.append((f"{x['id']}-x", f"❌ [{TG}] HUỶ lệnh chờ {x['side']} LIMIT {anchor.get(x['id'], x['limit'])} XAUUSD: {x['why']}."))
        for bf in bo_opens:  # tín hiệu đang mở mà chưa báo (vd. lượt chạy bị trễ) cũng được báo, nếu vào trong 4 giờ gần đây
            if bf["id"] in sent or now_vn - datetime.fromisoformat(bf["t_in"]) > timedelta(hours=4):
                continue
            icon = "🟢" if bf["side"] == "MUA" else "🔴"
            rk = abs(bf["entry"] - bf["sl"])
            k = next((j for j, o in enumerate(bo_opens) if o is bf), 0)
            nth = f" · NHỒI lần {k} (các tín hiệu trước đã hoà vốn)" if k > 0 else ""
            e_show = bf["entry"]
            if bf.get("kind") == "Lệnh chờ":
                pid = f"{C['pfx']}P-{bf['side']}-{int(datetime.fromisoformat(bf['t_sig']).replace(tzinfo=VN_TZ).timestamp())}"
                e_show = anchor.get(pid, e_show)  # lệnh chờ đã báo: giữ đúng giá LIMIT đã báo (người dùng đặt ở giá đó)
                head = (f"✅{icon} [{TG}{nth}] XAUUSD ĐÃ KHỚP lệnh chờ {bf['side']} {e_show}\n" if pid in sent else
                        f"{icon} [{TG} · lệnh chờ đã khớp{nth}] XAUUSD {bf['side']} {e_show}\n")
            else:
                head = f"{icon} [{TG} · Phá đỉnh/đáy {TFN}{nth}] XAUUSD {bf['side']} ~{e_show} (vào ngay theo giá hiện tại)\n"
            msgs.append((bf["id"], head + plan(bf["side"], e_show, e_show - (bf["entry"] - bf["sl"]), rk) + foot, (bf["id"], e_show)))
        for bo_open in bo_opens:  # tín hiệu đang chạy: báo dời SL hoà vốn, lệnh 1 chốt, và mỗi lần SL lệnh 2 được kéo lên
            oid, d = bo_open["id"], 1 if bo_open["side"] == "MUA" else -1
            if bkey != "bo" and oid not in sent:  # hệ mới: không báo quản lý lệnh cho tín hiệu chưa từng báo vào
                continue
            risk = abs(bo_open["entry"] - bo_open["sl"]) or 1
            locked = d * (bo_open["sl_now"] - bo_open["entry"]) / risk
            # Mức giá của bot dời theo giá giao ngay mỗi lượt (chênh lệch vài giá): quy mọi mức về giá vào ĐÃ BÁO
            # để tin dời SL / chốt khớp với lệnh người dùng đã đặt.
            off = anchor.get(oid, bo_open["entry"]) - bo_open["entry"]
            bo_open = {**bo_open, **{k: r2(bo_open[k] + off) for k in ("entry", "sl", "be", "tp1", "tp", "sl_now") if bo_open.get(k) is not None}}
            if bo_open.get("be_hit") and f"{oid}-be" not in sent:
                more = " Bot có thể báo thêm 1 tín hiệu cùng chiều nếu có tín hiệu mới." if len(bo_opens) < b.get("max_pos", 1) else ""
                msgs.append((f"{oid}-be", f"🛡️ [{TG}] XAUUSD {bo_open['side']} {bo_open['entry']} đã chạy 1:1 (tới {bo_open['be']}).\n"
                             f"➡️ DỜI SL CẢ 2 LỆNH VỀ GIÁ VÀO {bo_open['entry']}: nếu giá quay đầu, thoát hoà vốn thay vì lỗ.{more}"))
            if bo_open.get("half") and f"{oid}-tp1" not in sent:
                msgs.append((f"{oid}-tp1", f"🎯 [{TG}] XAUUSD {bo_open['side']} {bo_open['entry']}: LỆNH 1 CHỐT {bo_open.get('tp1')} (+{tp1r:g}R).\n"
                             f"Lệnh 2 giữ tiếp, SL đang ở {bo_open['sl_now']}, " + (f"chốt hẳn ở {bo_open['tp']} (1:{tpr:g})." if tpr else "không đặt TP, kéo SL theo giá.")))
            step = int(math.floor(locked + 1e-9))
            if bo_open.get("trailing") and step >= 1 and f"{oid}-lock{step}" not in sent:
                msgs.append((f"{oid}-lock{step}", f"💰 [{TG}] XAUUSD {bo_open['side']} {bo_open['entry']}: KÉO SL LỆNH 2 LÊN {bo_open['sl_now']}\n"
                             f"SL mới đã khoá lãi khoảng +{locked:.1f}R ({abs(bo_open['sl_now'] - bo_open['entry']):.1f} giá). " + (f"Chốt hẳn ở {bo_open['tp']}." if bo_open.get("tp") else "Không đặt TP, tiếp tục kéo SL.")))
        # tín hiệu đã báo vào lệnh nhưng lượt này không còn (nguồn giá sửa lại nến, vd. Yahoo đổi hợp đồng tương lai):
        # báo một lần để người dùng biết bot sẽ không báo dời SL / đóng lệnh cho tín hiệu đó nữa.
        live = {o["id"] for o in bo_opens} | {
            f"{C['pfx']}-{t['side']}-{int(datetime.fromisoformat(t['t_in']).replace(tzinfo=VN_TZ).timestamp())}"
            for t in b.get("trades", [])}
        for k in sorted(sent):
            m = re.fullmatch(rf"{C['pfx']}-(MUA|BÁN)-(\d+)", k)
            if not m or k in live or f"{k}-gone" in sent or time.time() - int(m.group(2)) > 3 * 86400:
                continue
            t_vn = datetime.fromtimestamp(int(m.group(2)), VN_TZ)
            msgs.append((f"{k}-gone", f"⚠️ [{TG}] Tín hiệu {m.group(1)} XAUUSD (nến {t_vn:%H:%M %d/%m}) đã báo trước đó nay không còn trong "
                                      f"dữ liệu mới (nguồn giá sửa lại nến). Bot sẽ không báo dời SL / đóng lệnh cho tín hiệu này nữa: "
                                      f"nếu đã vào lệnh, hãy tự giữ theo SL/TP đã đặt."))
        pb = (prev or {}).get(bkey) or {}
        prev_in = {o["t_in"] for o in (pb.get("opens") or ([pb["open"]] if pb.get("open") else []))}
        for t in b.get("trades", [])[:4]:
            key = f"x-{bkey}-{t['side']}-{t['t_in']}"
            if key not in sent and t["t_in"] in prev_in:
                tid = f"{C['pfx']}-{t['side']}-{int(datetime.fromisoformat(t['t_in']).replace(tzinfo=VN_TZ).timestamp())}"
                off = anchor.get(tid, t["entry"]) - t["entry"]
                msgs.append((key, f"⚪ [{TG}] Đóng tín hiệu {t['side']} XAUUSD vào {r2(t['entry'] + off)}: {t['reason']} tại {r2(t['exit'] + off)} "
                                  f"(lệnh 1 {t.get('r1', t['r']):+}R, lệnh 2 {t.get('r2', t['r']):+}R)"))
    for t in (data["trades"][:3] if he1 else []):
        key = f"x-{t['side']}-{t['t_in']}"
        if key not in sent and (prev or {}).get("open") and prev["open"]["t_in"] == t["t_in"]:
            msgs.append((key, f"⚪ Đóng lệnh {t['side']} XAUUSD vào {t['entry']}: {t['reason']} tại {t['exit']} ({t['r']:+}R)"))
    order = list(data.get("tg_sent", []))  # giữ thứ tự gửi để chỉ bỏ các tin cũ nhất
    for key, text, *anc in msgs:
        if _send(text):
            sent.add(key)
            order.append(key)
            if anc:
                anchor[anc[0][0]] = anc[0][1]
            if key.split("-", 1)[0] in ("BOP", "M3P") and key.endswith("-x"):  # nhớ lúc báo huỷ: lượt sau giữ nguyên là huỷ từ thời điểm này
                data.setdefault("bo_cancel", {})[key[:-2]] = pd.Timestamp.now(tz="UTC").isoformat()
    data["tg_sent"] = order[-200:]
    data["bo_cancel"] = dict(list(data.get("bo_cancel", {}).items())[-50:])
    data["anchor"] = dict(list(anchor.items())[-60:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--test-alert", action="store_true", help="chỉ gửi một tin thử tới các kênh báo lệnh rồi thoát")
    a = ap.parse_args()
    if a.test_alert:
        ok = _send(os.environ.get("TEST_MSG", "").strip() or "✅ Nhịp Vàng: tin thử. Bot đã kết nối, bạn sẽ nhận báo lệnh Hệ 2 XAUUSD tại đây.")
        print("Đã gửi tin thử" if ok else "Chưa gửi được: kiểm tra lại secret")
        sys.exit(0 if ok else 1)
    prev = None
    try:
        prev = json.loads(OUT.read_text())
    except Exception:
        pass
    h1, m15, meta = demo() if a.demo else fetch_real((prev or {}).get("basis_hist"))
    # lệnh chờ đã báo huỷ thì giữ nguyên là huỷ, kể cả khi dữ liệu lượt sau lệch vài giá
    cancel_at = dict((prev or {}).get("bo_cancel", {}))
    for k in (prev or {}).get("tg_sent", []):  # tin huỷ gửi trước khi có bo_cancel: coi như huỷ lúc hết hạn cũ (4 giờ)
        if k.startswith("BOP-") and k.endswith("-x") and k[:-2] not in cancel_at:
            cancel_at[k[:-2]] = (pd.Timestamp(int(k[:-2].rsplit("-", 1)[1]), unit="s", tz="UTC") + pd.Timedelta(hours=5)).isoformat()
    cancelled = {k: pd.Timestamp(v) for k, v in cancel_at.items()}  # thời điểm UTC đã gửi tin huỷ
    data = build(h1, m15, meta, cancelled)
    if prev and not data["demo"]:
        data["tg_sent"] = prev.get("tg_sent", [])
        data["bo_cancel"] = prev.get("bo_cancel", {})
        data["anchor"] = prev.get("anchor", {})
    telegram(data, prev)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    s = data["stats"]
    print(f"XAUUSD {data['price']} | {data['tf']} | {data['status']}")
    print(f"Mới: {data['fresh']} | đang mở: {data['open']}")
    b = data["bo"]
    print(f"Hệ 2: {b['status']} | mở: {b['open']} | thống kê: {b['stats']}")
    b = data["m30"]
    print(f"Hệ 3 M30: {b['status']} | mở: {b['open']} | thống kê: {b['stats']}")
    print(f"Backtest M15 từ {s.get('from')}: {s['n']} lệnh, thắng {s.get('win')}%, TB {s.get('avg_r')}R, "
          f"tổng {s.get('total_r')}R, PF {s.get('pf')}, sụt giảm {s.get('max_dd_r')}R")


if __name__ == "__main__":
    main()
