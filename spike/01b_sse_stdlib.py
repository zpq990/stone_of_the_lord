"""
Spike 1 备选：纯标准库实现 SSE 流式（无需 fastapi/uvicorn）
验证点：text/event-stream + data: 帧 + 分块流式 + 每帧 flush（禁缓冲）
对应设计 §5.6 / §5.7 的"边生成边推"
"""
import time
from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")   # 禁用反向代理缓冲
        self.end_headers()

        for tok in ["调研", "报告", "：", "结论", "是", "A", "方案", "更", "优", "。"]:
            self.wfile.write(f"data: {tok}\n\n".encode("utf-8"))
            self.wfile.flush()          # 关键：立即推送，不等缓冲
            time.sleep(0.15)

        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print("SSE server on http://127.0.0.1:8470")
    HTTPServer(("127.0.0.1", 8470), Handler).serve_forever()
