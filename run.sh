#!/bin/bash
# Blinkit Stock Scanner — quick start script
# Run from the project root: bash run.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$SCRIPT_DIR/backend"
VENV_DIR="$BACKEND_DIR/.venv"
ENV_FILE="$SCRIPT_DIR/.env"

# 1. Create .env if missing
if [ ! -f "$ENV_FILE" ]; then
  echo "📋 Creating .env from .env.example..."
  cp "$SCRIPT_DIR/.env.example" "$ENV_FILE"
  echo "✅ .env created. Edit it to add real Blinkit tokens later."
fi

# 2. Create venv if missing
if [ ! -d "$VENV_DIR" ]; then
  echo "🐍 Creating Python virtual environment..."
  python3 -m venv "$VENV_DIR"
fi

# 3. Check and install dependencies only if needed
if ! "$VENV_DIR/bin/python3" -c "import fastapi, uvicorn, curl_cffi, pydantic_settings" 2>/dev/null; then
  echo "📦 Installing dependencies into virtual environment..."
  "$VENV_DIR/bin/pip" install -q -r "$BACKEND_DIR/requirements.txt"
fi

# 4. Run the server
echo ""
echo "🚀 Starting Blinkit Stock Scanner..."
echo "   URL:  http://127.0.0.1:8000"
echo "   (Edit .env to toggle live Blinkit API or change default coordinates)"
echo ""
echo "   Press Ctrl+C to stop."
echo ""

cd "$BACKEND_DIR"
exec "$VENV_DIR/bin/python3" -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload

