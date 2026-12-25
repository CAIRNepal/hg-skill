# Your first contribution

This walkthrough follows a two-sentence field note through the whole process. The questions and results shown come from
running the tools on it.

## The source

```text
Field note on the Taleju Bhawani temple. The temple is standing and in use. It was built in 1621.

A small gilt image of the goddess is kept inside the Mulchowk courtyard and is shown only during Dashain.
```

It is short, but it holds a typical set of problems: a temple spelled differently from the graph's spelling, a year with
no calendar named, and a sacred image whose location should probably not be published.

## Step 1. Give the file to the assistant

> Please add `survey-note.txt` to HeritageGraph. Ask me about anything you are unsure of.

The assistant creates a **run folder** for this document. Everything about this contribution lives there, and your original
file is never changed.

## Step 2. The assistant drafts records

It reads the note and writes down what it found, and which passage each item came from: a temple, a place (Mulchowk), an
image of the goddess, and a date.

## Step 3. Questions

The checks run and questions appear. You can answer them in the conversation, or open the review page:

> Open the review page for this run.

![The review page showing four questions](../img/review-page.png)

A red bar means the question must be settled before you finish.

### Which calendar is "1621"?

Choose **Common Era**, **Bikram Sambat** or **Not sure**. Nepal Sambat is not offered here because NS 1621 would be in the
future.

*Answer: Common Era, because this is an English survey.*

### Is this temple already recorded?

The graph holds *Taleju Bhavānī Mandira (1564 CE)*. The spelling differs, but it may be the same temple. You also see
*Taleju Ghara*, a different building.

*Answer: same as Taleju Bhavānī Mandira.* The new facts are added to the existing record instead of creating a second one.

!!! note "Check before you agree"
    The graph's label mentions 1564 CE and this note says 1621. A careful contributor stops here: is 1621 a rebuilding,
    another temple, or a mistake? If you cannot tell, choose **Not sure**. The item is then left out of your upload and
    listed for an expert.

### Publish where the image is kept?

*Answer: Withhold.* The image is still recorded, without its location.

## Step 4. A rule you may meet

The graph has rules about what a complete record needs. For example, **a structure recorded as still standing must have a
location**. If you meet such a message, tell the assistant what your source says:

> The note places the temple at Mulchowk. Add that as its location.

The change is logged with your reason, and can be undone.

!!! warning "Never invent a fact to satisfy a rule"
    If your source does not say where the temple is, do not guess. Ask for the existence status to be removed, or leave
    that temple out.

## Step 5. Check a sample

> Show me the facts I should check by hand.

For each fact you see the source passage and mark it correct or wrong. This matters: data can pass every automatic check
and still be untrue.

## Step 6. Sign off

> Show me the completion checklist.

When you are satisfied, sign with your own name. **Do this yourself** rather than asking the assistant to do it:

```bash
hg complete <run folder> --sign "Your Name"
hg bundle <run folder>
```

The second command rebuilds the upload folder so that it includes your signature and a citation file.

## Step 7. Upload

Your contribution is in `06_contribution_bundle` inside the run folder. See [Finishing and uploading](submit.md).

In this example the result was: the existing temple reused, the image recorded without its location, and no suspected
duplicates.
