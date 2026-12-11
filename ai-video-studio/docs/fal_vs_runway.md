# fal vs Runway 가격 비교 (공개 가격, 2026-12-11)

각 회사 공개 가격 페이지 기준이며 결제는 하지 않았습니다. 1크레딧 = $0.01. "8초"는 공개된 초당 가격으로 계산.
가격이 공개되지 않은 항목은 비워 두었습니다 (추정하지 않음).

| 모델 | Runway | fal | 더 싼 쪽 |
|---|---|---|---|
| Veo 3.1 (소리) | 8초 $3.20 | 8초 $3.20 | 같음 |
| Veo 3.1 (소리 없음) | $1.60 | $1.60 | 같음 |
| Veo 3.1 Fast (소리) | $1.20 | $1.20 | 같음 |
| Veo 3.1 Fast (소리 없음) | $0.80 | $0.80 | 같음 |
| Kling 3.0 Pro (소리 없음 / 소리) | $0.96 / $1.36 | $0.896 / $1.344 | fal 1~7% |
| Kling 3.0 Standard (소리 없음 / 소리) | $0.72 / $1.04 | $0.672 / $1.008 | fal 3~7% |
| Kling 4.0 720p / 1080p | $1.256 / $1.88 | $1.256 / $1.88 | 같음 |
| Runway Gen-4.5 / Gen-4 Turbo / gen4_image | $0.96 / $0.40 / 장당 $0.05 | 없음 | Runway에만 |
| Nano Banana (Gemini 2.5 Flash Image) | 장당 $0.05 | 장당 $0.0398 | fal 20% |
| ElevenLabs v3 · Multilingual v2 | 1,000자 $0.20 | 1,000자 $0.10 | fal 50% |
| ElevenLabs v4 Turbo | 1,000자 $0.03 | 1,000자 $0.04 | Runway 25% |
| ElevenLabs v4 | 1,000자 $0.05 | 1,000자 $0.08 | Runway 37% |
| Seedance 2.0 720p / 1080p | $2.40 / $3.20 | $2.43 / $5.46 | Runway (1080p는 41%) |
| Wan 3.0 · Wan 3.0 Prime · MiniMax H3 Max | 같음 | 같음 | 같음 |

**정리**
- 주력 모델(Veo, Kling 4)은 가격이 같습니다. 바꿀 이유는 가격이 아니라 **Runway에 없는 것**입니다.
  예: 이미 만든 영상의 입 모양 맞추기(Kling Lip Sync 8초 약 $0.14, sync.so, HeyGen), Kling 4.0 4K.
- 스튜디오의 기본 내레이션(v4 Turbo)은 Runway가 더 쌉니다. 감정 표현용 v3는 fal이 절반입니다.
- Runway 자체 모델(Gen-4.5, Aleph 등)은 fal에 없습니다.

**데이터 · 학습**
- Runway: 엔터프라이즈 계약이면 입력 · 결과를 학습에 쓰지 않고, 보관 안 함(zero retention) 옵션이 있습니다. 일반 계정 조건은 공개 페이지에 없습니다.
- fal: 입력 · 결과를 기본 90일 보관합니다. 요청마다 `X-Fal-Store-IO: 0`으로 끌 수 있습니다. 학습 사용 여부는 공개 페이지에 없습니다.
- 회사 도입 때 양쪽 다 계약서로 확인해야 합니다.

출처: https://docs.dev.runwayml.com/guides/pricing/ · https://dev.runwayml.com/enterprise · 각 모델의 https://fal.ai/models/<id>/llms.txt · https://fal.ai/docs/documentation/model-apis/media-expiration
