@echo off
echo ========================================
echo K8s Tool Web - Dependency Installer
echo ========================================
echo.

python --version

echo.
echo Installing dependencies from deps folder...
echo.

pip install -r requirements.txt --find-links=deps --no-index

echo.
echo Installation complete!
echo.
echo To run the application:
echo   python app.py
echo.
pause
