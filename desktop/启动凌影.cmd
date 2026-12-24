@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONNOUSERSITE=
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -X utf8 app.py
  goto finish
)
py -3.11 -X utf8 -c "import astropy,numpy,scipy,requests,flask,PIL,shapely,jplephem,erfa;from demio import HAS_GDAL;import sgp4.api;assert HAS_GDAL" >nul 2>nul
if not errorlevel 1 (
  py -3.11 -X utf8 app.py
  goto finish
)
python -X utf8 -c "import astropy,numpy,scipy,requests,flask,PIL,shapely,jplephem,erfa;from demio import HAS_GDAL;import sgp4.api;assert HAS_GDAL" >nul 2>nul
if not errorlevel 1 (
  python -X utf8 app.py
  goto finish
)
where uv >nul 2>nul
if not errorlevel 1 (
  echo 当前 Python 缺少依赖。首次运行将通过 uv 联网准备独立环境。
  uv run --no-project --with-requirements requirements.txt python -X utf8 app.py
  goto finish
)
echo 请安装 Python 3.11 并按《使用说明.md》在本文件夹内准备依赖。
:finish
if errorlevel 1 echo 启动未完成，请查看上方错误信息。
pause
