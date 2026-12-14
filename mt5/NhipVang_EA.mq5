//+------------------------------------------------------------------+
//| NhipVang_EA.mq5                                                  |
//| Tự vào lệnh XAUUSD theo Hệ 2 (phá 20 nến H1) và Hệ 3 (phá 80 nến  |
//| M30), cùng quy tắc với engine/gold.py của Nhịp Cổ Phiếu.          |
//| Công cụ thực thi kỷ luật, không phải lời khuyên đầu tư.          |
//+------------------------------------------------------------------+
// Quy tắc (giống bot báo lệnh):
//   Tín hiệu khi nến khung tín hiệu ĐÓNG CỬA:
//     MUA khi giá đóng cửa > đỉnh N nến trước, H4 tăng (giá > EMA50 > EMA200), D tăng (EMA20 > EMA50).
//     BÁN ngược lại.
//     Hệ 3 thêm: H1 cùng chiều (EMA20/EMA50 H1), D đủ mạnh (EMA20 cách EMA50 >= 1 ATR ngày),
//                H4 đi ngang vẫn vào theo D.
//   SL = 2,5 ATR(14) khung tín hiệu. Trần SL = 25 giá ở mức vàng 3.600 (co giãn theo giá), tối đa 30 giá.
//     SL vượt trần: đặt lệnh chờ LIMIT để SL đúng bằng trần, hiệu lực 3 giờ sau khi nến tín hiệu đóng.
//   Mỗi tín hiệu 2 lệnh: lệnh 1 chốt 1:2,5; lệnh 2 không chốt cố định.
//   Tới 1R: dời SL cả 2 lệnh về giá vào. Từ 4R (Hệ 2) / 5R (Hệ 3): kéo SL luôn cách mức lãi cao nhất 1,5R.
//   Tối đa 3 tín hiệu cùng lúc mỗi hệ. Tín hiệu mới chỉ vào khi mọi tín hiệu đang giữ đã về hoà vốn,
//   cùng chiều tín hiệu đầu và SL mới không vượt qua giá vào tín hiệu đầu.
// Yêu cầu: tài khoản MT5 kiểu Hedging (giữ được nhiều lệnh cùng lúc).
#property copyright "Nhịp Cổ Phiếu"
#property version   "1.00"
#property description "Tự vào lệnh XAUUSD theo Hệ 2 (H1) + Hệ 3 (M30) của Nhịp Vàng. Không phải lời khuyên đầu tư."

#include <Trade/Trade.mqh>

input group "Bật / tắt"
input bool   InpSys2    = true;    // Hệ 2: phá đỉnh/đáy 20 nến H1
input bool   InpSys3    = true;    // Hệ 3: phá đỉnh/đáy 80 nến M30
input group "Khối lượng"
input double InpLot     = 0.01;    // Lot mỗi lệnh (mỗi tín hiệu vào 2 lệnh)
input group "Kỹ thuật"
input long   InpMagic2  = 2602;    // Mã nhận diện lệnh Hệ 2
input long   InpMagic3  = 2603;    // Mã nhận diện lệnh Hệ 3
input int    InpSlipPts = 50;      // Trượt giá tối đa khi vào lệnh thị trường (point)
input bool   InpPush    = true;    // Gửi thông báo về app MT5 trên điện thoại

#define ATR_K      2.5
#define MAX_RISK   25.0
#define CAP_REF    3600.0
#define HARD_CAP   30.0
#define WAIT_H     3
#define TP1_R      2.5
#define BE_R       1.0
#define TRAIL_GAP  1.5

struct Book
{
   bool            on;
   long            magic;
   ENUM_TIMEFRAMES tf;
   int             look;
   int             maxpos;
   double          trail;
   bool            h1f;
   bool            flat;
   double          dmin;
   int             shift;   // giây: thời điểm tham chiếu khung lớn = giờ mở nến tín hiệu + shift (giống engine)
   string          tag;
   string          cmt;
};

struct Pos
{
   ulong    ticket;
   ulong    id;
   int      d;
   double   entry;
   double   risk;
   double   sl;
   double   tp;
   datetime t;
   double   sig;
};

Book   B[2];
CTrade trade;

//---------------------------------------------------------------- tiện ích
string GVn(string k)                 { return "NV_" + _Symbol + "_" + k; }
bool   GVhas(string k)               { return GlobalVariableCheck(GVn(k)); }
double GVget(string k, double def=0) { return GlobalVariableCheck(GVn(k)) ? GlobalVariableGet(GVn(k)) : def; }
void   GVset(string k, double v)     { GlobalVariableSet(GVn(k), v); }
void   GVdel(string k)               { GlobalVariableDel(GVn(k)); }

void Say(string s)
{
   Print(s);
   if(InpPush && !MQLInfoInteger(MQL_TESTER))
      SendNotification(StringSubstr(s, 0, 255));
}

string Px(double v) { return DoubleToString(v, _Digits); }

double Lot()
{
   double st = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double mn = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double v  = st > 0 ? MathRound(InpLot / st) * st : InpLot;
   return NormalizeDouble(MathMax(mn, v), 2);
}

double StopsDist()
{
   long s = MathMax(SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL), SymbolInfoInteger(_Symbol, SYMBOL_TRADE_FREEZE_LEVEL));
   return (double)s * _Point;
}

bool Done()
{
   uint rc = trade.ResultRetcode();
   return rc == TRADE_RETCODE_DONE || rc == TRADE_RETCODE_PLACED || rc == TRADE_RETCODE_DONE_PARTIAL;
}

//---------------------------------------------------------------- chỉ báo (giống engine/indicators.py)
bool Rates(ENUM_TIMEFRAMES tf, int start, int cnt, MqlRates &r[], int need)
{
   ArraySetAsSeries(r, false);   // phần tử 0 là nến cũ nhất
   int got = CopyRates(_Symbol, tf, start, cnt, r);
   return got >= need;
}

void Ema(const MqlRates &r[], int span, double &o[])
{
   int n = ArraySize(r);
   ArrayResize(o, n);
   if(n == 0) return;
   double a = 2.0 / (span + 1.0);
   o[0] = r[0].close;
   for(int i = 1; i < n; i++) o[i] = a * r[i].close + (1.0 - a) * o[i - 1];
}

void Atr(const MqlRates &r[], double &o[])   // ATR(14) kiểu Wilder
{
   int n = ArraySize(r);
   ArrayResize(o, n);
   if(n == 0) return;
   o[0] = r[0].high - r[0].low;
   for(int i = 1; i < n; i++)
   {
      double pc = r[i - 1].close;
      double tr = MathMax(r[i].high - r[i].low, MathMax(MathAbs(r[i].high - pc), MathAbs(r[i].low - pc)));
      o[i] = o[i - 1] + (tr - o[i - 1]) / 14.0;
   }
}

int ClosedIdx(const MqlRates &r[], ENUM_TIMEFRAMES tf, datetime ref)   // nến khung lớn ĐÃ ĐÓNG gần nhất tại thời điểm ref
{
   int ps = PeriodSeconds(tf);
   for(int i = ArraySize(r) - 1; i >= 0; i--)
      if(r[i].time + ps <= ref) return i;
   return -1;
}

//---------------------------------------------------------------- tín hiệu trên nến vừa đóng (shift 1)
bool Signal(const Book &b, int &dir, double &close, double &risk, double &cap, datetime &tsig)
{
   dir = 0;
   MqlRates r[];
   if(!Rates(b.tf, 1, 600, r, b.look + 30)) return false;
   int k = ArraySize(r) - 1;
   double at[];
   Atr(r, at);
   double hh = -DBL_MAX, ll = DBL_MAX;
   for(int i = k - b.look; i < k; i++) { hh = MathMax(hh, r[i].high); ll = MathMin(ll, r[i].low); }
   close = r[k].close;
   tsig  = r[k].time;
   risk  = ATR_K * at[k];
   cap   = MathMin(MAX_RISK * close / CAP_REF, HARD_CAP);
   datetime ref = r[k].time + b.shift;

   MqlRates h4[];
   if(!Rates(PERIOD_H4, 0, 1500, h4, 250)) return false;
   double e50[], e200[];
   Ema(h4, 50, e50);
   Ema(h4, 200, e200);
   int j = ClosedIdx(h4, PERIOD_H4, ref);
   if(j < 0) return false;
   int t4 = (h4[j].close > e50[j] && e50[j] > e200[j]) ? 1 : (h4[j].close < e50[j] && e50[j] < e200[j]) ? -1 : 0;

   MqlRates d1[];
   if(!Rates(PERIOD_D1, 0, 500, d1, 60)) return false;
   double de20[], de50[], dat[];
   Ema(d1, 20, de20);
   Ema(d1, 50, de50);
   Atr(d1, dat);
   int jd = ClosedIdx(d1, PERIOD_D1, ref);
   if(jd < 0) return false;
   int    dtr = de20[jd] > de50[jd] ? 1 : -1;
   double gap = dat[jd] > 0 ? (de20[jd] - de50[jd]) / dat[jd] : 0;

   int t1 = 0;
   if(b.h1f)
   {
      MqlRates h1[];
      if(!Rates(PERIOD_H1, 0, 800, h1, 60)) return false;
      double a20[], a50[];
      Ema(h1, 20, a20);
      Ema(h1, 50, a50);
      int jh = ClosedIdx(h1, PERIOD_H1, ref);
      if(jh < 0) return false;
      t1 = a20[jh] > a50[jh] ? 1 : -1;
   }

   bool flat = b.flat && t4 == 0;
   bool up = close > hh && (t4 == 1 || flat) && dtr == 1;
   bool dn = close < ll && (t4 == -1 || flat) && dtr == -1;
   if(b.h1f)    { up = up && t1 == 1;        dn = dn && t1 == -1; }
   if(b.dmin > 0) { up = up && gap >= b.dmin; dn = dn && gap <= -b.dmin; }
   dir = up ? 1 : (dn ? -1 : 0);
   return true;
}

//---------------------------------------------------------------- lệnh đang mở
int Collect(const Book &b, Pos &p[])
{
   ArrayResize(p, 0);
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong tk = PositionGetTicket(i);
      if(tk == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol || PositionGetInteger(POSITION_MAGIC) != b.magic) continue;
      Pos x;
      x.ticket = tk;
      x.id     = (ulong)PositionGetInteger(POSITION_IDENTIFIER);
      x.d      = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY ? 1 : -1;
      x.entry  = PositionGetDouble(POSITION_PRICE_OPEN);
      x.sl     = PositionGetDouble(POSITION_SL);
      x.tp     = PositionGetDouble(POSITION_TP);
      x.t      = (datetime)PositionGetInteger(POSITION_TIME);
      string kr = "R_" + (string)x.id;
      if(!GVhas(kr) && x.sl > 0) GVset(kr, MathAbs(x.entry - x.sl));   // 1R = khoảng SL ban đầu
      x.risk = GVget(kr, 0);
      x.sig  = GVget("S_" + (string)x.id, (double)x.t);              // 2 lệnh cùng tín hiệu có cùng mã
      int m = ArraySize(p);
      ArrayResize(p, m + 1);
      p[m] = x;
   }
   return ArraySize(p);
}

int SigCount(const Pos &p[])
{
   double s[];
   int n = 0;
   for(int i = 0; i < ArraySize(p); i++)
   {
      bool seen = false;
      for(int j = 0; j < n; j++) if(s[j] == p[i].sig) { seen = true; break; }
      if(!seen) { ArrayResize(s, n + 1); s[n] = p[i].sig; n++; }
   }
   return n;
}

bool AllBE(const Pos &p[])
{
   for(int i = 0; i < ArraySize(p); i++)
      if(p[i].sl <= 0 || p[i].d * (p[i].sl - p[i].entry) < -_Point * 0.5) return false;
   return true;
}

bool CanAdd(const Book &b, const Pos &p[], int d, double e, double rk)
{
   if(SigCount(p) >= b.maxpos || !AllBE(p)) return false;
   int f = -1;
   for(int i = 0; i < ArraySize(p); i++)
      if(f < 0 || p[i].sig < p[f].sig || (p[i].sig == p[f].sig && p[i].t < p[f].t)) f = i;
   if(f < 0) return true;
   // lệnh nhồi an toàn: cùng chiều tín hiệu đầu, SL không vượt qua giá vào tín hiệu đầu
   return d == p[f].d && d * ((e - d * rk) - p[f].entry) >= -_Point * 0.5;
}

//---------------------------------------------------------------- dời SL: hoà vốn ở 1R, kéo SL từ 4R/5R
void Manage(const Book &b, const Pos &p[])
{
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID), ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   if(bid <= 0 || ask <= 0) return;
   double stops = StopsDist();
   for(int i = 0; i < ArraySize(p); i++)
   {
      Pos x = p[i];
      if(x.risk <= 0) continue;
      double now = x.d == 1 ? bid : ask;
      string km = "M_" + (string)x.id;
      double best = GVget(km, x.entry);
      datetime from = (datetime)((long)x.t - (long)x.t % 60 + 60);   // các nến M1 sau phút vào lệnh
      if(TimeCurrent() > from)
      {
         double arr[];
         if(x.d == 1) { if(CopyHigh(_Symbol, PERIOD_M1, from, TimeCurrent(), arr) > 0) best = MathMax(best, arr[ArrayMaximum(arr)]); }
         else         { if(CopyLow(_Symbol, PERIOD_M1, from, TimeCurrent(), arr) > 0)  best = MathMin(best, arr[ArrayMinimum(arr)]); }
      }
      best = x.d == 1 ? MathMax(best, now) : MathMin(best, now);
      GVset(km, best);
      double mx  = x.d * (best - x.entry) / x.risk;
      double nsl = x.sl;
      if(mx >= BE_R && x.d * (x.entry - nsl) > 0) nsl = x.entry;
      if(mx >= b.trail)
      {
         double t = x.entry + x.d * (mx - TRAIL_GAP) * x.risk;
         if(x.d * (t - nsl) > 0) nsl = t;
      }
      nsl = NormalizeDouble(nsl, _Digits);
      if(x.d * (nsl - x.sl) < _Point * 10) continue;   // không cải thiện đáng kể (dưới 10 point)
      if(x.d * (now - nsl) <= 0)
      {  // giá đã đi qua mức SL mới: đóng luôn như khi chạm SL
         if(trade.PositionClose(x.ticket, InpSlipPts) && Done())
            Say(StringFormat("%s: đóng lệnh %s #%I64u ở %s vì giá đã chạm mức SL mới %s.", b.tag, x.d == 1 ? "MUA" : "BÁN", x.ticket, Px(now), Px(nsl)));
         continue;
      }
      if(x.d * (now - nsl) <= stops) continue;   // quá sát giá, chờ tick sau
      bool wasLoss = x.d * (x.sl - x.entry) < -_Point * 0.5;
      bool wasBE   = !wasLoss && x.d * (x.sl - x.entry) <= _Point * 0.5;
      if(trade.PositionModify(x.ticket, nsl, x.tp) && Done())
      {
         if(wasLoss)
            Say(StringFormat("%s: lệnh %s từ %s đạt 1R, đã dời SL về hoà vốn %s.", b.tag, x.d == 1 ? "MUA" : "BÁN", Px(x.entry), Px(nsl)));
         else if(wasBE && x.tp == 0)
            Say(StringFormat("%s: lệnh 2 %s từ %s đạt %.0fR, bắt đầu kéo SL (%s).", b.tag, x.d == 1 ? "MUA" : "BÁN", Px(x.entry), b.trail, Px(nsl)));
         else
            Print(b.tag, ": kéo SL lệnh #", x.ticket, " lên ", Px(nsl));
      }
      else
         Print(b.tag, ": không dời được SL #", x.ticket, " (", trade.ResultRetcode(), " ", trade.ResultRetcodeDescription(), ")");
   }
}

//---------------------------------------------------------------- vào 2 lệnh (thị trường hoặc LIMIT)
bool Open2(const Book &b, int d, bool limit, double price, double sl, double rk, double sig)
{
   price = NormalizeDouble(price, _Digits);
   sl    = NormalizeDouble(sl, _Digits);
   double tp  = NormalizeDouble(price + d * TP1_R * rk, _Digits);
   double lot = Lot();
   int modes = (int)SymbolInfoInteger(_Symbol, SYMBOL_EXPIRATION_MODE);
   ENUM_ORDER_TYPE_TIME tt = (modes & SYMBOL_EXPIRATION_GTC) != 0 ? ORDER_TIME_GTC : ORDER_TIME_DAY;
   bool ok = true;
   for(int k = 0; k < 2; k++)
   {
      double t = k == 0 ? tp : 0;   // lệnh 1 chốt 1:2,5; lệnh 2 không chốt cố định
      string c = b.cmt + (k == 0 ? " L1" : " L2");
      bool sent;
      if(limit) sent = d == 1 ? trade.BuyLimit(lot, price, _Symbol, sl, t, tt, 0, c) : trade.SellLimit(lot, price, _Symbol, sl, t, tt, 0, c);
      else      sent = d == 1 ? trade.Buy(lot, _Symbol, 0, sl, t, c)                  : trade.Sell(lot, _Symbol, 0, sl, t, c);
      if(!sent || !Done())
      {
         Print(b.tag, ": lỗi đặt lệnh ", k + 1, " (", trade.ResultRetcode(), " ", trade.ResultRetcodeDescription(), ")");
         ok = false;
         continue;
      }
      ulong id = trade.ResultOrder();   // với tài khoản Hedging, mã lệnh = mã vị thế sau khi khớp
      GVset("S_" + (string)id, sig);
      GVset("R_" + (string)id, rk);
   }
   return ok;
}

//---------------------------------------------------------------- lệnh chờ
string PK(const Book &b, string f) { return "P" + (string)b.magic + "_" + f; }
bool   HasPend(const Book &b)      { return GVhas(PK(b, "d")); }

int CountOrders(const Book &b)
{
   int n = 0;
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      ulong t = OrderGetTicket(i);
      if(t != 0 && OrderGetString(ORDER_SYMBOL) == _Symbol && OrderGetInteger(ORDER_MAGIC) == b.magic) n++;
   }
   return n;
}

void DelOrders(const Book &b)
{
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      ulong t = OrderGetTicket(i);
      if(t != 0 && OrderGetString(ORDER_SYMBOL) == _Symbol && OrderGetInteger(ORDER_MAGIC) == b.magic)
         trade.OrderDelete(t);
   }
}

void ClearPend(const Book &b)
{
   DelOrders(b);
   string f[] = {"d", "lim", "sl", "rk", "exp", "sig"};
   for(int i = 0; i < ArraySize(f); i++) GVdel(PK(b, f[i]));
}

void DoPending(const Book &b, const Pos &p[])
{
   if(!HasPend(b)) return;
   int      d   = (int)GVget(PK(b, "d"));
   double   lim = GVget(PK(b, "lim")), sl = GVget(PK(b, "sl")), rk = GVget(PK(b, "rk")), sig = GVget(PK(b, "sig"));
   datetime exp = (datetime)GVget(PK(b, "exp"));
   string   side = d == 1 ? "MUA" : "BÁN";
   bool filled = false;
   for(int i = 0; i < ArraySize(p); i++) if(p[i].sig == sig) filled = true;
   int no = CountOrders(b);
   if(filled)
   {
      if(no == 0) { ClearPend(b); Say(StringFormat("%s: lệnh chờ %s LIMIT %s đã khớp (SL %s).", b.tag, side, Px(lim), Px(sl))); }
      else if(TimeCurrent() >= exp) ClearPend(b);
      return;
   }
   if(TimeCurrent() >= exp)
   {
      ClearPend(b);
      Say(StringFormat("%s: lệnh chờ %s LIMIT %s hết hạn 3 giờ chưa khớp, đã huỷ.", b.tag, side, Px(lim)));
      return;
   }
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID), ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   if(bid <= 0 || ask <= 0) return;
   bool touched = d == 1 ? ask <= lim : bid >= lim;
   if(!CanAdd(b, p, d, lim, rk))
   {  // chưa đủ điều kiện nhồi: rút lệnh khỏi sàn; nếu giá tới mức chờ lúc này thì bỏ hẳn (giống engine)
      if(no > 0) DelOrders(b);
      if(touched)
      {
         ClearPend(b);
         Say(StringFormat("%s: giá tới lệnh chờ %s %s nhưng chưa đủ điều kiện nhồi, đã huỷ.", b.tag, side, Px(lim)));
      }
      return;
   }
   if(no > 0) return;   // lệnh đang nằm trên sàn
   if(touched)
   {  // giá đã ở mức chờ mà chưa có lệnh trên sàn: vào thị trường với cùng mức SL
      double e = d == 1 ? ask : bid;
      if(d * (e - sl) <= StopsDist()) { ClearPend(b); Say(b.tag + ": giá đã chạm mức SL của lệnh chờ, huỷ."); return; }
      if(Open2(b, d, false, e, sl, MathAbs(e - sl), sig))
         Say(StringFormat("%s: vào %s 2 lệnh ở %s (từ lệnh chờ), SL %s.", b.tag, side, Px(e), Px(sl)));
      ClearPend(b);
   }
   else
      Open2(b, d, true, lim, sl, rk, sig);
}

//---------------------------------------------------------------- nến mới
void NewBar(const Book &b, const Pos &p[])
{
   datetime t1 = iTime(_Symbol, b.tf, 1), t0 = iTime(_Symbol, b.tf, 0);
   if(t1 == 0 || t0 == 0) return;
   string kl = "LB" + (string)b.magic;
   if((datetime)GVget(kl, 0) == t1) return;
   if(TimeCurrent() - t0 > 600) { GVset(kl, (double)t1); return; }   // bật EA giữa nến: không vào trễ quá 10 phút
   int dir; double close, rk, cap; datetime ts;
   if(!Signal(b, dir, close, rk, cap, ts)) return;   // thiếu dữ liệu: thử lại tick sau
   GVset(kl, (double)t1);
   if(dir == 0) return;
   string side = dir == 1 ? "MUA" : "BÁN";
   if(HasPend(b)) { Print(b.tag, ": có tín hiệu ", side, " nhưng đang có lệnh chờ, bỏ qua."); return; }
   if(SigCount(p) >= b.maxpos || !AllBE(p)) { Print(b.tag, ": có tín hiệu ", side, " nhưng chưa đủ điều kiện nhồi, bỏ qua."); return; }
   if(rk <= cap)
   {
      double e = dir == 1 ? SymbolInfoDouble(_Symbol, SYMBOL_ASK) : SymbolInfoDouble(_Symbol, SYMBOL_BID);
      if(!CanAdd(b, p, dir, e, rk)) { Print(b.tag, ": có tín hiệu ", side, " nhưng SL lệnh nhồi vượt giá vào lệnh đầu, bỏ qua."); return; }
      if(Open2(b, dir, false, e, e - dir * rk, rk, (double)ts))
         Say(StringFormat("%s: vào %s 2 lệnh ở %s, SL %s (%.1f giá), lệnh 1 chốt %s, lệnh 2 kéo SL từ %.0fR.",
                          b.tag, side, Px(e), Px(e - dir * rk), rk, Px(e + dir * TP1_R * rk), b.trail));
   }
   else
   {
      double slp = close - dir * rk, lim = slp + dir * cap;
      datetime exp = ts + PeriodSeconds(b.tf) + WAIT_H * 3600;
      GVset(PK(b, "lim"), lim);
      GVset(PK(b, "sl"), slp);
      GVset(PK(b, "rk"), cap);
      GVset(PK(b, "exp"), (double)exp);
      GVset(PK(b, "sig"), (double)ts);
      GVset(PK(b, "d"), dir);
      Say(StringFormat("%s: tín hiệu %s, SL cần %.1f giá > trần %.1f nên đặt lệnh chờ %s LIMIT %s, SL %s, hiệu lực 3 giờ.",
                       b.tag, side, rk, cap, side, Px(lim), Px(slp)));
      DoPending(b, p);
   }
}

//---------------------------------------------------------------- vòng chính
void Work(int k)
{
   if(!B[k].on) return;
   Pos p[];
   Collect(B[k], p);
   Manage(B[k], p);
   Collect(B[k], p);
   DoPending(B[k], p);
   Collect(B[k], p);
   NewBar(B[k], p);
}

void Status()
{
   string s = "Nhịp Vàng EA";
   if(!TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) || !MQLInfoInteger(MQL_TRADE_ALLOWED))
      s += "  |  CHƯA BẬT Algo Trading: EA chưa thể vào lệnh!";
   for(int k = 0; k < 2; k++)
   {
      if(!B[k].on) { s += "\n" + B[k].tag + ": tắt"; continue; }
      Pos p[];
      Collect(B[k], p);
      s += StringFormat("\n%s: %d tín hiệu đang giữ (tối đa %d)%s", B[k].tag, SigCount(p), B[k].maxpos,
                        HasPend(B[k]) ? ", có lệnh chờ" : "");
   }
   Comment(s);
}

int OnInit()
{
   if((ENUM_ACCOUNT_MARGIN_MODE)AccountInfoInteger(ACCOUNT_MARGIN_MODE) != ACCOUNT_MARGIN_MODE_RETAIL_HEDGING)
   {
      Alert("Nhịp Vàng EA cần tài khoản kiểu Hedging (giữ nhiều lệnh cùng lúc). Tài khoản này là Netting nên EA dừng.");
      return INIT_FAILED;
   }
   string sym = _Symbol;
   StringToUpper(sym);
   if(StringFind(sym, "XAU") < 0 && StringFind(sym, "GOLD") < 0)
      Alert("Nhịp Vàng EA được viết cho vàng XAUUSD, nhưng biểu đồ đang là ", _Symbol, ".");

   B[0].on = InpSys2; B[0].magic = InpMagic2; B[0].tf = PERIOD_H1;  B[0].look = 20; B[0].maxpos = 3; B[0].trail = 4.0;
   B[0].h1f = false;  B[0].flat = false;      B[0].dmin = 0;        B[0].shift = 0;  B[0].tag = "Hệ 2"; B[0].cmt = "NV H2";
   B[1].on = InpSys3; B[1].magic = InpMagic3; B[1].tf = PERIOD_M30; B[1].look = 80; B[1].maxpos = 3; B[1].trail = 5.0;
   B[1].h1f = true;   B[1].flat = true;       B[1].dmin = 1.0;      B[1].shift = 29 * 60; B[1].tag = "Hệ 3 · M30"; B[1].cmt = "NV H3";

   trade.SetDeviationInPoints(InpSlipPts);
   trade.SetTypeFillingBySymbol(_Symbol);
   EventSetTimer(5);
   Print("Nhịp Vàng EA bắt đầu trên ", _Symbol, ", lot ", DoubleToString(Lot(), 2), " mỗi lệnh.");
   Status();
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   EventKillTimer();
   Comment("");
}

void OnTick()
{
   Work(0);
   Work(1);
   Status();
}

void OnTimer()
{
   Work(0);
   Work(1);
   Status();
}
//+------------------------------------------------------------------+
