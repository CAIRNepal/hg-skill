# Answering questions

Every doubt the tools have becomes a question with evidence and choices. Your answers are saved, so you are not asked
again when the run is repeated, and any answer can be undone.

## How to answer well

1. **Read the evidence first**, then the suggestion, if there is one.
2. **"Not sure" is a good answer.** A wrong merge is much harder to repair than an open question.
3. **Say why.** A short note helps the reviewer and your future self.
4. **Disagreement between sources is normal.** Keep both rather than forcing one.

## The kinds of question

| Question | What it means | How to decide |
|---|---|---|
| **Is this already recorded?** | The graph has something with a similar name | Compare place, deity, date and builder, not just the name. Many temples share a name |
| **Linked by name alone. Same one?** | The name matched exactly and nothing else was compared | As above |
| **Are these two the same?** | Two entries in your own document look alike | Read both passages |
| **Sources disagree** | Two values for one fact | Choose one, or **Keep both**: each claim is recorded with its source and marked as conflicting |
| **Two construction dates do not overlap** | Could be rebuilding, or an error | Keep both if you cannot tell |
| **This date has no era** | A bare year | Look at what calendar the rest of the source uses |
| **This quote is not in the source** | The AI quoted words that are not there | Remove the fact, or keep it knowing the reviewer is told |
| **Publish where it is?** | A movable object could be stolen if located | Withhold unless there is a clear reason |
| **No consent record** | Material from an oral history | Include only if you truly have consent |
| **Restricted material** | It came from a source marked restricted | Ask the community concerned before including it |
| **A data rule is not met** | The record is incomplete or contradicts itself | Supply what the source says, or remove the statement |

## Calendars

Nepali sources use several calendars. A year in one usually overlaps two years in the Common Era.

| Calendar | Short | Rough offset from CE |
|---|---|---|
| Nepal Sambat | NS | add 879 or 880 |
| Bikram (Vikram) Sambat | BS, VS | subtract 56 or 57 |
| Shaka Sambat | ŚS | add 78 or 79 |
| Common Era | CE | none |

Ask the assistant to convert, or run `hg date "NS 822"`. Always keep the date **as your source wrote it**; the conversion
is added beside it.

## Names

Write names as your source writes them. The tools compare spellings and scripts for you: *तलेजु भवानी मन्दिर*,
*Taleju Bhavānī Mandira* and *Taleju Bhawani Mandir* are recognised as possibly the same.

Matching is imperfect. **"Not found" does not prove something is absent**, especially for Newar names, local nicknames or
names in a different form. If you know another name, search for it: `hg find "<name>"`.

## Changing your mind

| You want to | Say to the assistant | Command |
|---|---|---|
| Undo the last answer | "Undo that" | `hg undo <run folder>` |
| Correct a fact | "Change the status to Destroyed, the source says it fell in 1934" | `hg edit` |
| See why a fact is there | "Where did this come from?" | `hg explain <run folder> <entity>` |

After changing answers, run the pipeline again (`hg run <run folder>`) so that the change takes effect.
