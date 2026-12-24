"""Ishga tushirish: python main.py"""

import asyncio
import json
import logging
import os
from types import SimpleNamespace

import aiohttp
from aiohttp import web

import sozlama
from jadval import Jadval
from kuzatuv import Kuzatuv
from ovoz import Ovoz

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("telethon").setLevel(logging.WARNING)
logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
log = logging.getLogger("main")

BOT = web.AppKey("bot", SimpleNamespace)


async def _yozish_aylanishi(jadval, soniya):
    while True:
        await asyncio.sleep(soniya)
        try:
            await jadval.yoz()
        except Exception as e:
            log.error("Yozishda xato: %s", type(e).__name__)


async def _telegram(b):
    await asyncio.sleep(b.s.kutish_soniya)
    try:
        b.kuzatuv = k = Kuzatuv(b.s, b.jadval, b.ovoz)
    except ValueError:  # Telethon kalit matnini o'qiy olmadi
        b.xato = "SESSION_STRING noto'g'ri nusxalangan"
        log.error(b.xato)
        return
    await asyncio.gather(k.ishla(), k.ovoz_ishchi())


async def _hayot(app):
    b = app[BOT]
    s = b.s
    ishlar = []
    async with aiohttp.ClientSession() as http:
        b.jadval = Jadval(http, s.sheet_url, s.sheet_secret)
        b.ovoz = Ovoz(http, s.ovoz_xizmati, s.ovoz_kaliti)
        if s.yetishmaydi:
            log.error("Render > Environment'da yetishmaydi: %s", ", ".join(s.yetishmaydi))
        else:
            ishlar = [
                asyncio.create_task(_telegram(b)),
                asyncio.create_task(_yozish_aylanishi(b.jadval, s.yozish_soniya)),
            ]
        yield
        # To'xtash: avval Telegram'dan uzilamiz, keyin navbatdagini yozamiz.
        # Ulgurmagan xabar yo'qolmaydi: keyingi ishga tushishda topiladi.
        for i in ishlar:
            i.cancel()
        await asyncio.gather(*ishlar, return_exceptions=True)
        if b.kuzatuv:
            try:
                await asyncio.wait_for(b.kuzatuv.client.disconnect(), 5)
            except Exception:
                pass
        try:
            await asyncio.wait_for(b.jadval.yoz(), 15)
        except Exception:
            pass


async def bosh(request):
    """Holat sahifasi. Ism, chat nomi va kalit ko'rsatilmaydi."""
    b = request.app[BOT]
    s, j, k = b.s, b.jadval, b.kuzatuv
    if s.yetishmaydi:
        holat = "sozlama yetishmaydi: " + ", ".join(s.yetishmaydi)
    elif b.xato:
        holat = b.xato
    elif k is None:
        holat = f"Telegram'ga ulanishdan oldin {s.kutish_soniya} soniya kutyapman"
    else:
        holat = k.holat
    return web.json_response(
        {
            "holat": holat,
            "chatlar_soni": len(k.chatlar) if k else 0,
            "papka_topildi": bool(k and k.papka_bor),
            "ovozdan_matn": b.ovoz.yoqilgan,
            "jadvalga_yozildi": j.yozildi,
            "navbatda": len(j.navbat),
            "jadval_xatosi": j.oxirgi_xato,
        },
        dumps=lambda x: json.dumps(x, ensure_ascii=False, indent=1),
    )


def yarat(s=None) -> web.Application:
    app = web.Application()
    app[BOT] = SimpleNamespace(
        s=s or sozlama.oqi(), jadval=None, ovoz=None, kuzatuv=None, xato="")
    app.router.add_get("/", bosh)
    app.cleanup_ctx.append(_hayot)
    return app


if __name__ == "__main__":
    web.run_app(yarat(), host="0.0.0.0", port=int(os.environ.get("PORT", "10000")))
