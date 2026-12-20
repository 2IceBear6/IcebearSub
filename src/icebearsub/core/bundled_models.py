"""Pinned small Core asset. Verification never writes into immutable payloads."""
from pathlib import Path

from icebearsub.core.model_integrity import ModelIntegrityError, _sha256

MODEL_FILE = "wespeaker_en_voxceleb_resnet34.onnx"
MODEL_SIZE = 26_534_127
MODEL_SHA256 = "9fea6516d7ad6bf0a76c7689f5a49b65d330fad6dde96c91bb4435ffbfe056a1"
MODEL_REVISION = "ff1ac5bca8ef11e90662b879aa923979e0bd277b"
MODEL_URL = (
    "https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34/resolve/"
    + MODEL_REVISION + "/voxceleb_resnet34.onnx"
)


def verify_speaker(root: Path) -> Path:
    from icebearsub.update.filesystem import no_links

    path = root / MODEL_FILE
    no_links(path)
    if not path.is_file() or path.stat().st_size != MODEL_SIZE or _sha256(path) != MODEL_SHA256:
        raise ModelIntegrityError("Bundled speaker model is missing or has an invalid checksum.")
    return path


# Kiểm tra bộ 3 model OCR đóng gói sẵn trong Core bằng kích thước và SHA-256 (không ghi file marker vào Core).
def verify_bundled_subtitle_ocr(root: Path) -> Path:
    from icebearsub.core.model_integrity import SUBTITLE_OCR_FILES
    from icebearsub.update.filesystem import no_links

    for filename, (expected_size, expected_sha256) in SUBTITLE_OCR_FILES.items():
        path = root / filename
        no_links(path)
        if not path.is_file() or path.stat().st_size != expected_size or _sha256(path) != expected_sha256:
            raise ModelIntegrityError(f"Bundled subtitle OCR model is missing or invalid: {filename}")
    return root


def verify_core_models(root: Path, *, required: bool) -> bool:
    """Allow pinned integrated speaker and OCR assets; retain old Core compatibility."""
    from icebearsub.core.model_integrity import SUBTITLE_OCR_FILES
    from icebearsub.core.voice_profile_model import MODEL_FILE as PROFILE_FILE, verify_voice_profile
    from icebearsub.update.filesystem import no_links

    no_links(root)
    files = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
    allowed = {
        "speaker-identification/" + MODEL_FILE,
        "speaker-identification/" + PROFILE_FILE,
        *("subtitle-ocr/" + name for name in SUBTITLE_OCR_FILES),
    }
    if files - allowed:
        raise ModelIntegrityError("Unexpected model payload in Core: " + ", ".join(sorted(files - allowed)))
    if not files and not required:
        return False
    if "speaker-identification/" + MODEL_FILE in files:
        verify_speaker(root / "speaker-identification")
    if "speaker-identification/" + PROFILE_FILE in files:
        verify_voice_profile(root / "speaker-identification")
    if any(name.startswith("subtitle-ocr/") for name in files):
        verify_bundled_subtitle_ocr(root / "subtitle-ocr")
    return True
