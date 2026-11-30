# Release checklist

Nothing here publishes. Each step is run by the maintainer.

1. Set the version in `pyproject.toml` and `src/slacheck/__init__.py`, and
   add a section with that version to `CHANGELOG.md`.
2. `make check` and `make docs`.
3. `make dist`. It builds the sdist and wheel, runs `twine check --strict`,
   installs the wheel in a clean environment outside the checkout, runs the
   CLI there, and prints the TestPyPI upload command without running it.
4. To rehearse on TestPyPI, run the printed command with a TestPyPI token.
5. Tag `vX.Y.Z`. To list the action on the GitHub Marketplace, draft a
   release from that tag and tick the Marketplace box; `action.yml` already
   carries the name, description, author and branding the listing needs.
6. The documentation builds to `site/` with `make docs`. Publishing it, for
   example on GitHub Pages, is a separate decision and is not enabled.
