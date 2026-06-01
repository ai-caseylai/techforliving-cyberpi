# CyberPi MQTT 物聯網通訊系統

> CyberPi ↔ broker.emqx.io ↔ Abu-Cowork AI ↔ Cloudflare 儀表板

---

## 系統架構

```
┌──────────┐    MQTT     ┌────────────────┐    MQTT     ┌──────────────┐
│ CyberPi  │ ←──────→ │ broker.emqx.io │ ←──────→ │  Abu-Cowork  │
│  ESP32   │  :1883     │  (公開免費)      │  :1883     │  AI Agent    │
│ 螢幕+喇叭 │            │                 │            │  MQTT 內建   │
└──────────┘            └───────┬────────┘            └──────────────┘
                                │ WSS :8084
                         ┌──────┴────────┐
                         │  Cloudflare   │
                         │  Worker       │
                         │  儀表板 HTML   │
                         └───────────────┘
```

### Topic 設計

| Topic | 方向 | 說明 |
|-------|------|------|
| `techforliving-cyberpi/{ID}/msg` | → CyberPi | Abu 回覆給 CyberPi |
| `techforliving-cyberpi/{ID}/cmd` | → Abu | CyberPi 發命令給 Abu |
| `techforliving-cyberpi/{ID}/online` | → 儀表板 | 裝置上線通知 (retained) |

- `{ID}` = WiFi MAC 尾 4 碼大寫（如 `344C`），每個 CyberPi 獨一無二
- `msg` 與 `cmd` 分離，避免 AI 回覆自己造成無限迴圈

---

## 使用手冊

### 快速開始（使用者）

#### 1. 部署 CyberPi 韌體

1. 打開 **mBlock 5**，USB 連接 CyberPi
2. 左側「設備」→「+ 添加」→ 選擇 CyberPi →「連接」
3. 切換到 **Python 模式**
4. 貼上 `cyberpi_mqtt_emqx30.py` 完整內容
5. 點 **上傳**

CyberPi 開機後自動：
- 連 WiFi `Casey`（密碼 `aabbccddee`）
- 連 broker.emqx.io
- MAC 尾 4 碼自動註冊為裝置 ID
- 螢幕顯示歷史訊息

#### 2. 啟動 Abu AI

```bash
cd ~/Documents/Myabu/Abu-Cowork
npm run tauri:dev
```

啟動後 Abu 自動連 broker.emqx.io，訂閱所有 CyberPi 的 cmd。

#### 3. 發送訊息

**方法 A：Abu 對話盒**

在 Abu 對話盒輸入：
```
幫我發送你好給 344C
```

Abu AI 會自動使用 `mqtt_publish` 工具發送。

**方法 B：命令列**

```bash
python3 send_344c.py "你的訊息"
```

**方法 C：儀表板網頁**

打開 `https://techforliving-cyberpi.ai-caseylai.workers.dev`

### CyberPi 操作

| 按鈕 | 動作 | LED | 音效 |
|------|------|-----|------|
| ⬆️ 搖桿上 | 上一頁（較新訊息） | 🔵 藍 | 高音 |
| ⬇️ 搖桿下 | 下一頁（較舊訊息） | 🟡 黃 | 中音 |
| 搖桿中鍵 | 清除所有訊息 | 🔴 紅 | — |
| 收到訊息 | 自動顯示 + 跳回最新頁 | 🔴 紅 0.8s | 短嗶 |

### 螢幕顯示

- 每頁 6 行訊息
- 每行 20 字元，超長自動折行
- 訊息存檔在 Flash，重開機不消失
- 最多保留 20 則訊息

---

## 開發手冊

### 檔案結構

```
cyberpi/
├── cyberpi_mqtt_emqx30.py   # 🎯 最新 CyberPi 韌體
├── emqx_bridge.py           # Mac 橋接器 (後備)
├── send_344c.py             # 命令列發送工具
├── clear_mqtt.py            # MQTT 清除工具
├── ws_server.py             # WebSocket 測試伺服器
├── cf-worker/
│   ├── index.js             # Cloudflare Worker 儀表板
│   └── wrangler.toml        # 部署設定
└── cyberpi_mqtt_emqx*.py    # 歷史開發版本 (01-29)
```

### CyberPi 韌體架構 (`emqx30.py`)

```python
# 1. MQTTClient（內嵌，純 socket 實作）
#    - connect()     → TCP + MQTT CONNECT
#    - subscribe()   → SUBSCRIBE 封包
#    - publish()     → PUBLISH 封包 (QoS 0)
#    - check_msg()   → 非阻塞檢查（不卡主迴圈）
#    - ping()        → PINGREQ 保持連線

# 2. 顯示模組
#    - make_pages()  → 訊息分行 + 分頁
#    - show_page()   → cyberpi.console.println()
#    - add_message() → 插入訊息 + 存檔
#    - save/load     → Flash 檔案持久化

# 3. 主迴圈（非阻塞）
#    - 按鈕檢查 → joystick.get_y() + is_press()
#    - LED 計時 → flash_until 非阻塞 timer
#    - MQTT 輪詢 → check_msg() 50ms timeout
#    - 心跳 → 每 60 秒 publish online
#    - Keepalive → 每 30 秒 ping
```

### Abu-Cowork MQTT 整合

修改的檔案（位於 `~/Documents/Myabu/Abu-Cowork/`）：

| 檔案 | 變更 |
|------|------|
| `src-tauri/Cargo.toml` | + `rumqttc = "0.24"` |
| `src-tauri/src/mqtt_client.rs` | **新建** — Rust MQTT 客戶端 |
| `src-tauri/src/lib.rs` | 註冊 commands + auto-start |
| `src/core/tools/toolNames.ts` | + `MQTT_PUBLISH` |
| `src/core/tools/definitions/mqttTools.ts` | **新建** — MQTT 工具定義 |
| `src/core/tools/builtins.ts` | 註冊 mqttPublishTool |
| `src/core/wsAutoReply.ts` | 擴充監聽 `mqtt-message` event |
| `builtin-skills/cyberpi/SKILL.md` | **新建** — CyberPi skill |

#### MQTT 指令流程

```
CyberPi → publish cmd → broker → Abu subscribe +/cmd
                                       ↓
                                  mqtt-message event
                                       ↓
                                  wsAutoReply.ts
                                       ↓
                                  runAgentLoop()
                                       ↓
                                  invoke('mqtt_publish')
                                       ↓
                                  publish msg → CyberPi
```

### Cloudflare 儀表板

```bash
cd cf-worker
npx wrangler deploy
```

儀表板使用 **mqtt.js** 在瀏覽器端直連 `broker.emqx.io:8084` (WSS)，無需後端。

### MQTT 通訊協定

| 參數 | 值 |
|------|-----|
| Broker | `broker.emqx.io` |
| TCP Port | `1883` |
| WSS Port | `8084` |
| 認證 | 無（公開 broker） |
| QoS | 0 (At Most Once) |
| Keepalive | 30s |
| Retained | online 訊息用 |

### 環境設定

```python
# cyberpi_mqtt_emqx30.py 頂部設定
WIFI_SSID = "Casey"           # WiFi 名稱
WIFI_PASS = "aabbccddee"     # WiFi 密碼
MQTT_BROKER = "broker.emqx.io"
MQTT_PORT = 1883
MQTT_TOPIC_PREFIX = "techforliving-cyberpi"
```

### 已知限制

| 限制 | 說明 |
|------|------|
| 螢幕 6 行 | println 第 7 行觸發自動滾動 |
| 無 TLS | CyberPi MicroPython SSL 無法與 EMQX Cloud 交握 |
| 公開 broker | broker.emqx.io 所有人可監聽，不適合機密訊息 |
| 單一 WiFi | 需與 WiFi `Casey` 在同一網路 |

### 版本歷史

| 版本 | Tag | 重點 |
|------|-----|------|
| v1.0.0 | `v1.0.0` | WebSocket server + Cloudflare 儀表板 |
| v1.1.0 | `v1.1.0` | MQTT 穩定版，cmd/msg 分離，非阻塞 check_msg |
| v1.2.0 | `v1.2.0` | 音效通知，連線提示音，GitHub 同步 |

### 部署檢查清單

- [ ] CyberPi Upload `cyberpi_mqtt_emqx30.py`
- [ ] Abu-Cowork 啟動 (`npm run tauri:dev`)
- [ ] Cloudflare Worker 部署 (`npx wrangler deploy`)
- [ ] 儀表板可訪問
- [ ] `send_344c.py` 可發送訊息
- [ ] CyberPi 收到訊息 + 音效 + 閃燈
- [ ] 上下翻頁正常
- [ ] Abu 對話盒可發送訊息
