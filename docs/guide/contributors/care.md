# Care with sensitive material

Read this before adding your first document. Some knowledge is not for everyone, and publishing cannot be undone: others
may already have copied it.

## Ask these questions first

- Was this shown or told to me in confidence?
- Does it describe rites, deities or rooms that are restricted (for example an *agam* deity or initiation rites)?
- Would publishing a location put an object at risk?
- Does it name living people?
- Who speaks for this knowledge: one person, a lineage, a Guthi, a community?

If in doubt, **leave it out** and ask.

## The AI assistant sees what you give it

A hosted AI assistant usually sends the text it reads to its provider. For restricted material, get permission from the
people concerned **before** the assistant reads it, or prepare those records by hand.

The HeritageGraph online search tools also receive whatever is typed into them. Search with a name only, never with
restricted text.

## Marking material as restricted

!!! danger "Most files are treated as public unless you say otherwise"
    PDF, text and scanned material is assumed to be **public** with a **CC-BY-4.0** licence (others may reuse it with
    credit). Spreadsheets are too, unless they have a column saying otherwise. **Say so before drafting begins** if that is
    wrong.

| Level | Meaning |
|---|---|
| `public` | May be openly published |
| `guthi-internal` | For members of the Guthi or community |
| `restricted-sacred` | Sacred or secret knowledge |

- **Spreadsheets:** add a column named `sensitivity` with one of the values above, and a column `license` if needed.
- **Other files:** tell the assistant, for example: "Mark every passage about the inner shrine as restricted-sacred and
  the licence as not open. Do it in the ingested file before you draft anything." Then check that it did: the passages in
  `00_preprocessed.json` carry a `sensitivity` value.

A record takes the **strictest** level of any passage it came from. To publish a bundle without restricted entries:

```bash
hg bundle <run folder> --public-only
```

A bundle built without `--public-only` still contains restricted entries, marked as such. **Do not share it openly.**

## Sacred objects and theft

By default the exact location of movable objects (images, paubhas, manuscripts and the like) is left out, including the
link to the temple that holds them.

**This protection has limits:**

- It works for items recorded as objects. Something recorded as a *structure* is not protected.
- It recognises places named elsewhere in the same document. A location described only in passing, in free text, can slip
  through.
- It does not look inside photographs.

So **read your notes and descriptions yourself** before uploading.

## Oral histories and consent

Put the interview in a folder (a *field packet*) with the transcript and a file called `consent.json`:

```text
interview-2026/
├── transcript.txt
└── consent.json
```

```json
{
  "records": [
    {
      "entities": ["heritageGraph:ritual-example"],
      "who": "Name or initials, as they wish",
      "permits": ["transcript", "publication"],
      "date": "2026-12-25",
      "withdraw": "How to contact us to withdraw"
    }
  ]
}
```

Then say: "Start a run from the folder `interview-2026`." Material without a record that permits `publication` is left out.

Before you record anyone, explain where it may end up, that copies cannot be recalled, and how to withdraw. One person's
yes may not be enough for knowledge a community holds.

## Traditional Knowledge labels

[Local Contexts](https://localcontexts.org/) labels are chosen by communities themselves. You may record that a community
has applied one. Do not assign one on their behalf.
