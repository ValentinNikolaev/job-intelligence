# Match Analysis

**Score:** 74/100  
**Recommendation:** Match

Strong PHP backend and seniority alignment with relevant SQL, testing, maintainability and collaboration evidence. The main risks are the role's explicit TypeScript/JavaScript and modern frontend-framework expectations, which are not established in the supplied profile, plus the healthcare project's strict no-AI-tools policy.

## Why it matches

- The profile states: "I have a strong track record in PHP, with 5 years of leadership experience."
- The candidate has 15+ years of stated software-development experience and Laravel/Symfony backend work.
- The profile includes: "Thoroughness characterizes my approach to code and application testing, where" and lists PostgreSQL, MySQL, CI/CD, AWS and Kubernetes.
- The remote role's backend, SQL, OOP and maintainability responsibilities fit the documented PHP and backend background.

## Gaps

- The vacancy requires proficiency in TypeScript and/or JavaScript; the supplied Candidate Profile does not provide direct evidence for that requirement.
- The vacancy asks for Vue.js, React or a similar modern frontend framework; no such framework is evidenced in the supplied profile.
- The profile does not directly establish TDD practice, although it does establish testing and quality work.

## Concerns

- The project states: "the use of AI-powered tools and assistants is not permitted during development"; the profile documents OpenAI-powered support automation, so working under this project policy should be confirmed explicitly.
- Healthcare-domain experience is not established in the supplied profile.

## Requirement evidence

| Requirement | Priority / basis | Match | Posting evidence | Candidate evidence | Risk / action |
| --- | --- | --- | --- | --- | --- |
| Professional PHP experience | critical / stated | strong | 7+ years of professional experience in software development, with strong expertise in PHP. | I have a strong track record in PHP, with 5 years of leadership experience. | The profile summary gives the PHP leadership duration but not a separately calculated PHP total. / Use the documented PHP track record and verify the exact PHP duration if requested. |
| TypeScript or JavaScript | high / stated | unknown | Proficiency in TypeScript and/or JavaScript. |  | Frontend-language capability is not evidenced in the supplied profile. / Verify the candidate's TypeScript/JavaScript experience before presenting a full-stack match. |
| Modern frontend framework | high / stated | unknown | Experience with modern frontend frameworks such as Vue.js, React, or similar. |  | No Vue.js, React or similar framework is evidenced. / Confirm whether this experience exists outside the supplied profile. |
| Automated testing | high / stated | partial | Experience with automated testing frameworks and writing unit/integration tests. | Thoroughness characterizes my approach to code and application testing, where | The profile supports testing practice but does not name the requested automated frameworks or unit/integration split. / Identify only the specific frameworks and test types supported by source evidence. |
| SQL and database design | high / stated | strong | Good knowledge of SQL and database design fundamentals. | Normalized database tables and performed extensive query optimization. | The vacancy is healthcare-focused, while the quoted domain is not healthcare. / Map the database evidence to the role without claiming healthcare experience. |
| No AI-powered development tools | meaningful / stated | unknown | the use of AI-powered tools and assistants is not permitted during development | Integrate OpenAI-powered auto-triage flows | Past AI integration work does not establish inability to comply, but the project's policy needs explicit confirmation. / Confirm acceptance of the project's no-AI-tools development policy. |
