/**
 * Cloudflare Worker — CyberPi Device Dashboard
 *
 * Serves HTML dashboard at / that connects directly to broker.emqx.io
 * via MQTT over WebSocket. Shows all CyberPi devices live.
 *
 * Deploy: npx wrangler deploy
 */

const DASHBOARD_HTML = `<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>CyberPi Dashboard</title>
<script src="https://unpkg.com/mqtt@5/dist/mqtt.min.js"></script>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,system-ui,sans-serif;background:#0f172a;color:#e2e8f0;min-height:100vh}
header{background:#1e293b;padding:16px 24px;border-bottom:1px solid #334155}
header h1{font-size:1.2rem;color:#38bdf8}
header p{font-size:.8rem;color:#94a3b8;margin-top:4px}
main{max-width:900px;margin:0 auto;padding:24px}
.status-bar{display:flex;gap:16px;margin-bottom:20px}
.stat{padding:12px 20px;border-radius:8px;background:#1e293b;font-size:.9rem}
.stat b{color:#38bdf8}
.devices{display:flex;flex-direction:column;gap:8px}
.device{background:#1e293b;border-radius:10px;padding:14px 20px;display:flex;align-items:center;gap:12px;border:1px solid #334155}
.device.online{border-color:#22c55e}
.device .led{width:10px;height:10px;border-radius:50%;background:#64748b;flex-shrink:0}
.device.online .led{background:#22c55e;box-shadow:0 0 8px #22c55e}
.device .info{flex:1}
.device .id{font-weight:600;font-size:.95rem}
.device .msg{font-size:.8rem;color:#94a3b8;margin-top:2px;max-width:500px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.device .time{font-size:.75rem;color:#64748b;flex-shrink:0}
.empty{text-align:center;padding:40px;color:#64748b}
</style>
</head>
<body>
<header>
  <h1>🤖 CyberPi Device Dashboard</h1>
  <p>techforliving-cyberpi — broker.emqx.io</p>
</header>
<main>
  <div class="status-bar">
    <div class="stat">📡 Broker: <b>broker.emqx.io</b></div>
    <div class="stat">🔌 線上: <b id="count">0</b></div>
  </div>
  <div class="devices" id="devices"></div>
  <div class="empty" id="empty">⏳ 等待裝置連線...</div>
</main>
<script>
const devices = new Map();
const list = document.getElementById('devices');
const empty = document.getElementById('empty');
const countEl = document.getElementById('count');

function render() {
  if (devices.size === 0) {
    empty.style.display = 'block';
  } else {
    empty.style.display = 'none';
  }
  countEl.textContent = devices.size;

  const sorted = [...devices.values()].sort((a,b) => b.lastSeen - a.lastSeen);
  list.innerHTML = sorted.map(d => {
    const ago = Math.floor((Date.now() - d.lastSeen) / 1000);
    const agoStr = ago < 10 ? '剛剛' : ago < 60 ? ago + 's 前' : Math.floor(ago/60) + 'm 前';
    const online = ago < 120;
    return '<div class="device' + (online ? ' online' : '') + '">' +
      '<div class="led"></div>' +
      '<div class="info"><div class="id">' + d.id + '</div>' +
      '<div class="msg">' + (d.lastMsg || '(等待中)') + '</div></div>' +
      '<div class="time">' + agoStr + '</div></div>';
  }).join('');
}

// 解析 topic: techforliving-cyberpi/A3F2/msg → deviceId = A3F2
function parseTopic(t) {
  const parts = t.split('/');
  if (parts.length >= 3 && parts[0] === 'techforliving-cyberpi') {
    return parts[1];
  }
  return null;
}

const client = mqtt.connect('wss://broker.emqx.io:8084/mqtt', {
  clientId: 'dashboard-' + Math.random().toString(36).slice(2,8),
  clean: true,
});

client.on('connect', () => {
  console.log('MQTT connected');
  empty.textContent = '🔗 已連線 broker.emqx.io，等待裝置...';
  empty.style.display = 'block';
  client.subscribe('techforliving-cyberpi/#');
});

client.on('error', (e) => {
  empty.textContent = '❌ 連線失敗: ' + e.message;
  empty.style.color = '#ef4444';
  empty.style.display = 'block';
});

client.on('close', () => {
  empty.textContent = '⏳ 重新連線中...';
  empty.style.display = 'block';
});

client.on('message', (topic, payload) => {
  const deviceId = parseTopic(topic);
  if (!deviceId) return;
  const msg = payload.toString();
  devices.set(deviceId, {
    id: deviceId,
    lastMsg: msg,
    lastSeen: Date.now(),
  });
  render();
});

// 每秒刷新時間戳
setInterval(render, 5000);
</script>
</body>
</html>`;

export default {
  async fetch(request) {
    const url = new URL(request.url);

    if (url.pathname === '/' || url.pathname === '/dashboard') {
      return new Response(DASHBOARD_HTML, {
        headers: { 'Content-Type': 'text/html; charset=utf-8' },
      });
    }

    if (url.pathname === '/api/devices') {
      // 靜態回應 — 即時資料在 dashboard 透過 MQTT 取得
      return Response.json({ info: '即時裝置資料請瀏覽 /' });
    }

    return new Response('Not Found', { status: 404 });
  },
};
