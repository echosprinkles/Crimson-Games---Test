#!/bin/zsh
# Start the Flask app on port 5020, stopping any old server still holding that port first.
cd "$(dirname "$0")"
PORT=5020
PIDS=$(lsof -tiTCP:$PORT -sTCP:LISTEN)
if [ -n "$PIDS" ]; then
  echo "Stopping old server on port $PORT (pid $PIDS)"
  kill $PIDS; sleep 1
fi
source venv/bin/activate
exec flask run --port $PORT
