"""Telegram qismi: faqat bitta papkadagi ("Ish") chatlarni o'qiydi.

Bot faqat o'qiydi. Hech kimga yozmaydi, xabarni "o'qildi" qilmaydi.

Xabar ikki yo'l bilan keladi:
 1. Telegram'dan darhol (yangi xabar hodisasi);
 2. har 10 daqiqada va har ishga tushganda oxirgi xabarlarni qayta ko'rish.
Ikkinchisi server uxlab qolgan yoki aloqa uzilgan paytdagi xabarlarni topadi."""

import asyncio
import logging
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

from telethon import TelegramClient, events, utils
from telethon.errors import AuthKeyDuplicatedError, AuthKeyError, UnauthorizedError
from telethon.sessions import StringSession
from telethon.tl.functions.messages import GetDialogFiltersRequest
from telethon.tl.types import DialogFilter, DialogFilterChatlist, InputPeerSelf

from ovoz import Doimiy, Vaqtincha

log = logging.getLogger("kuzatuv")

ZAXIRA = timedelta(hours=3)  # jadvaldagi oxirgi vaqtdan shuncha orqadan qarab chiqamiz
CHAT_CHEGARA = 1000
OVOZ_URINISH = 3


def ism(kim) -> str:
    if kim is None:
        return ""
    if getattr(kim, "title", None):
        return kim.title
    toliq = f"{getattr(kim, 'first_name', '') or ''} {getattr(kim, 'last_name', '') or ''}"
    return toliq.strip() or getattr(kim, "username", "") or ""


def turi(m) -> str:
    """Xabar turi, jadvalning Turi ustuni uchun."""
    if m.web_preview:  # havola: matn, garchi ichida rasm ko'rinsa ham
        return "matn"
    if m.voice:
        s = int((m.file.duration if m.file else 0) or 0)
        return f"ovoz {s // 60}:{s % 60:02d}"
    if m.photo:
        return "rasm"
    if m.video_note:
        return "dumaloq video"
    if m.sticker:
        return "stiker"
    if m.gif:
        return "gif"
    if m.video:
        return "video"
    if m.audio:
        return "audio"
    if m.geo or m.venue:
        return "joylashuv"
    if m.contact:
        return "kontakt"
    if m.document:
        return "fayl"
    return "matn"


def matni(m) -> str:
    matn = m.raw_text or ""
    if not m.voice and not m.web_preview and m.document and m.file and m.file.name:
        return f"[{m.file.name}] {matn}".strip()
    joy = m.venue or None
    if joy:
        return f"[{joy.title}, {joy.address}] {matn}".strip()
    return matn


class Kuzatuv:
    def __init__(self, s, jadval, ovoz, client=None):
        self.s, self.jadval, self.ovoz = s, jadval, ovoz
        self.tz = timezone(timedelta(hours=s.utc_farqi))
        self.client = client or TelegramClient(
            StringSession(s.session), s.api_id, s.api_hash,
            device_model="Ish chatlari boti", app_version="1.0",
        )
        self.chatlar: set[int] = set()
        self.papka_bor = False
        self.papka_izoh = ""
        self.men = 0
        self.korilgan: OrderedDict[str, None] = OrderedDict()
        self.ovoz_navbat: asyncio.Queue = asyncio.Queue()
        self.ovoz_ok = self.ovoz_xato = 0
        self.holat = "ishga tushmoqda"
        self.oxirgi_tekshiruv: datetime | None = None
        self.boshlangich_olindi = False

    # --- papka ---
    async def papkani_oqi(self) -> None:
        j = await self.client(GetDialogFiltersRequest())
        kerak = self.s.papka.strip().lower()
        for f in getattr(j, "filters", j):
            if not isinstance(f, (DialogFilter, DialogFilterChatlist)):
                continue
            nom = getattr(f.title, "text", None) or str(f.title)
            if nom.strip().lower() != kerak:
                continue
            topildi = set()
            # Papkada qadalgan chatlar alohida ro'yxatda keladi
            for p in [*(f.pinned_peers or []), *(f.include_peers or [])]:
                topildi.add(self.men if isinstance(p, InputPeerSelf) else utils.get_peer_id(p))
            self.chatlar = topildi
            self.papka_bor = True
            # "Barcha guruhlar" kabi umumiy belgilar bo'yicha chat olinmaydi:
            # shaxsiy chatlar tasodifan tushib qolmasin
            umumiy = any(getattr(f, b, None) for b in
                         ("contacts", "non_contacts", "groups", "broadcasts", "bots"))
            self.papka_izoh = "papkaga chatlarni bittalab qo'shing" if umumiy else ""
            return
        # Papka o'chirilgan yoki nomi o'zgargan: eski ro'yxat bilan davom etmaymiz
        self.chatlar, self.papka_bor = set(), False

    # --- xabar ---
    def _belgila(self, xid: str) -> bool:
        """Xabar birinchi marta ko'rilsa True."""
        if xid in self.korilgan:
            return False
        self.korilgan[xid] = None
        while len(self.korilgan) > 50000:
            self.korilgan.popitem(last=False)
        return True

    async def qabul(self, m) -> None:
        if m.chat_id not in self.chatlar or getattr(m, "action", None):
            return
        xid = f"{m.chat_id}:{m.id}"
        if not self._belgila(xid):
            return
        try:
            chat, kim = await m.get_chat(), await m.get_sender()
        except Exception as e:
            log.warning("Chat nomini olib bo'lmadi: %s", type(e).__name__)
            chat = kim = None
        qator = {
            "vaqt": m.date.astimezone(self.tz).strftime("%Y-%m-%d %H:%M:%S"),
            "chat": "Saqlangan xabarlar" if m.chat_id == self.men else ism(chat),
            "yuboruvchi": "Men" if m.out or m.chat_id == self.men else ism(kim),
            "turi": turi(m),
            "matn": matni(m),
            "xabar_id": xid,
        }
        if m.voice and self.ovoz.yoqilgan:
            soniya = int((m.file.duration if m.file else 0) or 0)
            if soniya > self.s.ovoz_max_daqiqa * 60:
                qator["matn"] = "[matnga aylanmadi: ovoz juda uzun]"
            else:
                self.ovoz_navbat.put_nowait((m, qator, soniya))
                return
        elif m.voice:
            qator["matn"] = "[ovozli xabar]"
        self.jadval.qosh(qator)

    async def ovoz_ishchi(self) -> None:
        while True:
            m, qator, soniya = await self.ovoz_navbat.get()
            await self._bitta_ovoz(m, qator, soniya)

    async def _bitta_ovoz(self, m, qator, soniya, tanaffus=30) -> None:
        sabab = ""
        for urinish in range(1, OVOZ_URINISH + 1):
            try:
                baytlar = await m.download_media(file=bytes)
                if not baytlar:
                    sabab = "ovozni yuklab bo'lmadi"
                    break
                mime = (m.file.mime_type if m.file else "") or "audio/ogg"
                qator["matn"] = await self.ovoz.matnga(baytlar, soniya, mime)
                self.ovoz_ok += 1
                self.jadval.qosh(qator)
                return
            except Doimiy as e:
                sabab = str(e)
                break
            except Vaqtincha as e:
                sabab = str(e)
            except Exception as e:
                sabab = type(e).__name__
            if urinish < OVOZ_URINISH:
                await asyncio.sleep(tanaffus * urinish * urinish)
        self.ovoz_xato += 1
        log.warning("Ovoz matnga aylanmadi: %s", sabab)
        qator["matn"] = f"[matnga aylanmadi: {sabab}]"
        self.jadval.qosh(qator)

    # --- o'tkazib yuborilganlarni topish ---
    async def qayta_kor(self, dan: datetime) -> int:
        """`dan` vaqtidan beri kelgan, hali ko'rilmagan xabarlarni oladi."""
        oldin = len(self.korilgan)
        async for d in self.client.iter_dialogs(limit=300):
            if d.id not in self.chatlar or not d.date or d.date < dan:
                continue
            yangi = []
            async for m in self.client.iter_messages(d.id, limit=CHAT_CHEGARA):
                if m.date < dan:
                    break
                yangi.append(m)
            for m in reversed(yangi):
                await self.qabul(m)
        return len(self.korilgan) - oldin

    async def _boshlangich(self) -> datetime | None:
        """Qaysi vaqtdan qayta ko'rish kerakligini jadvaldan biladi."""
        idlar, oxirgi = await self.jadval.oxirgi_holat()
        for x in idlar:
            self._belgila(x)
        if not oxirgi:
            return None  # jadval bo'sh: eski yozishmalar olinmaydi, bugundan boshlaymiz
        return datetime.strptime(oxirgi, "%Y-%m-%d %H:%M:%S").replace(tzinfo=self.tz) - ZAXIRA

    async def bir_aylanish(self) -> None:
        if not self.client.is_connected():
            await self.client.connect()
        if not await self.client.is_user_authorized():
            raise UnauthorizedError(None, "sessiya")
        if not self.men:
            self.men = (await self.client.get_me()).id
        boshi = datetime.now(timezone.utc)
        await self.papkani_oqi()
        if not self.boshlangich_olindi:
            dan = await self._boshlangich()
            self.boshlangich_olindi = True
            if dan is None:
                dan = boshi
        else:
            dan = (self.oxirgi_tekshiruv or boshi) - timedelta(minutes=10)
        # Tekshiruv yarmida uzilsa, keyingisi shu vaqtdan qayta boshlaydi
        if self.oxirgi_tekshiruv is None:
            self.oxirgi_tekshiruv = dan
        soni = await self.qayta_kor(dan)
        if soni:
            log.info("Qayta ko'rishda %d ta xabar topildi", soni)
        self.oxirgi_tekshiruv = boshi
        self.holat = "ishlayapti" if self.papka_bor else f"'{self.s.papka}' papkasi topilmadi"

    def holat_qatori(self) -> dict:
        h = {
            "Bot holati": self.holat,
            "Oxirgi tekshiruv": datetime.now(self.tz).strftime("%Y-%m-%d %H:%M:%S"),
            "Papkadagi chatlar soni": len(self.chatlar),
            "Papka haqida": self.papka_izoh or "joyida",
            "Ovozdan matn": "yoqilgan" if self.ovoz.yoqilgan else "o'chiq",
            "Matnga aylangan ovozlar": self.ovoz_ok,
            "Aylanmagan ovozlar": self.ovoz_xato,
            "Ovoz navbati": self.ovoz_navbat.qsize(),
        }
        return h

    async def ishla(self) -> None:
        @self.client.on(events.NewMessage())
        async def _yangi(e):
            try:
                await self.qabul(e.message)
            except Exception as x:
                log.error("Xabarni olishda xato: %s", type(x).__name__)

        while True:
            kut = self.s.tekshiruv_daqiqa * 60
            try:
                await self.bir_aylanish()
            except (AuthKeyDuplicatedError, AuthKeyError, UnauthorizedError):
                self.holat = "Telegram sessiyasi bekor bo'lgan, qaytadan kirish kerak"
                log.error(self.holat)
            except Exception as e:
                self.holat = f"xato: {type(e).__name__}"
                if isinstance(e, RuntimeError):
                    self.holat = f"xato: {e}"
                log.error("%s", self.holat)
                kut = 60
            await self.jadval.holat_yoz(self.holat_qatori())
            await asyncio.sleep(kut)
