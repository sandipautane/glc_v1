"""Stub adapter for Laptop microphone (local voice-first).

Group assignment: implement on_message and send against the mock-API
fake in tests/channels/mocks/local_mic_mock.py. See docs/ADAPTER_GUIDE.md
for the standard workflow.
"""

from __future__ import annotations

import base64
import hashlib
import io
import wave
from datetime import UTC, datetime
from typing import Any

from glc.channels.base import ChannelAdapter
from glc.channels.envelope import ChannelMessage, ChannelReply
from glc.security.allowlists import allowed
from glc.security.pairing import get_pairing_store
from glc.security.trust_level import classify
from glc.voice.stt import transcribe
from glc.voice.tts import synthesize


def is_silent(wav_bytes: bytes) -> bool:
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
            frames = wav_file.readframes(wav_file.getnframes())
            return all(b == 0 for b in frames)
    except Exception:
        return False


class Adapter(ChannelAdapter):
    name = "local_mic"

    async def on_message(self, raw: Any) -> ChannelMessage | None:  # type: ignore[override]
        mock = self.config.get("mock")
        if mock is not None:
            mock.pop_disconnect()

        wav_bytes = raw.get("wav_bytes")
        if not wav_bytes:
            return None

        if is_silent(wav_bytes):
            return None

        speaker_id = raw.get("speaker_id", "guest")
        speaker_handle = raw.get("speaker_handle", "stranger")

        is_public = self.config.get("is_public_channel", False)
        if is_public:
            pairings = get_pairing_store()
            owners = [p.channel_user_id for p in pairings.owners(channel=self.name)]
            ok, _ = allowed(
                self.name,
                speaker_id,
                owner_ids=owners,
                is_public_channel=is_public,
                was_mentioned=False,
            )
            if not ok:
                return None

        trust_level = classify(self.name, speaker_id)

        stt_result = await transcribe(wav_bytes, mime="audio/wav")
        transcript = stt_result.text

        sha = hashlib.sha256(wav_bytes).hexdigest()
        if mock is not None and hasattr(mock, "store_artifact"):
            voice_audio_ref = mock.store_artifact(sha, wav_bytes)
        else:
            voice_audio_ref = f"art:{sha}"

        arrived_at = datetime.now(UTC)

        return ChannelMessage(
            channel=self.name,
            channel_user_id=speaker_id,
            user_handle=speaker_handle,
            text=transcript,
            voice_audio_ref=voice_audio_ref,
            trust_level=trust_level,
            arrived_at=arrived_at,
            metadata=raw.get("metadata", {}),
        )

    async def send(self, reply: ChannelReply) -> Any:
        tts_res = await synthesize(reply.text or "")
        audio_bytes = base64.b64decode(tts_res.audio_b64)

        payload = {"audio_bytes": audio_bytes}

        mock = self.config.get("mock")
        if mock is not None:
            return await mock.send(payload)
        return payload

