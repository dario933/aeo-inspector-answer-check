# AEO Inspector – Customer Answer Check

A redesign can keep every headline and still change a service fee from **$89 to $119**. This Antigravity skill compares approved customer answers with a local page and gives the agency the lines to review before launch.

## Try the two-minute demo

Use Python 3.10 or newer. No package installation, account or API key is needed for the standalone checker. From the repository root, run

```sh
python -I -B skills/check-customer-answers/scripts/check.py --demo
```

The fictional [Ohio repair shop page](skills/check-customer-answers/examples/redesign.html) includes five checks against [approved answers](skills/check-customer-answers/examples/approved.json).

| Item | Expected result | What to check |
| --- | --- | --- |
| Visit fee | Changed | Line 12 shows $119 instead of $89. |
| Booking hours | Matched | Line 14 preserves the approved hours. |
| Estimate | Changed | Line 16 drops the condition that the customer books a repair. |
| Service area | Missing | The Columbus and Dublin question is absent. |
| Parts coverage | Conflict | Lines 18 and 21 promise different coverage periods. |

## Use in Antigravity

See the [Antigravity plugin guide](https://antigravity.google/docs/plugins/). To install directly from this repository, run

```sh
agy plugin install https://github.com/dario933/aeo-inspector-answer-check
```

Alternatively, to check and install a local copy, run the following in the directory containing `plugin.json`.

```sh
agy plugin validate --strict .
agy plugin install ./
```

Run `/check-customer-answers` and ask to try the fictional demo. For a real review, specify one approved JSON file and one redesigned page. The skill can also compare pasted material manually and will identify that result as a manual review.

## Check your own page

Create a UTF-8 JSON file from the client's approved wording. Use a unique ID and an exact question or label for each answer.

```json
[
  {
    "id": "visit-fee",
    "label": "What does a service visit cost?",
    "answer": "$89 per visit."
  }
]
```

Use a question followed by one answer paragraph or put both in a single block. In a plain text file, each nonblank line counts as a block.

```html
<h2>What does a service visit cost?</h2>
<p>$89 per visit.</p>
```

```sh
python -I -B skills/check-customer-answers/scripts/check.py approved.json redesign.html
```

Add `--json` for structured output. Add `--strict` for a launch check that exits with code 1 when any item needs review. Input errors return code 2. By default, a completed report returns code 0 even when there are findings.

## How to interpret a report

The checker looks for the full label at the start of a text block. The answer can follow on the same line after whitespace or a colon, or in the next block. It collapses whitespace and ignores case, while preserving punctuation and numbers. If a label occurs more than once, the checker compares all occurrences. Blank and nonblank copies also count as a conflict.

An HTML `<br>` counts as a space unless another known label starts after it. In `Visit fee: $89.<br>First hour only.`, the condition is part of the fee. The checker flags a change if the approved answer is only `$89.`.

A changed phrase needs human review. A missing label may have moved or been renamed. **A match covers only the identified answer block.** Review nearby paragraphs for additional conditions. The checker cannot verify client policy, inspect unlabeled claims elsewhere or guarantee visibility in search or AI answers.

Use one small, well-formed HTML export or plain text file. The parser skips scripts, styles, templates, `hidden` and `aria-hidden="true"` content. It does not evaluate CSS or JavaScript. Line references point to the start of the relevant text block. For a combined question and answer, this is the start of the combined block. Adjacent paragraphs beyond the first answer block are outside the comparison.

Each file may contain up to 1 MiB of UTF-8 text. Supply 1 to 100 records with unique labels up to 180 characters, answers up to 500 characters and IDs up to 64 letters, digits, hyphens or underscores. Pages are limited to 20,000 blocks and 1,000 label occurrences. Reports show up to 200 characters per observation and mark shortened excerpts. Comparisons use the entire answer.

## Privacy and support

The standalone helper only reads the two specified local inputs. It never requests a URL, installs packages, writes files or sends analytics. Reports contain excerpts of the input. Keep them private. Antigravity and its selected model can process prompts, files and results under their own terms. Run the helper in a local terminal without an agent for confidential material.

Report an issue with a fictional example in [GitHub Issues](https://github.com/dario933/aeo-inspector-answer-check/issues). For a separate public website review, [open the free AEO Inspector agency assessment](https://aeoinspector.com/for-agencies?utm_source=placement-1971).

## Development

Run `python -I -B -m unittest discover -s tests -v` from the repository root.

Released by Orion CMD LLC under the [MIT license](LICENSE).
