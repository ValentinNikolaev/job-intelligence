# Match Analysis

**Score:** 72/100  
**Recommendation:** Match

Good backend and architecture fit for Netpeak's remote PHP/Symfony enterprise product, with strong PHP, Symfony-related, PostgreSQL, RabbitMQ, Elasticsearch, REST, and event-driven evidence; frontend Vue/React and Doctrine-specific depth are not established.

## Why it matches

- PHP and Symfony are present in the candidate profile, alongside 15+ years of backend development.
- PostgreSQL, RabbitMQ, Elasticsearch, REST APIs, event-driven systems, and reliable delivery pipelines are evidenced.
- The candidate has technical leadership and architecture experience.
- Ukrainian language and remote work align with the vacancy context.

## Gaps

- Vue 3 or React with TypeScript, HTML5, and CSS3 are not evidenced.
- Symfony 7.x for two years, Doctrine, Centrifugo, Symfony Workflow, PHPStan/Psalm, and S3 are not specifically established.

## Concerns

- The vacancy is unusually broad for a full-stack role, so frontend ownership may materially affect fit.

## Requirement evidence

| Requirement | Priority / basis | Match | Posting evidence | Candidate evidence | Risk / action |
| --- | --- | --- | --- | --- | --- |
| 3+ years PHP 8.x with type system and static analysis | critical / stated | partial | PHP 8.x | over 15 years of expertise | PHP 8.x duration and PHPStan/Psalm are not explicit. / Verify versions and static-analysis practice before advancing. |
| Two years of Symfony 7.x | critical / stated | partial | Досвід розробки на фреймворку | Laravel/Symfony-based product-wide logger package | Symfony is evidenced but Symfony 7.x and two years are not. / Confirm Symfony version and duration. |
| Vue or React frontend experience | high / stated | missing | Досвід frontend-розробки |  | The profile does not contain frontend framework evidence. / Treat as a material screening gap or scope the role toward backend. |
| PostgreSQL, Redis, and Doctrine | high / stated | partial | PostgreSQL | PostgreSQL | PostgreSQL is evidenced elsewhere, but Redis and Doctrine are not explicit in the profile. / Verify hands-on Redis and Doctrine work. |
| RabbitMQ and reliable event delivery | high / stated | partial | чергами/брокерами повідомлень | Build routing logic | RabbitMQ is listed, but Transactional Outbox is not named. / Explain the evidenced delivery guarantees without claiming the named pattern. |
