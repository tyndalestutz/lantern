#!/bin/bash
# Download single web pages / PDFs into ~/ai/library/files (for `lib build`). Records sha256 + URL + date.
# usage: bash ~/ai/lib/fetch_pages.sh ~/ai/lib/pages-wave1b.txt
# Sends only a generic browser User-Agent (some .gov sites refuse curl's default); nothing about this machine.
set -u
LIST="${1:?usage: fetch_pages.sh LISTFILE}"; DEST="$HOME/ai/library/files"; mkdir -p "$DEST"
UA='Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0'
ok=0; bad=0
while read -r name url; do
  [[ -z "${name:-}" || "$name" == \#* ]] && continue
  tmp="$DEST/.part-$name"
  code=$(curl -sSL --compressed --max-time 60 --max-filesize 100000000 -A "$UA" \
         -H 'Accept: text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8' -H 'Accept-Language: en-US,en;q=0.5' \
         -o "$tmp" -w '%{http_code}' "$url")
  if [[ "$code" == 200 && -s "$tmp" ]]; then
    mv "$tmp" "$DEST/$name"
    echo "$(sha256sum "$DEST/$name" | cut -c1-64)  $name  $url  fetched $(date +%F)" >> "$DEST/SOURCES.txt"
    echo "OK  $(du -h "$DEST/$name" | cut -f1)  $name"; ok=$((ok+1))
  else
    rm -f "$tmp"; echo "BAD (HTTP $code)  $name  $url"; bad=$((bad+1))
  fi
done < "$LIST"
echo "done: $ok ok, $bad bad"
