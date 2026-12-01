"""Record real CLI runs with VHS, one command per scene, in a scratch copy of examples/."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from theme import BUILD, MONO, ROOT, TERMINAL_THEME

WIDTH, HEIGHT, PADDING, FONT_SIZE = 2560, 1440, 60, 40
CAPTURES = BUILD / "captures"
WORK = BUILD / "work"
PROMPT = (
    r"""PS1='$(s=$?; [ $s -ne 0 ] && printf "\[\e[31m\]exit $s\[\e[0m\] ")\[\e[36m\]$\[\e[0m\] '"""
)


@dataclass
class Scene:
    name: str
    command: str  # "\\\n" continues the command on a second line
    wait: str
    setup: list[str] = field(default_factory=list)
    settle: str = "1.5s"


SCENES = [
    Scene("infeasible", "slacheck check examples/shop.yaml --slo 99.94", "Single-service repairs"),
    Scene(
        "json",
        "slacheck check examples/shop.yaml --slo 99.94 --format json \\\n  | jq '.checks[0].improvements'",
        "estimated_cost",
    ),
    Scene(
        "sarif",
        "slacheck check examples/shop.yaml --slo 99.94 --format sarif \\\n  > slacheck.sarif",
        "exit 1",
    ),
    Scene(
        "sarif-read",
        "jq -r '.runs[0].results[0] | .ruleId, .level, .message.text' \\\n  slacheck.sarif | fold -sw 60",
        "improve payment to",
        setup=["slacheck check examples/shop.yaml --slo 99.94 --format sarif > slacheck.sarif; true"],
    ),
    Scene(
        "apply",
        "sed -i 's/pct: 99.95,/pct: 99.975,/' examples/shop.yaml \\\n  && git diff -U0 | tail -2 | tr -s ' '",
        "99.975",
    ),
    Scene(
        "feasible",
        "slacheck check examples/shop.yaml --slo 99.94",
        "Feasible",
        setup=["sed -i 's/pct: 99.95,/pct: 99.975,/' examples/shop.yaml"],
    ),
    Scene("zones", "slacheck check examples/shop-zones.yaml", "Single-service repairs"),
    Scene("workflow", "cat .github/workflows/availability.yml", "upload-sarif"),
]


def tape(scene: Scene) -> str:
    setup = " && ".join([
        f"cd {WORK}", "git checkout -q -- .", "git clean -qfd", f"export PATH={Path(sys.executable).parent}:$PATH", *scene.setup, f"export {PROMPT}", "clear",
    ])
    lines = [
        f"Output {scene.name}.mp4",
        f"Output {scene.name}.txt",
        'Set Shell "bash"',
        f'Set FontFamily "{MONO}"',
        f"Set FontSize {FONT_SIZE}",
        f"Set Width {WIDTH}",
        f"Set Height {HEIGHT}",
        f"Set Padding {PADDING}",
        "Set Framerate 30",
        "Set CursorBlink false",
        f"Set Theme {json.dumps(TERMINAL_THEME)}",
        "Set TypingSpeed 40ms",
        "Hide",
        f"Type `{setup}`",
        "Enter",
        "Sleep 1s",
        "Show",
        "Sleep 500ms",
        # Long commands are typed over two lines so the capture stays narrow.
        *"\nEnter\n".join(f"Type `{part}`" for part in scene.command.split("\n")).split("\n"),
        "Sleep 300ms",
        "Enter",
        f"Wait+Screen@20s /{scene.wait}/",
        f"Sleep {scene.settle}",
    ]
    return "\n".join(lines) + "\n"


def prepare_workdir() -> None:
    """A throwaway git repository holding the examples, so edits never touch the checkout."""
    shutil.rmtree(WORK, ignore_errors=True)
    (WORK / ".github/workflows").mkdir(parents=True)
    shutil.copytree(ROOT / "examples", WORK / "examples", ignore=shutil.ignore_patterns("workflows"))
    shutil.copy(ROOT / "examples/workflows/availability.yml", WORK / ".github/workflows/")
    env = {
        "GIT_AUTHOR_NAME": "demo", "GIT_AUTHOR_EMAIL": "demo@example.invalid",
        "GIT_COMMITTER_NAME": "demo", "GIT_COMMITTER_EMAIL": "demo@example.invalid",
        "PATH": "/usr/bin:/bin", "HOME": str(WORK),
    }
    for command in (["git", "init", "-q"], ["git", "add", "-A"], ["git", "commit", "-qm", "base"]):
        subprocess.run(command, cwd=WORK, env=env, check=True)


def main(names: list[str]) -> None:
    CAPTURES.mkdir(parents=True, exist_ok=True)
    prepare_workdir()
    for scene in SCENES:
        if names and scene.name not in names:
            continue
        path = CAPTURES / f"{scene.name}.tape"
        path.write_text(tape(scene))
        subprocess.run(["vhs", path.name], cwd=CAPTURES, check=True, stdout=subprocess.DEVNULL)
        screens = re.split(r"\n─+\n", (CAPTURES / f"{scene.name}.txt").read_text())
        final = [screen for screen in screens if screen.strip()][-1]
        if not re.search(scene.wait, final):
            raise SystemExit(f"{scene.name}: expected output /{scene.wait}/ not on screen")
        print(f"captured {scene.name}", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1:])
