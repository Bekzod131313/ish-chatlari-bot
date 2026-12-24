"""Sozlamalar. Hammasi muhit o'zgaruvchilaridan (Render > Environment) o'qiladi.
Kodning ichida hech qanday kalit yo'q va bo'lmasligi kerak."""

import os
from dataclasses import dataclass, field

MAJBURIY = ("API_ID", "API_HASH", "SESSION_STRING", "SHEET_URL", "SHEET_SECRET")


@dataclass
class Sozlama:
    # Kalitlar repr=False: tasodifan logga chiqib ketmasin
    api_id: int = 0
    api_hash: str = field(default="", repr=False)
    session: str = field(default="", repr=False)
    sheet_url: str = field(default="", repr=False)
    sheet_secret: str = field(default="", repr=False)
    ovoz_xizmati: str = "yoq"
    ovoz_kaliti: str = field(default="", repr=False)
    papka: str = "Ish"
    utc_farqi: int = 5  # O'zbekistonda yozgi vaqt yo'q
    ovoz_max_daqiqa: int = 30
    yozish_soniya: int = 20
    tekshiruv_daqiqa: int = 10
    # Yangi versiya qo'yilganda Render eski nusxani yangisi ishga tushgandan
    # 60 soniya keyin to'xtatadi. Bitta sessiya ikki joydan birga ulansa,
    # Telegram uni bekor qilishi mumkin, shuning uchun shuncha kutamiz.
    kutish_soniya: int = 90
    yetishmaydi: list = field(default_factory=list)


def oqi(muhit=os.environ) -> Sozlama:
    def ol(nom, asosiy=""):
        return (muhit.get(nom) or "").strip() or asosiy

    def son(nom, asosiy):
        try:
            return int(ol(nom, str(asosiy)))
        except ValueError:
            return asosiy

    s = Sozlama(
        api_id=son("API_ID", 0),
        api_hash=ol("API_HASH"),
        session=ol("SESSION_STRING"),
        sheet_url=ol("SHEET_URL"),
        sheet_secret=ol("SHEET_SECRET"),
        ovoz_xizmati=ol("OVOZ_XIZMATI", "yoq").lower(),
        ovoz_kaliti=ol("OVOZ_KALITI"),
        papka=ol("PAPKA", "Ish"),
        utc_farqi=son("UTC_FARQI", 5),
        ovoz_max_daqiqa=son("OVOZ_MAX_DAQIQA", 30),
        kutish_soniya=son("KUTISH_SONIYA", 90),
    )
    s.yetishmaydi = [n for n in MAJBURIY if not ol(n)]
    if not s.api_id and "API_ID" not in s.yetishmaydi:
        s.yetishmaydi.append("API_ID (raqam bo'lishi kerak)")
    return s
