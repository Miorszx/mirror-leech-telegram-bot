import re, asyncio, time, os, importlib.util
src = open("/app/config.py").read()
api = int(re.search(r"TELEGRAM_API\s*=\s*(\d+)", src).group(1))
hsh = re.search(r'TELEGRAM_HASH\s*=\s*"([^"]+)"', src).group(1)
sess = re.search(r'USER_SESSION_STRING\s*=\s*"([^"]+)"', src).group(1)
from pyrogram import Client
from pyrogram.methods.advanced.save_file import SaveFile
spec = importlib.util.spec_from_file_location("sf", "/tmp/save_file_patched.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
SaveFile.save_file = m.SaveFile.save_file
async def one(c, f, label):
    t = time.time(); res = await c.save_file(f); dt = time.time()-t
    sz = os.path.getsize(f)
    print(f"{label}: {sz/1048576:.0f}MB / {dt:.1f}s = {sz/dt/1048576:.2f} MB/s")
async def main():
    c = Client(":mem250", api, hsh, session_string=sess, no_updates=True); await c.start()
    await one(c, "/tmp/test250.bin", "PATCHED 250MB (4 workers)")
    await c.stop()
asyncio.run(main())
