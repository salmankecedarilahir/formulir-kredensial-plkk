"""Eksperimen browser lokal, bukan eksportir aplikasi dan tidak memakai database/Blob.

Jalankan dengan Python yang memiliki Playwright dan Chromium. Server hanya bind loopback.
Data dan respons yang dibuat seluruhnya sintetis. Tidak ada ZIP atau file yang disimpan.
"""

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright

BLOCK = bytes(range(256)) * 256
attempts = {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"synthetic prototype")
            return
        query = parse_qs(parsed.query)
        key = query.get("id", [""])[0]
        size = int(query.get("size", ["0"])[0])
        attempts[key] = attempts.get(key, 0) + 1
        if key.startswith("missing") or (key.startswith("retry") and attempts[key] == 1):
            self.send_error(503)
            return
        if key.startswith("slow"):
            time.sleep(0.2)
        self.send_response(200)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            for offset in range(0, size, len(BLOCK)):
                self.wfile.write(BLOCK[:min(len(BLOCK), size - offset)])
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass


JS = r"""async ({count, size, fault}) => {
  const files = []; let failures = 0, retries = 0, requests = 0;
  let peakHeap = 0, bytes = 0; const start = performance.now();
  for (let i = 0; i < count; i++) {
    const id = fault && i === 0 ? 'retry-' + count :
      fault && i === 1 ? 'missing-' + count :
      fault && i === 2 ? 'slow-' + count : 'ok-' + count + '-' + i;
    let ok = false;
    for (let n = 0; n < 2; n++) {
      try {
        requests++;
        const res = await fetch('/file?id=' + id + '&size=' + size,
          {cache:'no-store', signal: id.startsWith('slow-') ? AbortSignal.timeout(50) : undefined});
        if (!res.ok) throw new Error('network');
        const data = await res.arrayBuffer();
        if (data.byteLength !== size) throw new Error('short');
        const hash = [...new Uint8Array(await crypto.subtle.digest('SHA-256', data))]
          .map(x => x.toString(16).padStart(2,'0')).join('');
        files.push({name: i + '.bin', data: new Blob([data]), hash});
        bytes += data.byteLength; ok = true; break;
      } catch (_) { if (n === 0) retries++; }
    }
    if (!ok) failures++;
    peakHeap = Math.max(peakHeap, performance.memory?.usedJSHeapSize || 0);
  }
  // Blob meniru retensi input dan output paket; ini belum membangun ZIP.
  const packageBlob = new Blob(files.map(x => x.data));
  return {count, size, success: files.length, failures, retries, requests, bytes,
    packageBytes: packageBlob.size, hashes: [...new Set(files.map(x => x.hash))],
    elapsedMs: Math.round(performance.now()-start), peakHeap};
}"""


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=[
                "--js-flags=--max-old-space-size=64", "--enable-precise-memory-info",
            ])
            print(json.dumps({"chromium": browser.version, "js_heap_limit_mb": 64}))
            for count, size, fault in [(1, 1048576, False), (20, 1048576, False),
                                       (200, 262144, True), (1, 10485760, False)]:
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                start = time.monotonic()
                result = page.evaluate(JS, {"count": count, "size": size, "fault": fault})
                expected = hashlib.sha256((BLOCK * (size // len(BLOCK) + 1))[:size]).hexdigest()
                result["hash_ok"] = result.pop("hashes") == [expected]
                result["wall_ms"] = round((time.monotonic() - start) * 1000)
                assert result["success"] + result["failures"] == count
                assert result["bytes"] == result["packageBytes"] and result["hash_ok"]
                if fault:
                    assert result["failures"] == 2 and result["retries"] == 3
                print(json.dumps(result))
                page.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
