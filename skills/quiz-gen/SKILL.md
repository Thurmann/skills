---
name: quiz-gen
description: Create or improve quizzes in the PracticeCore JSON format for PracticeCLI and the browser, including MultiAnswer and Match questions, per-answer explanations, and typed-answer leniency, with answer-choice cue review and a final wording cleanup.
---

# Quiz Gen

Use this skill when creating or revising a quiz consumed by PracticeCore, including the PracticeCLI app and browser client. Read `references/practicecore-json.md` before writing a file; it documents the shared schema, supported answer types, leniency, explanations, and MultiAnswer and Match scoring.

## Inputs

Use the user's requested topic, source material, question count, output location, difficulty, and whether to include explanations (default: include one per item). If a count is not specified, ask only when the surrounding task does not imply one. Check existing quiz files or supplied material for topic coverage and question overlap before drafting. Write new items rather than copying source questions unless the user asks for reuse. When the user supplies official sample or exam questions, use them as a source for wording and style (stem length, phrasing such as “Pick two”, level of detail), not as items to copy.

## Draft and review workflow

1. Draft the requested number of questions and answer choices. Keep each stem focused on one learning objective, and format it per [Question text formatting](references/practicecore-json.md#question-text-formatting): plain sentences by default, Markdown only for code, terms that need emphasis, lists of statements, or small tables of data, with any instruction as the last sentence. Use `MultipleChoice` for one correct option, `MultiAnswer` for selecting a set of correct options, `Match` for pairing each numbered item with a lettered item (terms with definitions, causes with effects, commands with purposes), and `SimpleAnswer` for interchangeable accepted text answers. For `MultiAnswer`, state “Select all that apply” (or the required count when appropriate), make each option independently assessable, and verify the complete correct set. For `MultipleChoice`, make the correct answer uniquely defensible. For `MultiAnswer`, include at least one distractor, since selecting every option is graded wrong only when some option is incorrect. For `SimpleAnswer`, list real alternative forms in `answer` and choose leniency per the reference: a small file-wide value such as `"0.1"` for typos, and `"0"` on items where a one-letter difference is a different answer.

   For `Match`, use 3–6 left items of one kind and right items of one kind, each right item a plausible partner for every left item. Add one or two unused right items as distractors so the last pair cannot be found by elimination, and scramble the key so it does not follow the list order (avoid `1-A, 2-B, 3-C`). Each left item gets exactly one partner; reuse a right item only when the stem says letters may be used more than once. Keep the stem a plain instruction such as “Match each command to what it does.”, since a metadata question template replaces the engine's default “match each numbered option to a lettered option” hint.

   Add an `explanation` to each mapping unless the user opted out: one to three sentences on why the key is right and, for choice questions, why the most tempting distractor is wrong (for `Match`, the most confusable pair). Refer to options by content, not position, because answers may be shuffled.

   Use official wording for definitions. When a stem or option states what a specific setting, API, command, or concept does, take the description from the product's official documentation or official course material, quoted or closely followed, even when that makes the item easier to guess. Do not paraphrase a definition into vaguer words to hide the key; learners must recognize the wording the real exam and documentation use. Make the distractors the official descriptions of other, confusable settings or concepts (for example, Kafka's own descriptions of `session.timeout.ms` and `max.poll.interval.ms`), so the item tests which description belongs to which name.

   Randomize option order mechanically, not by hand, because drafting order leaks into position (the correct option written first, the same concept always written first). PracticeCore can shuffle options at runtime, but learners often practice with shuffling off, so the file order is what they see. Do this for every file:

   - `MultipleChoice`: decide each item's correct position by a shuffled, balanced list of slots (each position used about equally in the file), then shuffle the distractors around it. Avoid the same correct position more than twice in a row, and never let one position hold a clear majority in a file or across a set of files.
   - `MultiAnswer`: shuffle all options, so the correct ones are not grouped at the start.
   - `Match`: shuffle the left items too, not only the right items, keeping each left item with its partner. When several `Match` items in a file (or a set of files) share right items, such as the same categories, check that a recurring left concept does not keep the same number and a recurring right item does not keep the same or neighbouring letters; reshuffle until both vary.
   - Use a seeded random generator so a rebuild is reproducible. After rewriting options in later steps, rerun the same shuffle instead of placing replacements by hand.
2. Independently rank the options for each item using only these answer-choice cues:

   - The correct option stands out because it is longer or more detailed.
   - Distractors introduce unrelated topics or concepts.
   - The correct answer can be guessed through general-knowledge elimination without understanding the quiz topic.

   Ask reviewers to estimate cue-based likelihoods. Treat any option above 50% as a rewrite candidate, except when the cue comes only from official wording (the option quotes or follows the official definition the stem asks about): accept that flag instead of paraphrasing, and fix any other cue in the item. Check factual accuracy and the answer key separately from cue scoring.

   For `MultiAnswer`, assess each option's apparent correctness separately; probabilities need not sum to 100%. Apply the rewrite threshold to cue-revealed correct options, not to legitimate subject knowledge. Review distractors for conspicuous wording that makes them easy to reject.

   For `Match`, rank each left item's likely partner among the right items using the same cues; also flag right items whose grammar, length, or wording pairs them with only one left item, and unused distractors that are easy to rule out.

3. For flagged items, generate new distractors that are plausible for someone who understands the broad topic, but wrong for the specific scenario. Keep choices similar in length, grammar, specificity, and subject area. For definition items, prefer official descriptions of confusable settings or concepts over invented ones, and keep the official wording of the correct option. Avoid near-paraphrases and accidental extra correct options; preserve the intended correct set for `MultiAnswer` and the intended pairs for `Match`, recomputing `matches` if either list changes order.
4. Have a different independent reviewer rank the revised items. Repeat steps 3–4 for `rewrite_rounds` cycles: default **3**, configurable from **0 to 5**. Stop early if no items remain flagged. Never exceed five rewrite cycles. If a strong choice set cannot be made, rephrase the stem or replace the item with a clearer topic question.
   Rankers see stems and options only, never explanations, because an explanation reveals the key.
5. After the final ranking pass, update each explanation to match the final options and key, then do a language cleanup pass across every stem, option, and explanation. Remove ambiguous pronouns, hidden assumptions, awkward wording, and accidental clues; preserve meaning, correct answers, keys, and official wording of definitions. Check technical claims against authoritative sources when accuracy is uncertain or version-sensitive.

When using subagents, keep rankers independent of the generator, give all agents the same quiz version, and use the same model for each role. If the user specifies a model, follow that preference; otherwise use the cheapest, most efficient model consistently, e.g. GPT-6-Luna.

## Final validation

Before delivery:

- Validate the JSON parses and matches the PracticeCore structure in the reference. Use the target version's `practicecore.ParseJSON` when available.
- Confirm `metadata.question` is set (normally `%data.baseline%`), every placeholder in it is one listed under [Question template and placeholders](references/practicecore-json.md#question-template-and-placeholders), and no item has a per-item `question`.
- Confirm every item has a non-empty stem, valid mapping key, recognized question type, and non-empty options: `answer` for `SimpleAnswer`, `MultipleChoice`, and `MultiAnswer`; `left` and `right` for `Match`.
- For `MultipleChoice`, verify `correctChoice` is 1-based and points to exactly one correct answer.
- For `MultiAnswer`, verify `correctChoices` is a non-empty array of unique integers in `1..len(answer)`, each option is non-blank, and the indexes identify every correct option and no distractors. Use `correctChoices`, not `correctChoice`.
- For `Match`, verify `left` and `right` have no blank entries and `right` has at most 26; `matches` has exactly one `"<number>-<LETTER>"` pair per left item, each number in `1..len(left)` and each letter in `A..` the letter of `len(right)`; and every pair is factually correct. Do not add `answer`, `correctChoice`, or `correctChoices` to a `Match` mapping.
- If explanations are included, verify every mapping has a non-empty `explanation` that agrees with the final key and names no option by number or letter.
- Verify every leniency value is a string holding a number from 0 to 100, and that items with short or near-identical accepted answers do not rely on a lenient match.
- Check that stem Markdown stays within the supported subset and reads well as plain text, and that no stem starts a line with an unintended `1. ` list marker.
- Check for duplicate or near-duplicate stems and verify keys after any option reordering.
- Check answer positions with a script, not by eye, and report the counts: for each file, how often each `correctChoice` position is correct (roughly equal, with no position more than twice in a row) and, across the files you deliver together, the same totals. For `Match`, list each recurring left concept's number and each recurring right item's letter across items, and reshuffle if either stays the same or clusters; also avoid keys that follow list order.
- Report the output file, question count, question types used, and any remaining limitations.
