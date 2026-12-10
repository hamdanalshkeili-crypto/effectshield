#!/usr/bin/env bash
# Fetch the web fonts used by the video and PDF renderers (SIL Open Font License) into video/fonts/.
set -euo pipefail
cd "$(dirname "$0")" && mkdir -p fonts && cd fonts
UA="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
curl -s -A "$UA" "https://fonts.googleapis.com/css2?family=Patrick+Hand&family=Courier+Prime:wght@400;700&family=Inter:wght@400;500;600&family=Instrument+Serif:ital@0;1&family=JetBrains+Mono:wght@400;600&display=block" -o g.css
python3 - <<'EOF'
import re, urllib.request, hashlib
css = open('g.css').read()
for u in sorted(set(re.findall(r'url\((https://fonts\.gstatic\.com/[^)]+)\)', css))):
    fn = hashlib.md5(u.encode()).hexdigest()[:12] + '.woff2'
    urllib.request.urlretrieve(u, fn); css = css.replace(u, fn)
open('fonts.css', 'w').write(css)
EOF
