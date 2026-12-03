# Mercor Go Engineer — Interview Preparation

## Recruiter / HR Screening

The listing describes a remote contract, includes Italy, and gives $130 per hour. Clarify payment for research, Studio validation and revisions, plus weekly task volume and scheduling. The candidate lives in Rome and has a confirmed B2B entity; its jurisdiction is unspecified. Confirm authorization, notice period and start date from him. Any expectation beyond the posted rate requires a vacancy-specific benchmark.

The role combines technical evaluation and writing. Explain how production Go experience helps reason about service behavior, and ask about the balance of investigation, writing and review. Prior Mercor task-authoring is unconfirmed. Prepare a precise written explanation of a known Go subsystem; the candidate's English is recorded as upper-intermediate.

## Culture Fit / Behavioral Interview

Prepare stories about investigating existing code, checking a hypothesis and debugging production. Snowflake-to-Intercom consolidation involved examining three jobs before merging them. The support-agent defects or telephony retry controls may provide another case if the candidate recalls observations and verification steps.

Expect prompts on review feedback, technical writing and changing a design after evidence appears. Fin migration with fallback is a controlled-change example. A specific airSlate feedback conversation needs the candidate's account. State his contribution and observed result.

## Technical Interview

**High priority — reading a pinned Go repository.** Practice starting from the exact commit, locating the entry point, following call paths through packages, identifying interface implementations and tracing the state that controls the requested behavior. Record what the code does, what tests demonstrate, and what remains uncertain. Check relevant PR or issue history only as context for intent; current code at the pinned revision determines behavior. In a live assessment, keep an evidence trail of file paths and precise function names. The candidate's Snowflake consolidation shows source-code investigation, while repeated outside-repository analysis remains to be demonstrated.

**High priority — concurrency and failure semantics.** Review goroutine ownership, context cancellation, channels, mutexes, error propagation, race detection and shutdown. Given a worker or queue question, derive which operations can run together, which side effects may repeat and what must be idempotent. Verify with a small experiment or targeted test when allowed. The candidate has event-driven and Go production experience, but the profile does not document individual concurrency topics. Present answers as reasoned analysis of the assessment code, not as unsupported career claims.

**High priority — evaluation quality.** A good question should have one clear scope, a verifiable answer from the pinned code and enough detail to prevent a plausible answer based on generic Go knowledge. For a rubric discussion, distinguish positive evidence of correct reasoning from negative checks for tempting wrong explanations. Make each criterion observable and avoid penalizing harmless wording differences. Explain why a foil is plausible and which specific repository fact disproves it. This is general preparation for the role, not a solution to any assigned Mercor assessment. The posting names Studio stages Check, Golden, Run and Analyze; ask Mercor what each stage validates in practice.

**Medium priority — tools and environments.** Practice Git history queries, comparing commits, reading Go module boundaries, running focused tests and documenting an answer in a README. Confirm the candidate's actual Docker and command-line workflow before claiming detailed fluency. Kubernetes, SQS, AWS and CI/CD are supported by candidate sources. The Go gateway offers a real example of a vendor-neutral event model, service contracts and adapters; use it to explain interface boundaries without presenting it as benchmark design.

## CV Deep-Dive Questions

For the gateway, identify vendor SDK ownership, normalized events and adapter checks. For Snowflake, explain shared structure, tests and removal of repeated reads. For telephony, describe eligibility and security sign-off with team attribution. For the support agent, trace one actual defect. For Fin, explain the comparison and fallback.

For CRURATED, explain DataLake ownership and parallel event versions. For airSlate, identify the database and release changes with team attribution. The five Go years are aggregate. Explain overlapping role dates from confirmed sources.

## Company-Specific Preparation

Each task includes a repository commit, question, rubrics, foils and golden solution. Mercor expects refinement, Studio validation and README documentation. Read assessment instructions when supplied. Ask about permitted tools and confidentiality. Address expert-review objections against the pinned code.

## Preparation Plan

First, confirm contract terms, task volume and candidate availability. Next, rehearse a source-backed example of Go boundary design and one of codebase investigation. Before the technical round, practice tracing a small unfamiliar Go package at a fixed commit, writing down the observed path and testing one edge case. Review concurrency, standard-library behavior and module structure. Before any Mercor assessment, read its own rules and avoid preparing a canned solution. Before the final conversation, select one genuine story about code review or technical writing and one about adjusting a design after evidence changed.

## Questions to Ask

1. What share of a typical task is repository investigation versus rewriting questions and rubrics?
2. Are research, Studio iterations and reviewer-requested revisions paid at the posted hourly rate?
3. How many tasks are normally available each week for an Italy-based contractor?
4. What evidence makes a codebase question fairly answerable at a pinned commit?
5. How does an expert reviewer distinguish a useful negative rubric from an overly prescriptive one?
6. What do Check, Golden, Run and Analyze each verify in Studio?
7. Which tools and local experiments are permitted during a technical assessment?
8. How is feedback delivered when a submitted task needs revision?
