@echo off
echo Building static blog...
python build.py
if %errorlevel% neq 0 (
    echo Build failed!
    pause
    exit /b %errorlevel%
)
echo.
echo Build complete! Output is in docs\
echo To push to GitHub, run:
echo   git add .
echo   git commit -m "Update blog"
echo   git push
pause
