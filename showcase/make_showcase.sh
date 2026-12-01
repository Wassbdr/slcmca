#!/usr/bin/env bash
# Rebuild the showcase from measured results.
#   make_showcase.sh           poster, diagram, metadata
#   make_showcase.sh --video   also the hero GIF and the three videos
# Pinned tools: VHS 0.10.0, ttyd 1.7.7, FFmpeg 4.4, Manim Community 0.19.0,
# IBM Plex 6.4 fonts (OFL 1.1, in showcase/video/fonts). Manim needs the cairo
# and pango development packages.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export DEMO_VENV="${DEMO_VENV:-$ROOT/.showcase-venv}"
export PYTHONHASHSEED=0
VIDEO=0
[[ "${1:-}" == "--video" ]] && VIDEO=1

tools=(python3 ffmpeg ffprobe)
[[ $VIDEO == 1 ]] && tools+=(vhs ttyd jq git)
for tool in "${tools[@]}"; do
  command -v "$tool" >/dev/null || { echo "Install $tool and put it on PATH." >&2; exit 1; }
done
if [[ $VIDEO == 1 ]]; then
  [[ "$(vhs --version)" == *0.10.0* ]] || { echo "VHS 0.10.0 is required." >&2; exit 1; }
fi

[ -d "$DEMO_VENV" ] || python3 -m venv "$DEMO_VENV"
source "$DEMO_VENV/bin/activate"
extra=showcase
[[ $VIDEO == 1 ]] && extra=showcase,video
if ! python -c "import matplotlib, slacheck; $VIDEO and __import__('manim')" >/dev/null 2>&1; then
  python -m pip install ".[$extra]"
fi

if [[ "${SHOWCASE_USE_RESULTS:-0}" != 1 ]]; then
  make bench
  make bench-extended
fi

if [[ $VIDEO == 1 ]]; then
  mkdir -p showcase/videos showcase/.build
  (
    cd showcase/video
    python capture.py
    python demo.py
    for scene in Explainer Results; do
      manim render -v WARNING --progress_bar none --disable_caching -r 1920,1080 --fps 30 \
        --media_dir ../.build/manim motion.py "$scene"
      out="../videos/$(echo "$scene" | tr '[:upper:]' '[:lower:]').mp4"
      ffmpeg -y -loglevel error -i "$(find ../.build/manim -name "$scene.mp4" -path '*1080p30*')" \
        -c:v libx264 -preset slow -crf 20 -pix_fmt yuv420p -movflags +faststart -an "$out"
    done
  )
  test "$(wc -c < showcase/demo.gif)" -lt 8000000
  for video in showcase/videos/*.mp4; do test "$(wc -c < "$video")" -lt 10000000; done
fi
python showcase/build_assets.py
ls -lh showcase/demo.gif showcase/poster.png showcase/how-it-works.png showcase/videos showcase/stills
