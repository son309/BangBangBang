# Okarun · MVP

Tank fan-made lấy cảm hứng từ Okarun trong Dandadan, ID `10000901`, ngoại hình
`9901`. Dùng hình SVG/PNG và nhân vật Canvas đơn giản, không cần tải thêm bộ
sprite lớn. Tank nằm trong khu thử tank và tab **Tank** của cửa hàng, giá
**1.000 Bạc**, mua vĩnh viễn LV1. Không tự cấp tank hay thay đổi người chơi cũ.

| Thao tác | Hiệu ứng | Hồi chiêu |
| --- | --- | --- |
| Đánh thường | Cận chiến 180 đơn vị, một mục tiêu theo hướng ngắm | 650 ms ở LV1 |
| E – Bứt tốc | Lao tối đa 340 đơn vị trong 240 ms; gây 150% công vật lý dọc đường; không xuyên tường | 7 giây |
| Space – Ý chí bảo vệ | Lá chắn 18% HP tối đa, tồn tại 4 giây | 12 giây |
| R – Toàn lực | Trong 6 giây tăng 50% tốc độ chạy và 40% tốc độ đánh | 22 giây |

Ở LV1: 1.953 HP, 238 công vật lý, tốc độ 205. Có dữ liệu nâng cấp LV1–6;
công thức dùng nguyên liệu hiện có. Chỉ số là bản cân bằng MVP.

Kỹ năng, sát thương, va chạm, tiền mua, quyền sở hữu và hồi chiêu do server xử
lý. Template mới được ghép trong bộ nhớ từ `server/okarun_templates.json`;
không sửa schema, seed MySQL hay các bản ghi nhân vật hiện có. Mua tank sử
dụng giao dịch và receipt chống gửi lặp của shop hiện tại.

Kiểm tra trên MySQL thử nghiệm riêng, tài khoản có quyền tạo database:

```sh
PYTHONPATH=server:tests BB_TEST_MYSQL_URL=mysql://root@127.0.0.1:13306/ BB_ACCELERATION=python python -m unittest discover -s tests -p test_okarun_mvp.py
node tests/test_okarun_frontend.mjs
```

Sinh lại catalog và ảnh bằng `python tools/build_okarun_catalog.py`, sau khi
cài `tools/requirements-okarun.txt`. Đây là phụ thuộc phát triển; server khi
chạy dùng trực tiếp các file đã được lưu trong Git.
