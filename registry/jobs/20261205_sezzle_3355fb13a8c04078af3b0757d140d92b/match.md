# Match Analysis

**Score:** 74/100  
**Recommendation:** Match

Strong senior backend and payments-adjacent fit for the Mexico-targeted Sezzle posting: Go, payment gateways, PCI DSS, distributed systems and AI tooling are evidenced; acquiring depth, degree, daily Claude-equivalent use and country-specific hiring eligibility remain uncertain.

## Why it matches

- 15+ years of software development and senior/lead experience, including backend ownership in Go.
- Payment integrations with Stripe, PayPal and Skrill, plus PCI DSS-compliant development experience.
- Event-driven queues, retries, delivery guarantees, AWS, Kubernetes, CI/CD and production observability are evidenced.
- Support automation and AI-tooling experience provide relevant ownership and cross-functional delivery evidence.

## Gaps

- The profile does not explicitly evidence acquiring authorization/settlement, chargebacks, tokenization or 3DS/SCA.
- The profile does not explicitly evidence Kafka, SQS or RabbitMQ by name for this candidate.
- Bachelor degree and hands-on Claude or equivalent usage are not explicitly established as personal qualifications.

## Concerns

- The vacancy is advertised for Chile; whether an Italy-based candidate can be hired under this country-specific posting is unknown.
- The role requires a payments-focused track record and secure AI use in a payment-data environment; these need confirmation in screening.

## Requirement evidence

| Requirement | Priority / basis | Match | Posting evidence | Candidate evidence | Risk / action |
| --- | --- | --- | --- | --- | --- |
| 7+ years backend or full-stack engineering with meaningful payments, fintech or money-movement experience | critical / stated | partial | 7+ years of backend or full-stack engineering experience, with meaningful time spent on payments, fintech, or money-movement systems | I'm a highly experienced developer with over 15 years of expertise. | Payments breadth is evidenced, but the profile does not establish 7+ years in payments specifically. / Confirm the duration and depth of payment-domain work in screening. |
| Payment processor/gateway integrations and payment fundamentals | critical / stated | partial | Hands-on experience integrating with payment processors, gateways, or acquiring systems, and familiarity with payments fundamentals: authorization vs. settlement, tokenization, idempotency, reconciliation, and chargebacks/disputes | Develop integration with Stripe/PayPal/Skrill payment gateway providers. | The named profile evidence does not cover the full acquiring-fundamentals set. / Verify authorization, settlement, reconciliation, disputes and tokenization examples. |
| Distributed cloud architecture with outbox or queues | high / stated | partial | Experience in distributed, cloud-based architectures using patterns like transactional outboxes or queuing tools (Kafka, SQS, RabbitMQ) | Architect a scalable, event-driven system using queues and EventBridge, increasing | EventBridge and queues are evidenced, but transactional outbox and the named queue products are not. / Map the event-delivery and retry designs to the required patterns. |
| PCI DSS handling | high / stated | partial | Operate within PCI DSS scope — tokenization, network tokens, secure handling of payment data, and 3DS/SCA flows where applicable | PCI DSS (Payment Card | PCI DSS experience is explicit, but tokenization and 3DS/SCA are not. / Clarify the concrete PCI controls and payment-data responsibilities. |
| Hands-on Claude or equivalent LLM use | high / stated | partial | Demonstrated, hands-on use of Claude or an equivalent LLM to enhance productivity, research, and communication | OpenAI-powered auto-triage flows, resulting in the automated handling or | The profile shows production LLM integration, not necessarily personal daily use for engineering productivity. / Confirm the tools, workflow and secure-data boundaries used personally. |
| Strong Go or comparable Python for REST APIs | high / stated | strong | Strong Go (preferred), or comparable experience in Python, building and serving REST APIs | I design and own a support automation platform | / |
