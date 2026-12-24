"""Ovozli xabarni matnga aylantirish.

OVOZ_XIZMATI=gapi    gapi.uz (o'zbek va rus tili)
OVOZ_XIZMATI=gemini  Google Gemini Transcribe
OVOZ_XIZMATI=yoq     aylantirilmaydi, jadvalda faqat ovoz kelgani yoziladi"""

import asyncio
import base64
import json

import aiohttp

GAPI = "https://console.gapi.uz/v1"
# Pullik qo'shimchalar yangi loyihada yoqiq turadi, bizga keragi yo'q
GAPI_SOZLAMA = {
    "diarization": False,
    "speaker_identification": False,
    "voice_events": False,
    "pii": False,
    "summary": False,
}
GEMINI = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "gemini-transcribe-1:generateContent"
)


class Vaqtincha(Exception):
    """Keyinroq qayta urinsa bo'ladigan xato."""


class Doimiy(Exception):
    """Qayta urinishdan foyda yo'q."""


class Ovoz:
    def __init__(self, http: aiohttp.ClientSession, xizmat: str, kalit: str):
        self.http, self.xizmat, self.kalit = http, xizmat, kalit
        self.yoqilgan = xizmat in ("gapi", "gemini") and bool(kalit)
        self.kutish = 5  # gapi natijasini so'rash oralig'i, soniya

    async def matnga(self, baytlar: bytes, soniya: int, mime: str) -> str:
        fn = self._gapi if self.xizmat == "gapi" else self._gemini
        try:
            matn = await fn(baytlar, soniya, mime or "audio/ogg")
        except (aiohttp.ClientError, TimeoutError) as e:
            raise Vaqtincha(type(e).__name__) from None
        matn = matn.strip()
        if not matn:
            raise Doimiy("ovozda gap eshitilmadi")
        return matn

    async def _sorov(self, usul: str, url: str, **kw) -> tuple[int, dict]:
        async with self.http.request(
            usul, url, timeout=aiohttp.ClientTimeout(total=240), **kw
        ) as r:
            try:
                j = json.loads(await r.text())
            except ValueError:
                j = {}
            if not isinstance(j, dict):
                j = {}
            if r.status in (401, 403):
                raise Doimiy("ovoz xizmati kaliti noto'g'ri")
            if r.status == 429 and j.get("error") == "insufficient_balance":
                raise Doimiy("ovoz xizmatida bugungi daqiqalar tugagan")
            if r.status == 429 or r.status >= 500:
                raise Vaqtincha(f"ovoz xizmati band ({r.status})")
            if r.status >= 400 and r.status != 409:
                raise Doimiy(f"ovoz xizmati xatosi ({r.status})")
            return r.status, j

    async def _gapi(self, baytlar: bytes, soniya: int, mime: str) -> str:
        bosh = {"Authorization": f"Bearer {self.kalit}"}
        forma = aiohttp.FormData()
        forma.add_field("file", baytlar, filename="ovoz.ogg", content_type=mime)
        forma.add_field("settings", json.dumps(GAPI_SOZLAMA))
        # 5 daqiqagacha bitta so'rovda, uzuni navbat orqali
        yol = "transcribe" if 0 < soniya <= 290 else "jobs"
        kod, j = await self._sorov("POST", f"{GAPI}/{yol}", data=forma, headers=bosh)
        if kod == 200 and "text" in j:
            return j["text"] or ""
        ish = str(j.get("job_id") or j.get("id") or "")
        if not ish.replace("-", "").replace("_", "").isalnum():
            raise Doimiy("ovoz xizmati kutilmagan javob berdi")
        for _ in range(180):
            await asyncio.sleep(self.kutish)
            _, h = await self._sorov("GET", f"{GAPI}/jobs/{ish}", headers=bosh)
            if h.get("state") == "done":
                kod, j = await self._sorov("GET", f"{GAPI}/jobs/{ish}/result", headers=bosh)
                if kod == 200:
                    return j.get("text") or ""
            elif h.get("state") in ("failed", "cancelled"):
                raise Doimiy("ovoz xizmati matn chiqara olmadi")
        raise Vaqtincha("ovoz xizmati uzoq javob bermadi")

    async def _gemini(self, baytlar: bytes, soniya: int, mime: str) -> str:
        if len(baytlar) > 14 * 1024 * 1024:  # base64 bilan 20 MB chegarasi
            raise Doimiy("ovoz juda katta")
        tana = {
            "contents": [{"parts": [{"inlineData": {
                "mimeType": mime, "data": base64.b64encode(baytlar).decode()}}]}],
            "generationConfig": {
                "audioTranscriptionConfig": {"languageCodes": ["uz-UZ", "ru-RU"]}},
        }
        _, j = await self._sorov(
            "POST", GEMINI, json=tana, headers={"x-goog-api-key": self.kalit})
        qismlar = ((j.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        return " ".join(q.get("text", "") for q in qismlar)
