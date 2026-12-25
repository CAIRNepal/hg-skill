# HeritageGraph contributor tools

HeritageGraph is an open knowledge graph of Nepal's cultural heritage, run by [CAIR-Nepal](https://cair-nepal.org):
temples, deities, festivals, Guthis, places and the people connected with them.

This project (`hg-skill`) helps you turn what you already have (a survey report, a spreadsheet, field notes, an interview
transcript) into records the graph can hold. An AI assistant does the typing. **You make the decisions.**

## You do not need to be a programmer

If you are a historian, art historian, archaeologist, anthropologist, conservator, archivist, Guthi member or student,
this guide is written for you. You will talk to an AI assistant in ordinary language. It runs the tools.

## What happens to your material

```mermaid
flowchart TD
    A[Your document] --> B[AI reads it and drafts records]
    B --> C[Checks find doubts]
    C --> D[You answer questions]
    D --> E[You sign off]
    E --> F[You upload]
    F --> G[A reviewer checks]
    G --> H[Published in HeritageGraph]
```

| Who | Does what |
|---|---|
| The AI assistant | Reads your source, drafts records, runs the checks, shows you the evidence |
| The tools | Look for duplicates, date problems, conflicts and sensitive details |
| **You** | Decide whether two things are the same, which date is right, what may be published |
| A reviewer | Accepts, returns with comments, or rejects your contribution |

## Three promises, and their limits

1. **Nothing is published by these tools.** They prepare a folder on your computer. You choose whether to upload it.
2. **AI suggestions stay labelled** as suggestions until a person confirms them.
3. **Sensitive details are held back by default**: exact locations of movable sacred objects, and oral histories without
   recorded consent.

The limits matter. Your AI assistant may send the text it reads to the company that runs it, and the safeguards cannot
catch everything. Read [Care with sensitive material](contributors/care.md) **before** you add your first document.

## Where to go

| You want to | Read |
|---|---|
| Set up your computer | [Getting started](contributors/start.md) |
| See a whole contribution, step by step | [Your first contribution](contributors/first-contribution.md) |
| Understand the questions you are asked | [Answering questions](contributors/questions.md) |
| Protect sacred, private or vulnerable material | [Care with sensitive material](contributors/care.md) |
| Finish and submit | [Finishing and uploading](contributors/submit.md) |
| Fix a problem | [Troubleshooting](contributors/troubleshooting.md) |
| Look up a word | [Plain-language glossary](glossary.md) |
| Know what software is involved | [Software used](software.md) |
| Work on the code | [Developer guide](developers/index.md) |
