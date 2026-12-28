#!/usr/bin/env bash
# Add a platform-matched reader to an already built application image. No vault mounts or publishing.
set -euo pipefail
if [ "$#" -ne 4 ]; then
  echo "Usage: $0 BASE_IMAGE WORKER SHA256 OUTPUT_IMAGE" >&2
  exit 2
fi
base=$1
worker=$2
pin=$3
target=$4
[[ "$base" != "$target" && "$pin" =~ ^[0-9a-f]{64}$ && -x "$worker" ]]
context=$(mktemp -d)
cleanup_page_reader() {
  for name in page-ocr Dockerfile LICENSE-MIT NOTICE THIRD-PARTY-LICENSES.txt; do
    if [ -f "$context/$name" ]; then rm "$context/$name"; fi
  done
  rmdir "$context"
}
trap cleanup_page_reader EXIT
notices=${CASEORG_PAGE_OCR_NOTICES:-$(dirname "$worker")}
for name in LICENSE-MIT NOTICE THIRD-PARTY-LICENSES.txt; do
  cp "$notices/$name" "$context/$name"
done
cp "$worker" "$context/page-ocr"
[[ "$(shasum -a 256 "$context/page-ocr" | cut -d' ' -f1)" == "$pin" ]]
platform=$(docker image inspect "$base" --format '{{.Os}}/{{.Architecture}}')
cat > "$context/Dockerfile" <<'EOF'
ARG BASE=scratch
FROM ${BASE}
ARG PIN
COPY LICENSE-MIT NOTICE THIRD-PARTY-LICENSES.txt /usr/local/share/doc/page-ocr/
COPY --chmod=755 page-ocr /usr/local/bin/page-ocr
ENV CASEORG_PAGE_OCR=/usr/local/bin/page-ocr CASEORG_PAGE_OCR_SHA256=${PIN}
RUN python -c 'from PIL import Image; from caseorg_core.extraction.page_ocr import recognize; result=recognize(Image.new("RGB",(320,128),"white")); assert result["status"]=="empty"'
EOF
docker build --network=none --platform "$platform" --build-arg "BASE=$base" --build-arg "PIN=$pin" -t "$target" "$context"
