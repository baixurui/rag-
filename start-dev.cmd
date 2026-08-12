@echo off
setlocal EnableExtensions

cd /d "%~dp0"
set "ROOT_DIR=%CD%"

if "%BACKEND_PORT%"=="" set "BACKEND_PORT=8010"
if "%FRONTEND_API_BASE_URL%"=="" set "FRONTEND_API_BASE_URL=http://localhost:%BACKEND_PORT%/api/v1"

if "%~1"=="--check" (
  if not exist "docker-compose.yml" (
    echo Missing docker-compose.yml
    exit /b 1
  )
  if not exist "backend\app\main.py" (
    echo Missing backend\app\main.py
    exit /b 1
  )
  if not exist "frontend\package.json" (
    echo Missing frontend\package.json
    exit /b 1
  )
  echo start-dev.cmd check passed
  exit /b 0
)

if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo Created .env from .env.example
)

echo Starting infrastructure: mysql redis qdrant
docker compose up -d mysql redis qdrant
if errorlevel 1 exit /b %errorlevel%

echo Applying backend database migrations
pushd "%ROOT_DIR%\backend"
alembic upgrade head
if errorlevel 1 exit /b %errorlevel%
popd

echo Starting backend: http://localhost:%BACKEND_PORT%
start "my-rag backend" cmd /k "pushd "%ROOT_DIR%\backend" && uvicorn app.main:app --host 0.0.0.0 --port %BACKEND_PORT% --reload"

echo Starting frontend: http://localhost:5173
start "my-rag frontend" cmd /k "pushd "%ROOT_DIR%\frontend" && set "VITE_API_BASE_URL=%FRONTEND_API_BASE_URL%" && npm run dev"

echo.
echo Development environment is starting:
echo - Backend health: http://localhost:%BACKEND_PORT%/health
echo - Frontend:       http://localhost:5173
echo - API base URL:   %FRONTEND_API_BASE_URL%
echo.
echo Close the backend and frontend command windows to stop them.
