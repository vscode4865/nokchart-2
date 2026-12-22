@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo ====================================================
echo   녹차트 2 실시간 방송 수집기 (1회 기록 모드)
echo ====================================================
echo - 방송이 열려 있으면 바로 기록을 시작합니다.
echo - 방송 종료 후 자동으로 차트 JSON을 생성합니다.
echo - 중도 종료하려면 Ctrl+C 를 누르세요 (지금까지 기록된 데이터 자동 저장).
echo - collector.env 에서 AUTO_GIT_PUSH=true 로 설정하면 GitHub Pages에 자동 게시됩니다.
echo.
python scripts\record_live.py --once
echo.
pause
