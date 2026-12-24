"""Additional timed transcription; the existing text-only STT contract is untouched."""
import math
from pathlib import Path


def transcribe_segments(path: Path, prompt: str = "") -> list[dict]:
    from app.services.stt import _decode_audio, _get_model
    audio = _decode_audio(path)
    segments, _ = _get_model().transcribe(
        audio, language=None, beam_size=5, best_of=5, vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 350, "speech_pad_ms": 120},
        condition_on_previous_text=False, initial_prompt=prompt or "普通话技术面试，包含 Redis、Java 等术语。", temperature=0.0,
    )
    result = []
    duration = len(audio) / 16000
    for segment in segments:
        start, end, text = float(segment.start), min(float(segment.end), duration), segment.text.strip()
        if text and math.isfinite(start) and math.isfinite(end) and 0 <= start < end:
            result.append({"id": f"s{len(result) + 1}", "start": round(start, 3), "end": round(end, 3), "text": text})
    if not result:
        raise ValueError("未识别到有效时间片段，请检查音频")
    return result
