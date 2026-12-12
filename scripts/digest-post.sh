#!/bin/sh
# Post the latest finished sitting day to the public Telegram channels (roadmap U10; hkv-digest.timer).
#
# For each language with TELEGRAM_CHANNEL_<RU|HE|EN|AR>=@name in /srv/hkv/.env: read https://<site>/<lang>/digest.txt
# (first line: the day; the rest: the message in Telegram's HTML, written by the site in its own words) and send it
# to that channel once - the last day sent is kept in state/digest-<lang>. The bot (TELEGRAM_BOT_TOKEN, the one the
# alerts use) must be an administrator of the channel. With no channel configured nothing is sent.
#
#   scripts/digest-post.sh            post what is new
#   scripts/digest-post.sh --dry-run  print the message of every language; send nothing, keep no state
set -u
cd "$(dirname "$0")/.."
dry=${1:-}
env_of() { sed -n "s/^$1=//p" .env 2>/dev/null | head -n 1; }
token=$(env_of TELEGRAM_BOT_TOKEN)
domain=$(env_of SITE_DOMAIN)
site=${HKV_SITE:-https://${domain:-knessetvotes.org}}
fail=0
sent=0
for lang in ru he en ar; do
  up=$(printf %s "$lang" | tr '[:lower:]' '[:upper:]')
  channel=$(env_of "TELEGRAM_CHANNEL_$up")
  [ -n "$channel" ] || [ "$dry" = "--dry-run" ] || continue
  body=$(curl -fsS -m 60 "$site/$lang/digest.txt") || { echo "$lang: cannot read $site/$lang/digest.txt" >&2; fail=1; continue; }
  day=$(printf '%s\n' "$body" | head -n 1)
  text=$(printf '%s\n' "$body" | tail -n +2)
  case "$day" in
    [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]) ;;
    *) echo "$lang: no finished sitting day to post"; continue ;;
  esac
  if [ "$dry" = "--dry-run" ]; then
    printf -- '--- %s, %s, to %s\n%s\n\n' "$lang" "$day" "${channel:-(no channel configured)}" "$text"
    continue
  fi
  last=$(cat "state/digest-$lang" 2>/dev/null || true)
  # a day is sent once, and never an older one after a newer (ISO dates sort as text)
  if [ -n "$last" ] && [ "$(printf '%s\n%s\n' "$last" "$day" | sort | tail -n 1)" = "$last" ]; then
    echo "$lang: $day already posted"; continue
  fi
  [ -n "$token" ] || { echo "$lang: TELEGRAM_BOT_TOKEN is not set in .env" >&2; fail=1; continue; }
  # the URL holds the token, so it goes to curl as config on stdin, not on the command line seen in `ps`
  if printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$token" | curl -fsS -m 30 -K - \
       --data-urlencode "chat_id=$channel" --data-urlencode "parse_mode=HTML" --data-urlencode "disable_web_page_preview=true" \
       --data-urlencode "text=$text" >/dev/null; then
    mkdir -p state && printf '%s\n' "$day" > "state/digest-$lang"
    echo "$lang: posted $day to $channel"; sent=$((sent + 1))
  else
    echo "$lang: Telegram refused the post for $day to $channel" >&2; fail=1
  fi
done
[ "$dry" = "--dry-run" ] || echo "posted: $sent"
exit $fail
