@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  极氪账号短信登录（换 Token 用，过期才需要重跑）
echo ============================================
python login.py
echo.
pause
