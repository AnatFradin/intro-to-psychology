#!/bin/zsh
# transcribe.sh: Hebrew transcript of a podcast, with [mm:ss] timestamps, for checking its content.
# Usage: transcribe.sh <podcast.m4a> <out.md>
# Needs: ffmpeg, whisper-cli (brew install whisper-cpp), and the ivrit.ai Hebrew model in ~/.cache/whisper-models/.
set -euo pipefail
IN="$1"; OUT="$2"
MODEL="$HOME/.cache/whisper-models/ivrit-large-v3-turbo.bin"
[[ -f "$IN" ]] || { echo "no such file: $IN" >&2; exit 1; }
[[ -f "$MODEL" ]] || { echo "model missing: $MODEL" >&2; exit 1; }

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
ffmpeg -nostdin -loglevel error -i "$IN" -ar 16000 -ac 1 -c:a pcm_s16le "$TMP/a.wav"
whisper-cli -m "$MODEL" -l he -t 8 -np -f "$TMP/a.wav" > "$TMP/raw.txt"

base=${${IN:t}:r}
mkdir -p "${OUT:h}"
{
  print -r -- "# תמלול: $base"
  print -r -- ""
  print -r -- "> תמלול אוטומטי (whisper-cpp, מודל עברי של ivrit.ai), לבדיקת התוכן. יכולות להיות בו טעויות שמיעה וכתיב, בעיקר בשמות ובמונחים."
  print -r -- ""
  # "[00:01:02.340 --> 00:01:05.000]   text"  ->  "[01:02] text"
  sed -E -n 's/^\[([0-9]+):([0-9]+):([0-9]+)\.[0-9]+ --> [^]]*\][[:space:]]*(.*)$/\1 \2 \3 \4/p' "$TMP/raw.txt" |
    while read -r h m s text; do
      [[ -z "$text" ]] && continue
      printf '[%02d:%02d] %s  \n' $((10#$h * 60 + 10#$m)) $((10#$s)) "$text"
    done
} > "$OUT"
echo "DONE: $OUT ($(grep -c '^\[' "$OUT") lines)"
