#!/bin/bash
# Blinkit Stock Scanner — quick start script
# Run from the project root: bash run.sh

set -e

BACKEND_DIR="$(dirname "$0")/backend"
VENV_DIR="$BACKEND_DIR/.venv"
ENV_FILE="$BACKEND_DIR/../.env"

# 1. Create .env if missing
if [ ! -f "$ENV_FILE" ]; then
  echo "📋 Creating .env from .env.example..."
  cp "$(dirname "$0")/.env.example" "$ENV_FILE"
  echo "✅ .env created. Edit it to add real Blinkit tokens later."
fi

# 2. Create venv if missing
if [ ! -d "$VENV_DIR" ]; then
  echo "🐍 Creating Python virtual environment..."
  python3 -m venv "$VENV_DIR"
fi

# 3. Activate venv
source "$VENV_DIR/bin/activate"

# 4. Install dependencies
echo "📦 Installing dependencies..."
pip install -q -r "$BACKEND_DIR/requirements.txt"

# 5. Run the server
echo ""
echo "🚀 Starting Blinkit Stock Scanner..."
echo "   Mode: MOCK (fake Delhi stores)"
echo "   URL:  http://127.0.0.1:8000"
echo ""
echo "   Press Ctrl+C to stop."
echo ""

cd "$BACKEND_DIR"
USE_MOCK_ADAPTER=${USE_MOCK_ADAPTER:-true} "$VENV_DIR/bin/python3" -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload

