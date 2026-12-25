from aiofiles import open as aiopen
from aiofiles.os import path as aiopath
from os import path as ospath
from base64 import b64encode
from re import match as re_match
from secrets import token_urlsafe
from pyrogram.types import RichTextUrl

from .. import LOGGER, bot_loop, task_dict, task_dict_lock, DOWNLOAD_DIR
from ..helper.ext_utils.bot_utils import (
    get_content_type,
    sync_to_async,
    arg_parser,
    find_unknown_flags,
    COMMAND_USAGE,
)
from ..helper.ext_utils.exceptions import DirectDownloadLinkException
from ..helper.ext_utils.links_utils import (
    is_url,
    is_magnet,
    is_gdrive_link,
    is_rclone_path,
    is_telegram_link,
    is_gdrive_id,
    is_tldv_link,
)
from ..helper.listeners.task_listener import TaskListener
from ..helper.mirror_leech_utils.download_utils.aria2_download import (
    add_aria2_download,
)
from ..helper.mirror_leech_utils.download_utils.alldebrid_resolver import (
    fetch_url_bytes,
    alldebrid_resolve,
    alldebrid_resolve_magnet,
    alldebrid_resolve_torrent,
)
from ..helper.mirror_leech_utils.status_utils.alldebrid_status import (
    AllDebridStatus,
)
from ..helper.mirror_leech_utils.download_utils.torbox_resolver import (
    torbox_resolve,
    torbox_resolve_magnet,
    torbox_resolve_torrent,
)
from ..helper.mirror_leech_utils.download_utils.direct_downloader import (
    add_direct_download,
)
from ..helper.mirror_leech_utils.download_utils.tldv_downloader import (
    add_tldv_download,
)
from ..helper.mirror_leech_utils.download_utils.hls_download import (
    add_hls_download,
)
from ..helper.mirror_leech_utils.download_utils.vidara_download import (
    add_vidara_download,
)
from ..helper.mirror_leech_utils.download_utils.direct_link_generator import (
    direct_link_generator,
)
from ..helper.mirror_leech_utils.download_utils.gd_download import add_gd_download
from ..helper.mirror_leech_utils.download_utils.jd_download import add_jd_download
from ..helper.mirror_leech_utils.download_utils.qbit_download import add_qb_torrent
from ..helper.mirror_leech_utils.download_utils.nzb_downloader import add_nzb
from ..helper.mirror_leech_utils.download_utils.rclone_download import (
    add_rclone_download,
)
from ..helper.mirror_leech_utils.download_utils.telegram_download import (
    TelegramDownloadHelper,
)
from ..helper.ext_utils.files_utils import clean_target
from ..helper.telegram_helper.message_utils import (
    send_message,
    send_status_message,
    update_status_message,
    get_tg_link_message,
)


async def _clean_local_torrent(link):
    """Remove a ``.torrent`` we materialised under DOWNLOAD_DIR.

    A Telegram reply-download drops the .torrent in the download dir and
    nothing else ever removes it, so a plain file reply leaves a stray
    leftover behind after the task finishes. By the time we call this the
    bytes are already in memory, so the file is dead weight. Only files that
    actually live inside DOWNLOAD_DIR are removed - a path the user typed
    themselves is left untouched.
    """
    if not (isinstance(link, str) and link.endswith(".torrent")):
        return
    try:
        real = ospath.realpath(link)
        root = ospath.realpath(DOWNLOAD_DIR)
        if (real == root or real.startswith(root.rstrip("/") + "/")) and await aiopath.exists(
            link
        ):
            await clean_target(link)
    except Exception as e:
        LOGGER.error(f"Could not clean torrent file {link}: {e}")


class Mirror(TaskListener):
    def __init__(
        self,
        client,
        message,
        is_qbit=False,
        is_leech=False,
        is_jd=False,
        is_nzb=False,
        same_dir=None,
        bulk=None,
        multi_tag=None,
        options="",
    ):
        if same_dir is None:
            same_dir = {}
        if bulk is None:
            bulk = []
        self.message = message
        self.client = client
        self.multi_tag = multi_tag
        self.options = options
        self.same_dir = same_dir
        self.bulk = bulk
        super().__init__()
        self.is_qbit = is_qbit
        self.is_leech = is_leech
        self.is_jd = is_jd
        self.is_nzb = is_nzb

    async def new_event(self):
        if self.message.rich_message:
            items = self.message.rich_message.blocks[0].text
            text = items[0].text + (
                items[1] + items[2].text + items[3]
                if len(items) > 3 and isinstance(items[2], RichTextUrl)
                else items[1]
            )
        else:
            text = self.message.text
        text = text.split("\n")
        input_list = text[0].split(" ")

        args = {
            "-doc": False,
            "-med": False,
            "-d": False,
            "-j": False,
            "-s": False,
            "-b": False,
            "-e": False,
            "-ei": "",
            "-z": False,
            "-sv": False,
            "-ss": False,
            "-f": False,
            "-fd": False,
            "-fu": False,
            "-hl": False,
            "-bt": False,
            "-ut": False,
            "-ad": False,
            "-tb": False,
            "-i": 0,
            "-sp": 0,
            "link": "",
            "-n": "",
            "-m": "",
            "-up": "",
            "-rcf": "",
            "-au": "",
            "-ap": "",
            "-h": [],
            "-t": "",
            "-ca": "",
            "-cv": "",
            "-ns": "",
            "-tl": "",
            "-ff": set(),
        }

        arg_parser(input_list[1:], args)

        unknown_flags = find_unknown_flags(input_list[1:], args)
        if unknown_flags:
            _typo_hint = {
                "-gd": "-up gd",
                "-gf": "-up gf",
                "-rc": "-up rc",
            }
            _lines = []
            for _f in unknown_flags:
                if _f in _typo_hint:
                    _lines.append(f"• `{_f}` → maksud kau `{_typo_hint[_f]}`?")
                else:
                    _lines.append(f"• `{_f}` tak dikenali")
            _warn = (
                "⚠️ Flag tak dikenali:\n"
                + "\n".join(_lines)
                + "\n\nTarget upload guna `-up gd` (GDrive) / `-up rc` (rclone) / `-up gf` (Gofile)."
                + "\nTask tak dijalankan — hantar semula."
            )
            await send_message(self.message, _warn)
            await self.remove_from_same_dir()
            return

        self.select = args["-s"]
        self.seed = args["-d"]
        self.name = args["-n"]
        self.up_dest = args["-up"]
        self.rc_flags = args["-rcf"]
        self.link = args["link"]
        self.compress = args["-z"]
        self.extract = args["-e"]
        self.extract_include = args["-ei"]
        self.join = args["-j"]
        self.thumb = args["-t"]
        self.split_size = args["-sp"]
        self.sample_video = args["-sv"]
        self.screen_shots = args["-ss"]
        self.force_run = args["-f"]
        self.force_download = args["-fd"]
        self.force_upload = args["-fu"]
        self.convert_audio = args["-ca"]
        self.convert_video = args["-cv"]
        self.name_sub = args["-ns"]
        self.hybrid_leech = args["-hl"]
        self.thumbnail_layout = args["-tl"]
        self.as_doc = args["-doc"]
        self.as_med = args["-med"]
        self.folder_name = f"/{args["-m"]}".rstrip("/") if len(args["-m"]) > 0 else ""
        self.bot_trans = args["-bt"]
        self.user_trans = args["-ut"]
        self.is_alldebrid = args["-ad"]
        self.is_torbox = args["-tb"]
        self.ffmpeg_cmds = args["-ff"]

        headers = args["-h"]
        if headers:
            headers = headers.split("|")
        is_bulk = args["-b"]

        bulk_start = 0
        bulk_end = 0
        ratio = None
        seed_time = None
        reply_to = None
        file_ = None
        session = ""

        try:
            self.multi = int(args["-i"])
        except:
            self.multi = 0

        if not isinstance(self.seed, bool):
            dargs = self.seed.split(":")
            ratio = dargs[0] or None
            if len(dargs) == 2:
                seed_time = dargs[1] or None
            self.seed = True

        if not isinstance(is_bulk, bool):
            dargs = is_bulk.split(":")
            bulk_start = dargs[0] or "0"
            if len(dargs) == 2:
                bulk_end = dargs[1] or "0"
            is_bulk = True

        if not is_bulk:
            if self.multi > 0:
                if self.folder_name:
                    async with task_dict_lock:
                        if self.folder_name in self.same_dir:
                            self.same_dir[self.folder_name]["tasks"].add(self.mid)
                            for fd_name in self.same_dir:
                                if fd_name != self.folder_name:
                                    self.same_dir[fd_name]["total"] -= 1
                        elif self.same_dir:
                            self.same_dir[self.folder_name] = {
                                "total": self.multi,
                                "tasks": {self.mid},
                            }
                            for fd_name in self.same_dir:
                                if fd_name != self.folder_name:
                                    self.same_dir[fd_name]["total"] -= 1
                        else:
                            self.same_dir = {
                                self.folder_name: {
                                    "total": self.multi,
                                    "tasks": {self.mid},
                                }
                            }
                elif self.same_dir:
                    async with task_dict_lock:
                        for fd_name in self.same_dir:
                            self.same_dir[fd_name]["total"] -= 1
        else:
            await self.init_bulk(input_list, bulk_start, bulk_end, Mirror)
            return

        if len(self.bulk) != 0:
            del self.bulk[0]

        await self.run_multi(input_list, Mirror)

        await self.get_tag(text)

        path = f"{DOWNLOAD_DIR}{self.mid}{self.folder_name}"

        if not self.link and (reply_to := self.message.reply_to_message):
            if reply_to.text:
                self.link = reply_to.text.split("\n", 1)[0].strip()
        if is_telegram_link(self.link):
            try:
                reply_to, session = await get_tg_link_message(self.link)
            except Exception as e:
                await send_message(self.message, f"ERROR: {e}")
                await self.remove_from_same_dir()
                return

        if isinstance(reply_to, list):
            self.bulk = reply_to
            b_msg = input_list[:1]
            self.options = " ".join(input_list[1:])
            b_msg.append(f"{self.bulk[0]} -i {len(self.bulk)} {self.options}")
            nextmsg = await send_message(self.message, " ".join(b_msg))
            if self.message.from_user:
                nextmsg.from_user = self.user
            else:
                nextmsg.sender_chat = self.user
            await Mirror(
                self.client,
                nextmsg,
                self.is_qbit,
                self.is_leech,
                self.is_jd,
                self.is_nzb,
                self.same_dir,
                self.bulk,
                self.multi_tag,
                self.options,
            ).new_event()
            return

        if reply_to:
            file_ = (
                reply_to.document
                or reply_to.photo
                or reply_to.video
                or reply_to.audio
                or reply_to.voice
                or reply_to.video_note
                or reply_to.sticker
                or reply_to.animation
                or None
            )

            if file_ is None:
                if reply_text := reply_to.text:
                    self.link = reply_text.split("\n", 1)[0].strip()
                else:
                    reply_to = None
            elif reply_to.document and (
                file_.mime_type == "application/x-bittorrent"
                or file_.file_name.endswith((".torrent", ".dlc", ".nzb"))
            ):
                self.link = await reply_to.download()
                file_ = None

        if (
            not self.link
            and file_ is None
            or is_telegram_link(self.link)
            and reply_to is None
            or file_ is None
            and not is_url(self.link)
            and not is_magnet(self.link)
            and not await aiopath.exists(self.link)
            and not is_rclone_path(self.link)
            and not is_gdrive_id(self.link)
            and not is_gdrive_link(self.link)
        ):
            await send_message(
                self.message, COMMAND_USAGE["mirror"][0], COMMAND_USAGE["mirror"][1]
            )
            await self.remove_from_same_dir()
            return

        if len(self.link) > 0:
            LOGGER.info(self.link)

        try:
            await self.before_start()
        except Exception as e:
            await send_message(self.message, e)
            await self.remove_from_same_dir()
            return

        if self.is_torbox:
            try:
                if is_magnet(self.link):
                    resolved = await torbox_resolve_magnet(
                        self.link,
                        is_cancelled=lambda: self.is_cancelled,
                    )
                    self._torbox_torrent_id = resolved.get("torbox_torrent_id", 0)
                    self.link = resolved

                elif (
                    isinstance(self.link, str)
                    and self.link.endswith(".torrent")
                    and await aiopath.exists(self.link)
                ):
                    async with aiopen(self.link, "rb") as f:
                        torrent_bytes = await f.read()

                    resolved = await torbox_resolve_torrent(
                        torrent_bytes,
                        ospath.basename(self.link),
                        is_cancelled=lambda: self.is_cancelled,
                    )
                    self._torbox_torrent_id = resolved.get("torbox_torrent_id", 0)
                    # drop the local .torrent before self.link becomes a dict
                    await _clean_local_torrent(self.link)
                    self.link = resolved

            except DirectDownloadLinkException as e:
                msg = str(e)
                LOGGER.info(msg)
                if msg.startswith("ERROR:"):
                    await send_message(self.message, msg)
                await self.remove_from_same_dir()
                return
            except Exception as e:
                await send_message(self.message, e)
                await self.remove_from_same_dir()
                return

        if self.is_alldebrid and (
            is_magnet(self.link) or self.link.endswith(".torrent")
        ):
            # Single evolving status message: register an AllDebridStatus in
            # task_dict under the SAME mid as the eventual download and push
            # resolver snapshots into it. The aggregated status message (and
            # its SetInterval refresher) is created NOW, so the resolve phase
            # is no longer silent and the very same message keeps living once
            # the direct links are ready - it just swaps AllDebridStatus for
            # DirectStatus/QueueStatus under the same mid.
            alldebrid_gid = token_urlsafe(10)
            alldebrid_status = AllDebridStatus(self, alldebrid_gid)
            async with task_dict_lock:
                task_dict[self.mid] = alldebrid_status
            if self.multi <= 1 and not self.is_rss:
                await send_status_message(self.message)

            async def _alldebrid_progress(snapshot):
                # The poll snapshots carry the magnet's own ``id``; stash it so
                # a cancel during resolve can still delete the magnet (normally
                # only set after resolve completes).
                magnet_id = snapshot.get("id")
                if magnet_id:
                    try:
                        self._alldebrid_magnet_id = int(magnet_id)
                    except (TypeError, ValueError):
                        pass
                alldebrid_status.update(snapshot)
                try:
                    # force=False -> reuse update_status_message's built-in 3s
                    # throttle, so a fast unlock burst (many files) can't flood
                    # Telegram with delete+resend cycles.
                    await update_status_message(self.message.chat.id)
                except Exception:
                    pass

            try:
                if is_magnet(self.link):
                    LOGGER.info("AllDebrid magnet route")
                    resolved = await alldebrid_resolve_magnet(
                        self.link,
                        is_cancelled=lambda: self.is_cancelled,
                        progress_callback=_alldebrid_progress,
                    )
                else:
                    LOGGER.info(f"AllDebrid torrent file route: {self.link}")
                    if isinstance(self.link, str) and await aiopath.exists(self.link):
                        async with aiopen(self.link, "rb") as fh:
                            torrent_bytes = await fh.read()
                    else:
                        torrent_bytes = await fetch_url_bytes(self.link)
                    resolved = await alldebrid_resolve_torrent(
                        torrent_bytes,
                        ospath.basename(self.link),
                        is_cancelled=lambda: self.is_cancelled,
                        progress_callback=_alldebrid_progress,
                    )
                    # .torrent bytes are in memory now; drop the local copy so
                    # a file reply doesn't leave a stray leftover in the
                    # download dir. Only inside DOWNLOAD_DIR is touched.
                    await _clean_local_torrent(self.link)
            except DirectDownloadLinkException as e:
                msg = str(e)
                LOGGER.info(msg)
                if self.is_cancelled:
                    # Canonical cancel path (same as DirectListener.cancel_task)
                    # so the AllDebrid magnet is deleted, the queue/dir cleaned
                    # and the status message torn down. on_download_error also
                    # calls remove_from_same_dir() internally.
                    await self.on_download_error("Download Cancelled by User!")
                    return
                await self.remove_from_same_dir()
                async with task_dict_lock:
                    if self.mid in task_dict:
                        del task_dict[self.mid]
                await update_status_message(self.message.chat.id)
                if msg.startswith("ERROR:"):
                    await send_message(self.message, msg)
                return
            except Exception as e:
                if self.is_cancelled:
                    await self.on_download_error("Download Cancelled by User!")
                    return
                await self.remove_from_same_dir()
                async with task_dict_lock:
                    if self.mid in task_dict:
                        del task_dict[self.mid]
                await update_status_message(self.message.chat.id)
                await send_message(self.message, e)
                return

            if self.is_cancelled:
                await self.on_download_error("Download Cancelled by User!")
                return

            # Resolve done. Keep AllDebridStatus registered under this mid so
            # the status message never hits an empty render (which would delete
            # it): the dispatcher below immediately overwrites the very same
            # mid with DirectStatus/QueueStatus, morphing the SAME message from
            # "AllDebrid: Ready" into "Download: <name>" with no new message.
            if isinstance(resolved, dict):
                self._alldebrid_magnet_id = resolved.get("magnet_id", 0)
                self.link = resolved
                self.is_jd = False
                self.is_qbit = False

        # JDownloader has no hoster plugin for some sites (e.g. akirabox) and
        # its vidara plugin can go stale. Resolve those to a direct URL first
        # so JD only has to fetch a plain file/stream.
        if (
            self.is_jd
            and isinstance(self.link, str)
            and any(h in self.link for h in ("vidara.to/", "akirabox.to/"))
        ):
            try:
                _r = await sync_to_async(direct_link_generator, self.link)
                if isinstance(_r, tuple):
                    self.link, _hdrs = _r
                    headers.extend(_hdrs)
                else:
                    self.link = _r
                LOGGER.info(f"JD pre-resolved: {self.link[:100]}")
            except DirectDownloadLinkException as e:
                LOGGER.info(f"JD pre-resolve failed: {e}")
            except Exception as e:
                LOGGER.info(f"JD pre-resolve error: {e}")

        if (
            self.link
            and isinstance(self.link, str)
            and not self.is_jd
            and not self.is_nzb
            and not self.is_qbit
            and not is_magnet(self.link)
            and not is_rclone_path(self.link)
            and not is_gdrive_link(self.link)
            and not self.link.endswith(".torrent")
            and file_ is None
            and not is_gdrive_id(self.link)
        ):
            if self.is_torbox:
                try:
                    resolved = await torbox_resolve(
                        self.link,
                        is_cancelled=lambda: self.is_cancelled,
                    )
                    self._torbox_web_id = resolved.get("torbox_web_id", 0)
                    self.link = resolved
                except DirectDownloadLinkException as e:
                    msg = str(e)
                    LOGGER.info(msg)
                    if msg.startswith("ERROR:"):
                        await send_message(self.message, msg)
                    await self.remove_from_same_dir()
                    return
                except Exception as e:
                    await send_message(self.message, e)
                    await self.remove_from_same_dir()
                    return

            if self.is_alldebrid:
                try:
                    resolved = await alldebrid_resolve(self.link)
                    if isinstance(resolved, str):
                        self.link = resolved
                        LOGGER.info(f"AllDebrid link: {self.link}")
                    else:
                        self.link = resolved
                except DirectDownloadLinkException as e:
                    msg = str(e)
                    LOGGER.info(msg)
                    if msg.startswith("ERROR:"):
                        await send_message(self.message, msg)
                        await self.remove_from_same_dir()
                        return
                except Exception as e:
                    await send_message(self.message, e)
                    await self.remove_from_same_dir()
                    return

            if isinstance(self.link, str):
                _terabox_cdn = any(h in self.link for h in (
                    ".1024terabox.com/", ".terabox.com/file/",
                    ".1024tera.com/", ".teraboxapp.com/",
                    "dm-d.terabox.com/", "kul-ddata.1024terabox.com/",
                    "data.1024terabox.com/", "data.1024tera.com/"))
                # TeraBox CDN dlinks return 403 without the account cookie and a
                # dubox User-Agent, so get_content_type() sees 403 and skips the
                # resolver. Attach the required headers up-front instead.
                if _terabox_cdn:
                    headers.extend([
                        "user-agent: dubox;P2SP;2.2.91.249;dubox;4.2.0.1;I2404;android-android;16;JSbridge1.0.10;jointbridge;1.1.39;",
                        "referer: https://www.terabox.com/",
                    ])
                    try:
                        _tb_cookie = []
                        if ospath.isfile("cookies.txt"):
                            with open("cookies.txt") as _cf:
                                for _line in _cf:
                                    _raw = _line.strip()
                                    if not _raw:
                                        continue
                                    if _raw.startswith("#HttpOnly_"):
                                        _raw = _raw[len("#HttpOnly_"):]
                                    elif _raw.startswith("#"):
                                        continue
                                    _cols = _raw.split("\t")
                                    if len(_cols) >= 7 and "terabox" in _cols[0] or (len(_cols) >= 6 and "terabox" in _cols[0]):
                                        _tb_cookie.append(f"{_cols[-2]}={_cols[-1]}")
                        if _tb_cookie:
                            headers.append("cookie: " + "; ".join(_tb_cookie))
                            LOGGER.info(f"TeraBox cookie attached ({len(_tb_cookie)} cookies)")
                    except Exception as _e:
                        LOGGER.info(f"TeraBox cookie read error: {_e}")
                    LOGGER.info(f"TeraBox CDN link: {self.link[:90]}")
                    content_type = None
                else:
                    content_type = await get_content_type(self.link)
                if not _terabox_cdn and (content_type is None or re_match(
                    r"text/html|text/plain", content_type
                )):
                    try:
                        self.link = await sync_to_async(
                            direct_link_generator, self.link
                        )
                        if isinstance(self.link, tuple):
                            self.link, headers = self.link
                        elif isinstance(self.link, str):
                            LOGGER.info(f"Generated link: {self.link}")
                    except DirectDownloadLinkException as e:
                        e = str(e)
                        if "This link requires a password!" not in e:
                            LOGGER.info(e)
                        if e.startswith("ERROR:"):
                            await send_message(self.message, e)
                            await self.remove_from_same_dir()
                            return
                    except Exception as e:
                        await send_message(self.message, e)
                        await self.remove_from_same_dir()
                        return

        if file_ is not None:
            await TelegramDownloadHelper(self).add_download(
                reply_to, f"{path}/", session
            )
        elif isinstance(self.link, dict):
            await add_direct_download(self, path)
        elif self.is_jd:
            await add_jd_download(self, path)
        elif self.is_qbit:
            await add_qb_torrent(self, path, ratio, seed_time)
        elif self.is_nzb:
            await add_nzb(self, path)
        elif is_rclone_path(self.link):
            await add_rclone_download(self, f"{path}/")
        elif is_gdrive_link(self.link) or is_gdrive_id(self.link):
            await add_gd_download(self, path)
        elif is_tldv_link(self.link):
            await add_tldv_download(self, path, headers)
        elif isinstance(self.link, str) and "vidara.to/" in self.link:
            await add_vidara_download(self, path)
        elif isinstance(self.link, str) and ".m3u8" in self.link:
            await add_hls_download(self, path, headers)
        else:
            ussr = args["-au"]
            pssw = args["-ap"]
            if ussr or pssw:
                auth = f"{ussr}:{pssw}"
                headers.extend(
                    [f"authorization: Basic {b64encode(auth.encode()).decode('ascii')}"]
                )
            await add_aria2_download(self, path, headers, ratio, seed_time)


async def mirror(client, message):
    bot_loop.create_task(Mirror(client, message).new_event())


async def qb_mirror(client, message):
    bot_loop.create_task(Mirror(client, message, is_qbit=True).new_event())


async def jd_mirror(client, message):
    bot_loop.create_task(Mirror(client, message, is_jd=True).new_event())


async def nzb_mirror(client, message):
    bot_loop.create_task(Mirror(client, message, is_nzb=True).new_event())


async def leech(client, message):
    bot_loop.create_task(Mirror(client, message, is_leech=True).new_event())


async def qb_leech(client, message):
    bot_loop.create_task(
        Mirror(client, message, is_qbit=True, is_leech=True).new_event()
    )


async def jd_leech(client, message):
    bot_loop.create_task(Mirror(client, message, is_leech=True, is_jd=True).new_event())


async def nzb_leech(client, message):
    bot_loop.create_task(
        Mirror(client, message, is_leech=True, is_nzb=True).new_event()
    )
