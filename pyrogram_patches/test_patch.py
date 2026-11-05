import re, asyncio, time, os, importlib.util
src = open("/app/config.py").read()
api = int(re.search(r"TELEGRAM_API\s*=\s*(\d+)", src).group(1))
hsh = re.search(r'TELEGRAM_HASH\s*=\s*"([^"]+)"', src).group(1)
sess = re.search(r'USER_SESSION_STRING\s*=\s*"([^"]+)"', src).group(1)

from pyrogram import Client
from pyrogram.methods.advanced.save_file import SaveFile

spec = importlib.util.spec_from_file_location("sf_patched", "/tmp/save_file_patched.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
SaveFile.save_file = m.SaveFile.save_file
print("PATCHED save_file bound OK")


async def main():
    c = Client(":mempatch", api, hsh, session_string=sess, no_updates=True)
    await c.start()
    f = "/tmp/test100.bin"
    t = time.time()
    res = await c.save_file(f)
    dt = time.time() - t
    sz = os.path.getsize(f)
    print(f"100MB: {sz/1048576:.0f}MB / {dt:.1f}s = {sz/dt/1048576:.2f} MB/s -> {type(res).__name__}")
    await c.stop()

asyncio.run(main())
