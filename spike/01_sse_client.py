"""
Spike 1 客户端：消费 /agents/research 的 SSE 流，打印每个 token 的到达时间，
以验证"边生成边推"（首 token 延迟 + 帧间间隔）。
"""
import time
import urllib.request

URL = "http://127.0.0.1:8470/agents/research"

req = urllib.request.Request(URL, method="POST", data=b"{}")
start = time.perf_counter()
with urllib.request.urlopen(req, timeout=10) as resp:
    print(f"status={resp.status} content-type={resp.headers.get('Content-Type')}")
    first = True
    for raw in resp:
        line = raw.decode().strip()
        if not line:
            continue
        t = time.perf_counter() - start
        if line.startswith("data:"):
            payload = line[5:].strip()
            tag = "首token" if first else "后续"
            if first:
                first = False
            print(f"[{t:6.2f}s] {tag:6s} {payload}")
print(f"[{time.perf_counter()-start:6.2f}s] 流结束")
