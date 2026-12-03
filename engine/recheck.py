"""Kiểm tra định kỳ (hằng tháng) Hệ 2 + Hệ 3 vàng: chạy lại backtest bằng chính code bot với dữ liệu mới nhất,
so thông số hiện tại với các biến thể lân cận trên 6 năm, 12 tháng và 3 tháng, rồi gửi báo cáo ngắn qua ntfy.

KHÔNG tự đổi thông số bot thật. Một biến thể chỉ được gợi ý khi tốt hơn rõ rệt ở cả 6 năm lẫn 12 tháng
(R và tiền đều cao hơn ít nhất 10%, hệ số lợi nhuận không thấp hơn) mà sụt vốn ($) không tăng.
Mọi biến thể giữ trần SL hiện tại (≤ 30 giá) và 0,01 lot.

    python engine/recheck.py            # tải dữ liệu PAXG từ Binance, chạy, in và gửi báo cáo
    python engine/recheck.py --no-send  # chỉ in
"""
import argparse
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import gold as g  # noqa: E402

COST = 0.35       # phí chênh lệch mỗi lệnh (giá), như các kiểm định trước
START = pd.Timestamp("2021-01-01", tz="UTC")

# (tên, SL theo ATR, chốt lệnh 1, chỉnh Hệ 2, chỉnh Hệ 3)
VARIANTS = [
    ("Hiện tại", 2.5, 2.5, {}, {}),
    ("SL 2 ATR", 2.0, 2.5, {}, {}),
    ("SL 3 ATR", 3.0, 2.5, {}, {}),
    ("Lệnh 1 chốt 2R", 2.5, 2.0, {}, {}),
    ("Lệnh 1 chốt 3R", 2.5, 3.0, {}, {}),
    ("Hệ 2 phá 15 nến", 2.5, 2.5, {"look": 15}, {}),
    ("Hệ 2 phá 30 nến", 2.5, 2.5, {"look": 30}, {}),
    ("Hệ 2 kéo SL từ 3R", 2.5, 2.5, {"trail": 3.0}, {}),
    ("Hệ 2 kéo SL từ 5R", 2.5, 2.5, {"trail": 5.0}, {}),
    ("Hệ 3 lọc D ≥ 0,5", 2.5, 2.5, {}, {"dmin": 0.5}),
    ("Hệ 3 lọc D ≥ 1,5", 2.5, 2.5, {}, {"dmin": 1.5}),
    ("Hệ 3 phá 60 nến", 2.5, 2.5, {}, {"look": 60}),
    ("Hệ 3 phá 100 nến", 2.5, 2.5, {}, {"look": 100}),
    ("Hệ 3 kéo SL từ 4R", 2.5, 2.5, {}, {"trail": 4.0}),
]


def fetch_m30():
    """Nến 30 phút PAXG/USDT từ 2021 (Binance), bỏ cuối tuần như bot."""
    rows, start = [], int(START.timestamp() * 1000)
    while True:
        k = g._get(f"https://data-api.binance.vision/api/v3/klines?symbol=PAXGUSDT&interval=30m&limit=1000&startTime={start}")
        if not k:
            break
        rows += k
        if len(k) < 1000:
            break
        start = k[-1][0] + 1
    df = pd.DataFrame([[float(x) for x in r[1:6]] for r in rows], columns=["open", "high", "low", "close", "volume"],
                      index=pd.to_datetime([r[0] for r in rows], unit="ms", utc=True))
    df = df[~df.index.duplicated()].sort_index()
    return df[df.index.dayofweek < 5]


DATA = {}


def _init(m30_raw):
    h1r = m30_raw.resample("1h").agg(g.OHLC).dropna()
    h1 = g.add_ind(h1r)
    h4 = g.add_ind(h1r.resample("4h", origin="epoch").agg(g.OHLC).dropna())
    DATA.update(h1=h1, m30=g.add_ind(m30_raw), h4tr=h4.apply(g.trend_of, axis=1))


def _run(fr, C):
    t4 = g.closed_on(DATA["h4tr"], pd.Timedelta(hours=4), fr.index + C["shift"]).fillna("Đi ngang")
    t4.index = fr.index
    s, r, cp, _, _ = g.bo_setups(fr, t4, C, DATA["h1"])
    tr, _, _, _ = g.bo_backtest(fr, s, r, cp, C=C)
    df = pd.DataFrame(tr)
    if df.empty:
        return df
    df["rk"] = (df.entry - df.sl).abs()
    df["rc"] = df.r - COST / df.rk
    df["usd"] = 2 * (df.r * df.rk - COST)   # 2 lệnh × 0,01 lot: 1 giá = 1$ mỗi lệnh
    return df


def job(v):
    lab, atr_k, tp1, c2, c3 = v
    g.BO_ATR, g.BO_TP1_R = atr_k, tp1
    df = pd.concat([_run(DATA["h1"], dict(g.BOOKS["bo"], **c2)), _run(DATA["m30"], dict(g.BOOKS["m30"], **c3))])
    return lab, df


def stat(df, since=None):
    if since is not None:
        df = df[df.t_in >= since]
    df = df.sort_values("t_out")
    r, u = df.rc.to_numpy(), df.usd.to_numpy()
    eq, e2 = np.cumsum(r), np.cumsum(u)
    dd = float((np.maximum.accumulate(np.r_[0, e2])[1:] - e2).max()) if len(u) else 0.0
    return {"n": int(len(r)), "R": round(float(r.sum()), 1), "pf": round(float(r[r > 0].sum() / max(-r[r < 0].sum(), 1e-9)), 2),
            "usd": round(float(u.sum())), "dd_usd": round(dd), "win": round(float((r > 0.05).mean() * 100)) if len(r) else 0}


def better(v, b):
    """Biến thể tốt hơn rõ rệt: R và $ cao hơn ≥ 10%, PF không thấp hơn, sụt vốn $ không tăng."""
    return (v["R"] >= b["R"] * 1.1 and v["usd"] >= b["usd"] * 1.1 and v["pf"] >= b["pf"] and v["dd_usd"] <= b["dd_usd"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-send", action="store_true")
    a = ap.parse_args()
    m30 = fetch_m30()
    end = m30.index[-1]
    periods = {"6y": None, "12m": end - pd.Timedelta(days=365), "3m": end - pd.Timedelta(days=91)}
    month_start = (end - pd.DateOffset(months=1)).replace(day=1, hour=0, minute=0)
    month_end = end.replace(day=1, hour=0, minute=0)
    with ProcessPoolExecutor(initializer=_init, initargs=(m30,)) as ex:
        res = {lab: df for lab, df in ex.map(job, VARIANTS)}
    rep = {lab: {p: stat(df, s) for p, s in periods.items()} for lab, df in res.items()}
    cur = rep["Hiện tại"]
    dfc = res["Hiện tại"]
    lm = stat(dfc[(dfc.t_in >= month_start) & (dfc.t_in < month_end)])
    winners = [lab for lab in rep if lab != "Hiện tại" and better(rep[lab]["6y"], cur["6y"]) and better(rep[lab]["12m"], cur["12m"])]
    for lab, s in rep.items():
        print(f"{lab:20s} " + " | ".join(f"{p}: {x['n']} lệnh {x['R']:+.1f}R PF {x['pf']:.2f} {x['usd']:+,}$ sụt {x['dd_usd']}$"
                                         for p, x in s.items()))
    c6, c12, c3 = cur["6y"], cur["12m"], cur["3m"]
    msg = (f"📊 Kiểm tra tháng {end:%m/%Y} (backtest, 2 lệnh × 0,01 lot)\n"
           f"Tháng {month_start:%m/%Y}: {lm['n']} lệnh, {lm['R']:+.1f}R, {lm['usd']:+,}$\n"
           f"3 tháng: {c3['R']:+.1f}R, PF {c3['pf']}, {c3['usd']:+,}$\n"
           f"12 tháng: {c12['R']:+.1f}R, PF {c12['pf']}, {c12['usd']:+,}$, sụt tối đa {c12['dd_usd']}$\n"
           f"Từ 2021: {c6['R']:+.1f}R, PF {c6['pf']}, sụt tối đa {c6['dd_usd']}$\n")
    if winners:
        best = max(winners, key=lambda l: rep[l]["12m"]["usd"])
        b6, b12 = rep[best]["6y"], rep[best]["12m"]
        msg += (f"💡 Gợi ý xem xét: \"{best}\" tốt hơn rõ ở cả 12 tháng ({b12['R']:+.1f}R, {b12['usd']:+,}$, sụt {b12['dd_usd']}$) "
                f"và từ 2021 ({b6['R']:+.1f}R, sụt {b6['dd_usd']}$). Bot CHƯA đổi; nhắn Claude nếu muốn áp dụng.")
    else:
        msg += f"✅ Không biến thể nào trong {len(VARIANTS) - 1} cách chỉnh tốt hơn rõ rệt: giữ nguyên thông số."
    print("\n" + msg)
    if not a.no_send:
        g._send(msg)


if __name__ == "__main__":
    main()
