# Cin7 — Senior PHP/Python Developer interview preparation

## Recruiter / HR Screening

Open with PHP backend delivery, database work and production ownership. Simple App data pipelines and CRURATED analytics are supported; production Python data-stack work is not. The selected vacancy is a Poland-labelled contract; the candidate lives in Rome and has an existing B2B entity. Ask whether Italy-based contracting is possible. Keep Prague-specific Czech Lever questions separate. [Selected Poland posting](https://pl.linkedin.com/jobs/view/senior-php-python-developer-at-cin7-4494410499) · [Czech employer form](https://jobs.lever.co/cin7/6f2c5691-fadf-4bec-b384-36dd96f4985e/apply).

Connect motivation to dependable data movement and APIs. Give the confirmed September 2026 Simple App end date and explain the concurrent CRURATED consulting. English is recorded as upper-intermediate / professional working. Notice period and start date need confirmation. If salary is requested, follow the vacancy-specific benchmark workflow; the Czech form's CZK field does not set the Polish expectation.

## Culture Fit / Behavioral Interview

Prepare STAR outlines that separate personal contribution from team outcomes.

1. **Simplifying an existing system.** Use the Snowflake-to-Intercom jobs. Explain how shared structure was recognized, what was consolidated and how tests guarded behavior. Avoid inventing an incident or a broader rollout.
2. **Protecting customer data.** Use the Amazon Connect backend, privacy controls and formal security sign-off. Describe the candidate-owned backend decisions and the frontend/SRE contributions separately.
3. **Handling a hard database limit.** Use airSlate's peak database-load work. Explain the bottleneck, redistribution and stability consequence. Keep disputed metrics out unless their measurement context is confirmed.
4. **Collaborating across product and engineering.** Use airSlate release planning and team implementation. Give a concrete decision, who participated and what reached production.
5. **Working with an outside integration.** Use CRURATED's production Crutrade connection. Explain account linking and purchase checks, and be precise about which external behavior the candidate could control.
6. **Adapting an automation approach.** Use the Intercom Fin comparison and fallback. Describe the observed comparison and why the old classifier remained available.
7. **Learning a new domain.** Discuss an actual transition between support automation and analytics work. Frame learning as the candidate's process, not proof of Python data-stack expertise.

For mentoring and disagreement, select a real airSlate leadership episode rather than inventing one from a duty list.

## Technical Interview

**High priority — PHP/Symfony and databases.** Revisit the last production Symfony codebase, actual PHP version, APIs, tests and security. Practice query-plan analysis, indexes, cardinality and load measurement. Anchor past work in the airSlate case without claiming an unrecorded technique.

**High priority — Python data stack.** Cin7 calls Python 3.12+, pandas, NumPy and DuckDB must-haves. The record does not support production experience in them. Practice parsing, types, batching and memory. Distinguish study from professional delivery, including for Flask/FastAPI, Pydantic and asyncio.

**High priority — system design.** Design a hypothetical inventory pipeline with idempotent imports, versioned events, retries and stale-data states. Discuss PHP API and Python computation boundaries. Snowflake consolidation and CRURATED event versions are real analogies, not prior Cin7 work.

**Medium priority — testing and infrastructure.** Review PHPUnit, integration tests, migrations, Docker, Kubernetes and CI/CD. Discuss proving pipeline behavior. PHPSpec, Behat, pytest, Azure and Terraform delivery are unverified. **Medium priority — GraphQL and Temporal.** Study schemas, resolver batching, retries and idempotency. **Low priority — forecasting.** Review demand-series basics without claiming data-science ownership.

## CV Deep-Dive Questions

- Which parts of the Snowflake-to-Intercom consolidation did the candidate personally design, and what behavior did tests preserve? The source supports a shared engine, reduced history reads and removal of an item cap.
- What did the Simple App gateway abstract across Intercom and Zendesk, and where were vendor-specific adapters kept? Keep the answer within the documented Go service.
- How did the CRURATED event analytics system enter production, and what exactly did parallel event versions allow? Distinguish technical ownership from an organisation-wide platform claim.
- What was redistributed at airSlate to reduce peak database load, and how was improvement observed? Use qualitative stability if exact measurements cannot be substantiated.
- Which Symfony and Laravel projects are most recent, what PHP versions did they run, and which details can be shown or described publicly? These answers need the candidate's own recollection.
- Why does the CV include Go-heavy recent work for a PHP/Python role? Explain transfer through data pipelines, API contracts and production ownership without relabeling Go code as Python.

## Company-Specific Preparation

Map a seller's journey from multi-channel order to stock update and forecast input. Consider delayed events, duplicates, stale inventory and unavailable dependencies. Draft boundaries between PHP services, Python jobs and databases, with failure handling and observability. Cin7's scale belongs to the employer. [Selected Poland posting](https://pl.linkedin.com/jobs/view/senior-php-python-developer-at-cin7-4494410499).

## Preparation Plan

**Before screening.** Confirm Italy eligibility, recent PHP/Symfony version and how to describe the Python gap. Assemble Simple App, CRURATED and airSlate examples. Benchmark compensation if a salary answer is required.

**Before the technical round.** Practice a PHP API, one Python data exercise and an inventory system design with duplicates and delays. State assumptions, correctness checks and rollback criteria. Study GraphQL and Temporal concepts.

**Before final interviews.** Choose real leadership stories, verify dates and contribution, and ask about PHP/Python division and team expectations.

## Questions to Ask

1. What proportion of this role's current work is PHP/Symfony versus Python computation?
2. Is production experience with pandas, NumPy and DuckDB a strict prerequisite or an area the team supports learning?
3. Can this Poland-labelled contract engage a candidate working from Italy through an existing B2B entity?
4. Which PHP and Symfony versions run in the current services, and what migration work is planned?
5. What data quality checks protect inventory and forecasting inputs when upstream events are delayed or duplicated?
6. Which workloads use Temporal today, and who owns retry and failure recovery decisions?
7. How do developers and data scientists divide ownership of forecasting code and its tests?
8. What would success in the first three months look like for the person joining this team?
