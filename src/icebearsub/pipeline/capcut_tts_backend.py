"""Tổng hợp giọng nói trực tuyến qua CapCut TTS; đảm bảo chỉ xuất bản file audio hợp lệ."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import os
import random
import tempfile
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable, Iterable
from pathlib import Path
from urllib.parse import urlencode
from xml.sax.saxutils import escape

from icebearsub.core.capcut_voices import capcut_voice
from icebearsub.pipeline.process_registry import check_cancellation
from icebearsub.services.video_store import log_to_video
from icebearsub.utils.ffmpeg import get_video_duration

CAPCUT_CACHE_VERSION = "capcut-8.7.0-verified-v1"
CAPCUT_BASE_URL = "https://editor-api-sg.capcutapi.com"
ATTEMPT_TIMEOUT = 45.0
POLL_INTERVAL = 0.7
INITIAL_POLL_DELAY = 0.6
RETRY_DELAYS = (1.0, 2.0, 4.0)
MAX_CONCURRENCY = 2
_SERVICE_SLOTS = threading.BoundedSemaphore(MAX_CONCURRENCY)

_TTS_SIGN_PUBLIC_KEY_PEM = """-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAmTd34Lw4b7IuldSXh/zY
CMla+ITdGG5TeWz6ad+OySd4r+IrY45AoqrYUxhQ2dl+7z+i7r/5vEa8rr39BYfB
8AGMQLmZA8HmgpWBsqrn/V6daUALkKnkLb70Fn32CJigIuGXAYqxUdGuI340aC+0
v5Es3puJsHyzf01/AelE4Cdc6bZhQrASJLBh8R3BQToYClmDVSDUQk28o8sl/guA
Z4n303Vj+6Siv1HayPCdV6kpVVnMBAG4+umUbwGmn132N3fgpzLarFF3XyWmS1zh
D/J07iM/rP8GDO9IskHNHd2phrO0G6KzrcFAnTBHjVv+hCBEfzN/no3FNA9AuC36
mwIDAQAB
-----END PUBLIC KEY-----"""


class CapCutAudioError(RuntimeError):
    """Dịch vụ CapCut TTS hoàn tất yêu cầu nhưng không trả về audio hợp lệ."""


class _CapCutRetryableAPIError(CapCutAudioError):
    """Lỗi API CapCut có thể thử lại (ví dụ hệ thống bận ret=1014)."""


class _RequestPolicy:
    """Điều phối giới hạn đồng thời và giãn cách khi gặp lỗi tạm thời."""

    # Khởi tạo chính sách giới hạn request cho một batch.
    def __init__(self):
        self.limit = MAX_CONCURRENCY
        self.active = 0
        self.resume_at = 0.0

    # Chờ đến khi có slot khả dụng và hết thời gian cooldown.
    async def acquire(self, registry_id: str):
        while True:
            check_cancellation(registry_id)
            if (
                self.active < self.limit
                and asyncio.get_running_loop().time() >= self.resume_at
                and _SERVICE_SLOTS.acquire(blocking=False)
            ):
                self.active += 1
                return
            await asyncio.sleep(0.05)

    # Trả lại slot sau khi request kết thúc.
    def release(self):
        self.active -= 1
        _SERVICE_SLOTS.release()

    # Giảm concurrency về 1 và đặt thời gian chờ trước lần thử tiếp theo.
    def backoff(self, delay: float):
        self.limit = 1
        self.resume_at = max(self.resume_at, asyncio.get_running_loop().time() + delay)


# Tạo profile thiết bị ngẫu nhiên hợp lệ cho phiên gọi API CapCut.
def _build_device_profile() -> dict[str, str]:
    device_id = str(random.randint(10**19, 10**20 - 1))
    return {
        "aid": "359289",
        "app_name": "CapCut",
        "appvr": "8.7.0",
        "version_name": "8.7.0",
        "version_code": "8.7.0",
        "channel": "capcutpc_google",
        "device_platform": "mac",
        "device_type": "MacBookPro17,4",
        "device_brand": "MacBookPro17,4",
        "os_version": "15.7.4",
        "device_id": device_id,
        "iid": device_id,
        "region": "VN",
        "loc": "VN",
        "lan": "vi-VN",
        "pf": "3",
        "tdid": device_id,
    }


# Chuyển đối tượng Python sang chuỗi JSON nén không khoảng trắng.
def _compact_json(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


# Tạo chữ ký RSA PKCS#1 v1.5 cho payload TTS của CapCut.
def _make_tts_payload_sign(ssml: str, extra_info: str, device_id: str, app_id: str) -> str:
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.serialization import load_pem_public_key

    public_key = load_pem_public_key(_TTS_SIGN_PUBLIC_KEY_PEM.encode("ascii"))
    ssml_md5 = hashlib.md5(ssml.encode("utf-8")).hexdigest()
    sign_input = f"appid:{app_id}&did:{device_id}&creditDisable:false&ssml:{ssml_md5}&extraInfo:{extra_info}"
    encrypted = public_key.encrypt(sign_input.encode("utf-8"), padding.PKCS1v15())
    return base64.b64encode(encrypted).decode("ascii")


# Tạo header sign MD5 theo đường dẫn endpoint và thời gian thiết bị.
def _make_sign_header(base_path: str, appvr: str, device_time: str, tdid: str) -> str:
    sign_str = f"9e2c|{base_path[-7:]}|3|{appvr}|{device_time}|{tdid}|11ac"
    return hashlib.md5(sign_str.encode("utf-8")).hexdigest()


# Tạo tập HTTP header chuẩn cho các request tới CapCut API.
def _build_headers(device: dict[str, str], body_text: str, base_path: str) -> dict[str, str]:
    now = str(int(time.time()))
    trace_seed = uuid.uuid4().hex[:32]
    headers = {
        "content-type": "application/json",
        "appvr": device["appvr"],
        "ch": device["channel"],
        "device-time": now,
        "lan": device["lan"],
        "loc": device["loc"],
        "pf": device["pf"],
        "sign-ver": "1",
        "tdid": device["tdid"],
        "x-ss-stub": hashlib.md5(body_text.encode("utf-8")).hexdigest(),
        "x-ss-dp": device["aid"],
        "x-khronos": now,
        "x-tt-trace-id": f"00-{trace_seed}-{trace_seed[:16]}-01",
        "user-agent": "Cronet/TTNetVersion:1d7cc3b1 2025-07-16 QuicVersion:52c2b40d 2025-04-03",
        "accept-encoding": "gzip, deflate",
        "store-country-code": device["loc"].lower(),
        "store-country-code-src": "did",
        "is-dispatch-us-ttp": "0",
        "is-app-region-us-ttp": "0",
        "app-sdk-version": device["appvr"],
        "appid": device["aid"],
        "sign": _make_sign_header(base_path, device["appvr"], now, device["tdid"]),
    }
    return headers


# Tạo query string chung cho request CapCut API.
def _common_query(device: dict[str, str], babi_param: dict | None = None, *, include_region: bool = True) -> dict[str, str]:
    query = {
        "app_name": device["app_name"],
        "device_type": device["device_type"],
        "os_version": device["os_version"],
        "channel": device["channel"],
        "version_name": device["version_name"],
        "device_brand": device["device_brand"],
        "device_id": device["device_id"],
        "iid": device["iid"],
        "version_code": device["version_code"],
        "device_platform": device["device_platform"],
        "aid": device["aid"],
    }
    if include_region:
        query["region"] = device["region"]
    if babi_param is not None:
        query["babi_param"] = _compact_json(babi_param)
    return query


# Chia văn bản dài thành các đoạn ngắn để đảm bảo ổn định khi gọi CapCut TTS.
def _chunks(text: str, max_chars: int = 450) -> list[str]:
    result, pending = [], []
    for char in text:
        if pending and len(pending) >= max_chars:
            value = "".join(pending)
            split = max(value.rfind(" "), value.rfind("."), value.rfind(","), value.rfind(";")) + 1
            if split < len(value) // 2:
                split = len(value)
            result.append(value[:split])
            pending = list(value[split:])
        pending.append(char)
    if pending:
        result.append("".join(pending))
    return [item.strip() for item in result if item.strip()]


# Kiểm tra file MP3 đã tải có đầy đủ header và thời lượng hợp lệ hay không.
def valid_audio(path: str) -> bool:
    from icebearsub.pipeline.tts import _is_valid_mp3

    return _is_valid_mp3(path) and get_video_duration(path, timeout_seconds=5) > 0


# Kiểm tra bất đồng bộ file audio hợp lệ và hỗ trợ hủy tác vụ an toàn.
async def _verified(path: Path, registry_id: str) -> bool:
    check_cancellation(registry_id)
    task = asyncio.create_task(asyncio.to_thread(valid_audio, str(path)))
    try:
        result = await asyncio.shield(task)
    finally:
        if not task.done():
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
    check_cancellation(registry_id)
    return result


# Theo dõi awaitable với timeout và kiểm tra hủy tác vụ định kỳ.
async def _watch(awaitable, registry_id: str, timeout: float):
    task = asyncio.ensure_future(awaitable)
    deadline = asyncio.get_running_loop().time() + timeout
    try:
        while not task.done():
            check_cancellation(registry_id)
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError("CapCut TTS request timed out")
            await asyncio.wait({task}, timeout=0.1)
        check_cancellation(registry_id)
        return await task
    finally:
        if not task.done():
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task


# Trích xuất URL tải file audio từ phản hồi task đã hoàn tất của CapCut.
def _extract_speech_url(task_obj: dict) -> str:
    raw_payload = task_obj.get("payload")
    payload = json.loads(raw_payload) if isinstance(raw_payload, str) else (raw_payload or {})
    subtitles = payload.get("audio_subtitles") or []
    for item in subtitles:
        if isinstance(item, dict) and item.get("speech_url"):
            return str(item["speech_url"])
    return ""


# Gửi yêu cầu tạo task CapCut TTS, theo dõi tiến trình và tải file MP3 về đĩa.
async def _download(text: str, voice_type: str, resource_id: str, path: Path, registry_id: str):
    import aiohttp

    device = _build_device_profile()
    babi = {
        "feature_entrance": "editor",
        "feature_entrance_detail": "editor-feature-text_to_speech",
        "feature_key": "text_to_speech",
        "scenario": "video_editor",
    }
    ssml = (
        '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-US">\n'
        f'    <voice name="{escape(voice_type)}" mock_tone_info="" platform="sami" '
        f'resource_id="{escape(resource_id)}" emotion="" emotion_scale="0" style="" role="" '
        'moyin_emotion="" is_clone_tone="false" need_subtitle_timestamp="false">\n'
        f'        <prosody rate="1.0">{escape(text)}</prosody>\n'
        "    </voice>\n"
        "</speak>"
    )
    extra_info = _compact_json({"benefit_info": {}})
    payload_sign = _make_tts_payload_sign(ssml, extra_info, device["device_id"], device["aid"])
    payload = {
        "audio_format": "mp3",
        "babi_param": _compact_json(babi),
        "credit_disable": False,
        "extra_info": extra_info,
        "need_merge_voice": False,
        "need_subtitle_timestamp": False,
        "scene": "text_to_speech",
        "ssml": ssml,
        "sign": payload_sign,
    }
    body_text = _compact_json(
        {
            "bind_id": str(uuid.uuid4()),
            "can_queue": True,
            "enter_from": "text_to_speech",
            "tasks": [
                {
                    "context": str(uuid.uuid4()),
                    "payload": _compact_json(payload),
                    "req_key": "sami_text_to_speech",
                    "task_version": "v3",
                }
            ],
        }
    )
    create_path = f"{CAPCUT_BASE_URL}/lv/v1/common_task/new"
    create_url = f"{create_path}?{urlencode(_common_query(device, babi, include_region=True))}"
    create_headers = _build_headers(device, body_text, create_path)

    timeout = aiohttp.ClientTimeout(total=ATTEMPT_TIMEOUT)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(create_url, data=body_text.encode("utf-8"), headers=create_headers) as resp:
            resp.raise_for_status()
            create_data = await resp.json(content_type=None)

        ret = create_data.get("ret") if isinstance(create_data, dict) else None
        if str(ret) != "0":
            errmsg = str((create_data or {}).get("errmsg") or "unknown error")
            if str(ret) == "1014":
                raise _CapCutRetryableAPIError(f"CapCut API busy (ret={ret}): {errmsg}")
            raise CapCutAudioError(f"CapCut API error (ret={ret}): {errmsg}")

        tasks = (create_data.get("data") or {}).get("tasks") or []
        if not tasks:
            raise CapCutAudioError("CapCut API did not return a synthesis task")
        task_info = tasks[0]
        task_id = task_info["id"]
        token = task_info["token"]
        bind_id = task_info.get("bind_id") or (create_data.get("data") or {}).get("bind_id") or ""

        query_body = _compact_json(
            {
                "tasks": [
                    {
                        "bind_id": bind_id,
                        "id": task_id,
                        "req_key": "sami_text_to_speech",
                        "task_version": "v3",
                        "token": token,
                    }
                ]
            }
        )
        query_path = f"{CAPCUT_BASE_URL}/lv/v1/common_task/query"
        query_url = f"{query_path}?{urlencode(_common_query(device, None, include_region=False))}"

        speech_url = ""
        transient_query_errors = 0
        await asyncio.sleep(INITIAL_POLL_DELAY)
        while True:
            check_cancellation(registry_id)
            query_headers = _build_headers(device, query_body, query_path)
            async with session.post(query_url, data=query_body.encode("utf-8"), headers=query_headers) as qresp:
                qresp.raise_for_status()
                query_data = await qresp.json(content_type=None)
            qret = query_data.get("ret") if isinstance(query_data, dict) else None
            if str(qret) in {"3100", "1014"} and transient_query_errors < 6:
                transient_query_errors += 1
                await asyncio.sleep(POLL_INTERVAL)
                continue
            if str(qret) not in {"0", "None", ""}:
                raise CapCutAudioError(f"CapCut query error (ret={qret})")
            qtasks = (query_data.get("data") or {}).get("tasks") or []
            if qtasks:
                status = str(qtasks[0].get("status") or "").lower()
                if status in {"success", "succeed", "succeeded", "completed", "done"}:
                    speech_url = _extract_speech_url(qtasks[0])
                    break
                if status in {"failed", "failure", "error"}:
                    raise CapCutAudioError("CapCut TTS task failed")
            await asyncio.sleep(POLL_INTERVAL)

        if not speech_url:
            raise CapCutAudioError("CapCut TTS returned no audio URL")

        received = 0
        async with session.get(speech_url) as audio_resp:
            audio_resp.raise_for_status()
            with path.open("wb") as stream:
                async for chunk in audio_resp.content.iter_chunked(64 * 1024):
                    if chunk:
                        stream.write(chunk)
                        received += len(chunk)
        if not received:
            raise CapCutAudioError("Empty audio response")


# Xác định ngoại lệ có thể thử lại hay không.
def _retryable(exc: Exception) -> bool:
    import aiohttp

    if isinstance(exc, (aiohttp.ClientConnectorCertificateError, aiohttp.ClientConnectorSSLError)):
        return False
    if isinstance(exc, aiohttp.ClientResponseError):
        return exc.status in {403, 408, 429} or exc.status >= 500
    return isinstance(
        exc,
        (
            TimeoutError,
            ConnectionError,
            _CapCutRetryableAPIError,
            CapCutAudioError,
            aiohttp.ClientConnectionError,
            aiohttp.ClientPayloadError,
        ),
    )


# Tổng hợp một câu (hoặc ghép nhiều chunk) và lưu an toàn vào output.
async def _synthesize(
    text: str,
    voice_type: str,
    resource_id: str,
    output: Path,
    video_id: str,
    registry_id: str,
    policy: _RequestPolicy | None = None,
):
    policy = policy or _RequestPolicy()
    chunks = _chunks(text)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".capcut-", dir=output.parent) as temporary:
        root = Path(temporary)
        combined = root / "complete.mp3"
        with combined.open("wb") as destination:
            for chunk_index, chunk in enumerate(chunks, 1):
                part = root / "part.mp3"
                for attempt in range(1, len(RETRY_DELAYS) + 2):
                    check_cancellation(registry_id)
                    try:
                        await policy.acquire(registry_id)
                        try:
                            await _watch(
                                _download(chunk, voice_type, resource_id, part, registry_id),
                                registry_id,
                                ATTEMPT_TIMEOUT,
                            )
                        finally:
                            policy.release()
                        check_cancellation(registry_id)
                        if not await _verified(part, registry_id):
                            raise CapCutAudioError("Unusable audio response")
                        break
                    except Exception as exc:
                        check_cancellation(registry_id)
                        retry = _retryable(exc) and attempt <= len(RETRY_DELAYS)
                        if retry:
                            policy.backoff(RETRY_DELAYS[attempt - 1])
                        with contextlib.suppress(OSError, TimeoutError):
                            log_to_video(
                                video_id,
                                f"[CAPCUT_TTS] chunk={chunk_index} attempt={attempt} "
                                f"error={type(exc).__name__} ({exc}) retry={retry} concurrency={policy.limit}",
                            )
                        if not retry:
                            if _retryable(exc):
                                raise CapCutAudioError(
                                    "CapCut TTS chưa trả về audio hợp lệ sau 3 lần thử. "
                                    "Các câu đã tạo được giữ lại; thử lại sau hoặc chọn VieNeu/OmniVoice."
                                ) from None
                            import aiohttp

                            if isinstance(exc, (OSError, ValueError, TypeError)) and not isinstance(
                                exc, aiohttp.ClientError
                            ):
                                raise
                            raise RuntimeError(
                                "Không kết nối được CapCut TTS. Kiểm tra mạng, chứng chỉ và giọng đã chọn."
                            ) from None
                        await _watch(asyncio.sleep(RETRY_DELAYS[attempt - 1]), registry_id, 5)
                if len(chunks) > 1:
                    with part.open("rb") as source:
                        while data := source.read(64 * 1024):
                            destination.write(data)
        check_cancellation(registry_id)
        publish = part if len(chunks) == 1 else combined
        if len(chunks) != 1 and not await _verified(combined, registry_id):
            raise CapCutAudioError("CapCut TTS trả về audio không hợp lệ; giọng cũ được giữ nguyên.")
        check_cancellation(registry_id)
        os.replace(publish, output)


# Làm sạch ký tự điều khiển và kiểm tra văn bản có nội dung đọc được.
def _readable_text(text: str) -> str:
    text = " ".join(
        "".join(
            char
            for char in text
            if not unicodedata.category(char).startswith("C") or char in "\n\r\t"
        ).split()
    )
    if not any(unicodedata.category(char)[0] in {"L", "N"} for char in text):
        raise ValueError("Phụ đề không có nội dung đọc được để tạo giọng.")
    return text


# Chạy batch bất đồng bộ với 2 worker song song cho danh sách câu phụ đề.
async def _batch(
    requests: Iterable[tuple[str, str]],
    voice_type: str,
    resource_id: str,
    video_id: str,
    registry_id: str,
    on_completed: Callable[[int], None] | None,
):
    pending = iter(requests)
    policy = _RequestPolicy()
    completed = 0

    # Worker xử lý tuần tự từng câu lấy từ iterator chung.
    async def worker():
        nonlocal completed
        for text, output_path in pending:
            check_cancellation(registry_id)
            text = _readable_text(text)
            output = Path(output_path)
            if not await _verified(output, registry_id):
                await _synthesize(text, voice_type, resource_id, output, video_id, registry_id, policy)
            check_cancellation(registry_id)
            completed += 1
            if on_completed:
                on_completed(completed)

    workers = [asyncio.create_task(worker()) for _ in range(MAX_CONCURRENCY)]
    try:
        await asyncio.gather(*workers)
    finally:
        for task in workers:
            if not task.done():
                task.cancel()
        await asyncio.gather(*workers, return_exceptions=True)


# Tổng hợp hàng loạt câu phụ đề thành các file MP3 bằng CapCut TTS.
def synthesize_many_to_mp3(
    requests: Iterable[tuple[str, str]],
    voice: str,
    video_id: str,
    *,
    language_id: str = "vi",
    process_registry_id: str | None = None,
    on_completed: Callable[[int], None] | None = None,
):
    voice_type, resource_id = capcut_voice(voice, language_id)
    registry_id = process_registry_id or video_id
    check_cancellation(registry_id)
    asyncio.run(_batch(requests, voice_type, resource_id, video_id, registry_id, on_completed))


# Tổng hợp một đoạn văn bản thành file MP3 bằng CapCut TTS.
def synthesize_to_mp3(
    text: str,
    voice: str,
    output_path: str,
    video_id: str,
    *,
    language_id: str = "vi",
    process_registry_id: str | None = None,
):
    voice_type, resource_id = capcut_voice(voice, language_id)
    text = _readable_text(text)
    registry_id = process_registry_id or video_id
    check_cancellation(registry_id)
    asyncio.run(_synthesize(text, voice_type, resource_id, Path(output_path), video_id, registry_id))

