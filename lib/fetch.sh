#!/bin/bash
# Download a wave of Kiwix ZIM archives into ~/ai/library/zim, resumable, checksum-verified.
# usage: bash ~/ai/lib/fetch.sh ~/ai/lib/wave1.txt
set -u
LIST="${1:?usage: fetch.sh LISTFILE}"; DEST="$HOME/ai/library/zim"; mkdir -p "$DEST"; cd "$DEST" || exit 1
ok=0; bad=0
while read -r url; do
  [[ -z "$url" || "$url" == \#* ]] && continue
  f="${url##*/}"
  echo "== $f"
  for try in 1 2 3; do
    curl -fL -C - --retry 3 --retry-delay 5 -sS -o "$f" "$url" && break
    echo "   retry $try"
  done
  want="$(curl -fsSL "$url.sha256" | awk '{print $1}')"
  have="$(sha256sum "$f" | awk '{print $1}')"
  if [[ -n "$want" && "$want" == "$have" ]]; then echo "   OK $(du -h "$f" | cut -f1) sha256 verified"; ok=$((ok+1))
  elif [[ -z "$want" ]]; then echo "   ?? downloaded, no checksum published"; ok=$((ok+1))
  else echo "   BAD checksum: deleting (rerun to fetch again)"; rm -f "$f"; bad=$((bad+1)); fi
done < "$LIST"
echo "done: $ok ok, $bad bad. Free space: $(df -h "$DEST" | awk 'NR==2{print $4}')"
