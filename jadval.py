"""Google jadval bilan aloqa (jadvalga ulangan Apps Script orqali).

Xabarlar navbatda turadi va guruh bo'lib yuboriladi. Jadval javob bermasa,
xabar navbatda qoladi. Takror yuborilgan xabarni skript o'zi tashlab yuboradi."""

import json
import logging

import aiohttp

log = logging.getLogger("jadval")

MAX_NAVBAT = 5000
MAX_MATN = 45000  # bitta katakka 50 000 belgi sig'adi


class Jadval:
    def __init__(self, http: aiohttp.ClientSession, url: str, secret: str):
        self.http, self.url, self.secret = http, url, secret
        self.navbat: list[dict] = []
        self.yozildi = 0
        self.oxirgi_xato = ""

    async def _yubor(self, **tana) -> str:
        """Skript javobini qaytaradi. Xato bo'lsa RuntimeError."""
        # Apps Script javobni boshqa manzilga yo'naltirib beradi, aiohttp o'zi boradi
        try:
            async with self.http.post(
                self.url,
                json={"secret": self.secret, **tana},
                timeout=aiohttp.ClientTimeout(total=90),
            ) as r:
                matn = (await r.text()).strip()
                if r.status != 200:
                    raise RuntimeError(f"jadval javobi {r.status}")
        except (aiohttp.ClientError, TimeoutError) as e:
            # Xato matnida manzil bo'lishi mumkin, faqat turini yozamiz
            raise RuntimeError(f"jadvalga ulanib bo'lmadi ({type(e).__name__})") from None
        if matn == "forbidden":
            raise RuntimeError("SHEET_SECRET jadvaldagi so'z bilan bir xil emas")
        if not matn.startswith(("ok", "{")):
            raise RuntimeError("jadval kutilmagan javob berdi (ruxsat 'Anyone' emasmi?)")
        return matn

    def qosh(self, qator: dict) -> None:
        qator["matn"] = (qator.get("matn") or "")[:MAX_MATN]
        if len(self.navbat) >= MAX_NAVBAT:
            self.navbat.pop(0)
            self.oxirgi_xato = "navbat to'lib ketdi, eski xabar tushib qoldi"
        self.navbat.append(qator)

    async def yoz(self) -> None:
        while self.navbat:
            guruh = self.navbat[:100]
            try:
                await self._yubor(rows=guruh)
            except RuntimeError as e:
                self.oxirgi_xato = str(e)
                log.warning("Yozilmadi, keyin qayta urinaman: %s", e)
                return
            ketdi = {id(q) for q in guruh}  # shu orada yangi xabar kelgan bo'lishi mumkin
            self.navbat = [q for q in self.navbat if id(q) not in ketdi]
            self.yozildi += len(guruh)
            self.oxirgi_xato = ""

    async def oxirgi_holat(self) -> tuple[set[str], str]:
        """Jadvaldagi so'nggi xabar ID'lari va eng oxirgi vaqt (bo'sh bo'lsa "")."""
        j = json.loads(await self._yubor(holat_ol=True))
        return set(j.get("idlar", [])), j.get("oxirgi", "")

    async def holat_yoz(self, holat: dict) -> None:
        try:
            await self._yubor(holat_yoz=holat)
        except RuntimeError as e:
            self.oxirgi_xato = str(e)
