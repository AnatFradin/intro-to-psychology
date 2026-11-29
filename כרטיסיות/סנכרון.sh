#!/bin/bash
# סנכרון משחק הכרטיסיות עם main, גם מהמק וגם מהענן.
#   ./סנכרון.sh pull   ← לפני סבב: מביא את ההתקדמות העדכנית מ־main
#   ./סנכרון.sh push   ← אחרי סבב: שומר את ההתקדמות ב־main
# בענן העבודה יושבת בענף נפרד. כדי שהמשחק בטלפון יזכור מה שוחק אתמול,
# רק התיקייה כרטיסיות/ נדחפת ישר ל־main (דרך worktree זמני), ושאר הענף לא נוגע.
set -e
cd "$(dirname "$0")/.."
DIR="כרטיסיות"
BRANCH=$(git rev-parse --abbrev-ref HEAD)
MSG="${2:-כרטיסיות: התקדמות $(date +%Y-%m-%d)}

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"

case "$1" in
  pull)
    if [ "$BRANCH" = "main" ]; then
      git pull --rebase --autostash -q
    else
      git fetch -q origin main
      git checkout origin/main -- "$DIR"
    fi
    echo "סונכרן מ־main"
    ;;
  push)
    if [ "$BRANCH" = "main" ]; then
      git add "$DIR"
      git diff --cached --quiet || git commit -q -m "$MSG"
      git pull --rebase --autostash -q
      git push -q
    else
      git add "$DIR"
      git diff --cached --quiet || git commit -q -m "$MSG"
      git fetch -q origin main
      TMP=$(mktemp -d)
      git worktree add -q --detach "$TMP" origin/main
      rm -rf "$TMP/$DIR" && cp -R "$DIR" "$TMP/$DIR"
      (cd "$TMP" && git add "$DIR" && { git diff --cached --quiet || git commit -q -m "$MSG"; } && git push -q origin HEAD:main)
      git worktree remove --force "$TMP"
      git push -q -u origin "$BRANCH" 2>/dev/null || true
    fi
    echo "נשמר ב־main"
    ;;
  *) echo "usage: $0 pull|push [message]"; exit 1 ;;
esac
