//+------------------------------------------------------------------+
//| VangGop2He.mq5                                                   |
//| Bot vàng gộp 2 hệ cho vốn nhỏ: RSI(2) M30 + phá 10 nến H1.        |
//| Gắn vào biểu đồ XAUUSD khung M30. Mỗi lệnh 0,01 lot.              |
//|                                                                  |
//| Hệ A · RSI(2) M30: MUA khi D tăng (EMA20 D > EMA50 D, ngày đã     |
//|   đóng), giá M30 > EMA200 M30, RSI(2) < 10. BÁN ngược lại.        |
//|   SL = 2 ATR(14) M30 (4–20 giá), TP 1:1,5, tới 1R dời SL về giá    |
//|   vào, thoát khi RSI(2) > 60 (BÁN: < 40) hoặc sau 24 nến M30.      |
//| Hệ B · phá 10 nến H1: nến H1 đóng trên đỉnh 10 nến H1 trước, H4    |
//|   tăng (giá > EMA50 > EMA200 của H4 đã đóng), D tăng: MUA. BÁN     |
//|   ngược lại. SL = 2,5 ATR(14) H1. SL > 20 giá: lệnh chờ LIMIT cách |
//|   SL 20 giá, hiệu lực 3 giờ, huỷ nếu giá chạm SL trước. Tới 1R dời |
//|   SL về giá vào, từ 4R kéo SL cách mức lãi cao nhất 1,5R.          |
//| Mỗi hệ tối đa 1 lệnh; hai hệ không vào ngược chiều nhau.          |
//| Dừng hẳn (đóng hết, không vào thêm) khi lỗ đạt "vốn giả định".     |
//| Tín hiệu tham khảo, không phải lời khuyên đầu tư. Chạy demo trước. |
//+------------------------------------------------------------------+
#property copyright "Nhịp Cổ Phiếu"
#property version   "1.00"

#include <Trade/Trade.mqh>

input group "Chung"
input double InpLot          = 0.01;   // Khối lượng mỗi lệnh (lot)
input double InpMaxSl        = 20.0;   // SL tối đa (giá)
input double InpCapital      = 500.0;  // Vốn giả định (USD): lỗ tới mức này thì bot dừng hẳn
input long   InpMagicA       = 26120301; // Magic Hệ A
input long   InpMagicB       = 26120302; // Magic Hệ B
input group "Hệ A · RSI(2) M30"
input bool   InpUseA         = true;   // Bật Hệ A
input int    InpRsiLen       = 2;      // Độ dài RSI
input double InpRsiIn        = 10.0;   // MUA khi RSI < (BÁN khi > 100 − số này)
input double InpRsiOut       = 60.0;   // Thoát MUA khi RSI > (thoát BÁN khi < 100 − số này)
input double InpAAtrK        = 2.0;    // SL (số ATR M30)
input double InpAMinSl       = 4.0;    // SL tối thiểu (giá)
input double InpATpR         = 1.5;    // Chốt lời (R)
input int    InpAMaxBars     = 24;     // Thoát sau tối đa (số nến M30)
input group "Hệ B · phá 10 nến H1"
input bool   InpUseB         = true;   // Bật Hệ B
input int    InpBLook        = 10;     // Số nến H1 tìm đỉnh/đáy
input double InpBAtrK        = 2.5;    // SL (số ATR H1)
input double InpBTrailAt     = 4.0;    // Bắt đầu kéo SL khi đạt (R)
input double InpBGap         = 1.5;    // Kéo SL cách mức lãi cao nhất (R)
input int    InpBWaitHours   = 3;      // Lệnh chờ hiệu lực (giờ)

CTrade trade;
int hRsi, hEma200, hAtrM30, hAtrH1, hD20, hD50, hH4e50, hH4e200;
datetime lastM30 = 0, lastH1 = 0;
const double BE_R = 1.0;
string GV_START;

//+------------------------------------------------------------------+
double Buf(int handle, int shift)
  {
   double v[1];
   if(CopyBuffer(handle, 0, shift, 1, v) != 1) return EMPTY_VALUE;
   return v[0];
  }

int OnInit()
  {
   if(_Period != PERIOD_M30)
     {
      Alert("VangGop2He: hãy gắn bot vào biểu đồ XAUUSD khung M30.");
      return INIT_PARAMETERS_INCORRECT;
     }
   hRsi    = iRSI(_Symbol, PERIOD_M30, InpRsiLen, PRICE_CLOSE);
   hEma200 = iMA(_Symbol, PERIOD_M30, 200, 0, MODE_EMA, PRICE_CLOSE);
   hAtrM30 = iATR(_Symbol, PERIOD_M30, 14);
   hAtrH1  = iATR(_Symbol, PERIOD_H1, 14);
   hD20    = iMA(_Symbol, PERIOD_D1, 20, 0, MODE_EMA, PRICE_CLOSE);
   hD50    = iMA(_Symbol, PERIOD_D1, 50, 0, MODE_EMA, PRICE_CLOSE);
   hH4e50  = iMA(_Symbol, PERIOD_H4, 50, 0, MODE_EMA, PRICE_CLOSE);
   hH4e200 = iMA(_Symbol, PERIOD_H4, 200, 0, MODE_EMA, PRICE_CLOSE);
   if(hRsi == INVALID_HANDLE || hEma200 == INVALID_HANDLE || hAtrM30 == INVALID_HANDLE || hAtrH1 == INVALID_HANDLE ||
      hD20 == INVALID_HANDLE || hD50 == INVALID_HANDLE || hH4e50 == INVALID_HANDLE || hH4e200 == INVALID_HANDLE)
      return INIT_FAILED;
   trade.SetTypeFillingBySymbol(_Symbol);
   trade.SetDeviationInPoints(50);
   // Ghi nhớ số dư lúc bắt đầu để tính mức lỗ so với vốn giả định
   GV_START = "VangGop2He_start_" + IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)) + "_" + _Symbol;
   if(!GlobalVariableCheck(GV_START))
      GlobalVariableSet(GV_START, AccountInfoDouble(ACCOUNT_BALANCE));
   // không vào lệnh theo tín hiệu cũ ngay lúc vừa gắn bot
   lastM30 = iTime(_Symbol, PERIOD_M30, 0);
   lastH1  = iTime(_Symbol, PERIOD_H1, 0);
   PrintFormat("VangGop2He bắt đầu. Số dư gốc %.2f, dừng khi vốn sụt %.2f USD", GlobalVariableGet(GV_START), InpCapital);
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   IndicatorRelease(hRsi); IndicatorRelease(hEma200); IndicatorRelease(hAtrM30); IndicatorRelease(hAtrH1);
   IndicatorRelease(hD20); IndicatorRelease(hD50); IndicatorRelease(hH4e50); IndicatorRelease(hH4e200);
  }

//+------------------------------------------------------------------+
//| Tiện ích lệnh                                                     |
//+------------------------------------------------------------------+
// Chiều lệnh đang mở của magic (1 MUA, -1 BÁN, 0 không có) và ticket
int OpenPos(long magic, ulong &ticket)
  {
   ticket = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong t = PositionGetTicket(i);
      if(t == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol || PositionGetInteger(POSITION_MAGIC) != magic) continue;
      ticket = t;
      return PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY ? 1 : -1;
     }
   return 0;
  }

// Lệnh chờ của magic: trả chiều và ticket
int PendingOrder(long magic, ulong &ticket)
  {
   ticket = 0;
   for(int i = OrdersTotal() - 1; i >= 0; i--)
     {
      ulong t = OrderGetTicket(i);
      if(t == 0) continue;
      if(OrderGetString(ORDER_SYMBOL) != _Symbol || OrderGetInteger(ORDER_MAGIC) != magic) continue;
      ticket = t;
      ENUM_ORDER_TYPE ty = (ENUM_ORDER_TYPE)OrderGetInteger(ORDER_TYPE);
      return (ty == ORDER_TYPE_BUY_LIMIT || ty == ORDER_TYPE_BUY_STOP) ? 1 : -1;
     }
   return 0;
  }

// Rủi ro ban đầu (giá) lưu trong comment "A|12.34" / "B|12.34"
double RiskFromComment(string c)
  {
   int p = StringFind(c, "|");
   if(p < 0) return 0;
   return StringToDouble(StringSubstr(c, p + 1));
  }

double Norm(double px) { return NormalizeDouble(px, _Digits); }

bool ModifySl(ulong ticket, double sl)
  {
   if(!PositionSelectByTicket(ticket)) return false;
   double tp = PositionGetDouble(POSITION_TP);
   return trade.PositionModify(ticket, Norm(sl), tp);
  }

// Lãi lớn nhất (theo R) từ lúc mở lệnh, tính bằng giá cao/thấp nhất của khung tf từ lúc vào
double MaxFavR(ENUM_TIMEFRAMES tf, int dir, double entry, double risk, datetime opened, datetime upto)
  {
   MqlRates r[];
   int n = CopyRates(_Symbol, tf, opened, upto, r);
   if(n <= 0 || risk <= 0) return 0;
   double best = 0;
   for(int i = 0; i < n; i++)
     {
      if(r[i].time + PeriodSeconds(tf) > upto) continue;   // chỉ dùng nến đã đóng
      double fav = dir * ((dir == 1 ? r[i].high : r[i].low) - entry) / risk;
      if(fav > best) best = fav;
     }
   return best;
  }

//+------------------------------------------------------------------+
//| Bảo vệ vốn                                                        |
//+------------------------------------------------------------------+
bool Stopped()
  {
   double start = GlobalVariableGet(GV_START);
   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   if(start - eq < InpCapital) return false;
   // Lỗ đã bằng vốn giả định: đóng hết, huỷ lệnh chờ, không vào thêm
   ulong t;
   if(OpenPos(InpMagicA, t) != 0) trade.PositionClose(t);
   if(OpenPos(InpMagicB, t) != 0) trade.PositionClose(t);
   if(PendingOrder(InpMagicB, t) != 0) trade.OrderDelete(t);
   static bool told = false;
   if(!told)
     {
      Alert(StringFormat("VangGop2He: lỗ %.2f USD đã bằng vốn giả định %.2f USD. Bot dừng.", start - eq, InpCapital));
      told = true;
     }
   return true;
  }

//+------------------------------------------------------------------+
//| Xu hướng khung lớn (nến đã đóng)                                  |
//+------------------------------------------------------------------+
int DTrend()
  {
   double a = Buf(hD20, 1), b = Buf(hD50, 1);
   if(a == EMPTY_VALUE || b == EMPTY_VALUE) return 0;
   return a > b ? 1 : -1;
  }

int H4Trend()
  {
   double c = iClose(_Symbol, PERIOD_H4, 1), e50 = Buf(hH4e50, 1), e200 = Buf(hH4e200, 1);
   if(c == 0 || e50 == EMPTY_VALUE || e200 == EMPTY_VALUE) return 0;
   if(c > e50 && e50 > e200) return 1;
   if(c < e50 && e50 < e200) return -1;
   return 0;
  }

//+------------------------------------------------------------------+
//| Hệ A: chạy mỗi khi nến M30 đóng                                   |
//+------------------------------------------------------------------+
void SystemA(int dTr)
  {
   ulong tk;
   int dir = OpenPos(InpMagicA, tk);
   double rs = Buf(hRsi, 1);
   if(rs == EMPTY_VALUE) return;
   datetime now = iTime(_Symbol, PERIOD_M30, 0);   // giờ mở nến hiện tại = giờ đóng nến vừa xong

   if(dir != 0 && PositionSelectByTicket(tk))
     {
      double entry = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl = PositionGetDouble(POSITION_SL);
      double risk = RiskFromComment(PositionGetString(POSITION_COMMENT));
      datetime opened = (datetime)PositionGetInteger(POSITION_TIME);
      int bars = (int)((now - opened) / PeriodSeconds(PERIOD_M30));
      bool rsiExit = dir == 1 ? rs > InpRsiOut : rs < 100 - InpRsiOut;
      if(rsiExit || bars >= InpAMaxBars)
        {
         trade.PositionClose(tk);
         PrintFormat("Hệ A: đóng lệnh %s (%s)", dir == 1 ? "MUA" : "BÁN", rsiExit ? "RSI đã hồi" : "hết 12 giờ");
         return;
        }
      if(risk > 0 && dir * (entry - sl) > 0 && MaxFavR(PERIOD_M30, dir, entry, risk, opened, now) >= BE_R)
        {
         if(ModifySl(tk, entry)) PrintFormat("Hệ A: đạt 1R, dời SL về giá vào %.2f", entry);
        }
      return;
     }

   if(!InpUseA) return;
   double c = iClose(_Symbol, PERIOD_M30, 1), e200 = Buf(hEma200, 1), atr = Buf(hAtrM30, 1);
   if(c == 0 || e200 == EMPTY_VALUE || atr == EMPTY_VALUE) return;
   int sig = 0;
   if(dTr == 1 && c > e200 && rs < InpRsiIn) sig = 1;
   if(dTr == -1 && c < e200 && rs > 100 - InpRsiIn) sig = -1;
   if(sig == 0) return;
   ulong tb;
   int bDir = OpenPos(InpMagicB, tb);
   if(bDir != 0 && bDir != sig) return;            // không vào ngược chiều lệnh Hệ B
   double rk = MathMin(MathMax(InpAAtrK * atr, InpAMinSl), InpMaxSl);
   double px = sig == 1 ? SymbolInfoDouble(_Symbol, SYMBOL_ASK) : SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double sl = Norm(px - sig * rk), tp = Norm(px + sig * InpATpR * rk);
   string cm = StringFormat("A|%.2f", rk);
   trade.SetExpertMagicNumber(InpMagicA);
   bool ok = sig == 1 ? trade.Buy(InpLot, _Symbol, 0, sl, tp, cm) : trade.Sell(InpLot, _Symbol, 0, sl, tp, cm);
   if(ok) PrintFormat("Hệ A: %s %.2f lot tại %.2f | SL %.2f | TP %.2f | RSI %.1f", sig == 1 ? "MUA" : "BÁN", InpLot, px, sl, tp, rs);
   else   PrintFormat("Hệ A: lỗi vào lệnh %d %s", trade.ResultRetcode(), trade.ResultRetcodeDescription());
  }

//+------------------------------------------------------------------+
//| Hệ B: chạy mỗi khi nến H1 đóng                                    |
//+------------------------------------------------------------------+
void SystemB(int dTr)
  {
   ulong tk;
   int dir = OpenPos(InpMagicB, tk);
   datetime now = iTime(_Symbol, PERIOD_H1, 0);

   if(dir != 0 && PositionSelectByTicket(tk))
     {
      double entry = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl = PositionGetDouble(POSITION_SL);
      double risk = RiskFromComment(PositionGetString(POSITION_COMMENT));
      datetime opened = (datetime)PositionGetInteger(POSITION_TIME);
      if(risk <= 0) return;
      double mx = MaxFavR(PERIOD_H1, dir, entry, risk, opened, now);
      double nsl = sl;
      if(mx >= BE_R && dir * (entry - nsl) > 0) nsl = entry;
      if(mx >= InpBTrailAt)
        {
         double t = entry + dir * (mx - InpBGap) * risk;
         if(dir * (t - nsl) > 0) nsl = t;
        }
      if(MathAbs(nsl - sl) > _Point && ModifySl(tk, nsl))
         PrintFormat("Hệ B: dời SL tới %.2f (lãi cao nhất %.1fR)", nsl, mx);
      return;
     }

   ulong po;
   if(!InpUseB || PendingOrder(InpMagicB, po) != 0) return;
   double hc = iClose(_Symbol, PERIOD_H1, 1);
   int hiIdx = iHighest(_Symbol, PERIOD_H1, MODE_HIGH, InpBLook, 2);
   int loIdx = iLowest(_Symbol, PERIOD_H1, MODE_LOW, InpBLook, 2);
   double atr = Buf(hAtrH1, 1);
   if(hc == 0 || hiIdx < 0 || loIdx < 0 || atr == EMPTY_VALUE) return;
   double hi = iHigh(_Symbol, PERIOD_H1, hiIdx), lo = iLow(_Symbol, PERIOD_H1, loIdx);
   int h4 = H4Trend();
   int sig = 0;
   if(hc > hi && h4 == 1 && dTr == 1) sig = 1;
   if(hc < lo && h4 == -1 && dTr == -1) sig = -1;
   if(sig == 0) return;
   ulong ta;
   int aDir = OpenPos(InpMagicA, ta);
   if(aDir != 0 && aDir != sig) return;            // không vào ngược chiều lệnh Hệ A
   double rk = InpBAtrK * atr;
   double slp = hc - sig * rk;
   trade.SetExpertMagicNumber(InpMagicB);
   if(rk <= InpMaxSl)
     {
      double px = sig == 1 ? SymbolInfoDouble(_Symbol, SYMBOL_ASK) : SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double sl = Norm(px - sig * rk);
      string cm = StringFormat("B|%.2f", rk);
      bool ok = sig == 1 ? trade.Buy(InpLot, _Symbol, 0, sl, 0, cm) : trade.Sell(InpLot, _Symbol, 0, sl, 0, cm);
      if(ok) PrintFormat("Hệ B: %s %.2f lot tại %.2f | SL %.2f (−%.2f) | không TP, kéo SL từ %.0fR", sig == 1 ? "MUA" : "BÁN", InpLot, px, sl, rk, InpBTrailAt);
      else   PrintFormat("Hệ B: lỗi vào lệnh %d %s", trade.ResultRetcode(), trade.ResultRetcodeDescription());
     }
   else
     {
      double lim = Norm(slp + sig * InpMaxSl);
      double px = sig == 1 ? SymbolInfoDouble(_Symbol, SYMBOL_ASK) : SymbolInfoDouble(_Symbol, SYMBOL_BID);
      if(sig * (px - lim) <= 0) return;           // giá đã ở dưới (trên) mức limit: bỏ qua
      // hết hạn theo giờ nếu sàn hỗ trợ, nếu không thì để GTC và bot tự huỷ khi quá hạn
      bool canExp = (SymbolInfoInteger(_Symbol, SYMBOL_EXPIRATION_MODE) & SYMBOL_EXPIRATION_SPECIFIED) != 0;
      ENUM_ORDER_TYPE_TIME tt = canExp ? ORDER_TIME_SPECIFIED : ORDER_TIME_GTC;
      datetime exp = canExp ? TimeCurrent() + InpBWaitHours * 3600 : 0;
      string cm = StringFormat("B|%.2f", InpMaxSl);
      bool ok = sig == 1 ? trade.BuyLimit(InpLot, lim, _Symbol, Norm(slp), 0, tt, exp, cm)
                         : trade.SellLimit(InpLot, lim, _Symbol, Norm(slp), 0, tt, exp, cm);
      if(ok) PrintFormat("Hệ B: LỆNH CHỜ %s LIMIT %.2f | SL %.2f (−%.0f) | huỷ sau %d giờ hoặc khi giá chạm SL", sig == 1 ? "MUA" : "BÁN", lim, slp, InpMaxSl, InpBWaitHours);
      else   PrintFormat("Hệ B: lỗi đặt lệnh chờ %d %s", trade.ResultRetcode(), trade.ResultRetcodeDescription());
     }
  }

// Huỷ lệnh chờ Hệ B khi giá chạm mức SL trước khi khớp (kiểm tra mỗi tick)
void CheckPending()
  {
   ulong po;
   int d = PendingOrder(InpMagicB, po);
   if(d == 0 || !OrderSelect(po)) return;
   double sl = OrderGetDouble(ORDER_SL);
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID), ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   if((d == 1 && bid <= sl) || (d == -1 && ask >= sl))
     {
      trade.OrderDelete(po);
      Print("Hệ B: huỷ lệnh chờ vì giá chạm mức SL trước khi khớp");
      return;
     }
   // Sàn không hỗ trợ hết hạn theo giờ: tự huỷ khi quá hạn
   datetime exp = (datetime)OrderGetInteger(ORDER_TIME_EXPIRATION);
   datetime setup = (datetime)OrderGetInteger(ORDER_TIME_SETUP);
   if((exp == 0 && TimeCurrent() - setup >= InpBWaitHours * 3600) || (exp > 0 && TimeCurrent() >= exp))
      trade.OrderDelete(po);
  }

//+------------------------------------------------------------------+
void OnTick()
  {
   if(Stopped()) return;
   CheckPending();
   datetime m30 = iTime(_Symbol, PERIOD_M30, 0);
   if(m30 == lastM30) return;                     // chỉ tính khi có nến M30 mới (nến trước đã đóng)
   lastM30 = m30;
   int dTr = DTrend();
   datetime h1 = iTime(_Symbol, PERIOD_H1, 0);
   if(h1 != lastH1)
     {
      lastH1 = h1;
      SystemB(dTr);                               // Hệ B trước để Hệ A biết chiều lệnh B
     }
   SystemA(dTr);
  }
//+------------------------------------------------------------------+
