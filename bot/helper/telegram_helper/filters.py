from pyrogram.filters import create

from ... import user_data, auth_chats, sudo_users
from ...core.config_manager import Config


class CustomFilters:
    async def owner_filter(self, _, update):
        user = update.from_user or update.sender_chat
        return user.id == Config.OWNER_ID

    owner = create(owner_filter)

    async def authorized_user(self, _, update):
        user = update.from_user or update.sender_chat
        uid = user.id
        chat_id = update.chat.id
        thread_id = update.message_thread_id if update.topic_message else None
        return bool(
            uid == Config.OWNER_ID
            or (
                uid in user_data
                and (
                    user_data[uid].get("AUTH", False)
                    or user_data[uid].get("SUDO", False)
                )
            )
            or (
                chat_id in user_data
                and user_data[chat_id].get("AUTH", False)
                and (
                    thread_id is None
                    or thread_id in user_data[chat_id].get("thread_ids", [])
                )
            )
            or uid in sudo_users
            or uid in auth_chats
            or chat_id in auth_chats
            and (
                auth_chats[chat_id]
                and thread_id
                and thread_id in auth_chats[chat_id]
                or not auth_chats[chat_id]
            )
        )

    authorized = create(authorized_user)

    async def sudo_user(self, _, update):
        user = update.from_user or update.sender_chat
        uid = user.id
        return bool(
            uid == Config.OWNER_ID
            or uid in user_data
            and user_data[uid].get("SUDO")
            or uid in sudo_users
        )

    sudo = create(sudo_user)

    async def jd_panel_user_filter(self, _, update):
        """Reach /usettings: any authorized user, plus anyone the owner has
        given JDownloader panel access to.

        The panel is reached from /usettings, which is normally authorized-only.
        A user granted JD_ACCESS but not AUTH would otherwise hold a permission
        they cannot exercise. This opens exactly that one menu - not the bot.
        """
        if await CustomFilters().authorized_user(_, update):
            return True
        user = update.from_user or update.sender_chat
        uid = user.id
        if uid == Config.OWNER_ID:
            return True
        if Config.JD_ACCESS_PUBLIC:
            return True
        for chunk in str(Config.JD_ACCESS_USERS or "").replace(" ", "").split(","):
            if chunk:
                try:
                    if int(chunk) == uid:
                        return True
                except ValueError:
                    pass
        return bool(user_data.get(uid, {}).get("JD_ACCESS", False))

    jd_panel_user = create(jd_panel_user_filter)
