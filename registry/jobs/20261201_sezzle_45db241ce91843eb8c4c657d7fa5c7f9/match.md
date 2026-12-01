# Match Analysis

**Score:** 43/100  
**Recommendation:** Weak Match

The candidate has useful AWS, Kubernetes, database, observability, Go, and reliability evidence, but this is a principal infrastructure/SRE role requiring deep platform, networking, disaster-recovery, and on-call ownership not established by the profile.

## Why it matches

- AWS, Kubernetes, MySQL/PostgreSQL, Go, monitoring, logging, and production reliability appear in the profile.
- The candidate migrated services to Kubernetes and worked on performance and operational issues.
- AI-assisted support automation and resilient message delivery are directly evidenced.

## Gaps

- Deep AWS networking/IAM, Kubernetes platform internals, Terraform or equivalent IaC, and Aurora operations are not established.
- Disaster recovery exercises, 24/7 infrastructure ownership, capacity modeling, and principal-level infrastructure scope are not established.

## Concerns

- The role is explicitly infrastructure-focused and overlaps the policy's discouraged SRE role family.
- The posting requires a Bachelor's degree; the profile evidences a master's degree, which satisfies the educational level.

## Requirement evidence

| Requirement | Priority / basis | Match | Posting evidence | Candidate evidence | Risk / action |
| --- | --- | --- | --- | --- | --- |
| 12+ years across infrastructure/platform/SRE/software engineering | critical / stated | partial | infrastructure | over 15 years of expertise | Overall years fit, but the posting expects deep infrastructure scope rather than primarily backend development. / Verify the percentage and ownership of infrastructure work. |
| Deep AWS and Kubernetes production expertise | critical / stated | partial | Deep expertise with AWS | Migrated managed services from ECS to Kubernetes. | Some production platform evidence exists, but deep networking, IAM, scheduling, autoscaling, and cluster lifecycle are not shown. / Probe for direct platform ownership and incident examples. |
| Hands-on incident response and disaster recovery | critical / stated | unknown | disaster recovery |  | The profile mentions troubleshooting and reliability but not tested DR against RTO/RPO. / Require concrete recovery exercise evidence before treating this as a principal match. |
| Go/Python tooling and infrastructure as code | high / stated | partial | using Golang, Python, or similar languages | Go | Go is strong, but Terraform or equivalent infrastructure-as-code is not evidenced. / Separate application Go experience from infrastructure automation in screening. |
