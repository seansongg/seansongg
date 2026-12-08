"""Audio through the Runway API: voiceover, sound effects, music, sound for a video, dubbing.

From https://docs.dev.runwayml.com/api/ and /guides/pricing (read 2026-12-06); the preset voice
list came from the API's own validation message:
- POST /v1/text_to_speech  eleven_v4_turbo (3 credits / 1,000 chars, the default) or eleven_v3
  (expressive: tags like [laughs], [whispers]; 1 credit / 50 chars). voice {type: runway-preset,
  presetId}, speed 0.7-1.2, languageCode (ISO 639-1).
- POST /v1/sound_effect    eleven_text_to_sound_v2: promptText, duration 0.5-30, loop; 1 credit/s.
- POST /v1/text_to_music   eleven_music_v2_5: promptText (no artist or song names), duration
  3-600 s, instrumental; 196 credits per 10 min, billed on the requested length.
- POST /v1/video_to_audio  mirelo_sfx_2_0: videoUri, duration (<= video), promptText,
  preserveSpeech, numVariants; 2 credits per second per variant. Output is audio only.
- POST /v1/voice_dubbing   eleven_voice_dubbing: audioUri, targetLang (28 codes); 1 credit / 2 s.
"""
import math

from ..config import RUNWAY
from .base import Estimate
from .runway import RunwayProvider

VOICES = ["Maya", "Arjun", "Serene", "Bernard", "Billy", "Mark", "Clint", "Mabel", "Chad", "Leslie",
          "Eleanor", "Elias", "Elliot", "Brodie", "Sandra", "Kirk", "Kylie", "Lara", "Lisa", "Malachi",
          "Marlene", "Martin", "Miriam", "Paula", "Rusty", "Ragnar", "Maggie", "Jack", "Katie", "Noah",
          "James", "Rina", "Ella", "Mariah", "Frank", "Claudia", "Niki", "Vincent", "Kendrick", "Myrna",
          "Tom", "Wanda", "Benjamin", "Kiana", "Rachel", "Pip", "Grungle", "Monster", "Xylar"]
CHARACTER_VOICES = {"Pip", "Grungle", "Monster", "Xylar"}  # cartoon/creature voices, listed last
DUB_LANGS = {"en": "English", "fr": "French", "de": "German", "es": "Spanish", "it": "Italian",
             "pt": "Portuguese", "nl": "Dutch", "pl": "Polish", "sv": "Swedish", "da": "Danish",
             "fi": "Finnish", "cs": "Czech", "sk": "Slovak", "ro": "Romanian", "bg": "Bulgarian",
             "hr": "Croatian", "el": "Greek", "uk": "Ukrainian", "ru": "Russian", "tr": "Turkish",
             "ar": "Arabic", "hi": "Hindi", "ta": "Tamil", "ja": "Japanese", "ko": "Korean",
             "zh": "Chinese", "id": "Indonesian", "ms": "Malay", "fil": "Filipino"}


def _usd(c: float) -> float:
    return round(c * RUNWAY["usd_per_credit"], 2)


class _Audio(RunwayProvider):
    path = ""

    async def _post(self, body: dict) -> str:
        async with self._client() as c:
            r = await c.post(self.path, json=body)
            if r.status_code >= 400:
                raise RuntimeError(f"Runway {r.status_code}: {r.text[:300]}")
            return r.json()["id"]


class VoiceTurbo(_Audio):
    id, name, model, path = "voice_turbo", "ElevenLabs v4 Turbo (voiceover)", "eleven_v4_turbo", "/v1/text_to_speech"
    tasks = {"tts"}
    per_1000 = 3.0

    def options(self) -> dict:
        from .. import voices
        return {"tts": {"voices": voices.names() + VOICES, "expressive": False, "designed": voices.names()}}

    def estimate(self, task_type, params, inputs):
        chars = len(params.get("text") or "")
        credits = max(1, math.ceil(chars * self.per_1000 / 1000))
        return Estimate(None, credits, _usd(credits), f"{self.name}: {chars} characters.")

    async def submit(self, job):
        p = job["params"]
        from .. import voices
        body = {"model": self.model, "promptText": p["text"][:5000], "voice": voices.body(p.get("voice"))}
        if p.get("speed"):
            body["speed"] = max(0.7, min(1.2, float(p["speed"])))
        for k in ("stability", "style"):        # how it is spoken: steadier or wider-ranging, more of the speaker's manner
            if p.get(k) is not None:
                body[k] = max(0.0, min(1.0, float(p[k])))
        if p.get("language"):
            body["languageCode"] = p["language"]
        return await self._post(body)


class VoiceExpressive(VoiceTurbo):
    id, name, model = "voice_v3", "ElevenLabs v3 (expressive voiceover)", "eleven_v3"
    per_1000 = 20.0   # 1 credit per 50 characters

    def options(self) -> dict:
        from .. import voices
        return {"tts": {"voices": voices.names() + VOICES, "expressive": True, "designed": voices.names()}}


class SoundEffect(_Audio):
    id, name, model, path = "sfx", "ElevenLabs sound effects", "eleven_text_to_sound_v2", "/v1/sound_effect"
    tasks = {"sfx"}

    def estimate(self, task_type, params, inputs):
        d = params.get("duration")
        credits = math.ceil(float(d)) if d else 2
        return Estimate(d, credits, _usd(credits), "1 credit per second (2 if the length is left to the model).")

    async def submit(self, job):
        p = job["params"]
        body = {"model": self.model, "promptText": p["prompt"][:3000], "loop": bool(p.get("loop"))}
        if p.get("duration"):
            body["duration"] = max(0.5, min(30.0, float(p["duration"])))
        return await self._post(body)


class Music(_Audio):
    id, name, model, path = "music", "ElevenLabs Music", "eleven_music_v2_5", "/v1/text_to_music"
    tasks = {"music"}

    def estimate(self, task_type, params, inputs):
        d = int(params.get("duration") or 30)
        credits = max(1, math.ceil(d * 196 / 600))
        return Estimate(d, credits, _usd(credits), "About 0.33 credits per second of requested length.")

    async def submit(self, job):
        p = job["params"]
        body = {"model": self.model, "promptText": p["prompt"][:4100],
                "duration": max(3, min(600, int(p.get("duration") or 30)))}
        if p.get("instrumental") is not None:
            body["instrumental"] = bool(p["instrumental"])
        return await self._post(body)


class VideoSound(_Audio):
    id, name, model, path = "mirelo", "Mirelo (sound for a video)", "mirelo_sfx_2_0", "/v1/video_to_audio"
    tasks = {"video_sfx"}

    def estimate(self, task_type, params, inputs):
        d = inputs.get("reference_seconds") or 5
        credits = max(1, math.ceil(2 * d))
        return Estimate(d, credits, _usd(credits), "Mirelo: 2 credits per second of video.")

    async def submit(self, job):
        p, inp = job["params"], job["inputs"]
        async with self._client() as c:
            uri = await self._upload(c, inp["video"])
            body = {"model": self.model, "videoUri": uri, "duration": max(1, math.floor(inp["reference_seconds"])),
                    "preserveSpeech": bool(p.get("preserve_speech", True)), "format": "wav"}
            if p.get("prompt"):
                body["promptText"] = p["prompt"][:2000]
            r = await c.post(self.path, json=body)
            if r.status_code >= 400:
                raise RuntimeError(f"Runway {r.status_code}: {r.text[:300]}")
            return r.json()["id"]


class Dubbing(_Audio):
    id, name, model, path = "dub", "ElevenLabs dubbing", "eleven_voice_dubbing", "/v1/voice_dubbing"
    tasks = {"dub"}

    def options(self) -> dict:
        return {"dub": {"languages": DUB_LANGS}}

    def estimate(self, task_type, params, inputs):
        d = inputs.get("reference_seconds") or 10
        credits = max(1, math.ceil(d / 2))
        return Estimate(d, credits, _usd(credits), "Dubbing: 1 credit per 2 seconds.")

    async def submit(self, job):
        p, inp = job["params"], job["inputs"]
        async with self._client() as c:
            uri = await self._upload(c, inp["audio_in"])
            body = {"model": self.model, "audioUri": uri, "targetLang": p["lang"],
                    "disableVoiceCloning": not p.get("clone_voice", True)}
            r = await c.post(self.path, json=body)
            if r.status_code >= 400:
                raise RuntimeError(f"Runway {r.status_code}: {r.text[:300]}")
            return r.json()["id"]


AUDIO_PROVIDERS = (VoiceTurbo(), VoiceExpressive(), SoundEffect(), Music(), VideoSound(), Dubbing())
