from .. import user_data
from ..core.config_manager import Config
from ..helper.ext_utils.bot_utils import update_user_ldata, new_task
from ..helper.ext_utils.db_handler import database
from ..helper.telegram_helper.bot_commands import BotCommands
from ..helper.telegram_helper.message_utils import send_message


def _jd_access_ids():
    """Ids listed in Config.JD_ACCESS_USERS (comma separated)."""
    ids = set()
    for chunk in str(Config.JD_ACCESS_USERS or "").replace(" ", "").split(","):
        if chunk:
            try:
                ids.add(int(chunk))
            except ValueError:
                pass
    return ids


@new_task
async def authorize(_, message):
    msg = message.text.split()
    thread_id = None
    try:
        if len(msg) > 1:
            if "|" in msg:
                chat_id, thread_id = list(map(int, msg[1].split("|")))
            else:
                chat_id = int(msg[1].strip())
        elif (
            reply_to := message.reply_to_message
        ) and reply_to.id != message.message_thread_id:
            chat_id = (
                reply_to.from_user.id if reply_to.from_user else reply_to.sender_chat.id
            )
        else:
            if message.topic_message:
                thread_id = message.message_thread_id
            chat_id = message.chat.id
        if chat_id in user_data and user_data[chat_id].get("AUTH"):
            if (
                thread_id is not None
                and thread_id in user_data[chat_id].get("thread_ids", [])
                or thread_id is None
            ):
                msg = "Already Authorized!"
            else:
                if "thread_ids" in user_data[chat_id]:
                    user_data[chat_id]["thread_ids"].append(thread_id)
                else:
                    user_data[chat_id]["thread_ids"] = [thread_id]
                msg = "Authorized"
        else:
            update_user_ldata(chat_id, "AUTH", True)
            if thread_id is not None:
                update_user_ldata(chat_id, "thread_ids", [thread_id])
            await database.update_user_data(chat_id)
            msg = "Authorized"
    except Exception as e:
        msg = f"Error: {e}"
    await send_message(message, msg)


@new_task
async def unauthorize(_, message):
    msg = message.text.split()
    thread_id = None
    try:
        if len(msg) > 1:
            if "|" in msg:
                chat_id, thread_id = list(map(int, msg[1].split("|")))
            else:
                chat_id = int(msg[1].strip())
        elif (
            reply_to := message.reply_to_message
        ) and reply_to.id != message.message_thread_id:
            chat_id = (
                reply_to.from_user.id if reply_to.from_user else reply_to.sender_chat.id
            )
        else:
            if message.topic_message:
                thread_id = message.message_thread_id
            chat_id = message.chat.id
        if chat_id in user_data and user_data[chat_id].get("AUTH"):
            if thread_id is not None and thread_id in user_data[chat_id].get(
                "thread_ids", []
            ):
                user_data[chat_id]["thread_ids"].remove(thread_id)
            else:
                update_user_ldata(chat_id, "AUTH", False)
            await database.update_user_data(chat_id)
            msg = "Unauthorized"
        else:
            msg = "Already Unauthorized! Authorized Chats added from config must be removed from config."
    except Exception as e:
        msg = f"Error: {e}"
    await send_message(message, msg)


@new_task
async def add_sudo(_, message):
    id_ = ""
    msg = message.text.split()
    try:
        if len(msg) > 1:
            id_ = int(msg[1].strip())
        elif reply_to := message.reply_to_message:
            id_ = reply_to.from_user.id if reply_to.from_user else reply_to.sender_chat.id
        if id_:
            if id_ in user_data and user_data[id_].get("SUDO"):
                msg = "Already Sudo!"
            else:
                update_user_ldata(id_, "SUDO", True)
                await database.update_user_data(id_)
                msg = "Promoted as Sudo"
        else:
            msg = "Give ID or Reply To message of whom you want to Promote."
    except Exception as e:
        msg = f"Error: {e}"
    await send_message(message, msg)


@new_task
async def remove_sudo(_, message):
    id_ = ""
    msg = message.text.split()
    try:
        if len(msg) > 1:
            id_ = int(msg[1].strip())
        elif reply_to := message.reply_to_message:
            id_ = reply_to.from_user.id if reply_to.from_user else reply_to.sender_chat.id
        if id_:
            if id_ in user_data and user_data[id_].get("SUDO"):
                update_user_ldata(id_, "SUDO", False)
                await database.update_user_data(id_)
                msg = "Demoted"
            else:
                msg = "Already Not Sudo! Sudo users added from config must be removed from config."
        else:
            msg = "Give ID or Reply To message of whom you want to remove from Sudo"
    except Exception as e:
        msg = f"Error: {e}"
    await send_message(message, msg)


@new_task
async def grant_jd(_, message):
    """Owner grants JDownloader panel access to one user."""
    id_ = ""
    msg = message.text.split()
    try:
        if len(msg) > 1:
            id_ = int(msg[1].strip())
        elif reply_to := message.reply_to_message:
            id_ = (
                reply_to.from_user.id
                if reply_to.from_user
                else reply_to.sender_chat.id
            )
        if id_:
            if id_ in _jd_access_ids():
                msg = f"{id_} already has JD access (config list)."
            else:
                update_user_ldata(id_, "JD_ACCESS", True)
                await database.update_user_data(id_)
                msg = (
                    f"JD panel access granted to {id_}.\n"
                    f"Live now. Survives restart only with DATABASE_URL set - "
                    f"otherwise add the id to JD_ACCESS_USERS in config."
                )
        else:
            msg = (
                "Give ID or reply to the user's message.\n"
                f"Usage: /{BotCommands.GrantJdCommand} <user_id>"
            )
    except Exception as e:
        msg = f"Error: {e}"
    await send_message(message, msg)


@new_task
async def revoke_jd(_, message):
    """Owner removes JDownloader panel access from one user."""
    id_ = ""
    msg = message.text.split()
    try:
        if len(msg) > 1:
            id_ = int(msg[1].strip())
        elif reply_to := message.reply_to_message:
            id_ = (
                reply_to.from_user.id
                if reply_to.from_user
                else reply_to.sender_chat.id
            )
        if id_:
            update_user_ldata(id_, "JD_ACCESS", False)
            await database.update_user_data(id_)
            msg = f"JD panel access revoked for {id_}."
            if id_ in _jd_access_ids():
                msg += (
                    "\nThat id is still in Config.JD_ACCESS_USERS - "
                    "remove it there too, or access stays."
                )
        else:
            msg = (
                "Give ID or reply to the user's message.\n"
                f"Usage: /{BotCommands.RevokeJdCommand} <user_id>"
            )
    except Exception as e:
        msg = f"Error: {e}"
    await send_message(message, msg)


@new_task
async def list_jd(_, message):
    """Owner lists who currently has JDownloader panel access."""
    try:
        _Cfg = Config
        owner = _Cfg.OWNER_ID
        granted = sorted(
            uid for uid, d in user_data.items() if d.get("JD_ACCESS")
        )
        listed = sorted(_jd_access_ids())
        public = "ON" if _Cfg.JD_ACCESS_PUBLIC else "OFF"
        lines = [
            "<b>JDownloader panel access</b>",
            f"Owner: <code>{owner}</code> (always)",
            f"Public: <b>{public}</b>  (JD_ACCESS_PUBLIC)",
            "",
            "JD_ACCESS_USERS (config, survives restart):",
        ]
        lines.append(
            "  " + (", ".join(str(i) for i in listed) if listed else "kosong")
        )
        lines.append("")
        lines.append("Granted via /grantjd (live):")
        lines.append(
            "  " + (", ".join(str(i) for i in granted) if granted else "kosong")
        )
        msg = "\n".join(lines)
    except Exception as e:
        msg = f"Error: {e}"
    await send_message(message, msg)
