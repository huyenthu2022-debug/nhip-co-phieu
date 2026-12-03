"""Backtest Hệ 1, 2, 3 của engine/gold.py theo USD cho tài khoản nhỏ (mặc định 200 USD).

    python research/small_account.py [--data research/data/oanda_xau_m5.csv.gz]

Dùng nguyên quy tắc tín hiệu và quản lý lệnh trong engine/gold.py (không sửa engine), chỉ thêm phần tính tiền:
khối lượng lệnh, phí chênh lệch, ký quỹ, và mô phỏng xáo trộn thứ tự lệnh (Monte Carlo).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "engine"))
import gold as G  # noqa: E402

H1, H4 = pd.Timedelta(hours=1), pd.Timedelta(hours=4)


def load(path):
    df = pd.read_csv(path)
    df.index = pd.to_datetime(df.pop("t"), unit="s", utc=True)
    df = df[["open", "high", "low", "close", "volume"]].astype(float)
    if "paxg" in Path(path).name:
        df = df[df.index.dayofweek < 5]  # như engine: bỏ nến thứ 7, Chủ nhật của PAXG
    return df


def signals(m5):
    """Danh sách lệnh đã đóng của 3 hệ, chạy bằng chính hàm của engine."""
    m15 = m5.resample("15min").agg(G.OHLC).dropna()
    h1r = m5.resample("1h").agg(G.OHLC).dropna()
    m15i, h1 = G.add_sweep(G.add_ind(m15)), G.add_ind(h1r)
    h4 = G.add_ind(h1r.resample("4h", origin="epoch").agg(G.OHLC).dropna())
    h4tr_all, zone_all = h4.apply(G.trend_of, axis=1), G.h1_zones(h1)
    h4tr = G.closed_on(h4tr_all, H4, m15i.index).fillna("Đi ngang")
    zone = G.closed_on(zone_all, H1, m15i.index).fillna("")
    side, _, lvl, kind, risk, _ = G.setups(m15i, h4tr, zone)
    t1, _ = G.backtest(m15i, side, lvl, kind, risk)
    out = {"he1": [dict(x, n_ord=1, r_ord=[x["r"]]) for x in t1]}
    m30 = G.add_ind(m15.resample("30min", origin="epoch").agg(G.OHLC).dropna())
    for name, fr, C in (("he2", h1, G.BOOKS["bo"]), ("he3", m30, G.BOOKS["m30"])):
        tr = G.closed_on(h4tr_all, H4, fr.index + C["shift"]).fillna("Đi ngang")
        tr.index = fr.index
        s, rk, cap, _, _ = G.bo_setups(fr, tr, C, h1)
        trades, _, _, _ = G.bo_backtest(fr, s, rk, cap, C=C)
        out[name] = [dict(x, n_ord=2, r_ord=[x["r1"], x["r2"]]) for x in trades]
    for k, v in out.items():
        for x in v:
            x["sys"], x["risk_px"] = k, abs(x["entry"] - x["sl"])
    return out


def simulate(trades, start=200.0, mode="fixed", lot=0.01, risk_pct=0.01, step=0.01, min_lot=0.01, max_risk_pct=0.05,
             spread=0.35, lev=500, day_stop=None, oz_per_lot=100.0):
    """Mô phỏng theo thời gian: khối lượng tính lúc vào lệnh từ số dư đã chốt; lãi/lỗ cộng lúc đóng lệnh.
    mode fixed: mỗi lệnh con `lot` lot. mode risk: tổng rủi ro tín hiệu = risk_pct × số dư, làm tròn xuống theo `step`;
    nếu nhỏ hơn min_lot thì dùng min_lot khi rủi ro không quá max_risk_pct, ngược lại bỏ tín hiệu.
    step/min_lot: 0,01 với tài khoản thường; tài khoản cent: 0,01 lot cent = 0,0001 lot thường.
    day_stop: ngừng vào lệnh mới trong ngày khi lỗ đã chốt trong ngày ≥ day_stop × số dư đầu ngày."""
    ev = []
    for i, x in enumerate(trades):
        ev.append((x["t_in"], 1, i))
        ev.append((x["t_out"], 0, i))
    ev.sort(key=lambda e: (e[0], e[1]))  # đóng trước, mở sau trong cùng thời điểm
    bal, peak, mdd, size, used = start, start, 0.0, {}, 0.0
    curve, skipped, taken, day, day_open, day_pnl = [], 0, 0, None, start, 0.0
    for t, is_open, i in ev:
        x = trades[i]
        d = t.tz_convert(G.VN_TZ).date()
        if d != day:
            day, day_open, day_pnl = d, bal, 0.0
        if is_open:
            if bal <= 1:
                skipped += 1
                continue
            if day_stop and day_pnl <= -day_stop * day_open:
                skipped += 1
                continue
            n, rp = x["n_ord"], x["risk_px"]
            if mode == "fixed":
                l = lot
            else:
                raw = risk_pct * bal / (rp * oz_per_lot * n)
                l = np.floor(raw / step + 1e-9) * step
                if l < min_lot:
                    l = min_lot if min_lot * rp * oz_per_lot * n <= max_risk_pct * bal else 0
            margin = l * n * oz_per_lot * x["entry"] / lev
            if l <= 0 or used + margin > bal:
                skipped += 1
                continue
            size[i], used = (l, margin), used + margin
            taken += 1
        elif i in size:
            l, margin = size.pop(i)
            used -= margin
            oz = l * oz_per_lot
            pnl = sum(r * x["risk_px"] * oz for r in x["r_ord"]) - spread * oz * x["n_ord"]
            bal += pnl
            day_pnl += pnl
            peak = max(peak, bal)
            mdd = max(mdd, (peak - bal) / peak)
            curve.append((t, bal))
    return {"end": bal, "ret_pct": (bal / start - 1) * 100, "max_dd_pct": mdd * 100, "taken": taken, "skipped": skipped,
            "min_bal": min([start] + [b for _, b in curve]), "curve": curve}


def r_stats(trades, spread=0.35):
    if not trades:
        return {"n": 0}
    r = np.array([np.mean(x["r_ord"]) - spread / x["risk_px"] for x in trades])
    eq = np.cumsum(r)
    dd = float((np.maximum.accumulate(np.r_[0, eq])[1:] - eq).max())
    gain, loss = r[r > 0].sum(), -r[r < 0].sum()
    rp = np.array([x["risk_px"] for x in trades])
    months = max((trades[-1]["t_out"] - trades[0]["t_in"]).days / 30.4, 1)
    return {"n": len(r), "per_month": round(len(r) / months, 1), "win_pct": round((r > 0).mean() * 100, 1),
            "avg_r": round(r.mean(), 3), "total_r": round(r.sum(), 1), "pf": round(gain / loss, 2) if loss else None,
            "max_dd_r": round(dd, 1), "risk_px_median": round(float(np.median(rp)), 1), "risk_px_max": round(float(rp.max()), 1)}


def monte_carlo(trades, risk_pct, start=200.0, months=12, runs=5000, spread=0.35, seed=1):
    """Xáo trộn có hoàn lại các lệnh (theo R sau phí), kích thước theo % số dư, kỳ hạn `months` tháng.
    Giả định khối lượng chia nhỏ tuỳ ý (tài khoản cent); lệnh chồng nhau coi như nối tiếp."""
    rng = np.random.default_rng(seed)
    r = np.array([np.mean(x["r_ord"]) - spread / x["risk_px"] for x in trades])
    span = max((trades[-1]["t_out"] - trades[0]["t_in"]).days / 30.4, 1)
    n = max(int(round(len(r) / span * months)), 1)
    draws = rng.choice(r, size=(runs, n))
    eq = start * np.cumprod(1 + risk_pct * draws, axis=1)
    eq = np.maximum(eq, 0)
    peak = np.maximum.accumulate(np.c_[np.full(runs, start), eq], axis=1)[:, 1:]
    dd = ((peak - eq) / peak).max(axis=1)
    end = eq[:, -1]
    return {"risk_pct": risk_pct * 100, "trades_per_run": n, "median_end": round(float(np.median(end)), 0),
            "p5_end": round(float(np.percentile(end, 5)), 0), "p95_end": round(float(np.percentile(end, 95)), 0),
            "p_loss": round(float((end < start).mean() * 100), 1), "p_dd30": round(float((dd >= 0.3).mean() * 100), 1),
            "p_dd50": round(float((dd >= 0.5).mean() * 100), 1), "median_dd": round(float(np.median(dd) * 100), 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="research/data/oanda_xau_m5.csv.gz")
    ap.add_argument("--start", type=float, default=200.0)
    ap.add_argument("--spread", type=float, default=0.35)
    ap.add_argument("--out", default="research/out")
    a = ap.parse_args()
    m5 = load(a.data)
    print("Dữ liệu", a.data, len(m5), m5.index[0], m5.index[-1])
    sig = signals(m5)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    combos = {"Hệ 1": ["he1"], "Hệ 2": ["he2"], "Hệ 3": ["he3"], "Hệ 2+3": ["he2", "he3"], "Hệ 1+2+3": ["he1", "he2", "he3"]}
    res = {"data": a.data, "from": str(m5.index[0]), "to": str(m5.index[-1]), "systems": {}, "sims": [], "mc": [], "yearly": []}
    for k in ("he1", "he2", "he3"):
        res["systems"][k] = r_stats(sorted(sig[k], key=lambda x: x["t_out"]), a.spread)
        print(k, res["systems"][k])
    std = dict(step=0.01, min_lot=0.01)            # tài khoản thường: bước 0,01 lot (1 oz)
    cent = dict(step=0.0001, min_lot=0.0001)       # tài khoản cent: 0,01 lot cent = 0,01 oz
    for name, keys in combos.items():
        tr = sorted([x for k in keys for x in sig[k]], key=lambda x: x["t_in"])
        cfgs = [("Thường, cố định 0,01 lot", dict(mode="fixed", lot=0.01, **std)),
                ("Thường, rủi ro 2%, tối đa 5%", dict(mode="risk", risk_pct=0.02, max_risk_pct=0.05, **std)),
                ("Cent, rủi ro 1%", dict(mode="risk", risk_pct=0.01, **cent)),
                ("Cent, rủi ro 2%", dict(mode="risk", risk_pct=0.02, **cent)),
                ("Cent, rủi ro 3%", dict(mode="risk", risk_pct=0.03, **cent)),
                ("Cent, rủi ro 2%, dừng ngày -4%", dict(mode="risk", risk_pct=0.02, day_stop=0.04, **cent))]
        for lab, cfg in cfgs:
            s = simulate(tr, a.start, spread=a.spread, **cfg)
            row = {"combo": name, "cfg": lab, **{k: (round(v, 1) if isinstance(v, float) else v) for k, v in s.items() if k != "curve"}}
            res["sims"].append(row)
            print(row)
            if lab in ("Cent, rủi ro 1%", "Cent, rủi ro 2%"):
                pd.DataFrame(s["curve"], columns=["t", "bal"]).to_csv(out / f"curve_{name.replace(' ', '').replace('+', '_')}_{lab[-2:].strip()}.csv", index=False)
        for rp in (0.01, 0.02, 0.03):
            mc = {"combo": name, **monte_carlo(sorted(tr, key=lambda x: x["t_out"]), rp, a.start, spread=a.spread)}
            res["mc"].append(mc)
            print(mc)
        tr_o = sorted(tr, key=lambda x: x["t_out"])
        for y in sorted({x["t_out"].year for x in tr_o}):
            ty = [x for x in tr_o if x["t_out"].year == y]
            res["yearly"].append({"combo": name, "year": y, **r_stats(ty, a.spread)})
    (out / "results.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str))
    rows = [dict(sys=k, **{c: x.get(c) for c in ("t_in", "t_out", "side", "entry", "sl", "risk_px", "r", "reason")}) for k in sig for x in sig[k]]
    pd.DataFrame(rows).to_csv(out / "trades.csv", index=False)


if __name__ == "__main__":
    main()
