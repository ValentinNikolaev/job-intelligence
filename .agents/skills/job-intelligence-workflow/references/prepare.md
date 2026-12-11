# Prepare one to 10 application packages

## Conditional letter generation

Default scope: CV, application analysis and interview preparation. Inspect the apply
route before assigning letter work. Generate a letter only for a required form field;
for an email-only application, always draft the email in the company's evidenced
language. Skip optional fields. Required letters use a separate `--document cover-letter`
pass, reusing the final CV and research. Finish it before reporting the package ready.
Both channels require current voice, `write-cover-letter`, local `humanizer`,
`ai-detector`, and a separate naturalness rating of at least 90/100 from each of
three independent reviewers. The letter author cannot review or approve it.
Use one Quick council with three distinct reviewers and an anonymized peer review
by one of them; reuse these advisors after substantive edits. Every final paragraph
and employer-flow rule needs an exact-text review. Unresolved objections block delivery
regardless of score; retain the lowest independent rating. Preserve unselected artifacts.
The mandatory receipt schema and rubric are in `docs/application-review-contract.md`,
section "Conditional letter generation and delivery gate". Missing external feedback
required by the installed detector skill stays incomplete; never fabricate a score.



The default scope is the three-document package (CV, analysis and interview preparation). If the user explicitly asks
for exactly one document, set `<document>` to `cv`, `cover-letter`, `analysis`, or
`interview-preparation`, run only the required evidence/drafting roles, and pass
`--document <document>` to pending, validation, and publication. Preserve existing
unselected artifacts. Never infer partial scope from casual emphasis; without an
explicit single-document request, use the full-package flow below.

1. Read `prompts/job-intelligence-workflow.md` and `config/codex-workflows.yaml`.
   Confirm the task uses workflow `prepare`, the selected model profile, and that the
   explicit selection does not exceed `prepare_batch_size` (hard maximum: 10).
2. Require one to 10 vacancy IDs or registry directories explicitly named in the chat
   request. Preserve that sealed selection. Do not run `pending prepare all`, query an
   automatic preparation queue, or add another vacancy based on score or similarity.
3. Run `python run.py prepare-preflight <selector-1> [<selector-2> ...] --workflow
   prepare --model-profile <selected-profile> [--document <document>]` before reading
   vacancy evidence or assigning editorial work. The MongoDB snapshot it creates lives
   only under `.codex-work/vacancy-snapshots/`; never use a shared-checkout metadata
   file as a fallback. Stop the selected batch on its first reported hard rejection,
   stale/missing match, missing canonical metadata, or adapter error.
4. Verify the complete selection with
   `python run.py pending prepare <selector-1> [<selector-2> ...] --workflow prepare --model-profile <selected-profile> [--document <document>]`.
   The command prints only vacancies that are analyzed, fresh, score-eligible, and not
   already current. Match freshness uses the current candidate, vacancy, and prompt
   versions. The match must originate from an approved `analyze` profile, which may
   differ from the preparation profile. Preserve both provenance labels. If the match
   is missing or stale because the vacancy, candidate, or match prompt changed, run a
   genuine analysis in an allowed `analyze` task and rerun preflight and pending. Do not
   relabel an existing judgment. Do not draft a vacancy that remains absent; report the
   actual eligibility or freshness reason.
   When the candidate explicitly requests a CV-only refresh for a named vacancy
   whose existing application already has a CV, a current approved-profile
   `possible_match` below the normal score threshold may be refreshed with
   `--document cv --allow-low-score-cv-refresh` on both `pending prepare` and
   `prepare`. State the score and material gaps to the candidate. This narrow
   override does not admit a `not_match`, hard rejection, new application, other
   document, or automatic preparation selection.
5. Process each printed vacancy independently. For the current vacancy, read its
   `meta.yaml`, `job.md`, optional `company.md`, the configured candidate sources, and
   `prompts/vacancy-application.md`. Do not read non-selected vacancies, compare selected
   vacancies, or carry company research, requirements, keywords, or wording from one
   package into another.
   Consult relevant experience inventories in the configured candidate directory during
   evidence review to discover work that may fit the vacancy. Keep delivered work,
   proposals, duties, and unconfirmed figures separate. An inventory note is not
   a verified achievement; anchor every CV claim in a reviewed evidence-bank entry
   backed by direct candidate source or a later candidate confirmation.
6. For a full package, create `.codex-work/application/<vacancy-directory>/parts/`, then run Wave 1 with
   three independent roles in parallel when subagent slots are available. Route only
   the minimum inputs below and assign exactly one handoff file:
   - research: read this vacancy's `meta.yaml`, `job.md`, optional `company.md`, and only
     the minimal candidate motivation hooks needed for fit; do not read the full source
     CV. Verify company identity, role context, and one motivation point within the
     research budget, then write only `parts/research.md`, at least 100 words, with
     Fact, Inference, Unknown labels and at least one direct URL;
   - CV/evidence: read this vacancy and the configured candidate sources, perform no web
     research, and write only `parts/evidence-map.md`, at least 450 words. Include a
     requirement-to-evidence matrix and a complete proposed CV with Summary, Skills,
     Experience, Education, Languages, supported headline, and evidence-backed bullets;
   - requirements/risks: read this vacancy and configured candidate evidence, extract
     explicit and inferred requirements, gaps, ATS terms, recruiter risks, and likely
     interview probes, then write only `parts/requirements-risks.md`, at least 250
     words, separately covering explicit/inferred requirements, gaps, ATS terms,
     recruiter risks, and interview probes.
   Wave 1 roles must not publish, run deterministic project commands, or write `cv.md`,
   `cover-letter.md`, `analysis.md`, or `interview-preparation.md`.
   For `--document cv`, run only CV/evidence plus the main CV synthesis. For another
   single document, run only its necessary evidence/research handoffs and its owning
   final role; reuse an existing current CV only when that document depends on it.
7. The final CV must contain Summary, Skills, Experience, Education, and Languages;
   12–18 evidence-backed hard skills; the candidate's real LinkedIn and GitHub URLs;
   and at least 10 evidence-backed Experience bullets (six in compact format). Its
   Summary must be one employer-facing paragraph of 50–110 words that opens with the
   candidate's professional identity. Strip all evidence IDs, source/verification
   commentary, confirmation notes, placeholders, and drafting language from the final
   CV; keep those only in handoffs, `claims.yaml`, and `quality.yaml`. Never duplicate
   or lightly paraphrase an Experience bullet to meet a count or word minimum.
   Apply the mandatory **recent-experience editorial gate** before the CV is final:
   - Use the preparation career scope in `config/application-profile.yaml` as the CV boundary. Exclude employers outside its configured start and recency limits. Never mention excluded employers in any CV section,
     including Summary or Skills. Preserve every employer within this approved window in one
     Experience section, with consistent H3 employer/role/date headings and source-backed dates.
     Older permitted roles may have a dated heading with an empty body. Keep reverse chronology,
     overlaps and supported uncertainty; never invent continuity. This rule supersedes the former
     full-career coverage requirement. Preserve the approved section structure during revisions.
     Never add Additional or Earlier Experience. Use literal, entity-free headings and flat
     unordered Experience lists with one consistent marker; keep blank lines between items. Review
     exported list indentation and markers on every page. Record permitted employers, dates and
     sources in `cv_audit.role_coverage`, and excluded employers as internal scope decisions;
   - give every detailed role at least two distinct, source-backed outcome or decision
     bullets, and each role ending within the last five years at least three. Re-read
     the candidate source when a role falls short; preserve its dated employer/role
     entry in the same Experience section when detailed bullets are
     unnecessary, or ask a focused question when distinct facts remain unavailable.
     Older date-only entries use the same H3 role headings with no body; do not add
     a separate Additional or Earlier Experience section. Never divide one result into multiple bullets to pass this count;
   - order displayed roles by their actual end dates, newest first, including when
     part-time work overlaps another role. State overlapping engagements clearly;
   - treat roles ending within the last five years as the primary employer-facing
     narrative; give each such role at least four distinct, evidence-backed bullets
     when the candidate source supports them, and explain any shortfall to the user
     instead of compensating with older experience;
   - ensure those recent roles contain at least 60% of all Experience bullets;
   - keep roles ending more than five years ago compact. For a Senior or Tech Lead
     CV, aim for three distinct, non-duplicative bullets for each detailed role
      within the configured career window when the sources support them. A role with only one
     or two bullets needs a source review and a deliberate editorial decision; do
     not publish that shape by default or invent another achievement to fill it;
   - count bullets by role and read the finished Experience section as a hiring
     manager would. Reject a draft where a recent role has a single generic bullet,
     or where older roles carry the substantive detail that should describe recent
     work. Do this editorial review even when deterministic validation succeeds.
   Before compressing each detailed role, apply `responsibility_scope_review` from
   `config/cv-editorial-knowledge.yaml` in the existing CV/evidence pass. Map the
   supported boundaries in `parts/evidence-map.md`: involvement in problem and scope
   definition, independent decisions versus influence or participation, responsibility
   after merge, and consequences. Mark unknowns explicitly; ask a focused clarification
   when material rather than inventing authority or outcomes. After shortening, ensure
   the strongest vacancy-relevant bullets preserve the supported level of responsibility;
   do not force the whole chain into every bullet. Explain the retained boundaries in
   the existing `cv_audit.bullet_decisions` fields. The final editor checks this in the
   existing editorial pass. Cross-stack delivery alone never establishes product
   decision-making or a Product Engineer title.
   For Senior or Tech Lead positioning, also apply the **impact and judgment gate**:
   - lead each Experience bullet with a supported result or consequential change;
     name the candidate's contribution, the system or people affected, and the
     outcome. Use scale or a numeric result only when the source supports it;
     otherwise state the concrete operational or delivery consequence;
   - rank the bullets within each role before finalizing: lead with the strongest
     vacancy-relevant outcome and scope, then architecture judgment, operational
     reliability or security, and cross-team influence as evidence permits. A
     technology implementation or duty should never displace a stronger result;
     record the reason for the chosen order in the CV audit;
   - consult `config/cv-editorial-knowledge.yaml` for approved outcome shapes and
     rejected internal-detail patterns. For each final Experience bullet record
     `weight`, `signal_type`, `ordering_rationale`, and `verdict: approve` in
     `cv_audit.bullet_decisions`; add a positive versioned
     `cv_audit.editorial_review` with the actual editor identity. The guidance
     never supplies facts and is no reason to add filler;
   - prefer evidence of architecture decisions and their reason, reliability,
     observability, migrations, simplification, and cross-team influence over a
     list of technologies or planning duties. Never manufacture a trade-off,
     incident, cost saving, team reach, or learning story to satisfy this gate;
   - omit generic duties and repeated claims. If ten distinct outcome bullets
     cannot be grounded, choose `document_format: compact` when the user's
     requested format permits it, rather than padding the standard CV;
   - review every detailed role for senior-level signal: a concrete system or
     organizational consequence, ownership or judgment, and a distinct proof
     point. Reject generic planning, troubleshooting or tool-list bullets without
     a supported consequence. Never split one result into multiple bullets merely
     to satisfy the role count;
   - group Skills by domain, retain only defensible skills relevant to this
     vacancy, and check a rendered PDF against a two-page limit when PDF export
     is available. Keep the optional projects section only if it adds distinct,
     source-backed depth within that limit.
   - keep technologies and delivered results attributed to the employer and
     contribution supported by configured candidate sources and reviewed career
     clarifications. A skills list alone never establishes a delivered result.
   Before finalizing, surface any additional relevant numbers found in candidate
   sources that have not been candidate-confirmed. Ask the candidate to select
   which figures they can substantiate and how they were measured. If the
   candidate says a question is unclear, explain the metric, scope, personal
   contribution, and measurement source in a focused follow-up; do not treat
   the request for clarification as a rejection. Keep genuinely unanswered or
   uncertain numbers out of the CV; an unattended scheduled task
   records the question and proceeds with supported qualitative outcomes.
8. The research role must use the vacancy posting plus at most two primary company
   sources in one pass. Exceed that budget only for a critical unresolved eligibility
   or company-identity fact and record the reason in its handoff. After all three Wave 1
   handoffs finish, the main agent must reconcile conflicts, reject unsupported claims,
   and synthesize the final vacancy-specific `cv.md` without repeating the research.
9. Start default Wave 2 only after `cv.md` is final. Run the interview-preparation
   and application-analysis roles in parallel when slots are available, with
   exclusive ownership of one final file each. A cover-letter role runs only in
   a separate `--document cover-letter` pass after the apply route confirms a
   required form field or email-only application:
   - conditional cover letter (only for a required form field or email-only route, in a separate pass): receive this vacancy, final CV, verified `parts/research.md`, and only
     the candidate evidence required to ground the selected stories; invoke the
     highest installed version of `$write-cover-letter` in Draft mode and write only
     `cover-letter.md`. Read every current voice source configured in
     `config/application-review.yaml` before composing, in configured order. Select the
     actual channel: `cover_letter.channel: email` uses 100–180 words and three
     to four body paragraphs, with an editorial target of 100–130 body words.
     Keep two supported abilities in the internal workbench; use at most one
     brief visible example and explain relevance once. A natural purpose opening
     is allowed for email. For an attachment, standard format uses four to six
     body paragraphs (three to six in compact), two internal complementary evidence strands,
     and a company-specific hook grounded in verified research;
      normally narrate at most one short example; add a second only for a distinct
      substantive vacancy expectation and record the additional reader value;
     open with a role-specific proposition rather than the reusable "I am applying
     for" formula for attachments. Name a past employer only when its identity makes a selected
     example clearer; do not retell the CV or imply a personal result from a
     platform-wide figure;
   - interview preparation: receive this vacancy, final CV,
     `parts/requirements-risks.md`, and verified `parts/research.md`; write only
     `interview-preparation.md` without repeating company research;
   - application analysis: receive this vacancy, final CV, and all three Wave 1
     handoffs; synthesize the required audit, research, requirements, gaps, changes,
     scores, and recommendation and write only `analysis.md`.
   No role may edit another role's file. When a letter is selected, keep the
   `$write-cover-letter` workbench internal and run its claim-grounding check. If that
   skill is unavailable, stop; never substitute generic or retired inline letter logic.
10. The main agent must perform one cross-file consistency and claim-grounding pass after
   Wave 2. Resolve contradictions against candidate evidence and the final CV without
   starting another broad drafting loop. As part of that pass, read the final Summary
   as employer-facing copy and reject any evidence labels, audit commentary, gap list,
   source notes, placeholders, duplicated claims, or opening employer anecdote. If
   subagents or enough slots are unavailable,
   execute the same Wave 1 roles, main CV synthesis, and Wave 2 roles sequentially with
   the same file ownership and boundaries. Do not claim that the repository or current
   task switched models.
11. Do not let a role reread unneeded candidate sources, other handoffs, the full
   registry, or another vacancy directory. For a batch, each role still owns exactly
   one vacancy-keyed file. Agents may be
   distributed across vacancies, but no agent may combine evidence, research, handoffs,
   or final artifacts from different vacancies. Complete the three non-letter final drafts for the
   default scope, or only the explicitly selected draft, under its own
   `.codex-work/application/<vacancy-directory>/`.
12. Before validation, write `quality.yaml`, schema version 3, in the vacancy draft.
    Copy the selected vacancy row's exact `vacancy_binding` into the draft.
    Copy the exact `preparation_context_version` from this batch's preflight; a
    missing or changed value fails before publication. Never relabel old drafts.
    Record `workflow: two-wave` and final claim grounding plus cross-file
    consistency results. Only for a selected cover letter, record the skill
    name/version, completed workbench, two internal evidence strands with candidate
    sources, company-motivation fact and source URL, and letter channel (email or
    attachment). Complete the canonical employer-letter delivery check on the
    exact final text after simplifying.
    Apply `docs/application-review-contract.md` in the same passes: enrich only the
    selected evidence with exact contextual excerpts; list unknowns with `evidence
    questions`; use claims ledger schema 2 with attributed measurement records;
    record every source employer and independently reviewed scope decision in
    `cv_audit.role_coverage`; bind the final letter review to its text, mapping,
    company snapshot and current canonical voice files. Never invent a measurement
    baseline/method or turn a proposal into delivery. Reuse current verified sources.
13. After the main consistency pass, run the fast deterministic lint first:
   `python run.py lint-application <vacancy-directory> --input
   .codex-work/application/<vacancy-directory> [--document <document>]`.
   Correct every reported handoff, quote, evidence, hash, audit, or Experience-depth
   defect. Then preview the finalized CV from its ignored draft path with `python run.py
   documents preview-cv .codex-work/application/<vacancy-directory>/cv.md`. This
   uses publication's converter and DOCX options, checks extractable Experience text,
   enforces the two-page PDF budget, and renders pages under `.codex-work/previews/`.
   Inspect each rendered page yourself. A preview never touches the canonical DOCX,
   including when that file is open. A changed CV or converter option requires a new
   preview for only that vacancy.
   Finally run `python run.py validate-application <vacancy-directory> --input .codex-work/application/<vacancy-directory> [--document <document>]`.
   Do this once per selected vacancy after drafting is complete, not after each wave or
   file.
   Reuse completed vacancy research only while its posting, company sources, and
   candidate evidence inputs remain unchanged. Reuse a match only when it is fresh
   and from an approved analysis profile. Record elapsed time separately for
   analysis, editorial drafting, validation, conversion, visual review, diff review,
   and publication; use `docs/preparation-runbook.md` for the timing ledger.
   The validator checks the quality contract, required handoffs, structure, minimum word
   counts, provenance, and hashes before publication. If it fails, correct only that
   vacancy and rerun its validator.
14. After every selected draft passes, publish the verified batch once with
    `python run.py prepare <selector-1> [<selector-2> ...] --input .codex-work/application --workflow prepare --model-profile <selected-profile> [--document <document>] [--allow-low-score-cv-refresh]`.
    The deterministic publisher resolves every selector before publication and reads
    each package only from its matching vacancy-keyed draft directory. A legacy
    single-vacancy call may still pass that vacancy's draft directory directly. If DOCX
    conversion fails, correct only that deterministic issue and rerun publication.
    Current selected documents are skipped. For full scope, confirm the three Markdown files and CV DOCX, upload-friendly CV copies, and `manifest.yaml`; for single-document
    scope, confirm only that document's canonical and derived outputs plus the manifest,
    and verify other existing artifacts were unchanged. Confirm the manifest retains the
    quality contract, provenance, word counts, and hashes.
15. In the user-facing result, include a package-location entry for every successfully
    prepared vacancy. Each entry must contain the vacancy/company label, its direct
    source vacancy URL, the absolute local path to
    `registry/jobs/<vacancy-directory>/application/`, and, when the files were committed
    remotely, a stable URL to that directory pinned to the published commit SHA. If the
    posting is no longer reachable, preserve the recorded direct URL and label it as
    unavailable instead of silently omitting it. For every selected vacancy that was
    skipped or failed, say explicitly that no package was produced and give the reason.
    For an email application, include the exact reviewed subject next to the body
    and CV links. Read it from the letter's reviewed application route in the manifest.
    Do not report only a shared parent directory, catalog link, commit link, list of
    artifact filenames, or vacancy ID: the source URL and per-vacancy package directory
    links are mandatory handoff information.

## Version 3 preparation contract

All new drafts use quality schema 3 and `docs/application-quality.md`. Include the
verified evidence bank, claims ledger, sourced requirement matrix, format selection,
final CV audit and hash-bound review. Read the compact-format overrides in the
application prompt before drafting. Legacy schemas 1 and 2 stay readable with a migration
notice and does not become current v2 evidence by relabeling. Review actual exported
text and rendered pages; never mark an uninspected file visually reviewed.
