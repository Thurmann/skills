# PracticeCore quiz JSON reference

PracticeCore owns the shared JSON model, validation, and grading used by PracticeCLI and the browser's WebAssembly engine. This reference follows these files in `github.com/thurmann/practicecore`:

- `model/practicefile.go`
- `model/metadata.go`
- `model/translation.go`
- `model/translationmapping.go`
- `model/match.go`
- `core.go`

PracticeCLI's `resources/example.json` and `resources/multi_answer_example.json` provide client examples. `Match` requires PracticeCore v0.1.4 or later; a client pinned to an older engine (PracticeCLI used v0.1.2 when Match was added) rejects files that contain it, so check the target client's `go.mod` before using it. If targeting a different engine version, inspect that version's model and parser before relying on newer modes.

## File shape

```json
{
  "title": "Quiz title",
  "metadata": {
    "baseline": "question",
    "mappings": ["answer"],
    "leniency": "0.1",
    "question": "%data.baseline%"
  },
  "data": [
    {
      "baseline": "Question stem",
      "mappings": {
        "answer": {
          "type": "MultipleChoice",
          "answer": ["Option A", "Option B", "Option C", "Option D"],
          "correctChoice": 2,
          "explanation": "Why option B is right and the others are not."
        }
      }
    },
    {
      "baseline": "Which numbers are prime? Select all that apply.",
      "mappings": {
        "answer": {
          "type": "MultiAnswer",
          "answer": ["2", "4", "5", "9"],
          "correctChoices": [1, 3],
          "explanation": "2 and 5 have no divisors other than 1 and themselves; 4 = 2×2 and 9 = 3×3."
        }
      }
    }
  ]
}
```

`metadata.mappings` is an array of mapping names; an entry may append a mapping-specific leniency value using `name;leniency`. Each `data` item has a `baseline`, an optional `leniency`, and a `mappings` object keyed by the names declared in metadata. Do not add a per-item `question`: the parser accepts the field, but the engine ignores it, so its text is never shown.

Use consistent lowercase mapping names. Leniency values are JSON strings, such as `"0.1"`; see [Leniency](#leniency). The top-level file shape remains `title`, `metadata`, and `data`; MultiAnswer and Match add mapping types and answer-key fields, not a new file envelope. Mixed question types may share a file.

## Question template and placeholders

`metadata.question` is the template for every question in the file, filled in per item and mapping. Without it, the engine builds “Provide <mapping> relating to <baseline>”, adding “ given these choices:” for choice questions and a matching hint for `Match`.

- When each item has its own wording, set `"question": "%data.baseline%"` and write the full question in each `baseline`. This is the default for generated quizzes.
- When every item asks the same thing about a different value, put that wording in the template, such as `"What is the capital of %data.baseline%?"`, and keep `baseline` to the value. One item that needs different wording does not fit this form: switch the file to `%data.baseline%` instead.

| Placeholder | Replaced with |
| --- | --- |
| `%data.baseline%` | the item's `baseline` |
| `%metadata.baseline%` | the file's `metadata.baseline` (the baseline column's name, such as `English`) |
| `%mapping%`, `%metadata.mapping[i]%` | the name of the mapping being asked |
| `%metadata.mapping[0]%`, `%metadata.mapping[1]%`, … and `%mapping[0]%` | a mapping name by its position in `metadata.mappings` |
| `%metadata.leniency%` | the file-wide leniency string |

Placeholders are replaced before the question is formatted, so inserted values are read as Markdown too. The template can format them (`"What is the capital of **%data.baseline%**?"`), but a value containing `*`, `_`, a backtick, or `|` may render as formatting; escape those characters with a backslash in `baseline` when they must stay literal.

## Question text formatting

The browser quiz renders a small, safe Markdown subset in the question text (the `baseline` or `question` that the prompt is built from). PracticeCLI shows the same text as-is, so use formatting only where it helps and keep it readable as plain text.

- Line breaks: `\n` starts a new line; a blank line (`\n\n`) starts a new paragraph.
- `**bold**` and `*italics*` (also `__bold__` and `_italics_`, but only at word edges, so `snake_case` stays literal). Markers need text right inside them, so `5 * 3` stays literal.
- `` `inline code` `` and fenced code blocks (a line of three backticks before and after).
- Bullet lists with `- ` and numbered lists with `1. ` at the start of a line, for example statements to judge or steps in order.
- Tables in the GitHub pipe format: a header row, a delimiter row (`| --- | :---: | ---: |` sets left, center, or right alignment), then one row per line. Write `\|` for a literal pipe in a cell. Use a table when the question compares a few items on the same attributes; keep it to a handful of short columns so it fits a phone screen.
- Raw HTML is shown as text. Headings, links, and images are not supported.
- A line that starts with a number, a period, and a space (`1905. `) becomes a numbered list; write `1905\. ` to keep it as text.
- End the question with its instruction as the last sentence, such as “Select all that apply.” or “Velg alle som passer.”. The browser shows a trailing instruction (select, choose, pick, mark, tick, or check, or velg, merk, or kryss av, followed by all, any, or a count) as a muted hint under the question.
- Do not add manual spacing between sentences: the player can turn on “Space out sentences” for that.

## Leniency

Leniency only affects `SimpleAnswer` grading. It is ignored for `MultipleChoice`, `MultiAnswer`, and `Match`, which compare selected indexes or pairs.

- **Where it can be set**, most specific wins: per item (`data[].leniency`), then per mapping (`"name;0.2"` in `metadata.mappings`), then file-wide (`metadata.leniency`). With none of them set, an answer must match one accepted string exactly, including case and accents.
- **Value**: a JSON string holding a number from `0` to `100`. The parser rejects negative values, values above 100, and non-numbers. Values up to `1` are fractions (`"0.1"` = 10%); values above `1` are read as percentages (`"10"` = 10%). Prefer the fraction form.
- **Text answers**: when any leniency applies (even `"0"`), the input and each accepted answer are lowercased, trimmed, and stripped of diacritics. The input is accepted if its Damerau-Levenshtein distance divided by the longer string's length is at most the leniency. So `"0"` means "exact apart from case, spacing at the ends, and accents", and `"0.1"` allows about one typo per ten characters. Accepted answers of three characters or fewer still need an exact match after that normalization.
- **Numeric answers**: when the user's input parses as a number, it is accepted if it lies within `± leniency × value` of a numeric accepted answer. `"0.1"` accepts 90–110 for an answer of `100`. With leniency `"0"` the number must match exactly; an answer of `0` only accepts `0`.

Authoring guidance:

- Set a small file-wide leniency (`"0.1"` is the common choice in PracticeCLI examples) for typed-answer quizzes, so case, accents, and small typos do not fail a learner who knows the answer.
- Use `"0"` or omit leniency per item when a near miss is a different answer: short codes, commands, identifiers, or words that differ by one letter (for example `affect` and `effect`). Where a one-letter difference changes meaning, list only exact accepted forms and lower the item's leniency.
- Still list real alternatives (synonyms, abbreviations, spelled-out numbers) in `answer`; leniency covers typos, not equivalent forms.
- For numeric answers, choose the tolerance as a relative fraction of the value, and make the stem state the units and the expected precision.
- `%metadata.leniency%` in a question template is replaced by the file-wide leniency string.

## Explanations

Any mapping object may carry an optional `"explanation"` string. It is shown in the feedback after the question finishes. PracticeCLI shows it by default only when the learner ran out of tries or revealed the answer; its `-x`/`--explain` flag also shows it after a correct or partially correct answer. It is never shown after a skip. A missing or empty explanation shows nothing.

Write explanations as teaching feedback, not a restated key:

- One to three sentences on why the correct answer is correct, and, for choice questions, why the most tempting distractor is wrong.
- Self-contained: it is shown after the answer, so it may name the correct option, but refer to options by content, not by number or letter, because answer order can be randomized.
- For `MultiAnswer`, account for each correct option and the key distractors.
- For `Match`, name the pairs by content ("`ls` lists files"), not by number or letter, and address the most confusable pair; both lists may be shuffled.
- Do not introduce new claims that need their own verification, and do not contradict the stem or key. Review explanations in the accuracy check and the final language cleanup.
- Explanations are only available in the object form; the legacy string forms cannot carry one.

## Supported answer types

The model declares five `QuestionType` values; four are playable:

- **`SimpleAnswer`** — accepted text answers; use `answer` as a list of accepted spellings or equivalent forms.
- **`MultipleChoice`** — answer choices plus a 1-based `correctChoice` index.
- **`MultiAnswer`** — answer choices plus a non-empty `correctChoices` array of unique 1-based indexes. The user selects a set of options.
- **`Match`** — numbered `left` options, lettered `right` options, and a `matches` key pairing each left option with one right option. The user answers with pairs such as `1-B, 2-A`.
- **`TrueOrFalse`** — declared but explicitly rejected by the current PracticeCore file parser. Represent true/false prompts as `MultipleChoice` with choices such as `True` and `False`.

For predictable output, use the object form for mappings. `explanation` is optional on every type:

```json
{
  "type": "SimpleAnswer",
  "answer": ["accepted answer", "accepted alternative"],
  "explanation": "Optional feedback shown after the question finishes."
}
```

```json
{
  "type": "MultipleChoice",
  "answer": ["First", "Second", "Third", "Fourth"],
  "correctChoice": 3
}
```

`correctChoice` is a 1-based index into `answer`.

```json
{
  "type": "MultiAnswer",
  "answer": ["2", "4", "5", "9"],
  "correctChoices": [1, 3]
}
```

For `MultiAnswer`:

- `answer` must contain at least one option, with no empty or whitespace-only strings.
- `correctChoices` must contain at least one integer, with no duplicates; every index must lie in `1..len(answer)`. The engine permits a single correct index, though `MultipleChoice` normally communicates that intent better.
- Emit `correctChoices` rather than the singular `correctChoice`. Recompute every index whenever options are reordered; the stored key always refers to the file's option order.
- `answer` lists selectable options, including distractors. It does not list interchangeable text responses as it does for `SimpleAnswer`.
- An exact set match is correct and earns 1 point regardless of selection order. Anything else is a wrong attempt that the learner may retry. Its credit is `correct selected / total correct`; wrong selections are not subtracted. For the example, selecting only option 1 earns 0.5, selecting 1 and 2 also earns 0.5, and selecting 1 and 3 earns 1.
- Selecting every option is always wrong and earns 0, unless every option is correct. Include at least one distractor so that guard applies, and do not make "select everything" the key.
- Partial credit is only awarded when the question finishes as partially correct: when the last allowed try contains at least one correct option, or immediately on such a selection when the client enables the engine's `AcceptPartial` option (PracticeCLI's accept-partial flag). Retries do not accumulate points; skips and reveals earn 0.

Keep prompts explicit about selecting multiple options, and make the whole key defensible. Do not add scoring configuration fields to the quiz JSON; scoring, tries, and `AcceptPartial` are engine and client options.

## Match

```json
{
  "type": "Match",
  "left": ["Lists directory contents", "Prints the working directory", "Changes the directory"],
  "right": ["cd", "ls", "pwd", "mkdir"],
  "matches": ["1-B", "2-C", "3-A"],
  "explanation": "ls lists files, pwd prints where you are, and cd moves you; mkdir creates a directory, which none of the descriptions ask for."
}
```

For `Match`:

- `left` holds the numbered options (1, 2, 3...) and `right` the lettered ones (A, B, C...). Both must be non-empty with no blank or whitespace-only entries; `right` may hold at most 26 options. Do not add `answer`, `correctChoice`, or `correctChoices`.
- `matches` lists the key as strings `"<number>-<LETTER>"`, both 1-based positions in the file's list order: `"1-B"` pairs the first left option with the second right option. The parser also accepts `"1B"`, `"1:B"`, `"1=B"`, `"1 - b"`, and lowercase letters; emit `"1-B"`.
- Every left option needs exactly one pair: no left number may repeat or be missing. A right option may be used by several pairs or by none; unused right options are distractors.
- Recompute every pair when either list is reordered. At runtime, PracticeCore's `RandomAnswers` option shuffles both lists independently and remaps the key, so the file order only has to be self-consistent.
- Grading treats each pair like one MultiAnswer choice: all pairs right is correct (1 point); otherwise credit is `correct pairs / left options`, wrong pairs are not subtracted, and partial credit and `AcceptPartial` work as for `MultiAnswer`. The select-everything guard does not apply, because each number can only be matched once.
- Without a `metadata.question` template, the engine prompts “Provide <mapping> relating to <baseline> (match each numbered option to a lettered option):”. With a template, the stem itself must say what to match.

## Legacy string forms

The parser also accepts compact strings:

- `"answer"` — one `SimpleAnswer` value.
- `"answer;alternate"` — multiple accepted `SimpleAnswer` values.
- `"2|first;second;third"` — `MultipleChoice`, with correct index 2.
- `"MultipleChoice|2|first;second;third"` — typed choice form.
- `"MultiAnswer|1,3|first;second;third"` — typed multi-answer form with comma-separated correct indexes.
- `"Match|1-B,2-A|left1;left2|rightA;rightB;rightC"` — typed match form: comma-separated pairs, then the `;`-separated left options, then the right options.

`"TrueOrFalse|1|True;False"` is not a supported practice file mapping: the current file parser rejects it.

Prefer JSON objects for generated quiz files because they are easier to review and less prone to delimiter errors.
