# Troubleshooting

| What you see | What it means | What to do |
|---|---|---|
| `hg: command not found` | The tools are in their own space | Use the full command in [Getting started](start.md) |
| "duplicate check is SKIPPED" | No copy of the graph yet | `hg sync`, then run again |
| "No snapshot is published yet; built a mirror from the public endpoint" | Normal for now | Nothing |
| "Stage 1 extraction required" | The assistant has not drafted the records yet | Ask it to extract the run |
| "FAILS: ... violation(s)" | A data rule is not met | `hg next <run folder>` explains; supply what the source says |
| "GATE FAILED: suspected duplicate(s)" | Something may already exist | Answer the duplicate question, then run again |
| "Tesseract is not installed" | Needed for scans and photos | Install it with Nepali data, or type the text into a `.txt` file |
| A Nepali PDF comes out garbled | Old non-Unicode font, or a scanned page | Scan reading of PDFs is not built in. Save the pages as images and ingest those, or retype |
| "Not signed off" when merging | A run lacks a valid signature | Sign it, or add `--allow-unsigned` |
| The review page says "bad token" | The page is old | Reload it |
| Something was answered wrongly | | `hg undo <run folder>`, then run again |

Still stuck? Open an issue at <https://github.com/CAIRNepal/hg-skill/issues>. **Do not paste restricted material into an
issue: issues are public.**
