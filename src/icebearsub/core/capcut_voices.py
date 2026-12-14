"""Danh mục giọng đọc CapCut TTS được hỗ trợ trong IcebearSub."""

CAPCUT_VOICES = {
    "vi": (
        (
            "BV075_streaming",
            "7102355803792740865",
            "Thanh niên tự tin · Nam",
            "Confident Young Male · Male",
        ),
    ),
}


# Chuẩn hóa mã ngôn ngữ về dạng ngắn (ví dụ: vi-VN -> vi).
def _normalize_language_code(language: str) -> str:
    code = str(language or "").strip().lower().replace("_", "-").split("-")[0]
    return {
        "chinese": "zh",
        "japanese": "ja",
        "korean": "ko",
        "spanish": "es",
        "vietnamese": "vi",
        "english": "en",
    }.get(code, code)


# Trả về thông báo nếu ngôn ngữ đích chưa được CapCut TTS hỗ trợ trong ứng dụng.
def unsupported_language_notice(language: str, ui_language: str = "vi") -> tuple[str, str] | None:
    code = _normalize_language_code(language)
    if code in CAPCUT_VOICES:
        return None
    if ui_language == "vi":
        label = {
            "en": "tiếng Anh",
            "zh": "tiếng Trung",
            "ja": "tiếng Nhật",
            "ko": "tiếng Hàn",
            "es": "tiếng Tây Ban Nha",
        }.get(code, "ngôn ngữ đã chọn")
        return (
            "Ngôn ngữ chưa hỗ trợ",
            f"CapCut TTS hiện chỉ hỗ trợ giọng đọc tiếng Việt, chưa hỗ trợ {label}. "
            "Hãy chọn OmniVoice hoặc Edge TTS.",
        )
    label = {
        "en": "English",
        "zh": "Chinese",
        "ja": "Japanese",
        "ko": "Korean",
        "es": "Spanish",
    }.get(code, "the selected language")
    return (
        "Unsupported voice language",
        f"CapCut TTS currently supports Vietnamese only and does not support {label}. "
        "Choose OmniVoice or Edge TTS.",
    )


# Kiểm tra và trả về cặp (voice_type, resource_id) hợp lệ cho ngôn ngữ đích.
def capcut_voice(voice: str, language: str) -> tuple[str, str]:
    code = _normalize_language_code(language)
    choices = CAPCUT_VOICES.get(code)
    if not choices:
        raise ValueError("CapCut TTS hiện chỉ hỗ trợ tiếng Việt trong IcebearSub.")
    selected = str(voice or "").strip()
    for voice_type, resource_id, _label_vi, _label_en in choices:
        if selected == voice_type:
            return voice_type, resource_id
    raise ValueError("Chọn giọng CapCut TTS phù hợp với ngôn ngữ đích.")

