from .... import LOGGER
from ..download_utils.yt_dlp_download import YoutubeDLHelper


async def add_hls_download(listener, path, header):
    """Download an HLS (.m3u8) URL with the yt-dlp helper.

    aria2 treats a master playlist as plain text; yt-dlp parses the ladder
    and muxes fragments into a single file. Our vidara/akirabox plugin feeds
    this path, so the final URL can be an HLS playlist.
    """
    LOGGER.info(f"HLS download via yt-dlp: {listener.link[:90]}")
    helper = YoutubeDLHelper(listener)
    options = {}
    if header:
        options["http_headers"] = {}
        for h in header:
            if ":" in h:
                k, v = h.split(":", 1)
                options["http_headers"][k.strip()] = v.strip()
    await helper.add_download(path, "bv*+ba/b", False, options)
