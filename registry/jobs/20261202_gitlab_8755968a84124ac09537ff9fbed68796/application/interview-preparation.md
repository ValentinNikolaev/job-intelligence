# GitLab Backend Engineer (Go), Primitives: Workflow Engine — Interview Preparation

## Recruiter / HR Screening

The official application page checked on 3 December 2026 labels this opening **Remote, United Kingdom**. Valentin lives in Rome. Ask the recruiter at the start whether the team can hire someone working from Italy for this specific opening, under which employment or contractor arrangement, and whether an Italy-based hire would join the same on-call rotation. The syndicated listing's broad remote wording cannot settle that question. Keep the answer factual: Rome location and professional English at upper-intermediate level are in the candidate profile. Work authorization wording and sponsorship details need the candidate's exact confirmation before an application or interview answer.

For motivation, connect AutoFlow's shared production service to the candidate's Go helpdesk gateway, which normalized vendor events and enabled a business customer demo. Explain CRURATED as concurrent part-time consulting. Confirm availability and notice period from the candidate. Discuss compensation structure without giving an unresearched figure.

## Culture Fit / Behavioral Interview

Prepare STAR outlines for questions about shared contracts, production failures and migrations. Use the helpdesk gateway for a shared contract and the Fin migration with its retained classifier for a reversible rollout. The airSlate database change supports a reliability example, without a confirmed incident sequence.

Expect questions about async collaboration, code review, mentoring and trade-offs. The airSlate role supports planning and team delivery. Reconstruct one real interaction with the people, action and result. For AI tools, prepare a personal coding example with checks and a case where generated code was declined. Product AI work alone does not establish daily coding-agent use.

## Technical Interview

**High priority — Go services and shared contracts.** Explain how the Go helpdesk gateway represented inbound events from two vendors behind a neutral model. Walk through contract versioning, webhook authenticity, per-tenant isolation, ordering and integration boundaries. Use the actual CV result, then explain alternative designs as hypothetical AutoFlow design choices. For a migration, propose an inventory of callers and side effects, compatibility windows, dual-run or shadow comparison where feasible, explicit acceptance criteria, rollback ownership and monitoring. Ask who owns each step at GitLab.

**High priority — queues, retries and idempotency.** Design a workflow that receives duplicate events, executes a task and publishes a result once from the user's perspective. Discuss stable event IDs, deduplication scope, transactional state, retry limits, poison messages, dead-letter handling and recovery after a worker crash. The Simple App calling backend had centrally enforced eligibility and disabled built-in retries so provider behavior could not bypass calling rules. The Snowflake-to-Intercom engine combined ingestion and push phases with pagination, throttling and retries. These are credible starting points. Do not claim that either project implemented a general durable workflow engine or exactly-once delivery.

**High priority — production operations.** Outline how to investigate a rising queue backlog or stuck workflow: establish impact, inspect ingress and completion rates, compare queue age with worker errors, trace one event through logs and metrics, assess dependency latency, contain the issue and document recovery. airSlate experience supports database load and production diagnostics. Ask what GitLab's actual service-level objectives, runbooks and escalation paths are. Avoid naming a specific incident or SLO that the candidate has not confirmed.

**Medium priority — PostgreSQL, Kubernetes and testing.** Design workflow-state storage, indexes, safe schema migration and deployment rollback. Test duplicate deliveries, crash boundaries, delayed dependencies and version coexistence. Tie answers to the candidate's supported skills and tested integration engine.

**Low priority — GitLab internals.** Review public AutoFlow material if the recruiter supplies it. Do not guess its storage model, scheduler, delivery guarantee or deployment topology from the role title.

## CV Deep-Dive Questions

For the gateway, expect “What was vendor neutral and what did the first demo exercise?” For calling, explain where eligibility lived and how it controlled retries. For pipeline consolidation, explain preserved behavior and tests. The evaluation pipeline captured conversation text, action events and subscription state; discuss access and retention only from verified facts.

For CRURATED, explain why parallel event versions were needed; confirm the consumer migration sequence before describing it. For airSlate, identify work moved off busy database paths and the source of any measurement. Explain overlapping role dates without inventing employment arrangements.

## Company-Specific Preparation

GitLab says the team builds AutoFlow in Go, helps adjacent teams migrate and joins on-call. Recheck the official posting before interview. Discuss clear contracts and incremental migration as inferences, using the candidate's gateway and event-version work as examples. The posting asks for daily AI coding-tool use; verify a personal example before claiming that practice.

## Preparation Plan

First, resolve Italy eligibility and confirm authorization, availability and notice period. Rehearse the Go gateway and a real production debugging case. Before the technical round, draw a retried workflow state machine and explain idempotency, recovery and rollback. Before the final conversation, prepare grounded examples of product collaboration, leadership and coding-agent verification if available. Attribute any metrics to their source and team scope.

## Questions to Ask

1. Can this specific UK-labeled opening employ someone working from Italy, and under what arrangement?
2. Which GitLab services use AutoFlow today, and what migration is the team prioritizing next?
3. What contracts must a team satisfy before moving a service onto the engine?
4. How are workflow retries, duplicate inputs and failed side effects handled in production?
5. Who owns rollback and incident response during a service migration?
6. What signals tell the team that a migration has improved reliability or developer experience?
7. How is on-call organized across locations and time zones for this role?
8. How does the team review AI-generated changes when correctness depends on workflow state or concurrency?
