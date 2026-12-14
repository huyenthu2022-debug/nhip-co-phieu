# Nhịp Vàng EA cho MT5: hướng dẫn cài đặt

EA (Expert Advisor) này là "robot" chạy trong MetaTrader 5. Nó tự vào lệnh vàng theo đúng quy tắc của Hệ 2 và Hệ 3, giống hệt bot báo lệnh qua ntfy. Nó cũng tự đặt SL và TP, tự dời SL về hoà vốn khi đạt 1R, và tự kéo SL cho lệnh 2. EA không có cảm xúc: không chốt non, không dời SL ra xa, không bỏ lệnh.

> Đây là công cụ thực thi quy tắc, không phải lời khuyên đầu tư. Kết quả backtest không đảm bảo lợi nhuận tương lai. **Hãy chạy trên tài khoản DEMO ít nhất 2–4 tuần trước khi dùng tiền thật.**

## Mỗi tín hiệu EA làm gì

| Bước | Hệ 2 (H1) | Hệ 3 (M30) |
|---|---|---|
| Tín hiệu | Nến H1 đóng cửa vượt đỉnh/đáy 20 nến, H4 và D cùng chiều | Nến M30 đóng cửa vượt đỉnh/đáy 80 nến; H1 và D cùng chiều; D đủ mạnh; H4 cùng chiều hoặc đi ngang |
| Vào lệnh | 2 lệnh × 0,01 lot | 2 lệnh × 0,01 lot |
| SL | 2,5 ATR. Nếu SL rộng hơn trần (khoảng 25 giá, tối đa 30 giá), đặt lệnh chờ LIMIT để SL đúng bằng trần. Lệnh chờ tự huỷ sau 3 giờ. | Như Hệ 2 |
| Lệnh 1 | Chốt lời ở 1:2,5 | Chốt lời ở 1:2,5 |
| Lệnh 2 | Không chốt cố định. Từ 4R, SL luôn cách mức lãi cao nhất 1,5R | Như Hệ 2, nhưng bắt đầu kéo từ 5R |
| Hoà vốn | Khi đạt 1R, SL cả 2 lệnh dời về giá vào | Như Hệ 2 |
| Nhồi lệnh | Tối đa 3 tín hiệu. Tín hiệu mới chỉ vào khi các tín hiệu đang giữ đã về hoà vốn | Như Hệ 2 |

Lỗ tối đa của 1 tín hiệu là khoảng 2 lệnh × 25–30 giá × 0,01 lot, tức khoảng 50–60$.

## Bước 1. Mở tài khoản MT5 kiểu Hedging

- Tài khoản phải là **Hedging**, tức giữ được nhiều lệnh cùng lúc. Hầu hết sàn forex quốc tế đều mặc định như vậy. Nếu tài khoản là kiểu Netting, EA sẽ báo lỗi và dừng.
- Mở **tài khoản demo** trước. Trong MT5, vào **File → Open an Account**, chọn sàn, rồi chọn Demo.
- Kiểm tra mã vàng của sàn: thường là `XAUUSD`, nhưng có sàn dùng `XAUUSD.m`, `XAUUSDm` hay `GOLD`. EA chạy trên đúng mã của biểu đồ mà bạn gắn nó vào.
- Kiểm tra 0,01 lot vàng = 1 oz, tức giá chạy 1$ thì lời/lỗ 1$. Cách xem: chuột phải mã vàng → **Specification** → Contract size = 100.

## Bước 2. Cài EA

1. Tải file `NhipVang_EA.mq5`.
2. Trong MT5, vào **File → Open Data Folder**. Mở thư mục `MQL5` → `Experts` rồi chép file vào đó.
3. Quay lại MT5. Trong cửa sổ **Navigator** (Ctrl+N), chuột phải **Expert Advisors** → **Refresh**.
4. Nếu EA chưa hiện, nhấp đúp file trong Navigator để mở **MetaEditor**, rồi bấm **Compile** (F7). Phần Errors phải là `0 errors`. Nếu có lỗi, chụp màn hình gửi lại cho Claude.

## Bước 3. Chạy EA

1. Mở biểu đồ vàng (khung nào cũng được, EA tự đọc H1, M30, H4, D).
2. Kéo **NhipVang_EA** từ Navigator thả vào biểu đồ.
3. Trong tab **Common**, tích **Allow Algo Trading**.
4. Trong tab **Inputs**, giữ mặc định: Hệ 2 bật, Hệ 3 bật, lot 0,01. Bấm OK.
5. Trên thanh công cụ, bật nút **Algo Trading** (nút chuyển sang màu xanh).
6. Góc trái trên biểu đồ phải hiện dòng "Nhịp Vàng EA" và số tín hiệu đang giữ. Nếu thấy chữ "CHƯA BẬT Algo Trading", hãy làm lại bước 5.

## Bước 4. Nhận thông báo trên điện thoại (tuỳ chọn)

1. Cài app **MetaTrader 5** trên điện thoại. Vào **Settings → Messages** và chép mã **MetaQuotes ID**.
2. Trên máy tính, vào **Tools → Options → Notifications**. Tích **Enable Push Notifications**, dán MetaQuotes ID, bấm **Test**.

EA sẽ báo khi vào lệnh, đặt hoặc huỷ lệnh chờ, dời SL về hoà vốn và bắt đầu kéo SL. Thông báo ntfy từ bot cũ vẫn chạy song song.

## Bước 5. Chạy 24/7 bằng VPS

EA chỉ chạy khi MT5 đang mở và có mạng. Tắt máy tính là EA ngừng, nhưng lệnh đang mở vẫn còn SL/TP trên sàn. Để chạy liên tục, chọn một trong hai cách:

- **VPS của MetaQuotes (dễ nhất)**: trong Navigator, chuột phải tài khoản → **Register a Virtual Server**. Chọn gói khoảng 10–15$/tháng, rồi bấm **Migrate** để đẩy biểu đồ có EA lên VPS. Sau này mỗi lần đổi cài đặt EA thì Migrate lại.
- **VPS Windows thuê riêng** (Vultr, Contabo, hoặc VPS sàn tặng): cài MT5 lên đó và làm lại bước 2–3.

## Thử trước bằng Strategy Tester (khuyên làm)

1. Vào **View → Strategy Tester** (Ctrl+R) và chọn Expert **NhipVang_EA**.
2. Chọn mã vàng, Model **Every tick based on real ticks**, khoảng thời gian 1–2 năm, Deposit 1000 USD.
3. Bấm Start, rồi xem tab Backtest và Graph. Kết quả có thể khác backtest của web một chút, vì dữ liệu và spread của sàn khác nhau.

## Kỷ luật: đừng can thiệp tay

- **Không sửa SL/TP, không đóng lệnh bằng tay.** EA nhận lệnh của mình qua mã Magic 2602 (Hệ 2) và 2603 (Hệ 3). Sửa tay sẽ phá kỷ luật mà EA được tạo ra để giữ.
- Muốn dừng EA thì tắt nút Algo Trading, hoặc gỡ EA khỏi biểu đồ. Lệnh đang mở vẫn giữ SL/TP hiện tại trên sàn.
- Không chạy 2 bản EA cùng lúc trên cùng tài khoản (ví dụ máy nhà và VPS), vì lệnh sẽ bị nhân đôi.
- Có thể giao dịch tay các mã khác bình thường. EA chỉ quản lý lệnh có đúng mã Magic của nó.

## Khác biệt nhỏ so với bot báo lệnh

- Bot web tính nến H4 và D theo giờ UTC từ dữ liệu PAXG/OANDA. EA dùng nến của sàn, thường theo giờ GMT+2/+3. Vì vậy thỉnh thoảng hai bên lệch nhau một tín hiệu.
- Lệnh vào thị trường khớp theo giá Ask/Bid thật lúc nến mở, nên có spread và trượt giá.
- Nếu EA bật giữa chừng nến, nó chỉ vào tín hiệu của nến vừa đóng khi đang ở trong 10 phút đầu của nến mới, để không vào lệnh quá trễ.
