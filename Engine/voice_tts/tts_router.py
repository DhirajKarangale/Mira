"""FastAPI router for optimized offline English TTS (Paradee hf_alpha)."""
from __future__ import annotations

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import os
import pathlib
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from .tts_engine import HFAlphaTTS, LANGUAGE, SAMPLE_RATE, VOICE_NAME

router = APIRouter(prefix="/tts", tags=["tts"])

DEFAULT_ASSETS_DIR = pathlib.Path(__file__).resolve().parent / "assets"


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000, description="Text to synthesize")
    speed: float = Field(1.0, ge=0.5, le=2.0, description="Playback speed (>1.0 is faster)")
    use_cache: bool = Field(
        True,
        description="Serve repeated phrases from in-memory byte-capped LRU cache",
    )


def init_tts_state(app) -> None:
    """Call once inside FastAPI lifespan startup."""
    assets_dir = pathlib.Path(os.getenv("TTS_ASSETS_DIR", str(DEFAULT_ASSETS_DIR)))
    intra_threads = int(os.getenv("TTS_INTRA_OP_THREADS", "1"))
    max_workers = int(os.getenv("TTS_MAX_WORKERS", "2"))
    cache_mb = int(os.getenv("TTS_CACHE_MB", "32"))
    max_inflight = int(os.getenv("TTS_MAX_INFLIGHT", str(max_workers * 4)))

    app.state.tts = HFAlphaTTS(
        assets_dir=assets_dir,
        intra_op_threads=intra_threads,
        cache_max_bytes=cache_mb * 1024 * 1024,
        enable_warmup=True,
    )
    app.state.tts_executor = ThreadPoolExecutor(
        max_workers=max_workers,
        thread_name_prefix="hf-alpha",
    )
    app.state.tts_semaphore = asyncio.Semaphore(max_inflight)


def shutdown_tts_state(app) -> None:
    """Call once inside FastAPI lifespan shutdown."""
    executor: ThreadPoolExecutor | None = getattr(app.state, "tts_executor", None)
    if executor is not None:
        executor.shutdown(wait=True, cancel_futures=False)
        app.state.tts_executor = None
    app.state.tts = None
    app.state.tts_semaphore = None


def get_tts_status(app) -> dict:
    """Status snapshot for Engine /status endpoint."""
    tts: HFAlphaTTS | None = getattr(app.state, "tts", None)
    if tts is None:
        return {
            "status": "offline",
            "engine": "paradee",
            "voice": VOICE_NAME,
            "language": LANGUAGE,
            "sample_rate": SAMPLE_RATE,
        }
    return {
        "status": "ok",
        "engine": "paradee",
        "voice": VOICE_NAME,
        "language": LANGUAGE,
        "sample_rate": SAMPLE_RATE,
        "timestamps_enabled": tts.has_timestamps,
        "cache": tts.cache.stats(),
    }


def get_tts(request: Request) -> HFAlphaTTS:
    tts: HFAlphaTTS | None = getattr(request.app.state, "tts", None)
    if tts is None:
        raise HTTPException(
            status_code=503,
            detail="Local Paradee TTS engine (hf_alpha) is not initialized.",
        )
    return tts


def get_executor(request: Request) -> ThreadPoolExecutor:
    executor: ThreadPoolExecutor | None = getattr(request.app.state, "tts_executor", None)
    if executor is None:
        raise HTTPException(status_code=503, detail="TTS executor is not available.")
    return executor


def get_semaphore(request: Request) -> asyncio.Semaphore:
    sem: asyncio.Semaphore | None = getattr(request.app.state, "tts_semaphore", None)
    if sem is None:
        raise HTTPException(status_code=503, detail="TTS semaphore is not available.")
    return sem


@router.get("/health")
def tts_health(tts: Annotated[HFAlphaTTS, Depends(get_tts)]):
    return {
        "status": "ok",
        "engine": "paradee",
        "voice": VOICE_NAME,
        "language": LANGUAGE,
        "sample_rate": SAMPLE_RATE,
        "timestamps_enabled": tts.has_timestamps,
        "cache": tts.cache.stats(),
    }


@router.post(
    "",
    response_class=Response,
    responses={200: {"content": {"audio/wav": {}}}},
)
async def synthesize_wav(
    req: TTSRequest,
    tts: Annotated[HFAlphaTTS, Depends(get_tts)],
    executor: Annotated[ThreadPoolExecutor, Depends(get_executor)],
    sem: Annotated[asyncio.Semaphore, Depends(get_semaphore)],
):
    """Synthesize complete audio and return raw audio/wav bytes (zero base64 overhead)."""
    if not req.text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be blank.")

    t0 = time.perf_counter()
    async with sem:
        loop = asyncio.get_running_loop()
        wav_bytes, cache_hit = await loop.run_in_executor(
            executor, tts.synthesize_wav, req.text, req.speed, req.use_cache
        )
    latency_ms = (time.perf_counter() - t0) * 1000

    return Response(
        content=wav_bytes,
        media_type="audio/wav",
        headers={
            "X-Sample-Rate": str(SAMPLE_RATE),
            "X-Cache": "HIT" if cache_hit else "MISS",
            "X-Inference-Ms": f"{latency_ms:.1f}",
            "Cache-Control": "public, max-age=3600" if req.use_cache else "no-store",
        },
    )


@router.post("/stream")
async def synthesize_pcm_stream(
    req: TTSRequest,
    tts: Annotated[HFAlphaTTS, Depends(get_tts)],
    executor: Annotated[ThreadPoolExecutor, Depends(get_executor)],
    sem: Annotated[asyncio.Semaphore, Depends(get_semaphore)],
):
    """Stream raw signed 16-bit little-endian mono PCM @ 24 kHz sentence-by-sentence."""
    sentences = tts.prepare_sentences(req.text)
    if not sentences:
        raise HTTPException(status_code=400, detail="Text cannot be blank.")

    # Acquire semaphore before starting stream; release when stream finishes or client disconnects
    await sem.acquire()

    async def pcm_generator():
        loop = asyncio.get_running_loop()
        try:
            for sentence in sentences:
                chunk = await loop.run_in_executor(
                    executor, tts.synthesize_sentence_pcm16, sentence, req.speed
                )
                if chunk:
                    yield chunk
        finally:
            sem.release()

    return StreamingResponse(
        pcm_generator(),
        media_type="application/octet-stream",
        headers={
            "X-Sample-Rate": str(SAMPLE_RATE),
            "X-Channels": "1",
            "X-Sample-Format": "s16le",
            "X-Accel-Buffering": "no",
            "Cache-Control": "no-store",
        },
    )


@router.post("/timestamps")
async def synthesize_with_timestamps(
    req: TTSRequest,
    tts: Annotated[HFAlphaTTS, Depends(get_tts)],
    executor: Annotated[ThreadPoolExecutor, Depends(get_executor)],
    sem: Annotated[asyncio.Semaphore, Depends(get_semaphore)],
):
    """Return WAV audio (base64) + word timings [{word, start, end}].

    Requires bundle built with: python scripts/build_hf_alpha_bundle.py --timestamps
    """
    if not tts.has_timestamps:
        raise HTTPException(
            status_code=501,
            detail="Rebuild bundle with: python scripts/build_hf_alpha_bundle.py --timestamps",
        )
    async with sem:
        loop = asyncio.get_running_loop()
        wav_bytes, words = await loop.run_in_executor(
            executor, tts.synthesize_with_timestamps, req.text, req.speed
        )
    return {
        "sample_rate": SAMPLE_RATE,
        "words": words,
        "audio_base64": base64.b64encode(wav_bytes).decode("ascii"),
    }
