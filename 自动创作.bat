@echo off
chcp 65001>nul
cd /d "D:\项目\image-studio"
py -m agent.auto %*
pause
