import re, asyncio, time, os
src = open("/app/config.py").read()
api = int(re.search(r"TELEGRAM_API\s*=\s*(\d+)", src).group(1))
hsh = re.search(r'TELEGRAM_HASH\s*=\s*"([^"]+)"', src).group(1)
sess = re.search(r'USER_SESSION_STRING\s*=\s*"([^"]+)"', src).group(1)
# import the repo patch exactly like the bot does at startup
from bot.core import parallel_upload  # noqa
from pyrogram import Client
async def main():
    c = Client(":meme2e", api, hsh, session_string=sess, no_updates=True)
    await c.start()
    for f, label in [("/tmp/test100.bin","100MB")]:
        t=time.time(); res=await c.save_file(f); dt=time.time()-t
        sz=os.path.getsize(f)
        print(f"[REPO PATCH] {label}: {sz/1048576:.0f}MB / {dt:.1f}s = {sz/dt/1048576:.2f} MB/s -> {type(res).__name__}")
    await c.stop()
asyncio.run(main())
