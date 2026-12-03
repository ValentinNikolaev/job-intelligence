# Wooxy — Backend Software Developer (PHP / Go): Interview Preparation

## Recruiter / HR Screening

Introduce yourself as a senior backend engineer with PHP and Symfony experience, five aggregate years of production Go, and recent integrations and communication systems. Connect the PHP/Go role to the multi-tenant support gateway and CRURATED's PHP services. Explain that support communication is adjacent to email marketing without claiming campaign-delivery experience. [Role](https://ee.linkedin.com/jobs/view/backend-software-developer-php-go-at-wooxy-4495894329) · [company](https://wooxy.com/career).

Explain the overlap: CRURATED was part-time consulting from August 2024 to January 2026; Simple App ended in September 2026. Give a factual, forward-looking job-change answer. Confirm Italy-based eligibility for the Tallinn-listed remote role, contract type, time-zone overlap, travel, interview language and expected English level. Prepare the actual notice period and start date. Before naming compensation, establish employing entity, team location and pay policy and use the project's vacancy-specific benchmark.

## Culture Fit / Behavioral Interview

Prepare six STAR outlines with your decision, collaborators, result and evidence limit:

1. **How did you handle unclear integration requirements?** Use the Intercom/Zendesk gateway: vendor-neutral model, per-tenant ingestion and first business customer demo. Explain who accepted the interface. [`simple-2026-helpdesk-gateway`]
2. **Tell us about a security trade-off.** Use production calling: phone numbers excluded from agent interfaces and logs, plus security review. Distinguish your work from organization-wide compliance. [`simple-2026-telephony-privacy`]
3. **When did you simplify a production system?** Explain Snowflake-to-Intercom job consolidation, tests, removed repeated reads and processing cap. Prepare migration and rollback. [`simple-2026-snowflake-pipelines`]
4. **Describe a technical choice.** Discuss the Intercom Fin classifier comparison, decision criteria and fallback. [`user-supplied-simple-life-2025-2026-09-26.md`]
5. **How did you coordinate hands-on work?** Use airSlate's database, delivery or API work. Separate your implementation from colleagues' contributions. [`database-reliability`, `airslate-cicd-delivery`, `user-confirmed-airslate-impact-2026-10-04.md`]
6. **How did you manage compatibility?** Use CRURATED's parallel event publication. Explain consumers, staging and verification without invented metrics. [`crurated-confirmed-event-version-production`]

## Technical Interview

**High priority — PHP/Symfony and Go service design.** Review dependency injection, typed contracts, errors, tests and migrations. Expect coding in either language. Explain the gateway's vendor-neutral model and tenant separation. [`candidate-supported-backend-skills`, `simple-2026-helpdesk-gateway`]

**High priority — architecture.** Sketch multi-tenant ingestion: authentication, isolation, idempotency, retries, backpressure, observability and rollout. State assumptions. Use the SQS gateway and event-version work as examples; Wooxy's design remains hypothetical. [`simple-2026-helpdesk-gateway`, `crurated-confirmed-event-version-production`]

**High priority — databases and diagnosis.** Practice MySQL plans, indexes, locks, batching and measurement. Explain airSlate's reduced peak database load without invented percentages. Discuss Snowflake correctness checks. [`database-reliability`, `simple-2026-snowflake-pipelines`]

**Medium priority — infrastructure and delivery.** Review queues, RabbitMQ versus SQS semantics, CI/CD safeguards, Linux debugging, metrics and a failed-release rollback. The candidate can discuss RabbitMQ and airSlate CI/CD, but should say when a named component such as GitLab CI, HAProxy, nginx, MongoDB or Redis is unfamiliar or merely adjacent. [`airslate-cicd-delivery`, `candidate-supported-backend-skills`]

**Medium priority — domain and security.** Prepare reasoned answers about subscription state, opt-outs, personal data, consent, rate limiting, deliverability and abuse controls. Call out the boundary between the candidate's calling/support experience and marketing-email operations. Use privacy controls as evidence of design judgment, not as proof of campaign expertise. [`simple-2026-telephony-privacy`, `simple-2026-telephony-lawful-calling`]

**Low priority until clarified — AI-assisted coding practice.** The posting asks about it. Production LLM support-agent tools are evidenced, but daily personal use of coding agents is unconfirmed. Describe only actual tools and review habits after confirming them with the candidate. [`simple-2026-llm-agent`]

## CV Deep-Dive Questions

Expect: What did “first business customer demo” actually include, and was the gateway in production? How did the gateway represent Intercom and Zendesk differences, protect tenants and handle retries? Which parts of the calling platform did you implement, and what did security sign-off cover? What tests protected the Snowflake consolidation, and what cap disappeared? Why was Fin selected over the old classifier, and how was fallback retained? What were the support-agent actions and what evaluation data was captured? At CRURATED, which integration and event systems were production responsibilities, and how was compatibility maintained? At airSlate, what changed in the database workload, who implemented the pipeline, and how did Prometheus inform the API work? Prepare concise answers from the candidate sources; do not improvise metrics, adoption, volumes or tooling. [`simple-2026-helpdesk-gateway`, `simple-2026-telephony-privacy`, `simple-2026-snowflake-pipelines`, `crurated-confirmed-crutrade-production`, `database-reliability`, `airslate-api-performance`]

## Company-Specific Preparation

Read Wooxy's current career page and the selected role immediately before the call. The public vacancy presents a customer-communication product, PHP/Go backend work, integrations and AI-assisted development. Ask which parts of the stack are mandatory on day one and which are learning opportunities. Prepare one design sketch for safe multi-tenant ingestion and another for campaign-send safeguards, clearly labelling the latter as a proposed approach rather than prior delivery. Confirm whether the team owns delivery infrastructure, recipient data, campaign APIs or all three. The instruction to email a CV is an application route, not evidence that the full interview process or hiring geography is settled. [Career page](https://wooxy.com/career) · [selected role](https://ee.linkedin.com/jobs/view/backend-software-developer-php-go-at-wooxy-4495894329).

## Preparation Plan

**Must prepare before recruiter contact:** a ninety-second introduction, precise Simple App/CRURATED overlap, Italy work arrangement question, availability, language comfort and a compensation response based on the required benchmark. Confirm any actual personal coding-agent practice before discussing it.

**Before the technical round:** rehearse one PHP/Symfony and one Go implementation discussion, the gateway tenant-boundary diagram, database troubleshooting, queue failure cases, production rollout and rollback. Recheck each CV bullet against the underlying evidence and note what was personally implemented.

**Before a final or culture round:** build the six STAR outlines, ask for the team's actual problems, and explain why adjacent communication systems are relevant to Wooxy without claiming email-marketing domain ownership. Review recent company information only if needed for that round.

## Questions to Ask

1. Can Wooxy hire someone based in Italy for this remote role, and through which entity or contract?
2. Which current services are in PHP/Symfony, and which are in Go?
3. What would the first three months' most important backend outcome be?
4. Where does this team own campaign delivery versus customer-data APIs or integrations?
5. What are the hardest reliability or scaling problems in the existing message pipeline?
6. How are tenant isolation, recipient preferences and abuse controls enforced today?
7. Which named technologies are required on day one, and where is there room to learn?
8. How does the team evaluate AI-assisted development and review generated code?
9. How are production incidents, on-call duty and releases shared across the team?
