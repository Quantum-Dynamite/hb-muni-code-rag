# Decisions

Each entry: what we chose, what else we considered, and why.

## Source: the Word export, not the PDF and not the website

- **Chose:** the enCodePlus "Export MSWord" file for the whole code.
- **Considered:** the PDF export; reading the website page by page.
- **Why:** Word keeps the structure. Titles, chapters and sections are real
  heading levels (1,856 sections at heading level 4), so splitting the code
  is reliable. A PDF loses that and mixes in page headers and page numbers.
  The site's robots.txt asks automated tools not to crawl `/regs/`, so we
  take the one export file instead of crawling.
- **Links back:** every section has a page at
  `doc-viewer.aspx?secid=N`. The table-of-contents page lists all of them,
  which gives us the section-number-to-link map.

## Size and cost

- About 435,000 words, roughly 590,000 tokens. Embedding the whole code
  costs about $0.10 on Google.
- So the embedding provider doesn't matter for cost. We use Google to keep
  one bill.

## Models: Google throughout

- **Embeddings:** `gemini-embedding-001` on Vertex AI.
- **Answers:** Gemini 4 Hydrogen at low thinking while building. Once the
  test questions exist, we run them on Hydrogen, Neon and possibly Carbon
  and choose for the public version from the results.
- **Why:** keeps everything on Google Cloud, in one bill. The
  model is a setting, so changing it doesn't mean changing code.
- **Later test:** Voyage `voyage-law-2`, a legal embedding model, as a
  side-by-side comparison.

## Language: Python

- **Why:** the best tools for reading Word files and for search and
  evaluation are in Python, and Google Cloud Functions run Python. `uv`
  manages the Python version and packages so setup is one command.

## What goes in the search index

- **Leave out at first:** the ordinance history list at the end of the file.
  It answers "when did this change", not "what does the code say".
- **Repealed sections:** kept, marked as repealed, and left out of answers
  by default.
- **Tables (40) and images (10):** tables are kept as text so rows stay
  readable. Images are left out for now.

## Splitting into sections (Step 2)

- **One record per section** in `data/processed/sections.jsonl`, with:
  number, heading, Title, chapter, status, text, ordinance history,
  effective date, link and word count.
- **Subsection labels rebuilt.** Labels like "A.", "1." and "a." aren't in
  the Word text; Word draws them from its numbering settings. About 8,700
  paragraphs depend on this. Without the labels, an answer couldn't cite
  "17.46.010(A)(2)", which professionals need. We rebuild them from the same
  settings Word uses.
- **History and dates in their own fields.** The "(Ord. …)" lines and
  "Effective on:" dates come out of the text. They don't help search
  match a question, but they can answer "when did this change." About 1,290
  older sections have neither; that's how the source is, not a parsing error.
- **Status instead of deleting.** Each section is `in_force`, `repealed` or
  `reserved` (placeholders like "Reserved." and "For future use."). Only
  in-force sections go into search, but we keep the rest so a question about
  a repealed rule can get "that section was repealed."
- **Tables kept as text rows** ("Use | P/U | See Section"), inside the
  section they belong to.
- **Fixed one source error:** 17.29.020 (Public Facility Zone permitted
  uses) is styled as a chapter heading in the Word file. Read literally, its
  permitted-uses table would be lost. The splitter treats any chapter heading
  that starts with a section number as a section.
- **Result:** 1,857 sections; 1,834 in force, 17 repealed, 6 reserved.
  `scripts/check_sections.py` reports no problems.

## Links to enCodePlus

- **Source:** the site's table of contents, read once in a browser and saved
  to `data/raw/toc-links.txt` (section number = page id). A scripted download
  was blocked, and robots.txt asks tools not to crawl, so we read the page
  the way a visitor would. Saving the page from Chrome didn't work because the
  list loads after the page opens.
- **The file is committed** because a script can't regenerate it. Its header
  has a count and checksum to catch copying mistakes. If the city reorganizes
  the code, read it again.
- **Correction (found in Step 4):** in older sections the ordinance history
  sits at the end of the last paragraph, e.g. "... may be so cited. (Ord.
  00-1199 §4 (part), 2000)". I first said ~1,290 sections "have no history,
  that's how the source is." That was wrong; the splitter only caught history
  on its own line. It now pulls trailing history off too, matching nested
  parentheses. Sections without history went from 1,290 to 119. About 30
  history notes in the middle of sections (after a single amended
  subsection) are left in the text on purpose.
- **Exact match:** the Word file and the site list the same 1,857 section
  numbers, and the site's 14 "[Repealed]" marks all agree with ours. (The
  1,845 from my first look skipped entries that start with "[Repealed]".)
- **Two sections span two pages** on the site (3.14.010 and 17.40.240, the
  second page labeled "Continued."). We link to the first.
- **Each record has three links:** section, chapter and Title, so an answer
  can point to the exact section and also let people read around it.
- **Spot check:** 17.46.010's link opens the right page, and the site shows
  the same "A.", "1." labels we rebuilt, which confirms the numbering logic.
- **Carried to Step 3:** 24 sections are over ~1,500 words, more than the
  embedding model reads at once. The largest are definitions lists
  (17.04.040 at 6,178 words) and adopted building-code amendments (8.04.040
  at 7,834). They'll be split into smaller pieces that keep the section
  number.

## Google Cloud setup (Step 3)

- **Its own Google Cloud project**, so its costs show up separately and the
  website's own hosting project is untouched.
- **Budget alert:** $25/month, emails at 50%, 90% and 100%. An alert only
  notifies; the public search will also get a per-user and daily question cap.
- **No key files.** Scripts use the developer's own gcloud login, with the
  project set as its quota project.

## Pieces to embed ("chunks")

- **Sections up to 800 words are one piece.** That covers 1,752 of 1,834
  in-force sections; the median is 93 words, already specific.
- **82 longer sections are split into ~450-word pieces** (352 pieces), cut
  between paragraphs and preferably before a top-level subsection ("B."). A
  6,000-word definitions section as one embedding would be a blur of 50
  unrelated terms and match nothing well.
- **Each piece starts with a header** naming the section, chapter and Title,
  so a piece from the middle of a long section still says what it's from.
- **Result:** 2,104 pieces, largest 818 words (~1,100 tokens, under the
  model's 2,048-token limit).

## Embeddings

- **`gemini-embedding-001` at 768 dimensions** instead of the default 3,072:
  4× smaller index, little loss in quality. Testing 3,072 in Step 6 costs
  ~$0.10.
- **Documents and questions use different task types** (`RETRIEVAL_DOCUMENT`
  and `RETRIEVAL_QUERY`), so a question lands near the text that answers it.
- **Cache by text fingerprint.** A stopped run picks up where it left off,
  and after a code update only changed pieces are embedded again.
- **Actual run:** 2,104 pieces, ~582,000 tokens, 55 seconds, about $0.09.
  No rate limiting at 20 pieces per request.
- **Storage:** a 2,104 × 768 matrix in `index.npz` (~6 MB). Search is one
  matrix multiplication; no vector database needed at this size.

## First test searches (meaning only)

Seven questions, top results:

| Question | Top result | Verdict |
|---|---|---|
| can I rent out my house on Airbnb | 5.84.020 Short-term rentals generally | Right, but see below |
| how tall can my fence be | 17.46.130 Walls, fences and hedges | Right |
| can I bring my dog to the beach | 12.20.050 Animals (Beach and Strand) | Right |
| what time do construction workers have to stop making noise | 8.24.050 Construction (Noise Control) | Right |
| do I need a permit to cut down a tree | 12.36.060 Permit requirement for tree removal | Right |
| minimum front yard setback in the R-1 zone | 17.08.030 R-1 Development standards | Right |
| is smoking allowed on the pier | 8.40.020 Prohibition of smoking in public places | Right, with noise |

Lessons carried to Step 4:
- **Near-duplicates crowd the list.** Each residential zone has its own
  "Short term rentals prohibited" section, so the Airbnb results fill up
  with copies and push out 5.84.030 (coastal zone), which also matters.
- **Exact words are lost sometimes.** For smoking on the pier, two results
  are pier sections about fish stalls and bait, not smoking. Keyword search
  would weight the word "smoking" and fix this.
- **Scores are close together (0.64–0.77)** and only mean something
  relative to each other. A fixed cutoff like "ignore below 0.7" won't work;
  Step 6 will measure where good answers actually fall.

## Hybrid search (Step 4)

- **Keyword search: BM25**, written out in `scripts/retrieval.py` (about 30
  lines) rather than a library, so the formula is visible and the word
  splitting can be tailored to the code.
- **Code-aware word splitting.** Section numbers (17.46.010) and zone names
  (R-1, R-2A) stay whole; hyphenated terms are indexed whole and as parts, so
  "short-term" matches "short term". Words are stemmed with the standard
  Snowball English stemmer ("smoking", "smoked" and "smoke" all match). The
  first plural-only version missed "smoking" vs "smoke".
- **Merging: Reciprocal Rank Fusion**, k=60. Ranks, not raw scores, because
  the two searches score on different scales. Each search is collapsed to one
  entry per section first, so a long section split into 12 pieces doesn't
  get 12 votes.
- **Named-section lookup.** If a question contains a real section number, that
  section goes first. Meaning search doesn't understand "17.46.130" at all,
  and keyword search ranks the sections that cite it above the section itself.

### What the comparison showed

Rank of the section(s) a correct answer needs, within the top 10
(- = not in the top 10):

| Question | Semantic | Keyword | Hybrid (equal) | Hybrid (keyword 0.5) |
|---|---|---|---|---|
| can I rent out my house on Airbnb | 1, 10 | -, - | 2, - | 1, - |
| how tall can my fence be | 1 | 2 | 1 | 1 |
| can I bring my dog to the beach | 1 | 1 | 1 | 1 |
| construction noise hours | 1 | 8 | 2 | 2 |
| permit to cut down a tree | 1 | 6 | 2 | 2 |
| R-1 front yard setback | 1 | 1 | 1 | 1 |
| smoking on the pier | 3, 5 | 2, 5 | 2, 3 | 2, 3 |

- **For everyday questions, meaning search alone is as good or better.**
  Keyword search fails when people don't use the code's words: "Airbnb",
  "house", "cut down" don't appear in the relevant sections, so BM25 matches
  unrelated sections and drags the hybrid down a place.
- **Keyword search earns its place on code terms:** a typed section number
  (meaning search misses 17.46.130 entirely), and "smoking on the pier",
  where hybrid lifts both smoking sections into the top 3.
- **Every needed section is in the hybrid top 3, except 5.84.030 (coastal
  short-term rentals).** In a RAG system that's what matters most: the
  answering model reads the top ~8–10 sections, so being #2 instead of #1
  costs little, while being missing means a wrong answer.
- **Not decided yet:** the keyword weight (1.0 vs 0.5) and whether to add a
  re-ranker. Tuning on 7 questions would be fitting the test to the answer;
  Step 6 decides with the full test set.
- **Known gaps for Step 5:** the fish-stall section ("smoked fish", "pier")
  stays near the top for the smoking question, and the coastal-zone
  short-term-rental rule is missed. The answering model can ignore the first;
  the second needs a fix, such as asking which zone the property is in or
  pulling in related sections.

## Answers (Step 5)

- **Model: `gemini-4-hydrogen`, thinking "low", temperature 0.** All three
  Gemini 4 models respond in this project, but only through the `global`
  endpoint (us-central1 returns 404). Embeddings stay on us-central1.
- **What the model reads:** the top 8 hybrid results, plus up to 6 related
  sections, capped at 14:
  - **sections the top 5 cite by number** ("see Section 17.46.210"), and
  - **the next section in the chapter for the top 3.** This fixed the gap
    from Step 4: 5.84.020 bans short-term rentals "except within the Coastal
    Zone" without citing a number, and the coastal rule is the next section,
    5.84.030. The Airbnb answer now covers both.
  - Sections over 1,500 words are sent as matched pieces only.
- **Instructions:** answer only from the sections; cite every statement as
  [17.46.130(B)]; plain answer first, then specifics; when the answer depends
  on an unstated fact (zone, Coastal Zone, lot type, private vs public
  property), explain how it differs and ask one follow-up question; say so
  when the code doesn't address it.
- **Structured reply** (JSON with a fixed shape): status (`answered`,
  `partial`, `not_in_code`), answer, follow-up, and citations with an exact
  quote each.
- **Citation check on every answer:** every cited section must be one we
  sent, and every quote must appear word for word in that section ("..." is
  allowed for omissions, with the pieces in order). A made-up quote fails.
  The first run flagged every quote because the model shortened them with
  "..."; the check now handles that, and a fabricated test quote still fails.
- **Links come from our data, never from the model**, so the model can't
  produce a broken or invented link.

### Results on 11 questions

Full answers are in [step5-sample-answers.md](step5-sample-answers.md).

- **All 11 passed the citation check.**
- **Airbnb:** explains the citywide ban, the Coastal Zone exception and its
  three requirements (registration, business license, 14% occupancy tax),
  and the zones where short-term rentals are banned anyway, then asks for the
  zone and rental length.
- **Fence:** 42 inches anywhere, 6 feet behind the front yard, permit at 42
  inches or more, plus corner-lot, open-space-zone and right-of-way limits
  from four different chapters.
- **Smoking on the pier:** correct, by combining the ban in public places
  (8.40.020) with the definition that includes piers (8.40.010). The
  fish-stall section that kept ranking high in search was ignored.
- **Section lookup ("what does 17.46.130 say"):** a full summary by subsection.
- **Not in the code (best restaurant):** `not_in_code`, no invented answer.
- **Tree permit:** answers for parkway trees and says plainly that the
  provided sections don't cover private property, then asks where the tree is.
- **Checked by hand:** the dog answer's claim that dogs on the Strand must be
  leashed is right (6.08.020 lists the Strand). One thing a professional
  would notice: 12.20.050 bans animals on the beach "under any
  circumstances", while 6.08.020 has a service-dog exception; the answer
  gives the exception without noting the conflict.

### Cost

- **$0.011 to $0.034 per answer, average about $0.02** (3,000–14,000 tokens
  in; 500–2,200 out, including thinking). My Step 1 estimate of $0.013
  assumed less context. At 1,000 questions a month that's about $20 on
  Hydrogen, or about $40 on Neon.
- Ways to cut it if needed: fewer related sections, shorter answers, or
  medium thinking only for `partial` questions. Step 6 measures whether the
  extra context actually improves answers before trimming.

### Gaps for Step 6

- "How tall can I build my house" covers R-1 and R-3 but not R-1A or R-2
  before asking for the zone. Broad questions may need more sections.
- Answers sometimes run past the 250-word target (the fence answer has four
  chapters' worth of rules). That may be right for professionals.
- Conflicting sections should be flagged, not merged (the service-dog case).

## Test set (Step 6)

- **40 questions** in `data/eval/questions.jsonl`: 16 resident, 19
  professional, 2 section lookups, 3 not in the code. Each has its correct
  section(s) and the facts a right answer must state, taken from reading the
  section text.
- **Caveat: I wrote these questions,** after browsing section headings to
  find topics. That probably favors search, since many questions sit close to
  a heading. Ten or more real questions from residents and professionals,
  with sections looked up by hand, would make the scores more trustworthy.

## Search scores

37 questions with known sections (`scripts/eval_search.py`):

| Method | hit@1 | hit@5 | all@10 | MRR |
|---|---|---|---|---|
| Meaning (semantic) | 0.78 | 1.00 | 1.00 | 0.87 |
| **Meaning + named-section lookup** | **0.81** | **1.00** | **1.00** | **0.89** |
| Keyword (BM25) | 0.54 | 0.78 | 0.89 | 0.67 |
| Hybrid, keyword weight 1.0 | 0.68 | 0.95 | 0.95 | 0.79 |
| Hybrid, keyword weight 0.5 | 0.70 | 0.97 | 0.95 | 0.81 |
| Hybrid, keyword weight 0.3 | 0.76 | 0.97 | 0.97 | 0.86 |

hit@1: correct section ranked first. hit@5: a correct section in the top 5.
all@10: every needed section in the top 10. MRR: 1 for first place, 1/2 for
second, and so on, averaged.

- **Decision: meaning search plus named-section lookup** (`SEARCH_MODE =
  "semantic_plus"`), not the hybrid. On this test set every hybrid setting
  scored below meaning search alone, and the more weight keyword search got,
  the worse it did.
- **Why the hybrid lost:** when keyword search returns junk, rank fusion
  still gives that junk votes and pushes good results down. "Can our
  restaurant use styrofoam takeout containers": the code says
  "polystyrene", never "styrofoam". Meaning search ranks the right section
  (8.64.030) #2; keyword search doesn't have it in its top 30; the hybrid
  drops it to #10, outside what the answering model reads.
- **Keyword search's one real win, typed section numbers,** is covered by the
  named-section rule (meaning search ranks 17.46.140 above 17.46.130 for
  "17.46.130").
- **This differs from the course's general advice** to combine both. Hybrid
  usually wins on large, varied collections where exact identifiers matter
  (product codes, names). Here the collection is small and consistent, and
  people ask in everyday words. The BM25 code stays in `retrieval.py` and can
  be switched back on with one setting if real questions show a need.
- **What the model reads covers every needed section for 37 of 37
  questions** (search top 8 + cited and neighboring sections).

## Outside comparison: enCodePlus search and Google AI

Run in Chrome on 2026-12-03. Details per question are in
`data/eval/outside_comparison.csv`.

### enCodePlus search (finding the section)

- **Full-sentence questions return nothing.** It's keyword search that
  requires every word: "can I rent out my house on Airbnb" gets zero
  results. So each question was searched with its own key words, as a person
  would type them ("fence height", "styrofoam", "R-1 front yard setback"),
  without translating into code terms.

| Search | hit@1 | hit@5 | in top 10 | MRR |
|---|---|---|---|---|
| enCodePlus (keywords) | 0.54 | 0.70 | 0.73 | 0.61 |
| Ours (meaning + named lookup, full question) | 0.81 | 1.00 | 1.00 | 0.89 |

- **enCodePlus misses when people's words differ from the code's:**
  Airbnb, beer (code: alcoholic beverage), van (vehicle), cell tower
  (wireless communications facility), styrofoam (polystyrene), construction
  noise, smoking pier, drone (finds the chapter, not the permit section).
- **It also missed "R-2 lot coverage" and "R-3 height"**, probably because of
  how it handles the hyphen in zone names.
- **It does well on exact terms and section numbers:** 20 of 37 had the
  right section first.

### Google AI Overview (answering)

Graded by hand against the same expected facts, reading the first ~900
characters of each overview.

| | Right | Partial | Wrong | Cites enCodePlus |
|---|---|---|---|---|
| Google AI Overview (37 code questions) | 30 | 7 | 0 | 23 |

- **Google is a strong baseline.** No answer contradicted the code on an
  expected fact, and it handles everyday wording well (styrofoam ->
  polystyrene, Airbnb -> short-term rental). It often cites enCodePlus directly.
- **Where it falls short of a code tool:**
  - **Softened rules:** surfers are "advised" to stay 100 feet from the pier;
    the code makes it unlawful.
  - **Wrong authority:** for volleyball court reservations it points to LA
    County permits and misses the city-reserved courts by the pier.
  - **Misleading caveats:** the R-1 setback answer says small lots may differ;
    the small-lot section doesn't change setbacks.
  - **Mixed sources:** Zoneomics, Reddit, real-estate blogs and Facebook
    posts sit next to the code, and readers can't tell which is which.
  - **Details off:** on fences on retaining walls, it says 42 inches in all
    cases; the code allows the normal height on cut walls.
- **Where Google does more:** it adds context from outside the code, like a
  2026 court ruling on short-term rentals, fees, phone numbers and where to
  apply. Some of that is useful; none of it can be checked against the code.
- **Not-in-code questions:** Google answers them (restaurants, minimum wage,
  the mayor), which is right for a general search engine. Ours says the code
  doesn't address them, which is right for a code tool.
- **Caveat:** some "partial" grades may be because only the first ~900
  characters were read, so the 30/37 is a floor for Google.

### What this means

The honest pitch isn't "Google gets it wrong." It's: **every statement is
from the current Hermosa code, cited to the subsection and checked word for
word, with nothing from blogs or other cities mixed in, and it says so when
the code doesn't cover something.** Our search finds the right section where
enCodePlus's keyword search can't, and our answers match Google on easy
questions while being stricter on the rules themselves.

## Audience and launch

- Built for local professionals and residents. Answers start with a plain
  summary, followed by section citations and quoted text.
- Development starts with Title 17 (Zoning). The site goes public only once
  the whole code is indexed.

## Web API (Step 7)

The answering code is unchanged; `scripts/server.py` wraps `answer()` in a
small web API (FastAPI) that the Quantum Dynamite site will call.

- **Hosting: Cloud Run in the same project as the search**, not the
  website's Firebase project. Costs, the $25 budget alert and Vertex
  permissions stay in one place. The catch: Firebase Hosting can only send
  `/api/...` to a Cloud Run service in its own project, so the page calls
  the API on its own address instead, which needs CORS (next point).
- **CORS:** browsers only let a page call an API on another domain if the
  API lists that page. Allowed: the website's own address (set in
  ALLOWED_ORIGINS) and localhost:4321 for local development. Others are
  refused (tested).
- **Limits, to cap the bill:** 50 answers a day for everyone together (about
  $0.75 a day at most, $23 a month, under the budget alert) and 15 a day per
  visitor. Both are in `settings.py`. A question counts when it's accepted,
  even if Google then fails; simpler, and the caps are what protect the bill.
- **Counts live in Firestore** on Cloud Run (one document per day), because
  Cloud Run can restart the server or run several copies, and counts in
  memory would reset or split. On a local computer they're kept in memory.
- **Visitors are counted by a hash of IP address + date**, never the
  address. The last X-Forwarded-For entry is used because Cloud Run adds the
  real address at the end; earlier entries can be faked by the visitor.
- **Shorter retries:** the scripts retry for minutes when Gemini is busy;
  the server tries 3 times (about 15 seconds) and then says "busy, try again".
- **Logging:** each question, its status, the sections used, time and cost
  go to Cloud Logging, to learn what people ask and find gaps. No IP
  addresses. The page should say questions are kept.
- **Input:** 3 to 500 characters.
- **Not yet:** bot protection (e.g. Cloudflare Turnstile) beyond the limits.
  Worth adding if the daily cap starts filling up from scripts.

### Deployed

- Live on Cloud Run (us-central1), running as its own service account with
  only two roles: call Gemini (aiplatform.user) and use Firestore (datastore.user).
- First live answer: 7.9 seconds, $0.014, counted in Firestore
  (usage/2026-12-04) and logged in Cloud Logging. Health check: 0.25 s.
- Two setup snags, both now in docs/deploy.md: the build account in new
  projects has no permissions (gave it run.builder and
  serviceUsageConsumer), and an organization policy (domain restricted
  sharing) blocks "allUsers", so public access uses `--no-invoker-iam-check` on
  this one service instead of changing the organization policy.

## Choosing the answer model (Step 6)

All 40 test questions answered by each Gemini 4 model through the full
pipeline, graded by gemini-4-carbon against the expected facts
(`scripts/eval_answers.py`, results in `data/eval/results/`).

| | Hydrogen | Neon | Carbon |
|---|---|---|---|
| Expected facts stated | 98% | 98% | 98% |
| Answers with every fact | 97% | 97% | 97% |
| Answers with a wrong fact | 0% | 0% | 0% |
| Citation check passed | 100% | 100% | 95% |
| Cites a correct section | 100% | 100% | 100% |
| "Not in the code" handled right | 100% | 100% | 100% |
| Median seconds per answer | 10.5 | 44 | 67 |
| Cost per answer | $0.018 | $0.044 | $0.043 |

- **Decision: keep Hydrogen.** The bigger models were no more accurate on
  this test set, cost about 2.5 times as much, and were 4 to 6 times
  slower. Average times are inflated by Google's busy-capacity waits, so
  medians are shown.
- **Carbon failed the citation check twice** (r11, r14): it joined pieces
  of a section with "..." out of order. The check caught both, which is
  what it is for, and the page shows a warning when it happens.
- **The one miss all three share:** r12 (e-bikes on the Strand) leaves out
  the 8 mph limit. It's in 12.20.230, which was sent; the models answered
  the yes/no and skipped the limit. A prompt line asking for speed and
  size limits that apply could fix it; not worth tuning to one question.
- **Caveats:** the grader is a Gemini model grading Gemini models, and I
  wrote both the questions and the expected facts. The test set mostly has
  one clear answer per question; harder, multi-section questions may
  separate the models more. Adding real questions from the public logs is
  the best next check.
- Running all three plus grading cost about $5.50.

## Questions with several parts (December 4, 2026)

An outside test asked how many parking spaces a new R-1 house needs and
what size they must be. The answer covered the count and said it didn't
have 17.44.130, where the stall sizes are. Rather than fix that one
question, I added 8 harder test questions (7 with several parts, 1 that
depends on a cross-reference; m01-m07, x01) and found two gaps that both
drop the second half of a question:

- **References to sections that rank just below the cut.** Only the top 10
  sections, and references from the top 3, were sent. Now references are
  followed from all top 10, but only to sections that also rank in the top
  50 for the question, so two signals have to agree. (Following every
  reference would pull in sections like day care rules from a list of
  permitted uses.)
- **Long sections sent as one piece.** Sections over 1,500 words are sent
  as their matching pieces, but the search kept only the best piece per
  section, so 12.16.090 (sidewalk dining) sent the permit and insurance
  rules and not the 5-foot clear walkway. Now every piece ranked in the
  top 30 of all 2,096 is sent. A vaguely worded version of the question
  put the walkway pieces at 11 and 19, so 15 would have been too tight.

- Needed sections found, 45 answerable questions: 44 with the old search
  (missed the m01 stall sizes), 45 with the new one.
- Answers graded, all 48: with only the reference fix, 46 fully right and
  one wrong (m06 said the code gives no walkway width); with both fixes,
  47 fully right and none wrong. The original 40 scored the same as
  before the change.
- Code sent per answer rose from about 3,460 to 4,450 words on average,
  and cost from $0.018 to $0.022.

The remaining miss is still r12 (the 8 mph Strand limit). 17.44.020(E)
refers ADU parking to 17.21.070(F), but the rules are in (G); x01 checks
the answer finds (G) anyway, and it does.
