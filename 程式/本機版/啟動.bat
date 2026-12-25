@echo off
chcp 65001 >nul
title 亞鈦進銷存系統（關閉此視窗即停止系統）
cd /d %~dp0
echo ============================================
echo   亞鈦五金有限公司 進銷存＋內帳系統
echo   啟動中，瀏覽器會自動開啟登入頁面
echo   本機網址：http://127.0.0.1:8765
echo   其他員工請連：http://本機內網IP:8765
echo   （查內網IP方式請看 使用說明.txt）
echo   停止系統：直接關閉這個視窗
echo ============================================
python\python.exe app.py
pause
