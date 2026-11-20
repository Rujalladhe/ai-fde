# Shared by tunnel.sh and tunnel_frontend.sh, which set PORT, KEY, NAME and PING, then source this file.
#
# A quick tunnel doesn't survive the Mac losing its network for a while (Wi-Fi drop, sleep): Cloudflare deletes its
# address, and cloudflared keeps running and retrying ("control stream encountered a failure"), so the process looks
# fine while every call's AI is deaf (seen 2026-11-20: twice in one evening). keep() checks the address every
# CHECK_S seconds and starts a new tunnel when the name is gone for about a minute, or Cloudflare has had no
# connection from cloudflared for about two (cloudflared retries up to every 64 s, so it gets its chances first).
# The backend reads the new address from .env by itself (config.get_settings), so nothing else needs a restart.

CHECK_S=${TUNNEL_CHECK_S:-20}
FIRST_S=${TUNNEL_FIRST_S:-60}     # a new address can take a moment to show up everywhere

start() {      # a new quick tunnel to localhost:$PORT; sets URL and PID
  local log
  log=$(mktemp -t "$NAME")
  cloudflared tunnel --no-autoupdate --url "http://localhost:$PORT" >"$log" 2>&1 &
  PID=$!
  URL=""
  for _ in $(seq 1 30); do
    URL=$(grep -Eo 'https://[a-z0-9-]+\.trycloudflare\.com' "$log" | grep -v '^https://api\.' | head -1 || true)
    [ -n "$URL" ] && return 0
    sleep 1
  done
  echo "Tunnel did not start; log: $log"
  kill "$PID" 2>/dev/null || true
  return 1
}

write_env() {  # $KEY=$URL in .env
  if grep -q "^$KEY=" .env; then sed -i '' -E "s#^$KEY=.*#$KEY=$URL#" .env; else echo "$KEY=$URL" >> .env; fi
}

alive() {      # our cloudflared is still running (a finished child can linger as a zombie)
  kill -0 "$PID" 2>/dev/null && [ "$(ps -p "$PID" -o stat= 2>/dev/null | cut -c1)" != Z ]
}

check() {      # up / gone (Cloudflare's DNS has no such name) / down (its edge has no connection from us) / unknown
  local host=${URL#https://} dns ip code
  dns=$(curl -s --max-time 8 -H 'accept: application/dns-json' "https://cloudflare-dns.com/dns-query?name=$host&type=A" || true)
  case "$dns" in
    *'"Status":3'*) echo gone; return ;;
    *'"Status":0'*) ;;
    *) echo unknown; return ;;      # no answer (the network is down?): a new tunnel wouldn't help yet
  esac
  ip=$(printf '%s' "$dns" | grep -Eo '"data":"[0-9.]+"' | head -1 | cut -d'"' -f4 || true)
  [ -n "$ip" ] || { echo unknown; return; }
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 --resolve "$host:443:$ip" "$URL$PING" || true)
  case "$code" in
    530) echo down ;;               # a 502 would be our server being down, not the tunnel
    000|"") echo unknown ;;
    *) echo up ;;
  esac
}

stop() {       # a plain kill makes cloudflared wait up to 30 s for open requests
  kill "$PID" 2>/dev/null || true
  for _ in 1 2 3 4 5; do alive || return 0; sleep 1; done
  kill -9 "$PID" 2>/dev/null || true
}

keep() {       # until our cloudflared is stopped by someone, or .env names another tunnel
  local score=0
  sleep "$FIRST_S"
  while alive; do
    if ! grep -qxF "$KEY=$URL" .env; then
      echo "$(date +%H:%M:%S) $KEY in .env is another tunnel now; no longer watching $URL"
      wait "$PID" || true
      return 0
    fi
    case "$(check)" in
      gone) score=$((score + 2)) ;; # 3 checks in a row
      down) score=$((score + 1)) ;; # 6 checks in a row
      up) score=0 ;;
    esac                            # unknown: wait and see
    if [ "$score" -lt 6 ]; then sleep "$CHECK_S"; continue; fi
    echo "$(date +%H:%M:%S) $URL is gone (the network dropped for a while?). Starting a new tunnel."
    stop
    until start; do sleep "$CHECK_S"; done
    write_env
    echo "$(date +%H:%M:%S) Tunnel: $URL (pid $PID). Written to .env."
    score=0
    sleep "$FIRST_S"
  done
  wait "$PID" || true
}
