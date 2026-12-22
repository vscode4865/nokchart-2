@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo 녹차트 2 미리보기 서버를 시작합니다...
echo 잠시 후 브라우저(http://127.0.0.1:8000/index.html)가 열립니다.
echo 종료하려면 이 창을 닫으세요.
echo.
start "" /b python -c "import time, webbrowser; time.sleep(1.0); webbrowser.open('http://127.0.0.1:8000/index.html')"
python -m http.server 8000 --bind 127.0.0.1
pause
