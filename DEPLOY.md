# 녹차트 2 운영·배포 가이드 (PC 사용 / GitHub Pages / 무료 클라우드 서버 전환)

---

## 1. 내 윈도우 PC에서 바로 쓰기 (지금 바로 가능)

1. 방송을 볼 때(또는 방송 시작 직전) 폴더의 **`record.bat`**을 더블클릭합니다.
2. 방송이 감지되면 10초 간격 시청자 수·방제·게임과 실시간 채팅을 `recordings/<날짜_시간>/`에 저장합니다.
   * 닉네임, 유저 ID, 후원 금액·후원 메시지는 수신 즉시 버리고 저장하지 않습니다.
3. 방송이 끝나고 유예 시간(기본 6분)이 지나면 자동으로 분석해 아래 파일을 갱신합니다.
   * `data/broadcasts/<id>.json`
   * `data/catalog.json`
   * `data/local-bundle.js`
4. 중도에 창을 닫아야 할 때는 `X` 대신 **`Ctrl+C`**를 누르면 지금까지 기록된 데이터를 차트 JSON으로 저장한 뒤 종료합니다.
5. 놓친 방송은 다시보기(VOD) 번호나 주소로 채팅만 복구할 수 있습니다.
   ```powershell
   python scripts\backfill_vod.py https://chzzk.naver.com/video/12345678
   ```
   * 외부 통계에서 확인한 시청자 수나 게임 구간을 수동으로 보정하려면 `patch.example.json`을 복사해 수정한 뒤 아래처럼 적용합니다.
   ```powershell
   # 다시보기 복구와 동시에 보정
   python scripts\backfill_vod.py https://chzzk.naver.com/video/12345678 --patch patch.json

   # 이미 만들어진 방송 JSON에 나중에 보정만 적용
   python scripts\patch_broadcast.py 2026-12-20_vod-16774147 patch.json
   ```
6. 나중에 `assets/js/config.js`의 반응 단어를 바꿨다면, 기존 녹화 로그를 새 규칙으로 다시 집계할 수 있습니다.
   ```powershell
   python scripts\analyze_recording.py --all
   ```

---

## 2. GitHub Pages로 사이트 공개 + 방송 종료 후 자동 게시

### 최초 1회 설정
1. GitHub에 새 저장소(예: `nokchart-2`, Public)를 만들고 이 폴더를 올립니다.
   ```powershell
   git init
   git branch -M main
   git add .
   git commit -m "init: nokchart-2"
   git remote add origin https://github.com/<본인아이디>/nokchart-2.git
   git push -u origin main
   ```
   > `.gitignore`에 `recordings/`와 `collector.env`가 등록되어 있어 원시 로그나 개인 설정은 올라가지 않습니다.
2. GitHub 저장소 → **Settings → Pages → Build and deployment**에서:
   * Source: `Deploy from a branch`
   * Branch: `main` / `/ (root)` 선택 후 저장합니다.
3. 1~2분 뒤 `https://<본인아이디>.github.io/nokchart-2/` 주소로 사이트가 공개됩니다.

### 방송 종료 후 자동 게시 켜기
1. `collector.env.example` 파일을 복사해 **`collector.env`**로 이름을 바꿉니다.
2. `collector.env` 안의 `AUTO_GIT_PUSH=false`를 **`AUTO_GIT_PUSH=true`**로 바꿉니다.
3. 이제 `record.bat`을 켜두기만 하면 방송이 끝날 때 `data/` 폴더만 자동으로 커밋·푸시되어 GitHub Pages에 1~2분 내 반영됩니다.

---

## 3. 나중에 24시간 무료 클라우드 서버로 옮기기 (예: Oracle Cloud Always Free)

PC를 켜두지 않고 24시간 자동 감지·기록·게시로 전환하고 싶을 때 아래 순서대로 옮기면 됩니다.

1. **무료 Linux VM 생성:** Oracle Cloud Always Free(Ubuntu 22.04/24.04) 등에 접속합니다.
2. **저장소 복제 및 파이썬 환경 준비:**
   ```bash
   git clone https://github.com/<본인아이디>/nokchart-2.git
   cd nokchart-2
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```
3. **Git 푸시 인증 설정:** GitHub Personal Access Token(Fine-grained, 해당 저장소 Contents Read/Write 권한) 또는 Deploy Key(SSH)를 설정합니다.
4. **설정 파일 작성:**
   ```bash
   cp collector.env.example collector.env
   nano collector.env   # AUTO_GIT_PUSH=true 확인 (필요 시 IDLE_POLL_SEC 등 조정)
   ```
5. **24시간 백그라운드 서비스 등록 (`systemd`):**
   ```bash
   # deploy/nokchart-collector.service 안의 User/경로를 본인 계정명에 맞게 확인 후 복사
   sudo cp deploy/nokchart-collector.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now nokchart-collector
   ```
6. **동작 로그 확인:**
   ```bash
   journalctl -u nokchart-collector -f
   ```

> **서버 차단 예방 기본값:** 대기 폴링 180초(±15초 지터), 새벽·오전(05~12시) 자동 420초 감속, `429`/`403` 응답 시 지수 백오프(최대 15분)가 기본 적용되어 있습니다.
