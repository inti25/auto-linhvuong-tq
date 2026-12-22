# Commands

## Chạy `python LinhVuongWeb.py`

### 1. Nền tảng Deploy (Render, Railway, Coolify, Dokploy...)

**Có đủ 3 ô (Install / Build / Start):**

- **Install Command:**
  ```bash
  python3 -m venv .venv && .venv/bin/pip install --upgrade pip && .venv/bin/pip install -e ".[web]"
  ```
- **Build Command:** *(không cần bước compile frontend; nếu nền tảng bắt buộc nhập thì dùng lệnh kiểm tra nhanh)*
  ```bash
  .venv/bin/python -c "import linhvuong.web.server; print('Ready')"
  ```
- **Start Command:**
  ```bash
  .venv/bin/python LinhVuongWeb.py --host 0.0.0.0 --port "${PORT:-8000}"
  ```

**Chỉ có 2 ô (Build / Start — như Render):**

- **Build Command:**
  ```bash
  python3 -m venv .venv && .venv/bin/pip install --upgrade pip && .venv/bin/pip install -e ".[web]"
  ```
- **Start Command:**
  ```bash
  .venv/bin/python LinhVuongWeb.py --host 0.0.0.0 --port "${PORT:-8000}"
  ```

**Biến môi trường nên cấu hình:**
- `LINHVUONG_WEB_USERNAME=admin`
- `LINHVUONG_WEB_PASSWORD=<mat_khau_manh>` *(bắt buộc nên đặt vì khi bind `0.0.0.0`, hệ thống luôn bật xác thực Web Admin)*
- `LINHVUONG_DATA_DIR=/data` *(nếu mount persistent volume/disk để giữ `gui_settings.json`, `auto_profile_*.json`, `vault.enc`, `logs/`)*
- `LINHVUONG_VAULT_KEY=<chuoi_bi_mat>` *(tùy chọn, cho phép tự đăng nhập lại & tiếp tục tác vụ sau restart)*
- Lưu ý: `linhvuong/web/server.py` đọc `LINHVUONG_WEB_PORT` chứ không tự đọc `PORT`, nên truyền `--port "${PORT:-8000}"` ở Start Command để tương thích cổng động.

### 2. Chạy trực tiếp trên Terminal

**Ubuntu / Linux / macOS:**
```bash
# Install
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[web]"

# Start
python LinhVuongWeb.py --host 0.0.0.0 --port 8080
```

**Windows (PowerShell):**
```powershell
# Install
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -e ".[web]"

# Start
python LinhVuongWeb.py --host 127.0.0.1 --port 8000
```

## Build PyInstaller (`LinhVuong.py`)

```bash
python -m PyInstaller --clean --onefile --windowed --name LinhVuong --icon linhvuong.ico --add-data "linhvuong.ico;." --add-data "linhvuong.png;." --add-data "linhvuong_menu.png;." --add-data "qrcode.png;." --exclude-module PIL --exclude-module Pillow --exclude-module numpy --collect-all linhvuong LinhVuong.py
```