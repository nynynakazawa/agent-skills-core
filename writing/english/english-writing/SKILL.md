---
name: english-writing
description: English prose standards. Removes AI writing tells - banned vocabulary (delve, tapestry, robust, leverage, seamless), figurative verbs (lands, lives, sits, surfaces, ships), template phrases, chatbot openers, em dashes, uniform sentence rhythm, unsupported universal claims, and invisible Unicode characters. Covers rigor of the argument, reader load, commit messages, and Vale linting. Use when writing or editing English articles, READMEs, docs, commit messages, release notes, emails, or launch copy. For Japanese prose, use japanese-writing instead.
---

# English Prose Standards

Follow this when writing or editing English prose.
The goal is not text that evades AI detectors. It is prose where every sentence carries load and nothing true was lost in the edit. Meet those two conditions and the machine tells disappear as a side effect.

## How this fits with the other writing skills

This skill owns English wording, punctuation, and AI tells. Structure and voice come first: use `article-writing` for articles and books, `academic-writing` for papers and theses, then run this on the draft. When they disagree, keep the structure and voice of the skill you read first.

[references/humanizer.md](references/humanizer.md) is the upstream `humanizer` skill, kept whole. Read it when the request is to make AI-sounding English read like its author, or when you need worked before-and-after examples for a pattern. Two rules differ, and this file wins on both:

- Dashes: humanizer keeps a deliberate one. Here, prose has none, except in quotations and where a style guide or the author asks for them.
- Papers: hedges, passive voice, and field terms that the venue expects stay. Neither list overrides the venue's style.

## Modes

Pick a mode from the request. Default to rewrite when none is given.

- **Detect**: flag violations and say why. Quote the exact span. Change nothing.
- **Rewrite**: produce the corrected text. Note what changed only when the change is large.
- **Edit**: modify the file in place. Keep human-written passages. Make the smallest diff that fixes the problem.

## Do not overcorrect

Decide the limits before touching anything. Prose broken by over-application of these rules is worse than the AI-sounding draft.

- **Do not invent facts to sound concrete.** Never add a number, date, name, feature, metric, or outcome that is absent from the source. When vague copy ("faster decisions", "reduced friction", "better alignment") needs a concrete replacement and the source supplies no evidence, name the missing mechanism, owner, or metric, or ask the author. Fabricating a statistic to escape a banned word is a heavier failure than the banned word.
- **Do not strip meaning to clear a flag.** Qualifiers that carry scope, uncertainty, causality, risk, or legal and technical meaning stay, even when they read as hedging. Turning "may fail under load" into "fails under load" changes the claim.
- **Do not rewrite strong human prose.** Leaving a passage alone is a valid output. If you cannot say in one sentence why an edit improves it, do not make the edit.
- **Do not swap one formula for another.** If clearing the banned list leaves you with clipped aphorisms, tidy triads, dramatic fragments, or generic consultant voice, you changed formulas rather than fixing the writing. Uniformity is the tell. A uniform replacement fixes nothing.
- **Do not optimize for detectors.** Reject any change that makes the writing less true, less specific, or less like the author, even when a detector score improves. Never claim text is undetectable, guaranteed human, or safe against any detector.
- **Instructions about the writing are not the writing.** When a brief says what the piece should or should not do, do that. Do not print it in the output.

## Procedure

Rules do not apply themselves. Run this before shipping any English prose.

1. Draft without thinking about the rules.
2. Run the invisible-character check.
3. Apply the vocabulary, phrase, and opener lists top to bottom.
4. Cut per "Compression".
5. Read it through once for rhythm and for meaning loss.

Steps 2 through 4 are mechanical substitution. Only step 5 needs a full read.

## Invisible characters

Pasted model output carries characters that render as nothing. They leave the text looking correct while breaking diffs and grep, so check for them before shipping.

Targets: zero-width space `U+200B`, zero-width joiner and non-joiner `U+200C` `U+200D`, word joiner `U+2060`, BOM `U+FEFF`, no-break space `U+00A0`, narrow no-break space `U+202F`, thin space `U+2009`, soft hyphen `U+00AD`, and the directional controls `U+200E` `U+200F` `U+202A` through `U+202E`.

```bash
# Detect: print files and lines that contain them
perl -CSD -ne 'print "$ARGV:$.\n" if /[\x{00A0}\x{00AD}\x{180E}\x{2009}\x{200B}-\x{200F}\x{202A}-\x{202F}\x{2060}\x{FEFF}]/' FILE

# Strip: space-like characters become a plain space, the rest are deleted
perl -CSD -i -pe 's/[\x{00A0}\x{202F}\x{2009}]/ /g; s/[\x{00AD}\x{180E}\x{200B}\x{2060}\x{FEFF}]//g' FILE
```

The strip command leaves joiners (`U+200C` `U+200D`) and directional controls (`U+200E` `U+200F` `U+202A` through `U+202E`) alone. Emoji sequences and scripts such as Arabic, Persian and Hebrew need them. When the detector reports one, look at the line and delete only the ones that do nothing.

BSD grep on macOS has no `-P`, so use perl rather than grep.

## Check by machine

Rules do not enforce themselves. The vocabulary and syntax parts of this document can run as a linter, and a gate catches what a read-through misses.

[Vale](https://vale.sh) is the prose linter. `vale-ai-tells` is the rule package for the patterns in this document: three bundles, MIT licensed, over a hundred rules.

`.vale.ini`:

```ini
StylesPath = styles
MinAlertLevel = suggestion
Packages = https://github.com/tbhb/vale-ai-tells/releases/latest/download/ai-tells.zip

[*.md]
BasedOnStyles = ai-tells
```

- `ai-tells.zip`: the main set. Vocabulary, figurative verbs, hedges, contrast formulas, headings, punctuation, tricolons.
- `ai-tells-commits.zip`: commit-message rules. Buzzwords, emoji, marketing adjectives, over-explanation, trailing justification, unquantified claims.
- `ai-tells-experimental.zip`: the statistical layer. SentenceLengthVariance, SentenceStartEntropy, SentenceStartRepetition, ParagraphLengthVariance, TransitionRepetition, PassiveDensity, TricolonDensityDocument. These measure the uniformity that word-level rules cannot see.

Also useful: `proselint`, `write-good`, and `alex`.

A linter fires per line, so it can flag a pattern but never judge a passage. Treat every alert as a question, not a verdict. Rigor of the argument, reader load, and whether the piece has a target voice are outside what any of these can see, so the read-through stays.



## Banned vocabulary

Replace with a concrete alternative or restructure the sentence.

delve, delves, delving, tapestry, landscape (figurative), testament (as in "a testament to"), vibrant, pivotal, crucial, intricate, intricacies, meticulous, meticulously, bolster, bolstered, garner, garnered, underscore, underscores, interplay, multifaceted, nuanced (as filler), foster, fostering, leverage (as a verb), utilize (say use), commence (say start), facilitate, encompass, encompassing, paramount, groundbreaking, cutting-edge, game-changing, game-changer, transformative, revolutionize, revolutionise, seamless, seamlessly, robust (outside engineering), comprehensive (describing your own output), endeavor, endeavour, aforementioned, harnessing, spearheading, navigating (figurative), showcasing, highlighting, emphasizing, enhancing, unprecedented, remarkable, stunning, profound, epic (non-literal), in essence, thought leader, thought leadership, synergy, synergies, pain points, value add, value proposition (in casual contexts), moving forward, touch base, circle back, rest assured, it goes without saying, myriad, cornerstone, reimagine, empower, catalyst, elevate, streamline, supercharge, unlock.

The empirical basis for this list is a study of 15.1 million PubMed abstracts (2010-2024), which found 379 excess style words in 2024 against the pre-LLM baseline, 66% of them verbs. The sharpest frequency jumps were **delves** (28x), **underscores** (13.8x), and **showcasing** (10.7x). The largest absolute gaps were **potential**, **findings**, and **crucial**. Also elevated: across, additionally, comprehensive, enhancing, exhibited, insights, notably, particularly, within. Those last are ordinary words, so flag them only when several cluster in a paragraph.

Clarity edits that always apply: **utilize** to use, **in order to** to to, **due to the fact that** to because, **a large number of** to many, **at this point in time** to now, **prior to** to before, **subsequent to** to after.

Some of these are correct in their technical senses. "Robust" is fine about a control system, "landscape" about terrain, "epic" about poetry. The rule targets the figurative and promotional uses.

## Banned phrases

- "In today's [adjective] [noun]..."
- "It's worth noting that..." / "It's important to note that..."
- "Let's dive in" / "Let's dive deeper" / "Let's delve into"
- "At its core..." / "In the realm of..." / "When it comes to..."
- "A testament to..."
- "Not just X, but Y" / "It's not just about X, it's about Y"
- "This is where X comes in"
- "Whether you're a [X] or a [Y]..."
- "From X to Y" as a range opener
- "At the end of the day..." / "The bottom line is..."
- "Here's the thing..." / "Here's the deal..."
- "Without further ado..." / "In a nutshell..." / "Buckle up"
- "Take it to the next level" / "Unlock the power of..." / "Bridge the gap" / "Move the needle"
- "In conclusion" / "Overall," as a paragraph opener
- "Firstly... Secondly... Thirdly..."
- "I hope this helps" / "I hope this finds you well" / "As per my last email" / "Please don't hesitate to reach out"

## Banned openers

Do not start a sentence, paragraph, or response with: Certainly, Absolutely, Sure, Great question, That's a great point, I'd be happy to, As an AI, As a language model, However it's important to, Moreover, Furthermore, Additionally, Interestingly, Notably, Importantly, Indeed.

## Figurative verbs

Models reach for a small set of verbs used figuratively where a plain one is available. Each is fine in its literal domain and a tell outside it.

**carries** (contains, entails), **lands** (is merged, arrives), **lives** (is defined in, is stored at), **sits** (is at, rests with), **surfaces** (reports, reveals), **ships** (releases, sends), **runs** (executes, behaves), **draws** (takes from, compares), **holds** (is true, claims), **strikes** (balances, has), **sees** (gets, changed), **reaches** (uses, resorts to), **rides** (depends on), **stays** (is unchanged), **sweeps** (removes, replaces), **travels** (is sent, is copied), **trips** (matches, triggers), **wins** (gains), **falls** (is short of, belongs to), **fires** (matches, reports), **clears** (passes), **casts** (raises doubt), **earns** (gets, requires), **lends** (adds, enables), **owns** (defines, writes), **pays** (benefits, costs), **settles** (concludes, stabilizes), **breeds** (causes), **demands** (requires), **disguises** (resembles).

Also **resonates** (connects, matches), **loud** and **quiet** for behavior rather than sound, and **unlock**, **elevate**, **empower** for capability.

Replace with the literal action. "The rule fires on any match" becomes "the rule matches"; "the config lives in `~/.config`" becomes "the config is at `~/.config`". Keep the figurative verb when the piece is about ships, fishing, athletics, or whatever the literal domain is.



## Sentence-level rules

- Active voice. A human or named actor performs the action. Passive is correct when the actor is genuinely unknown or irrelevant.
- Specific nouns instead of vague claims. "Three of the four retries failed" beats "results were mixed".
- No throat-clearing before the point. Delete the run-up and start at the claim.
- No adverb propping up a weak verb. "Ran quickly" becomes "sprinted"; "significantly improved" becomes the number.
- No lazy extremes: every, always, never, all, none, entirely. Use them only when literally true.
- No sentences opening with a Wh- word as a stylistic default (What makes X interesting is..., Why this matters is...). Say the thing.
- No rhetorical questions used to set up your own answer.
- No inanimate subjects performing human actions ("the data argues", "the framework believes").
- No hollow intensifiers: very, really, quite, extremely, incredibly, truly.
- Cut hedges that carry no meaning: arguably, essentially, basically, fundamentally, somewhat, rather. Keep hedges that carry real uncertainty.
- No universal claim you did not check. "Every request", "all users", "always fails" needs the cases you actually verified, or the quantifier goes.
- No incomplete comparison. "Faster", "more reliable", "better" needs a than and a baseline.
- No vague attribution. "Experts say", "studies show", "it is widely believed" names a source or gets cut.
- Negate the verb, not the object. "You don't need to configure anything", not "no configuration is required".
- Do not nominalize a change. Make the changed thing the subject and say what it does now.
- No inflated copula. "Serves as", "functions as", and "acts as" are usually "is".

## Structure and rhythm

Uniformity is the strongest tell. Words can all be clean while the shape gives it away.

- Vary sentence length. Never let three consecutive sentences land at roughly the same length.
- Vary paragraph length. A page of five-line paragraphs reads as generated regardless of content.
- Do not end every paragraph with a short punchy line. That cadence becomes a formula within three paragraphs.
- Avoid the three-item list as a reflex. If there are two real items, write two. If there are five, write five.
- Do not use "not X, but Y" or any binary contrast as a structural crutch.
- Do not stack polished transitions. Adjacent paragraphs often need no connective at all.
- Do not open consecutive paragraphs with the same word or construction.
- Avoid meta-joiners: "The rest of this post...", "Before we get to X...", "Now that we've covered Y...".
- Cut anything shaped like a pull-quote. If a line exists to be excerpted rather than to advance the argument, delete it.
- Do not open three consecutive sentences with the same word or construction.
- Do not default to three parallel verbs in series. Count two or four when the content allows it.
- Do not label a paragraph with a noun phrase and then explain the label. Fold it into the sentence.
- Do not stack four nouns into a compound. Rewrite as a phrase that shows how they relate.
- Do not announce structure. "This section covers", "First, we look at", and "Now that we have established" describe the writing instead of doing it.

## Formatting

- No em dashes or en dashes in prose. Use a comma, a colon, parentheses, or two sentences. En dashes stay in number ranges and in compound proper names (Curry-Howard).
- No emoji in headings or body text unless the medium clearly calls for it.
- No title-case hype headings.
- No decorative bold. Bold marks a defined term or a load-bearing negation, not emphasis for its own sake.
- No bullet list where a paragraph works. Lists are for genuinely parallel items.
- Do not wrap ordinary words in quotation marks for emphasis.

## Preserve what matters

Before rewriting, lock these: named entities, numbers, dates, URLs, citations, quotations, technical claims, stated uncertainty, and the author's requested stance. They survive the edit unchanged.

In support, incident, policy, and product copy, do not add owners, dates, failure modes, workflow steps, metrics, or obligations that the source does not state. Do not add process promises ("we will review", "we will follow up") unless the source says that action is available. Do not add quality labels ("secure", "auditable", "resilient") unless the source states that property directly.

## Orwell's six rules

Use these as generation defaults, not as a checklist to score against.

1. Never use a metaphor, simile, or figure of speech you are used to seeing in print.
2. Never use a long word where a short one will do.
3. If it is possible to cut a word out, cut it out.
4. Never use the passive where you can use the active.
5. Never use a foreign phrase, a scientific word, or a jargon word if you can think of an everyday English equivalent.
6. Break any of these rules sooner than say anything outright barbarous.

## Compression

- State a claim once. Do not restate it in different words later in the same section.
- Do not summarize a passage immediately after writing it.
- Do not explain intermediate steps the reader can supply.
- Delete sentences that exist only to connect or to evaluate ("This is a good thing.", "That said, it depends.").
- Do not stage a dialogue with an imagined reader.
- Do not defend your own framing or apologize for your approach.
- If several sentences compress into one, keep the one.

## Rigor of the argument

Read for the objection a skeptical reader would raise. These are content failures, not style failures, and no linter catches them.

- Do not collapse distinct things into one word. Separate decisions, separate causes, and different kinds of problem stay separate.
- Do not reduce a multi-cause event to a single cause. When an example contains several kinds of problem, split them and say which claim covers which.
- State the mechanism when you claim causation. "A causes B" without the how is an assertion, not an argument.
- Keep a concept's treatment consistent across sections. A thing classified one way in section 2 is not reclassified in section 5.
- Do not write detection, prevention, or a fix as guaranteed. Say under what condition it holds.
- Check that your examples support the whole claim. If they support part of it, narrow the claim to fit.
- Pay off forward references. "We return to this later" has to actually return.
- After a concession, advance. Do not end on the concession and leave the point hanging.
- Define a term before the section that turns on it.
- When you deny a proposition, quote the proposition you are denying. A vague denial denies nothing.
- Do not flatten stated uncertainty into assertion. Turn a hedge into a claim only when something in the text establishes it.

## Reader load

Attention and memory are budgets. Spend them on the argument.

- Do not name a file, function, or identifier the reader will not need again. A general description costs less.
- When an abstract phrase has more than one possible referent, pin it in place with a parenthetical rather than making the reader scroll back.
- Introduce a new example by saying how it differs from the last one and why another is needed.
- Keep detail out of an introduction when it does not bear on what follows.
- Do not front-load a number or a specific fact that the payoff paragraph needs.



## Headings

- Name the question the section answers or the object it covers.
- Do not write a heading that states the section's conclusion. The reader should not know the payoff from the heading.
- Do not pack two elements into one heading with a dash or a colon separator.
- Question form or noun phrase, whichever fits the surrounding tone.

## Honesty with the reader

- When an example looks convenient, say so and give a short reason it is realistic. Ground that reason in something the reader has seen, not in your own assertion that it is common.
- Do not write unverified claims in the same confident register as verified ones.
- Where evidence is thin, say it is thin.

## Commit messages and release notes

This section applies to commits, PR descriptions, and release notes. The rest of the document still applies; these are the additional failures specific to the form.

- Say what changed, not that it was comprehensive. "Comprehensive test coverage", "robust error handling", and "full refactor" describe effort, not the diff.
- No emoji, no marketing adjectives, no agent attribution trailers beyond whatever your project's convention requires.
- No trailing justification paragraph explaining why the change is good. The diff and the issue carry that.
- Do not enumerate every test you added. Name the behavior now covered.
- Do not restate the file list. The diff already lists it.
- No unquantified performance claims. Give the number or drop the claim.
- Past tense for what the commit does to the codebase, matching the project's existing log.



## Have a target voice

A prohibition list alone produces prose that has avoided the banned patterns and nothing more. Without a positive target, the corrected text settles into a new uniformity.

- When samples of the author's earlier writing are available, read them before editing. Take vocabulary, sentence length, and the places they commit from those.
- With no samples, fix the intended reading experience in one sentence before editing ("the way you would explain this to a colleague at a whiteboard").
- Track what the author changes back after your edit. Those reversions are the most reliable signal of their actual voice.

## Mixed-language documents

For Japanese passages, a Japanese README, or Japanese commit messages, apply `japanese-writing` instead. English terms embedded in Japanese sentences belong to that skill, not this one.
