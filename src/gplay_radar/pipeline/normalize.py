from __future__ import annotations

import re
import unicodedata

# Base English stopwords + per-language stopwords for EU / LATAM / SEA / MENA markets
STOPWORDS_BY_LANG: dict[str, set[str]] = {
    "en": {
        "a", "an", "and", "any", "app", "apps", "at", "best", "by", "choose", "download",
        "for", "free", "from", "get", "good", "home", "how", "in", "into", "is", "it",
        "more", "my", "new", "no", "of", "on", "online", "or", "our", "pro", "the", "to",
        "top", "with", "your", "you", "all", "one", "easy", "fast", "simple", "smart",
        "super", "ultra", "plus", "lite", "hd", "2024", "2025", "2026", "2027",
        "android", "phone", "mobile", "official", "real", "full", "make", "use",
    },
    "de": {
        "der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einem",
        "und", "oder", "für", "fur", "mit", "ohne", "von", "vom", "im", "in", "zu",
        "zum", "zur", "auf", "aus", "bei", "nach", "über", "kostenlos", "gratis",
        "deutsch", "neu", "neue", "beste", "bester", "bestes", "einfach", "einfacher",
        "einfache", "schnell", "schneller", "schnelle", "kostenlose", "mein", "meine",
    },
    "fr": {
        "le", "la", "les", "un", "une", "des", "du", "de", "d", "et", "ou", "pour",
        "avec", "sans", "en", "au", "aux", "sur", "par", "dans", "mon", "ma", "mes",
        "gratuit", "gratuite", "application", "meilleur", "facile", "rapide", "français",
    },
    "es": {
        "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al", "se",
        "y", "o", "para", "por", "con", "sin", "en", "sobre", "mi", "tu", "su",
        "gratis", "gratuito", "gratuita", "aplicacion", "aplicación", "mejor",
        "facil", "fácil", "rapido", "rápido", "como", "cómo", "español", "espanol",
    },
    "pt": {
        "o", "a", "os", "as", "ao", "aos", "se", "um", "uma", "uns", "umas", "de", "do",
        "da", "dos", "das", "no", "na", "nos", "nas", "e", "ou", "para", "por", "com",
        "sem", "em", "meu", "minha", "seu", "sua", "gratis", "grátis", "gratuito",
        "gratuita", "aplicativo", "melhor", "facil", "fácil", "rapido", "rápido", "como",
    },
    "id": {
        "yang", "dan", "atau", "di", "ke", "dari", "untuk", "dengan", "tanpa",
        "gratis", "aplikasi", "hp", "terbaik", "cara", "buat", "bisa", "mudah",
        "cepat", "offline", "terbaru", "indonesia", "kamu", "saya",
    },
    "tr": {
        "ve", "veya", "için", "icin", "ile", "bir", "bu", "en", "iyi", "ücretsiz",
        "ucretsiz", "bedava", "uygulama", "uygulaması", "uygulamasi", "türkçe",
        "turkce", "telefon", "nasıl", "nasil", "kolay", "hızlı", "hizli", "yeni",
    },
    "ar": {
        "في", "من", "على", "إلى", "الى", "مع", "بدون", "عن", "و", "أو", "او", "لك",
        "مجاني", "مجانا", "تطبيق", "برنامج", "للاندرويد", "أفضل", "افضل", "عربي",
        "الهاتف", "الجوال", "سهل", "سريع", "جديد", "الكل", "كل",
    },
    "vi": {
        "và", "hoặc", "cho", "của", "từ", "trong", "trên", "với", "không", "miễn", "phí",
        "ứng", "dụng", "tốt", "nhất", "dễ", "nhanh", "mới", "điện", "thoại", "android",
        "việt", "cách", "làm", "tải",
    },
    "th": {
        "และ", "หรือ", "สำหรับ", "ของ", "จาก", "ใน", "บน", "กับ", "ฟรี", "แอป", "แอพ",
        "ที่ดีที่สุด", "ง่าย", "เร็ว", "ใหม่", "มือถือ", "ภาษาไทย", "ดาวน์โหลด",
    },
    "pl": {
        "i", "lub", "dla", "z", "bez", "na", "w", "do", "od", "po", "za", "o", "mój",
        "moja", "darmowy", "darmowa", "darmowe", "za", "darmo", "aplikacja", "najlepszy",
        "prosty", "szybki", "nowy", "polski", "telefon",
    },
}

STOPWORDS = STOPWORDS_BY_LANG["en"]

EDGE_FILLERS_BY_LANG: dict[str, set[str]] = {
    "en": {
        "the", "a", "an", "and", "any", "at", "in", "on", "to", "for", "from",
        "your", "my", "our", "with", "of", "by", "get", "choose", "more", "all",
        "app", "apps", "pro", "2024", "2025", "2026", "2027",
    },
    "de": {
        "der", "die", "das", "und", "oder", "für", "mit", "ohne", "von", "im", "in",
        "zu", "auf", "am", "um", "an", "als", "auch", "app", "apps", "kostenlos",
        "gratis", "pro", "2025", "2026", "2027",
    },
    "fr": {
        "le", "la", "les", "de", "du", "des", "et", "ou", "pour", "avec", "sans",
        "en", "sur", "au", "aux", "se", "application", "app", "apps", "gratuit",
        "pro", "2025", "2026", "2027",
    },
    "es": {
        "el", "la", "los", "las", "de", "del", "al", "se", "lo", "y", "o", "para",
        "por", "con", "sin", "en", "aplicación", "aplicacion", "app", "apps",
        "gratis", "pro", "2025", "2026", "2027",
    },
    "pt": {
        "o", "a", "os", "as", "ao", "aos", "se", "de", "do", "da", "dos", "das",
        "e", "ou", "para", "pra", "por", "com", "sem", "em", "no", "na", "nos",
        "nas", "mais", "aplicativo", "app", "apps", "grátis", "gratis", "pro",
        "2025", "2026", "2027",
    },
    "id": {"yang", "dan", "di", "ke", "dari", "untuk", "dengan", "aplikasi", "app", "apps", "gratis", "pro"},
    "tr": {"ve", "için", "icin", "ile", "bir", "en", "uygulama", "uygulaması", "app", "apps", "ücretsiz", "pro"},
    "ar": {"في", "من", "على", "إلى", "الى", "مع", "بدون", "تطبيق", "برنامج", "للاندرويد", "مجاني", "مجانا", "و"},
    "vi": {"và", "cho", "của", "với", "không", "miễn", "phí", "ứng", "dụng", "app", "apps", "pro"},
    "th": {"และ", "สำหรับ", "ฟรี", "แอป", "แอพ", "app", "apps", "pro"},
    "pl": {"i", "lub", "dla", "z", "bez", "na", "w", "do", "aplikacja", "app", "apps", "darmowy", "pro"},
}

GENERIC_FUNCTIONAL_NOUNS_BY_LANG: dict[str, set[str]] = {
    "en": {
        "scanner", "scan", "tracker", "reader", "editor", "cleaner", "clean", "launcher",
        "simulator", "identifier", "detector", "monitor", "calculator", "translator",
        "recorder", "manager", "viewer", "player", "workout", "workouts", "counter",
        "converter", "printer", "assistant", "companion", "story", "drama", "vpn",
        "browser", "calendar", "diary", "journal", "planner", "notes", "taker", "finder",
        "enhancer", "generator", "maker", "builder", "creator", "helper", "emulator",
        "restore", "recovery", "effects", "effect", "trainer", "coach", "guide", "log",
        "downloader", "download", "gallery", "photo", "photos", "video", "videos",
        "alarm", "clock", "weather", "remote", "control", "universal", "tv", "cast",
        "mirror", "screen", "share", "compass", "flashlight", "wallpaper", "ringtone",
        "keyboard", "pdf", "document", "documents", "file", "files", "storage", "junk",
        "wifi", "speed", "barcode", "qr", "music", "radio", "fitness", "gym", "yoga",
        "chair", "step", "steps", "pedometer", "fasting", "calorie", "calories", "sleep",
        "pressure", "blood", "heart", "rate", "pulse", "coin", "coins", "plant", "plants",
        "rock", "bird", "insect", "resume", "invoice", "receipt", "budget", "habit",
        "voice", "audio", "sound", "volume", "booster", "equalizer", "collage", "filter",
        "filters", "camera", "digital", "selfie", "sticker", "font", "widget", "vault",
        "lock", "backup", "transfer", "compress", "ocr", "caption", "tuner", "ruler",
        "magnifier", "progress", "ranked", "short", "reel", "reels", "mini", "ai", "smart",
    },
    "de": {
        "scanner", "reiniger", "cleaner", "drucker", "übersetzer", "ubersetzer", "erkenner",
        "rechner", "zähler", "zahler", "kalender", "tagebuch", "notizen", "editor",
        "leser", "recorder", "rekorder", "emulator", "simulator", "launcher", "tracker",
        "monitor", "assistent", "trainer", "workout", "messer", "wiederherstellung",
        "wecker", "uhr", "galerie", "foto", "fotos", "video", "videos", "downloader",
        "fernbedienung", "wetter", "kompass", "taschenlampe", "blutdruck", "puls",
        "pulsmesser", "kalorien", "kalorienzähler", "schlaf", "fitness", "fitnesstracker",
        "kamera", "filter", "vpn", "datei", "dateimanager", "speicher", "musik", "radio",
        "tv", "pdf", "münzen", "pflanzen", "stuhlyoga", "kurzdrama", "ki",
    },
    "fr": {
        "scanner", "nettoyeur", "imprimante", "traducteur", "identificateur", "compteur",
        "suivi", "éditeur", "editeur", "lecteur", "enregistreur", "simulateur", "émulateur",
        "lanceur", "assistant", "coach", "journal", "calculatrice", "agenda", "notes",
        "galerie", "photo", "photos", "vidéo", "video", "alarme", "réveil", "télécommande",
        "météo", "tension", "fréquence", "calories", "sommeil", "caméra", "filtre", "vpn",
        "fichier", "pdf", "plante", "pièce", "yoga", "drama", "ia",
    },
    "es": {
        "escáner", "escaner", "scanner", "limpiador", "impresora", "traductor", "identificador",
        "contador", "rastreador", "monitor", "editor", "lector", "grabador", "grabadora",
        "simulador", "emulador", "lanzador", "asistente", "entrenador", "ejercicios",
        "diario", "notas", "medidor", "recuperar", "restaurar", "detector", "descargador",
        "galería", "galeria", "foto", "fotos", "video", "alarma", "reloj", "control",
        "remoto", "clima", "presión", "presion", "frecuencia", "calorías", "calorias",
        "sueño", "cámara", "camara", "filtro", "vpn", "archivo", "archivos", "pdf", "tv",
        "fútbol", "futbol", "vivo", "ia",
    },
    "pt": {
        "scanner", "escaner", "limpador", "impressora", "tradutor", "identificador",
        "contador", "rastreador", "monitor", "editor", "leitor", "gravador", "simulador",
        "emulador", "launcher", "assistente", "treino", "diário", "diario", "notas",
        "medidor", "recuperar", "restaurar", "detector", "galeria", "foto", "fotos",
        "vídeo", "video", "alarme", "despertador", "controle", "remoto", "clima",
        "pressão", "pressao", "batimento", "calorias", "sono", "câmera", "camera",
        "filtro", "vpn", "arquivo", "arquivos", "pdf", "tv", "futebol", "vivo", "ia",
    },
    "id": {
        "pemindai", "scanner", "pembersih", "printer", "penerjemah", "pelacak", "penghitung",
        "editor", "pembaca", "perekam", "simulator", "emulator", "launcher", "asisten",
        "catatan", "drama", "deteksi", "pemulihan", "kalkulator", "pengukur", "galeri",
        "foto", "video", "alarm", "remot", "kamera", "filter", "vpn", "pdf", "kalori",
        "jantung", "tekanan", "darah", "tv",
    },
    "tr": {
        "tarayıcı", "tarayici", "temizleyici", "yazıcı", "yazici", "çeviri", "ceviri",
        "çevirici", "takip", "takipçi", "sayacı", "sayaci", "ölçer", "olcer", "düzenleyici",
        "okuyucu", "kaydedici", "simülatör", "emülatör", "başlatıcı", "asistan", "not",
        "notlar", "tanıma", "kurtarma", "hesaplayıcı", "galeri", "fotoğraf", "video",
        "alarm", "kumanda", "kamera", "filtre", "vpn", "pdf", "tansiyon", "nabız", "kalori",
    },
    "ar": {
        "ماسح", "تنظيف", "منظف", "طابعة", "مترجم", "ترجمة", "كاشف", "متتبع", "مقياس",
        "قياس", "محرر", "قارئ", "مسجل", "محاكي", "مفكرة", "ملاحظات", "مساعد", "تمارين",
        "دراما", "استرجاع", "استعادة", "حساب", "حاسبة", "تعديل", "منبه", "معرض", "صور",
        "فيديو", "ريموت", "كاميرا", "فلتر", "ضغط", "نبض", "سعرات", "pdf", "vpn",
    },
    "vi": {
        "quét", "dọn", "dẹp", "máy", "in", "dịch", "thuật", "đo", "huyết", "áp", "nhịp",
        "tim", "calo", "khôi", "phục", "ảnh", "chỉnh", "sửa", "phim", "ngắn", "giả",
        "lập", "báo", "thức", "điều", "khiển", "tivi", "lịch", "ghi", "chú", "pdf", "vpn",
        "camera", "filter", "scanner", "cleaner",
    },
    "th": {
        "สแกน", "ทำความสะอาด", "เครื่องพิมพ์", "แปลภาษา", "ความดัน", "หัวใจ", "แคลอรี่",
        "กู้คืนรูปภาพ", "แต่งรูป", "ละครสั้น", "อีมูเลเตอร์", "นาฬิกาปลุก", "รีโมท",
        "กล้อง", "ฟิลเตอร์", "pdf", "vpn", "scanner", "cleaner",
    },
    "pl": {
        "skaner", "czyszczenie", "drukarka", "tłumacz", "tlumacz", "ciśnienie", "cisnienie",
        "pulsometr", "tętno", "kalorie", "kalorii", "licznik", "odzyskiwanie", "zdjęcia",
        "zdjęć", "edytor", "dramaty", "emulator", "budzik", "pilot", "kamera", "filtr",
        "galeria", "pdf", "vpn", "cleaner",
    },
}

_DEV_CORP_SUFFIXES = {
    "inc", "ltd", "llc", "gmbh", "corp", "co", "limited", "app", "apps", "studio",
    "studios", "lab", "labs", "tech", "technologies", "technology", "mobile", "soft",
    "software", "group", "global", "games", "digital", "media", "dev", "devs", "oy",
    "ab", "sa", "sl", "bv", "hk", "pte", "publishing", "solutions", "team", "tools",
}

GENERIC_FUNCTIONAL_NOUNS = GENERIC_FUNCTIONAL_NOUNS_BY_LANG["en"]

# Suffixes/patterns that usually indicate non-product support/piracy noise
NOISE_PHRASE_PATTERNS = (
    re.compile(r"\b(apk|mod|hack|crack|cheat|login|sign in|customer service|how to cancel|delete account)\b"),
    re.compile(r"\b(iphone|ios|mac|windows|pc)\b"),
    re.compile(r"\b(descargar|baixar|telecharger|télécharger|herunterladen|indir|تحميل|pobierz)\b"),
    re.compile(r"(ดาวน์โหลด)"),
)

# English description action-to-noun extraction
_DESC_ACTION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bidentify\s+([a-z]{3,14})\b"), "identifier"),
    (re.compile(r"\bscan\s+([a-z]{3,14})\b"), "scanner"),
    (re.compile(r"\btrack\s+([a-z]{3,14})\b"), "tracker"),
    (re.compile(r"\bclean\s+([a-z]{3,14})\b"), "cleaner"),
    (re.compile(r"\btranslate\s+([a-z]{3,14})\b"), "translator"),
    (re.compile(r"\bdetect\s+([a-z]{3,14})\b"), "detector"),
    (re.compile(r"\brecord\s+([a-z]{3,14})\b"), "recorder"),
    (re.compile(r"\bmeasure\s+([a-z]{3,14})\b"), "monitor"),
]

_TITLE_SPLIT_RE = re.compile(r"\s*[:\-|–—•·/()\[\]،؛]+\s*")
_ARABIC_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]+")
# Preserve Thai combining vowels & tone marks (\u0E31, \u0E34-\u0E3A, \u0E47-\u0E4E) alongside \w
_NON_WORD_RE = re.compile(r"[^\w\s\u0E31\u0E34-\u0E3A\u0E47-\u0E4E]+|_", flags=re.UNICODE)


def get_stopwords(lang: str = "en") -> set[str]:
    key = (lang or "en").lower()
    base = set(STOPWORDS_BY_LANG["en"])
    if key in STOPWORDS_BY_LANG:
        base.update(STOPWORDS_BY_LANG[key])
    return base


def get_edge_fillers(lang: str = "en") -> set[str]:
    key = (lang or "en").lower()
    base = set(EDGE_FILLERS_BY_LANG["en"])
    if key in EDGE_FILLERS_BY_LANG:
        base.update(EDGE_FILLERS_BY_LANG[key])
    return base


def get_generic_functional_nouns(lang: str = "en") -> set[str]:
    key = (lang or "en").lower()
    base = set(GENERIC_FUNCTIONAL_NOUNS_BY_LANG["en"])
    if key in GENERIC_FUNCTIONAL_NOUNS_BY_LANG:
        base.update(GENERIC_FUNCTIONAL_NOUNS_BY_LANG[key])
    return base


def normalize_keyword(text: str) -> str:
    """Unicode-safe lowercase, strip Arabic tashkeel/punctuation/symbols, collapse whitespace."""
    raw = unicodedata.normalize("NFKC", str(text))
    # Prevent Turkish 'İ'.lower() from leaving combining dot above (\u0307)
    raw = raw.replace("İ", "i").lower().replace("\u0307", "")
    raw = _ARABIC_DIACRITICS_RE.sub("", raw)
    cleaned = _NON_WORD_RE.sub(" ", raw)
    return " ".join(cleaned.split())


def compact_keyword(text: str) -> str:
    """Space-stripped normalized form for matching joined brands like 'LoopMe' vs 'loop me'."""
    return "".join(normalize_keyword(text).split())


def core_tokens(text: str, lang: str = "en") -> list[str]:
    """Return meaningful non-stopword tokens (ignoring years/fillers) for keyword clustering."""
    stopwords = get_stopwords(lang)
    edge = get_edge_fillers(lang)
    ignore = stopwords | edge
    toks = normalize_keyword(text).split()
    core = [t for t in toks if t not in ignore and not t.isdigit() and len(t) >= 2]
    return core or [t for t in toks if len(t) >= 2]


def extract_developer_brand_tokens(developer: str, lang: str = "en") -> set[str]:
    """Extract distinctive brand tokens from a developer name (excluding corp suffixes & generic nouns)."""
    stopwords = get_stopwords(lang)
    generics = get_generic_functional_nouns(lang)
    ignore = stopwords | generics | _DEV_CORP_SUFFIXES
    return {
        t
        for t in normalize_keyword(developer).split()
        if len(t) >= 4 and t not in ignore and not t.isdigit()
    }


def singularize_token(token: str) -> str:
    """Very light English plural normalization for description noun extraction."""
    if token.isascii():
        if len(token) > 4 and token.endswith("ies"):
            return token[:-3] + "y"
        if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
            return token[:-1]
    return token


def extract_brand_prefix(title: str) -> str:
    """Extract likely brand name prefix before ':', '-', '|' delimiters."""
    parts = [p.strip() for p in _TITLE_SPLIT_RE.split(title) if p.strip()]
    if not parts:
        return normalize_keyword(title)
    return normalize_keyword(parts[0])


def matches_static_blacklist(keyword: str, blacklist: set[str]) -> str | None:
    """Return matched blacklist term if keyword is an exact or whole-word match."""
    norm = normalize_keyword(keyword)
    if not norm:
        return None
    if norm in blacklist:
        return norm
    tokens = set(norm.split())
    for term in blacklist:
        norm_term = normalize_keyword(term)
        if not norm_term:
            continue
        if " " in norm_term:
            if f" {norm_term} " in f" {norm} ":
                return term
        elif norm_term in tokens:
            return term
    return None


def is_valid_candidate_keyword(
    keyword: str,
    blacklist: set[str] | None = None,
    lang: str = "en",
) -> bool:
    """Filter out junk, pure stopwords, overly long queries, and noise across languages."""
    norm = normalize_keyword(keyword)
    if len(norm) < 3 or len(norm) > 65:
        return False
    tokens = norm.split()
    max_tokens = 5 if lang == "en" else 6
    if not tokens or len(tokens) > max_tokens:
        return False
    if all(t.isdigit() for t in tokens):
        return False
    stopwords = get_stopwords(lang)
    meaningful = [t for t in tokens if t not in stopwords and len(t) >= 2]
    if not meaningful:
        return False
    if len(tokens) == 1 and (len(tokens[0]) < 4 or tokens[0] in stopwords):
        return False
    for pat in NOISE_PHRASE_PATTERNS:
        if pat.search(norm):
            return False
    if blacklist and matches_static_blacklist(norm, blacklist):
        return False
    return True


def extract_phrases_from_chart_app(
    title: str,
    description: str = "",
    blacklist: set[str] | None = None,
    lang: str = "en",
    developer: str = "",
) -> list[str]:
    """Extract clean functional demand phrases from a chart app's localized title and description."""
    candidates: list[str] = []
    seen: set[str] = set()
    edge_fillers = get_edge_fillers(lang)
    stopwords = get_stopwords(lang)
    generic_nouns = get_generic_functional_nouns(lang)
    dev_tokens = extract_developer_brand_tokens(developer, lang=lang) if developer else set()
    dev_compact = compact_keyword(developer) if developer else ""

    def _looks_like_dev_brand(toks: list[str]) -> bool:
        if not dev_tokens and len(dev_compact) < 4:
            return False
        if any(t in dev_tokens for t in toks):
            return True
        if len(dev_compact) >= 4 and compact_keyword(" ".join(toks)).startswith(dev_compact):
            return True
        return False

    def _push(raw_phrase: str, *, require_generic: bool = False) -> None:
        norm = normalize_keyword(raw_phrase)
        toks = norm.split()
        while toks and toks[0] in edge_fillers:
            toks.pop(0)
        while toks and toks[-1] in edge_fillers:
            toks.pop()
        if not toks:
            return
        # Thai script writes multi-word phrases without spaces, so allow 1-token Thai phrases >=4 chars
        min_toks = 1 if lang == "th" else 2
        if len(toks) < min_toks or len(toks) > 4:
            return
        if len(toks) == 1 and len(toks[0]) < 4:
            return
        if _looks_like_dev_brand(toks):
            return
        if require_generic and not any(t in generic_nouns for t in toks):
            return
        phrase = " ".join(toks)
        if phrase in seen:
            return
        if not is_valid_candidate_keyword(phrase, blacklist=blacklist, lang=lang):
            return
        seen.add(phrase)
        candidates.append(phrase)

    parts = [p.strip() for p in _TITLE_SPLIT_RE.split(title) if p.strip()]
    single_segment = len(parts) == 1
    descriptor_parts = parts[1:] if len(parts) >= 2 else parts
    for part in descriptor_parts:
        subparts = [s.strip() for s in part.split("&") if s.strip()]
        for sub in subparts:
            # For single-segment titles with no delimiter (e.g. "LIDL Connect", "Bambu Handy"),
            # require at least one known functional noun unless '&' joins two functional concepts.
            req_gen = single_segment and len(subparts) == 1
            _push(sub, require_generic=req_gen)
            toks = normalize_keyword(sub).split()
            if len(toks) >= 3:
                for i in range(len(toks) - 1):
                    seg = toks[i : i + 2]
                    # Avoid awkward mid-phrase broken slices unless anchored by a functional noun
                    if any(t in generic_nouns for t in seg):
                        _push(" ".join(seg))
                for i in range(len(toks) - 2):
                    seg = toks[i : i + 3]
                    if any(t in generic_nouns for t in seg):
                        _push(" ".join(seg))
        if len(subparts) == 2:
            left_toks = normalize_keyword(subparts[0]).split()
            right_toks = normalize_keyword(subparts[1]).split()
            if len(left_toks) == 1 and len(right_toks) >= 2:
                _push(f"{left_toks[0]} {right_toks[-1]}")

    # English description action+noun mining (only for English markets)
    if description and lang == "en":
        desc_head = normalize_keyword(description[:220])
        for pattern, role_noun in _DESC_ACTION_PATTERNS:
            for match in pattern.finditer(desc_head):
                obj = singularize_token(match.group(1))
                if obj not in stopwords and len(obj) >= 3:
                    _push(f"{obj} {role_noun}")

    return candidates[:4]
