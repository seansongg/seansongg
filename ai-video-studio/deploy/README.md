# Aurum 사내 서버 설치 (RHEL 9)

이 폴더는 인프라팀에 넘기는 설치 묶음입니다. 회사 도메인, 인증서, SSO 프록시, API 키는 회사 환경에서 채웁니다.
이 저장소는 개인 프로토타입이라 회사 정보는 넣지 않습니다.

| 파일 | 용도 |
|---|---|
| `check-server.sh` | 설치 전 점검: Python, ffmpeg, 한중일 폰트, 외부 API 연결, 디스크 |
| `aurum.env.example` | 환경변수 예시. `/etc/aurum/aurum.env`로 복사, 권한 600 |
| `aurum.service` | systemd 서비스 (127.0.0.1:8000, 워커 1개) |
| `nginx-aurum.conf` | nginx 예시: HTTPS, 업로드 500MB, SSO 프록시, 클라이언트 검토 링크 |
| `backup.sh` | 데이터 폴더 백업 (DB는 SQLite 백업으로 일관되게) |

## 1. 준비
```bash
sudo dnf install -y python3.12 google-noto-sans-cjk-ttc-fonts
# ffmpeg: RHEL 저장소에 없음. EPEL + RPM Fusion 또는 사내 승인된 정적 빌드
./deploy/check-server.sh
```

## 2. 설치
```bash
sudo useradd --system --home /opt/aurum aurum
sudo mkdir -p /opt/aurum /srv/aurum/data /srv/aurum/backup /etc/aurum
sudo cp -r . /opt/aurum && sudo chown -R aurum:aurum /opt/aurum /srv/aurum
sudo -u aurum python3.12 -m venv /opt/aurum/.venv
sudo -u aurum /opt/aurum/.venv/bin/pip install -r /opt/aurum/requirements.txt   # 사내 PyPI 미러가 있으면 --index-url
sudo cp deploy/aurum.env.example /etc/aurum/aurum.env && sudo chmod 600 /etc/aurum/aurum.env   # 키 입력
sudo cp deploy/aurum.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now aurum
curl -s http://127.0.0.1:8000/api/health
```
`/api/health`는 모니터링용입니다. ffmpeg, 데이터 폴더 쓰기, 디스크가 괜찮으면 200, 아니면 503을 돌려줍니다.

## 3. 로그인 (SSO)
- `STUDIO_AUTH=header`이면 SSO 프록시가 넘긴 헤더(`X-Forwarded-Email`)로 사람을 확인합니다. 헤더가 없으면 401입니다.
- 앱은 그 헤더를 믿습니다. **반드시 127.0.0.1에서만 받고, nginx만 앱에 접근하게 해야 합니다.**
- 역할:
  - 로그인한 사람은 모두 제작자입니다.
  - AD와 관리자는 `STUDIO_ADS`, `STUDIO_ADMINS`(쉼표 구분)나 `<data>/roles.json`에 적습니다.
  - 승인 단계는 그 역할을 가진 사람만 진행할 수 있습니다. 외부 전송 규칙은 관리자만 바꿉니다.
- 클라이언트는 로그인하지 않고 검토 링크로 들어옵니다. 링크와 그 그림만 열립니다.

## 4. 외부로 나가는 데이터
- Runway 요청, 업로드한 파일, Claude 요청이 모두 기록됩니다. 기록 항목은 시간, 서비스, 용도, 파일 이름·크기·지문, 얼굴 여부, 사람, 프로젝트입니다.
- 화면에서는 "외부로 보낸 데이터"에서 봅니다. API는 `GET /api/egress`입니다.
- 관리자 규칙은 세 가지입니다:
  - 외부 생성 AI 끄기
  - Claude 끄기
  - 얼굴이 있는 사진·영상 외부 전송 금지

## 5. 방화벽
- 나가는 연결: `api.dev.runwayml.com` (필수), `api.anthropic.com` (선택), `huggingface.co` (Whisper 모델 첫 다운로드, 선택)
- 들어오는 연결: nginx 443만 엽니다. 8000은 열지 않습니다.

## 6. 백업
```bash
# aurum 사용자로 매일 (예: cron 0 3 * * *)
STUDIO_DATA_DIR=/srv/aurum/data /opt/aurum/deploy/backup.sh /srv/aurum/backup 14
```
- 데이터 폴더 하나만 백업하면 됩니다. DB, 업로드, 결과물, 브랜드 키트, 승인 기록이 모두 여기 있습니다.
- 사진·영상은 이미 압축돼 있어서 다시 압축하지 않습니다.
- VM 전체 백업(Veeam 등)은 인프라가, 이 백업은 앱 담당이 맡습니다.
