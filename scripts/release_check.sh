#!/usr/bin/env bash
# Build the distributions and rehearse an upload without publishing.
#   bash scripts/release_check.sh
set -euo pipefail
cd "$(dirname "$0")/.."

python -m pip install --quiet "build==1.2.2.post1" "twine==6.1.0"
rm -rf dist build
python -m build
python -m twine check --strict dist/*

version="$(python - <<'PY'
import pathlib, re
print(re.search(r'^version = "([^"]+)"', pathlib.Path("pyproject.toml").read_text(), re.M)[1])
PY
)"
grep -q "^## ${version}\b" CHANGELOG.md || { echo "CHANGELOG.md has no section for ${version}" >&2; exit 1; }

# Install the wheel in a clean environment, outside the checkout, and run it.
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
python -m venv "$work/venv"
"$work/venv/bin/pip" install --quiet dist/*.whl
cp examples/shop.yaml "$work/"
(cd "$work" && venv/bin/slacheck check shop.yaml --slo 99.9 >/dev/null)
(cd "$work" && venv/bin/slacheck export shop.yaml --format openslo --output out >/dev/null)
test "$(cd "$work" && venv/bin/python -c 'import slacheck, importlib.metadata as m; print(m.version("slacheck"))')" = "$version"

# The upload command for TestPyPI, printed and not run.
echo "dry run: python -m twine upload --repository testpypi dist/slacheck-${version}*"
ls -l dist
