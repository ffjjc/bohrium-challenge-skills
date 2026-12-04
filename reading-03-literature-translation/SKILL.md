---
name: scitrans-pro
description: Evidence-aligned scientific translation for journal papers. Reads the real case input (PDF/Markdown/text), builds a segment-level plan with a locked glossary and typed protection tokens, translates batch by batch with context carry-over, verifies numbers/units/citations/terms/negation mechanically, repairs only the risky segments, and writes a contract-shaped result.json plus bilingual and glossary artifacts. Use when a task asks to translate a paper, a section range or an abstract into another language and to keep scientific facts, citations, formulas and terminology verifiable.
---

# SciTrans-Pro

Translate scientific documents so that every paragraph can be checked against the source.
The script does the deterministic work (parsing, segmentation, glossary index, protection,
verification, assembly). **You** do the translation and the targeted repair. Do not paste
model output into `result.json` by hand: always let `assemble` build it.

## 0 When to use / when not to

- Use for: journal papers, preprints, abstracts, methods sections, figure captions, tables,
  bilingual deliverables, translation QA of an existing draft.
- Do not use for: literary translation, OCR-only images with no text layer (report the gap
  instead), or requests that need rewriting rather than translating.

## 1 Quick start

```sh
SKILL=/skills/weekly-skill          # or the directory holding sci_trans.py
PY=python3                          # use `python` if python3 is missing

# 1 plan   (reads /input/case.json, the material, glossary and scope)
$PY $SKILL/sci_trans.py prepare --case /input/case.json --work /app/work

# 2 translate: read /app/work/batches/*.json, write /app/work/translations.jsonl
$PY $SKILL/sci_trans.py status --work /app/work        # progress + remaining batch ids

# 3 verify
$PY $SKILL/sci_trans.py check --plan /app/work/plan.json \
  --translations /app/work/translations.jsonl --out /app/work/checks.json

# 4 repair only if checks.json reports hard findings (see §6)
$PY $SKILL/sci_trans.py merge --base /app/work/translations.jsonl \
  --patch /app/work/repairs.jsonl --out /app/work/translations.jsonl

# 5 assemble
$PY $SKILL/sci_trans.py assemble --plan /app/work/plan.json \
  --translations /app/work/translations.jsonl --checks /app/work/checks.json --out /app/output

# 6 report the measured quality of the run (for the final message)
$PY $SKILL/sci_trans.py scorecard --plan /app/work/plan.json \
  --translations /app/work/translations.jsonl --checks /app/work/checks.json
```

Run step 1–2 and **assemble a partial result as soon as the first batch is translated**, then
keep improving. A case that ends with a valid `result.json` beats a case that ends with a
perfect plan and no output.

```sh
# minimum viable output, safe to run at any moment
$PY $SKILL/sci_trans.py assemble --plan /app/work/plan.json \
  --translations /app/work/translations.jsonl --out /app/output
```

If the skill is not installed at `/skills/weekly-skill`, run the same commands from the
directory that contains `sci_trans.py` and use `python3 sci_trans.py ...`.
If `python3` is not on PATH, use `python sci_trans.py ...` (the script needs Python 3.8+,
standard library only). `python3 sci_trans.py selftest` proves the install works (no network,
no model). A bare `python3 sci_trans.py` prints the command list and exits 0.

Fail-soft rules, in order of priority. The evaluator reads `result.json`, not your intentions, so
every step below keeps a readable file on disk even when a later step fails:

1. If step 1 fails, do not stop. `prepare` needs a readable material and `/input/case.json`; if the
   path is different, find the case JSON under `/input`, `/app/input`, `/workspace` or the working
   directory and pass it explicitly with `--case`. If the material is a PDF and no extractor is
   installed, ask for `--material` pointing at any text copy, and if none exists say so in
   `uncertainties` and translate the sections you can read.
2. Translate and assemble after each batch, not only at the end: a `status: partial` result with
   ten translated segments scores, a complete plan with no `result.json` scores nothing.
3. If `check` cannot run (missing `plan.json`, damaged JSONL), assemble without `--checks` — the
   result is then marked `unvalidated` rather than claiming a clean run, which is honest and still
   contains the translations.
4. Every claim in the final message must survive a re-read of `result.json` and `scorecard`; if a
   number is not in those files, do not state it.

## 2 Read the task before translating

1. Open `/input/task.md` and `/input/case.json`. Identify: source language, target language,
   requested range (whole paper / sections / pages / paragraph), glossary, output contract.
2. Never infer the content from file names or labels. Read the actual material.
   `prepare` accepts `.pdf` (pdftotext, else pypdf/PyMuPDF), `.docx` (zip + WordprocessingML,
   standard library), `.tex` (prose with section titles kept, floats dropped), `.html`,
   `.json` (a `text`/`content`/`body` field) and plain `.md`/`.txt` in UTF-8, GB18030 or Latin-1.
3. `prepare` resolves the material path, honours `scope` (sections/pages/sids), and prints
   counts. When the case file has no `scope` but the task text names a range ("the abstract
   and the introduction", "Section 3"), do not translate the whole paper: read
   `work/segments.jsonl`, note the sids that belong to that range, then write a **copy** of the
   case (`/app/work/case.scoped.json`) with `"scope": {"sids": [...]}` and run `prepare` on the
   copy. Keep `/input/case.json` untouched so the run stays reproducible, and record the
   decision in your final message.
4. Check these numbers:
   - `segments` — how many units you must translate;
   - `terms` — the number of glossary candidates (locked entries plus unresolved candidates
     plus acronyms); `plan.json.terms` lists each with `status`;
   - `batches` — how many model requests the translation will take.
   For a long material (more than ~120 segments) add `--unit para`: consecutive sentences of one
   block become one segment (up to `--unit-chars`, default 1200), which roughly halves the
   segment count and lets the model see whole paragraphs. The request count falls less, because
   batches are bounded by characters, not by segment count. Keep the default `--unit sentence`
   for abstracts and short ranges, where per-sentence alignment is worth more.
5. If `segments` is 0, the material produced no text (scanned PDF, wrong path). Report the
   gap; do not invent content.
6. `--cues` is optional: without it the script reads `data/cues.json` next to itself, so the
   shipped table is the single source of truth. Pass `--cues` only to override it.

## 3 Translation loop

Each `batches/bNNN.json` contains: `segments` (sid + source), `glossary` (source→target for
terms present in this batch), `prev_source` (a JSON array holding the last two source segments
of the previous batch, for context only), `protect` (literals that must survive verbatim),
`section`, `est_target_chars`.

For every batch, send one request with this shape:

```text
You are translating a scientific paper into {target_language}.
Section: {section}
Style: academic prose; keep hedging, negation, conditionals, causal and comparative
relations; add no facts; keep protected literals exactly; use the locked glossary.

LOCKED GLOSSARY (source => target, use verbatim where the source term occurs)
{glossary lines}

PREVIOUS SOURCE (context only, do not translate again)
{prev_source}

SEGMENTS
{"sid": "...", "source": "..."}
...

Return ONLY one JSON object per line, no prose, no code fence:
{"sid": "B007.S01", "t": "<translation>"}
Every sid appears exactly once. Do not echo the source. Do not merge or split segments.
Protected literals that must appear unchanged in t: {literals}
```

Write the returned lines to `/app/work/translations.jsonl` with a shell append or an editor.
Keep one object per sid; if you must redo a batch, rewrite its lines rather than appending a
second object for the same sid.

Translation rules that the checker enforces:

- Numbers, units, percentages, p-values, formulas, citations `[12]`, figure/table/equation
  references (`Fig. 3b`, `Eq. 2`) must appear unchanged. A unit may be written in Chinese
  (`小时`, `毫克`) — the checker accepts the mapped form — but the number must not change.
- Locked terms must use the locked rendering at **every** occurrence.
- Negation must not flip (`not associated` ≠ `相关`); hedges must not harden (`may` → `可能`,
  not `证明`); conditions must not disappear (`only if` → `仅当`).
- Headings and the title are translated. Reference entries and equation blocks may be left
  out: the assembler copies them verbatim and marks them `verbatim`. Segments of type
  `table_row` and `caption` are ordinary text and must be translated cell by cell.
- Do not translate author names, affiliations, gene/protein symbols, or model names that the
  glossary marks `keep_en`.

## 4 Glossary and context management

- `plan.json.terms` is the document glossary: `tid, source, target, keep_en, count, sids,
  basis, enforce, status`. User glossary entries are always enforced; an extracted term is
  enforced only when it occurs at least twice (consistency across a single occurrence is
  vacuous). Terms with `enforce: false` are candidates: use the suggested rendering if it fits,
  and say so if you choose another.
- Terms with an empty `target` and `keep_en=false` have `status: unresolved`: decide a rendering
  on first use and use it consistently. They are not enforced, because the script has no
  rendering to compare against, and they never enter `glossary.tsv`; `assemble` lists them under
  `uncertainties[term_unresolved]` so they stay visible. To make a decision binding, write it
  into `plan.json` (`target` + `basis`) **before the final `check`** — from then on that term is
  enforced like a locked one — and re-run `check` and `assemble`.
- If a source word has several field meanings, decide from the sentence context, not from a
  fixed dictionary; write the disambiguation into the term's `basis` by editing `plan.json`
  before assembling (optional but recommended for ambiguous cases).
- If you cannot decide a rendering, keep the source term and mark it `keep_en` in
  `plan.json`; the checker then requires the source form to appear.
- `locked: true` records where a rendering came from (user list or seed table); the gate that
  actually fails a run is `enforce`.
- Context carry-over: `prev_source` is the previous batch's tail. Keep pronouns and referring
  expressions consistent with it; do not re-translate it.

## 5 Protection and recovery

`protect.jsonl` and each batch's `protect` map list typed literals per segment:
`num, cite, ref, math, greek, doi, url, chem`. They are extracted before translation and
compared after it, so a changed digit, a dropped citation, a lost unit or a rewritten formula is
detected mechanically. A unit travels with its number (`5 mg/mL` is one binding, not `5 mg`), and
`μM` (molar) is never confused with `μm` (metre). Chemical formulas (`CH3NH3PbI3`, `Pb2+`) are
compared as written and reported softly, because subscripted Unicode is chemically equivalent.

Acronyms (`CIN`, `TNBC`, `HER2+`, `scRNA-seq`) are extracted as `keep_en` terms and listed in
`plan.json.terms` with `status: keep_en`; a plural form (`PSCs`) counts as the same term. They are
never rewritten, and a soft `V4_term_keep_en` fires when an occurrence is missing from the target.
Keep every acronym the source defines, and give the Chinese full form on first use with the
acronym in brackets (`染色体不稳定性（CIN）`); later occurrences use the acronym alone.

## 6 Verification and targeted repair

`check` writes `checks.json` and, when needed, `repair/hard.json` and `repair/soft.json`.
A queue file is deleted when its round is clean, so a stale `repair/hard.json` never survives
a clean check. `summary.coverage_ok` ignores segments the assembler carries over verbatim
(`summary.missing` counts only segments that still need a translation).

| rule | severity | meaning |
|-|-|-|
| V0_unknown_sid | hard | a translation row carries a sid that is not in the plan |
| V1_missing / V1_duplicate / V1_empty | hard | a segment has no translation, two rows, or an empty row |
| V1_verbatim | note | a reference/equation segment that will be copied verbatim |
| V2_protect_missing | hard | a protected literal changed or disappeared |
| V2_chem_missing | soft | a chemical formula is not reproduced as written (Unicode subscripts accepted) |
| V3_binding | hard | a number lost its unit (e.g. `5 mg/mL` → `5`) |
| V4_term | hard | a locked rendering is missing at an occurrence |
| V4_term_keep_en | soft | a `keep_en` term (or its plural) is missing from the target |
| V5_polarity_missing / V5_polarity_added | hard | negation flipped or invented |
| V5_cue_missing_cond / _comp / _concess / _causal / _hedge | soft | the cue class disappeared |
| V5_cue_added_causal | soft | a causal connector appeared in the target only |
| V6_foreign_residue | soft | Latin words that are not in the source (possible addition) |
| V6_untranslated | hard | the running text is still mostly Latin script (segment not translated) |
| V7_ratio | note, soft on outliers | target/source length ratio; flagged when far from the document median |
| V8_sentence_drop / V8_sentence_split | soft | a multi-sentence unit collapsed into fewer target sentences (or fanned out into more) |

Repair protocol (maximum 2 rounds):

1. Read `repair/hard.json`: each row has `sid`, `source`, `current`, `issues`.
2. Rewrite **only** those sids, fixing the named issue and nothing else. Keep the rest of the
   sentence stable so a fix cannot introduce a new fault.
3. Write `repairs.jsonl`, run `merge`, then run `check` again. If a hard finding persists after
   two rounds, leave the segment as it is, describe it in your final message, and let
   `assemble` mark it in `uncertainties`.
4. Soft findings are advisory: fix them when the fix is local and safe; otherwise leave them.
   Never "polish" sentences that have no finding.

## 7 Output

`assemble` writes to `/app/output`:

| file | content |
|-|-|
| `result.json` | contract-shaped result: `case_id`, `status`, `translation.segments[]` (`sid, locator, source, target, status, evidence, alignment`), `translation.text`, `glossary[]` (with `rendered`, `rendered_sids`), `coverage`, `checks`, `quality`, `uncertainties`, `artifacts` |
| `bilingual.md` | segment-level table: locator, source, target — for human review without the PDF |
| `glossary.tsv` | `source, target, keep_en, first_sid, sids, basis` |
| `qa_ledger.json` | every finding with rule, sid, severity and detail; coverage counters; contract binding report |
| `quality_report.md` | one-page summary: coverage, hard/soft counts per rule, rendered-term count, residual risks |
| `translation.md` | the readable deliverable: Chinese text with section headings, references dropped |

Every segment carries its own evidence block, so a reader can check the claim without the PDF:

```json
{"sid": "B010.S05", "status": "translated",
 "evidence": {"page": 3, "section": "1 Introduction", "btype": "para",
              "locator": "p3 | 1 Introduction | B010.S05", "source_sha256": "9f2c…"},
 "alignment": {"source_sentences": 1, "target_sentences": 1}}
```

`coverage` counts `translated / verbatim / missing`; `quality` repeats the hard/soft totals and
the per-rule histogram. `status` is `success` when every non-verbatim segment is translated and
no hard finding remains, `partial` when something is missing or unresolved, `unvalidated` when
you assembled without `--checks` (nothing was compared, so nothing is claimed), and the cause is
always listed in `uncertainties`. Never assemble the final result without `--checks`; the
checks-free call exists only for an early partial. If `output_contract` exists, its keys are
filled by name matching (including `uncertainties`, `checks` and `source`) and the mapping is
recorded in `result.json._contract_report`; check that report and fix the payload if a key could
not be mapped.

## 8 Failure handling and budget

| situation | action |
|-|-|
| no text from the PDF | `prepare` fails with a clear message → try `python3 -c "import pypdf"` or ask for a text copy; report the gap |
| `segments` too many for the budget | re-run `prepare` with `--max-batch 12 --batch-chars 8000`, or narrow `scope` |
| a batch returns malformed JSON | retry that batch once; keep the previous lines, never duplicate a sid |
| hard findings exceed the remaining budget | fix V2/V3/V5 first, then V4; report the rest |
| output contract unknown/empty | assemble still writes the canonical fields; say so in the final message |
| run is likely to end early | assemble after the first batch; `status: partial` is honest and still scores |

Budget: 64 model requests, 900 s, 16 384 tokens per response. One batch = one request. With the
default `--max-batch 8` a 120-segment paper needs ~15 batches, a 330-segment full paper ~42 —
most of the request budget. For a full paper raise `--max-batch` to 12–16 and narrow the scope
when the task names sections; reserve 3 requests for checks/repairs and 2 for retries. If the
remaining time is short, prioritise coverage (all sids translated) over repair.

Quality gates before you stop:

1. `coverage.missing == 0` — every non-verbatim segment has a target.
2. `checks.hard == 0` — no number, citation, unit, term or polarity failure left.
3. `quality.terms_rendered == quality.terms_locked` — every glossary entry (locked rendering or
   `keep_en` acronym) actually appears in the target text. Both `assemble.quality` and
   `scorecard.terms` use this same definition.
4. `status` reflects reality: `partial` whenever a translation is missing, `success` only after a
   `check` run. Remaining `term_unresolved` entries mean "candidate without a locked rendering",
   not a missing translation — say so in the final message instead of hiding it.
5. `scorecard` shows `warnings: []`; quote its coverage, term and literal rates in your final
   message instead of describing the result in prose. Its `literals` counters are
   presence checks; unit binding is covered by `checks` rule `V3_binding`.

## 9 Executable example

Input: a one-paragraph abstract in `examples/passage.txt`, case in `examples/case.json`.

```sh
python3 sci_trans.py prepare --case examples/case.json --work /app/work
# -> segments 3, batches 1
cat /app/work/batches/b001.json
# translate the three segments, write /app/work/translations.jsonl:
# {"sid": "B001.S01", "t": "..."}
python3 sci_trans.py status --work /app/work
python3 sci_trans.py check --plan /app/work/plan.json \
  --translations /app/work/translations.jsonl --out /app/work/checks.json
python3 sci_trans.py assemble --plan /app/work/plan.json \
  --translations /app/work/translations.jsonl --checks /app/work/checks.json --out /app/output
```

`examples/result.example.json` shows the assembled shape. It is an **illustrative output**,
not a benchmark result.

## 10 Known limits

1. The cue gate is a bilingual word-list check, not a semantic parser. It misses implicit
   negation (`fail to`, `absence of` are covered; irony is not) and does not classify
   `while`-clauses at all, because `while` is not in the cue table — an unreported concessive
   is invisible to the checker, so judge it yourself.
2. Layout parsing is heuristic. Two-column PDFs, side notes and tables may be split
   imperfectly; check `blocks.jsonl` when a segment looks like two sentences glued together.
3. Scanned PDFs need an OCR backend that this script does not ship. Without OCR, the run
   reports a gap instead of guessing.
4. Two-column PDFs are re-ordered by a gutter heuristic. It fails where a page has no stable
   gutter (full-width figures, dense tables); those blocks read as interleaved text. Check
   `blocks.jsonl` when a segment looks like two sentences glued together and drop such sids
   from the scope rather than translating them.
5. Text inside figures (axis labels, word clouds) can be extracted as paragraphs and land at
   the end of the reference section. They are marked `reference` and carried over verbatim,
   which keeps them out of the translation but also out of the coverage count.
6. `V6_untranslated` and `V7` are character-count heuristics: a table row or a formula that
   is legitimately Latin-heavy can trip them. They are advisory except for prose paragraphs.
7. The contract binder matches keys by name. A contract with unusual key names needs a manual
   mapping; the binding report says which keys were left null. Alias matching is substring
   based, so a key such as `target_language` can bind to `target`: check `_contract_report`
   before trusting a mapped contract.
8. The glossary seed table covers general academic vocabulary, not every field. Field terms
   are extracted from the document itself; unresolved ones must be decided by you and marked.
9. `apply_scope` keeps the title block even when the requested sections exclude it, so a
   scoped run can contain one more segment than the section list suggests.
10. The Chinese negation gate reads `不/无/未/非` as negation cues and masks a fixed list of
    terms built on them (`非线性`, `非晶`, `未配位`, …). A field term that starts with `非` but is
    not on that list (a new one appears in every field) can raise a hard `V5_polarity_added`;
    when it does, confirm the source really had no negation and treat the finding as a false
    positive in the repair round rather than rewording a correct term.
11. `V8` counts `。！？；` and `.!?;` as sentence ends, so a Chinese semicolon turns one sentence
    into two. It only flags soft findings, and `alignment` counts follow the same rule.
12. `status` can be `success`, `partial` or `unvalidated`. A contract that also allows `blocked`
    gets `partial` instead: the script never claims a state it cannot produce.
13. PDF reading needs `pdftotext` (preferred) or the `pypdf` module; `.docx` and `.tex` are read
    with the standard library, but the `.tex` reducer drops floats (their captions survive only
    when the case also ships the PDF) and `.docx` tables become pipe-separated text.
14. On a Windows console set `PYTHONIOENCODING=utf-8` or call `python -X utf8` when paths or
    text contain Chinese.
