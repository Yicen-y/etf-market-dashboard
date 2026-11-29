# -*- coding: utf-8 -*-
"""本地静态服务：让看板能通过 fetch 异步刷新 data.json。

用法：python scripts/serve.py [port]
然后浏览器打开 http://127.0.0.1:8765/

不启动服务，直接用 file:// 打开 out/index.html 也能看，
只是「刷新数据」按钮会退化为重载页面（内嵌数据）。
"""
import functools
import http.server
import os
import socketserver
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "out")


class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        pass


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    if not os.path.isdir(OUT):
        print("请先运行 python scripts/build.py 生成 out/")
        return
    handler = functools.partial(Handler, directory=OUT)
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", port), handler) as httpd:
        print("看板已启动： http://127.0.0.1:%d/" % port)
        print("按 Ctrl+C 停止")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n已停止")


if __name__ == "__main__":
    main()
