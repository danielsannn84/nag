# Instructions for AI agents working on nag

This file is for agents changing nag's own code. To have your agents *use* nag, see
[docs/agents.md](docs/agents.md).

- Read [CONTRIBUTING.md](CONTRIBUTING.md) first: the layout, the checks and the wording
  rules.
- Before you finish, run both checks and say what they printed:

  ```sh
  uv run --extra board python -m unittest discover -s tests -t .
  uvx ruff check .
  ```

- nag's text is read by people and by agents. Keep it plain and short, and keep the rule
  that a reply can never read like an answer.
- Colours and the logo come from `src/nag/brand.py`. Change them there, then redraw
  `docs/assets/` as CONTRIBUTING.md says.
- Examples and tests use the made-up name "Sam". Never commit real names, home-folder
  paths, tokens or other personal details.
- The live probes (`probes/`) start real agent sessions and use the owner's plan or API
  credit. Run them only when asked.
