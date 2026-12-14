"""Native HLS downloader for vidara.to.

Walks master.m3u8 -> best variant -> downloads each segment sequentially
with retry/backoff (the CDN rate-limits aggressive clients), then merges and
remuxes to mp4 with ffmpeg.
"""
import os
import re
import time
import asyncio
import aiofiles
from aiofiles.os import makedirs, remove as aioremove
from aioshutil import rmtree
from secrets import token_urlsafe
from httpx import AsyncClient

from .... import LOGGER, task_dict, task_dict_lock
from ...ext_utils.bot_utils import cmd_exec
from ...ext_utils.task_manager import check_running_tasks, stop_duplicate_check
from ...ext_utils.status_utils import MirrorStatus, get_readable_file_size, get_readable_time
from ...mirror_leech_utils.status_utils.queue_status import QueueStatus
from ...telegram_helper.message_utils import send_status_message

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


class VidaraStatus:
    def __init__(self, listener, obj, gid):
        self._obj = obj
        self._gid = gid
        self.listener = listener
        self.tool = "vidara"

    def gid(self): return self._gid
    def processed_bytes(self): return get_readable_file_size(self._obj.processed_bytes)
    def size(self): return get_readable_file_size(self._obj.estimated_total_size)
    def status(self): return MirrorStatus.STATUS_DOWNLOAD
    def name(self): return self.listener.name
    def speed(self): return f"{get_readable_file_size(self._obj.speed)}/s"
    def eta(self): return get_readable_time(self._obj.eta) if self._obj.eta else "-"

    def progress(self):
        try:
            pct = (self._obj.completed_segments / self._obj.total_segments) * 100
            return f"{round(pct, 2)}%"
        except Exception:
            return "0%"

    def task(self): return self


class VidaraDownloader:
    def __init__(self, listener, path):
        self.listener = listener
        self._path = path
        self.gid = token_urlsafe(10)
        self.processed_bytes = 0
        self.estimated_total_size = 0
        self.completed_segments = 0
        self.total_segments = 0
        self.speed = 0
        self.eta = 0
        self.start_time = time.time()

    async def _fetch_master(self, client, url):
        r = await client.get(url, headers={"User-Agent": UA}, timeout=30)
        r.raise_for_status()
        return r.text

    async def _download_segment(self, client, url, index, temp_dir):
        for attempt in range(5):
            try:
                async with client.stream("GET", url, headers={"User-Agent": UA}, timeout=60) as resp:
                    if resp.status_code == 429 or resp.status_code >= 500:
                        raise Exception(f"HTTP {resp.status_code}")
                    if resp.status_code != 200:
                        raise Exception(f"HTTP {resp.status_code}")
                    fp = os.path.join(temp_dir, f"seg_{index:05d}.ts")
                    async with aiofiles.open(fp, "wb") as f:
                        async for chunk in resp.aiter_bytes(chunk_size=32768):
                            if self.listener.is_cancelled:
                                return
                            await f.write(chunk)
                            self.processed_bytes += len(chunk)
                    self.completed_segments += 1
                    elapsed = time.time() - self.start_time
                    if elapsed > 0:
                        self.speed = self.processed_bytes / elapsed
                    self.listener.size = self.estimated_total_size
                    return
            except Exception as e:
                backoff = (attempt + 1) * 5
                LOGGER.info(f"vidara seg {index} attempt {attempt+1} failed ({e}); sleep {backoff}s")
                if attempt == 4:
                    raise
                await asyncio.sleep(backoff)

    async def download(self):
        headers = {"User-Agent": UA}
        async with AsyncClient(verify=False, follow_redirects=True) as client:
            # resolve stream url via the site API
            from ...mirror_leech_utils.download_utils.direct_link_generator import vidara
            try:
                stream = vidara(self.listener.link)
            except Exception as e:
                await self.listener.on_download_error(f"vidara: {e}")
                return
            # walk master -> variant
            try:
                master = await self._fetch_master(client, stream)
            except Exception as e:
                await self.listener.on_download_error(f"vidara master fetch: {e}")
                return
            base = stream.split("?")[0].rsplit("/", 1)[0]
            token = "?" + stream.split("?", 1)[1] if "?" in stream else ""
            variants = re.findall(r"^(index_\S+)", master, re.M)
            if not variants:
                variant_url = stream
            else:
                # pick the highest resolution variant
                variant_url = f"{base}/{variants[-1]}"
                if token and "token=" not in variant_url:
                    variant_url += token if "?" not in variant_url else "&" + token[1:]
            try:
                variant_txt = await self._fetch_master(client, variant_url)
            except Exception as e:
                await self.listener.on_download_error(f"vidara variant fetch: {e}")
                return
            segs = [l.strip() for l in variant_txt.splitlines()
                    if l.strip() and not l.startswith("#")]
            if not segs:
                await self.listener.on_download_error("vidara: no segments")
                return
            vbase = variant_url.rsplit("/", 1)[0]
            seg_urls = []
            for s in segs:
                seg_urls.append(s if s.startswith("http") else f"{vbase}/{s}")
            self.total_segments = len(seg_urls)
            self.estimated_total_size = self.listener.size or 0
            LOGGER.info(f"vidara: {self.total_segments} segments")

            temp_dir = os.path.join(self._path, "_vidara_temp")
            await makedirs(temp_dir, exist_ok=True)
            try:
                for i, u in enumerate(seg_urls):
                    if self.listener.is_cancelled:
                        break
                    await self._download_segment(client, u, i, temp_dir)
                    await asyncio.sleep(1)  # gentle pacing
            except Exception as e:
                if not self.listener.is_cancelled:
                    await self.listener.on_download_error(f"vidara segment: {e}")
                await rmtree(temp_dir, ignore_errors=True)
                return
            if self.listener.is_cancelled:
                await rmtree(temp_dir, ignore_errors=True)
                return

            output_ts = os.path.join(self._path, "vidara_output.ts")
            try:
                async with aiofiles.open(output_ts, "wb") as out:
                    for i in range(self.total_segments):
                        sf = os.path.join(temp_dir, f"seg_{i:05d}.ts")
                        if not os.path.exists(sf):
                            raise Exception(f"missing seg {i}")
                        async with aiofiles.open(sf, "rb") as inf:
                            await out.write(await inf.read())
            except Exception as e:
                await self.listener.on_download_error(f"vidara merge: {e}")
                await rmtree(temp_dir, ignore_errors=True)
                return
            await rmtree(temp_dir, ignore_errors=True)

            final_mp4 = os.path.join(self._path, self.listener.name or "vidara_video.mp4")
            if not final_mp4.endswith(".mp4"):
                final_mp4 += ".mp4"
            _, err, code = await cmd_exec(["ffmpeg", "-y", "-i", output_ts,
                                           "-c", "copy", "-movflags", "+faststart", final_mp4])
            await aioremove(output_ts)
            if code != 0:
                await self.listener.on_download_error(f"vidara remux failed: {err[:200]}")
                return
            self.listener.size = os.path.getsize(final_mp4)
            await self.listener.on_download_complete()


async def add_vidara_download(listener, path):
    downloader = VidaraDownloader(listener, path)
    gid = downloader.gid
    listener.name = listener.name or "vidara_video.mp4"

    add_to_queue, event = await check_running_tasks(listener)
    if add_to_queue:
        async with task_dict_lock:
            task_dict[listener.mid] = QueueStatus(listener, gid, "dl")
        await listener.on_download_start()
        if listener.multi <= 1 and not listener.is_rss:
            await send_status_message(listener.message)
        await event.wait()
        if listener.is_cancelled:
            return

    async with task_dict_lock:
        task_dict[listener.mid] = VidaraStatus(listener, downloader, gid)

    if not add_to_queue:
        await listener.on_download_start()
        if listener.multi <= 1 and not listener.is_rss:
            await send_status_message(listener.message)

    await downloader.download()
