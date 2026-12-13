"""yt-dlp plugin: vidara.to and akirabox.to"""
import json
import os
import re
import time
import urllib.request
import urllib.error

from yt_dlp.extractor.common import InfoExtractor
from yt_dlp.utils import ExtractorError

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def _get(url, headers=None, data=None, timeout=30):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": UA})
    if data is not None:
        req.data = json.dumps(data).encode()
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.getcode(), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _akira_via_browser(fid, page_url):
    """Solve the invisible check by pressing Download in a real browser."""
    from patchright.sync_api import sync_playwright
    result = {}
    with sync_playwright() as p:
        b = p.chromium.launch(headless=False, args=[
            "--no-sandbox", "--disable-blink-features=AutomationControlled"])
        ctx = b.new_context(viewport={"width": 1440, "height": 1000})
        pg = ctx.new_page()

        def on_resp(r):
            if "/api/files/" in r.url and "/download" in r.url:
                try:
                    body = r.text()
                    if '"url"' in body:
                        result["url"] = json.loads(body).get("url")
                except Exception:
                    pass

        pg.on("response", on_resp)
        try:
            pg.goto(page_url, wait_until="domcontentloaded", timeout=45000)
            time.sleep(8)
            btn = pg.locator("a.download-button").first
            if btn.count():
                try:
                    btn.click(timeout=6000)
                except Exception:
                    pass
            for _ in range(20):
                if result.get("url"):
                    break
                time.sleep(1)
        finally:
            b.close()
    return result.get("url")


class VidaraIE(InfoExtractor):
    _VALID_URL = r"https?://(?:www\.)?vidara\.to/v/(?P<id>[A-Za-z0-9]+)"

    def _real_extract(self, url):
        vid = self._match_id(url)
        hosts = ["https://vidara.to", "https://pioqthn.com"]
        payload = {"filecode": vid, "device": "web", "codecs": []}
        data = None
        for host in hosts:
            code, body = _get(f"{host}/api/stream", headers={
                "User-Agent": UA,
                "Referer": f"https://vidara.to/e/{vid}",
                "Origin": "https://vidara.to",
            }, data=payload)
            try:
                data = json.loads(body)
                if data.get("streaming_url"):
                    break
            except Exception:
                data = None
        if not data or not data.get("streaming_url"):
            raise ExtractorError("vidara: no streaming_url", expected=True)
        stream = data["streaming_url"]
        title = data.get("title") or vid
        fmts = self._extract_m3u8_formats(stream, vid, "mp4", m3u8_id="hls", fatal=False)
        return {"id": vid, "title": title, "formats": fmts or [{"url": stream}],
                "thumbnail": data.get("thumbnail")}


class AkiraboxIE(InfoExtractor):
    _VALID_URL = r"https?://(?:www\.)?akirabox\.to/(?P<id>[A-Za-z0-9]+)/file"

    def _real_extract(self, url):
        fid = self._match_id(url)
        page_url = f"https://akirabox.to/{fid}/file"
        code, body = _get(page_url)
        html = body.decode("utf-8", "replace")
        title = fid
        m = re.search(r"<title>([^<]+)", html)
        if m:
            title = m.group(1).split("·")[0].strip()
        dl = None
        code, body = _get(f"https://akirabox.to/api/files/{fid}/download",
                          headers={"User-Agent": UA, "Referer": page_url,
                                   "Cookie": f"dl_file_id={fid}"})
        try:
            dl = json.loads(body).get("url")
        except Exception:
            dl = None
        if not dl:
            self.to_screen("[akirabox] invisible check -> browser")
            dl = _akira_via_browser(fid, page_url)
        if not dl:
            raise ExtractorError("akirabox: no download url", expected=True)
        return {"id": fid, "title": title, "url": dl,
                "http_headers": {"User-Agent": UA, "Referer": "https://akirabox.to/"}}
