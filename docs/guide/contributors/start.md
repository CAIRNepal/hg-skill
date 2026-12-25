# Getting started

Setting up takes four programs and one command. If any of this is unfamiliar, ask a colleague who codes to do this page
with you once. After that you work by talking to the assistant.

## What you need

| Program | Why | Get it from |
|---|---|---|
| An AI coding agent: Claude Code, Codex or Gemini CLI | The assistant you talk to | The maker's website. These usually need a paid account or API key |
| Python 3.10 or newer | Runs the heritage tools | <https://www.python.org/downloads/> |
| Git | Downloads the project | <https://git-scm.com/> |
| Node.js 22.20 or newer | Installs the skill | <https://nodejs.org/> |
| Tesseract with Nepali data (optional) | Reads scanned pages and photos | <https://github.com/tesseract-ocr/tesseract> |

On Windows, tick **Add Python to PATH** during installation.

## Install the skill

Open a terminal (on Windows, PowerShell), go to the folder where you keep your documents, and run:

```bash
npx skills add CAIRNepal/hg-skill -a claude-code
```

Use `-a codex` or `-a gemini-cli` for those agents. A *skill* is a set of instructions that teaches the assistant how this
work is done.

## Start a conversation

Open your agent in the same folder and say, for example:

> I want to contribute to HeritageGraph. Check that my computer is ready.

The first time, the assistant downloads the tools into a folder called `.heritagegraph` in your home directory, and then
downloads a copy of the current graph so it can look for duplicates.

## Check it yourself

The assistant runs these. You can too:

| Command | What it tells you |
|---|---|
| `hg doctor` | Whether everything needed is installed |
| `hg sync` | Downloads the ontology and a copy of the graph. Run it again now and then |

!!! tip "If typing `hg` says 'command not found'"
    The tools are installed in their own space. Use the full form instead:

    - Windows: `%USERPROFILE%\.heritagegraph\hg-skill-venv\Scripts\python.exe -m hg.cli doctor`
    - macOS and Linux: `~/.heritagegraph/hg-skill-venv/bin/python -m hg.cli doctor`

!!! warning "Always sync before you start"
    Without a copy of the graph, the duplicate check is **skipped**. `hg run` prints a warning when this happens.

## Optional: the platform tool

A second program searches published records and submits your work. It needs
[uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.11 or newer.

```bash
uv tool install "heritagegraph-cli[runs] @ git+https://github.com/CAIRNepal/heritagegraph#subdirectory=cli"
heritagegraph doctor
heritagegraph find "Nyatapola temple"
```

It also installs itself as `hg`. In this guide `heritagegraph` means this platform tool and `hg` means the tools that
process your documents.

Next: read [Care with sensitive material](care.md), then [Your first contribution](first-contribution.md).
