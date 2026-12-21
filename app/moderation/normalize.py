"""Поиск стоп-слов, которые пытаются спрятать.

Как прячут мат и оскорбления и что с этим делаем:
- регистр и «ё»:                 ДУРАК, ёбаный        -> нижний регистр, ё = е
- звёздочки и символы:           д*рак, х**, f*ck     -> символ * # % @ $ может заменять букву
- латиница вместо кириллицы:     дурaк (a латинская)  -> похожие буквы считаются одной
- цифры:                         6лять, sh1t, 3ло     -> похожие цифры считаются буквами
- растягивание:                  дууурак, fuuuck      -> повтор буквы схлопывается
- буквы через пробел или точку:  д у р а к, д.у.р.а.к -> одинаковый разделитель между буквами
- транслит:                      blyat, suka, nahuy   -> латиница переводится в кириллицу
- невидимые символы:             ду\u200bрак          -> удаляются

Слово ищется как начало слова: «лох» не найдётся в «плохо», «сука» не найдётся в «сукно».
"""

import re
import unicodedata
from functools import lru_cache

# Какими символами подменяют букву. Ключ: буква стоп-слова.
LOOKALIKE: dict[str, str] = {
    # кириллица
    "а": "a@4", "б": "6b", "в": "b8", "е": "e", "з": "3z", "и": "u", "й": "uи",
    "к": "k", "м": "m", "н": "h", "о": "o0", "п": "n", "р": "p", "с": "c$",
    "т": "t", "у": "y", "х": "x", "ч": "4", "ш": "w", "ь": "b",
    # латиница
    "a": "а@4", "b": "в6", "c": "с(", "e": "е3", "g": "9", "h": "н", "i": "1!|l",
    "k": "к", "l": "1|", "m": "м", "o": "о0", "p": "р", "s": "$5", "t": "т7",
    "u": "уv", "x": "х", "y": "у",
}

# Символы-маски: могут заменить любую букву, кроме первой
MASKS = "*#%@$"

# Разделитель между буквами: «д у р а к», «д.у.р.а.к», «д-у-р-а-к»
SEPARATOR = r"[ .,\-_/|+~]{0,3}"

INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u2060\ufeff]")
REPEATED_LETTER = re.compile(r"([^\W\d_])\1+")

# Транслит: сначала длинные сочетания
TRANSLIT = [
    ("shch", "щ"), ("sch", "щ"), ("sh", "ш"), ("ch", "ч"), ("zh", "ж"), ("kh", "х"),
    ("ts", "ц"), ("ya", "я"), ("ja", "я"), ("yu", "ю"), ("ju", "ю"), ("yo", "е"),
    ("jo", "е"), ("ye", "е"), ("je", "е"),
    ("a", "а"), ("b", "б"), ("c", "ц"), ("d", "д"), ("e", "е"), ("f", "ф"), ("g", "г"),
    ("h", "х"), ("i", "и"), ("j", "й"), ("k", "к"), ("l", "л"), ("m", "м"), ("n", "н"),
    ("o", "о"), ("p", "п"), ("q", "к"), ("r", "р"), ("s", "с"), ("t", "т"), ("u", "у"),
    ("v", "в"), ("w", "в"), ("x", "х"), ("z", "з"), ("'", "ь"),
]
TRANSLIT_RE = re.compile("|".join(re.escape(src) for src, _ in TRANSLIT) + "|y")
TRANSLIT_MAP = dict(TRANSLIT)
VOWELS = "аеиоуыэюя"


def basic(text: str) -> str:
    """Нижний регистр, ё = е, без невидимых символов, «широкие» символы как обычные."""
    text = unicodedata.normalize("NFKC", text)
    return INVISIBLE.sub("", text).lower().replace("ё", "е")


def squeeze(text: str) -> str:
    """Схлопывает повтор буквы: «дууурак» -> «дурак». Цифры и символы не трогаем."""
    return REPEATED_LETTER.sub(r"\1", text)


def translit(text: str) -> str:
    """Латиница в кириллицу: «blyat» -> «блят», «nahuy» -> «нахуй»."""
    out: list[str] = []

    def replace(m: re.Match) -> str:
        src = m.group(0)
        if src == "y":
            # «y» после гласной это «й» (nahuy), иначе «ы»
            return "й" if out and out[-1][-1:] in VOWELS else "ы"
        return TRANSLIT_MAP[src]

    pos = 0
    for m in TRANSLIT_RE.finditer(text):
        out.append(text[pos : m.start()])
        out.append(replace(m))
        pos = m.end()
    out.append(text[pos:])
    return "".join(out)


def views(text: str) -> tuple[str, str]:
    """Два варианта текста для поиска: как написано и после транслита."""
    t = squeeze(basic(text))
    return t, squeeze(translit(t))


@lru_cache(maxsize=2048)
def pattern(word: str) -> re.Pattern:
    """Регулярное выражение для стоп-слова со всеми способами маскировки."""
    word = squeeze(basic(word.strip()))
    parts = []
    for i, ch in enumerate(word):
        if ch == " ":
            parts.append(r"\s+")
            continue
        chars = ch + LOOKALIKE.get(ch, "") + (MASKS if i else "")
        parts.append("[" + re.escape(chars) + "]")
    if " " in word or len(parts) < 2:
        body = "".join(parts)
    else:
        # Разделитель между всеми буквами одинаковый: «иди отсюда» не станет «идиот»
        body = parts[0] + f"(?P<sep>{SEPARATOR})" + "(?P=sep)".join(parts[1:])
    return re.compile(r"(?<!\w)" + body)


def contains(text_views: tuple[str, str], word: str) -> bool:
    p = pattern(word)
    return any(p.search(v) for v in text_views)


def is_plain(text: str, word: str) -> bool:
    """Слово написано прямо, без маскировки."""
    return re.search(r"(?<!\w)" + re.escape(basic(word)), basic(text)) is not None
