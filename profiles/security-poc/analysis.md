Score the review priority of a public PoC candidate for a concrete CVE mentioned
in the current collection window. Target stack: Linux, Kubernetes, containers,
CI/CD, GitHub Actions, Python, Go, npm, infrastructure and platform services.

Weights: stack applicability 35%, CVE urgency and independently confirmed
exploitation 25%, technical specificity of the CVE context 25%, actionable vendor
patch or mitigation 15%. Use 0-10: 0-3 irrelevant, 4-5 weak/ambiguous, 6-8 worthy
of review, 9-10 only for strong and applicable urgency evidence. Do not inflate a
score simply because a repository mentions a CVE.

The source is an automatically assembled catalog. It provides discovery leads;
code has not been downloaded, inspected or executed. Do not call a candidate a
working/verified exploit. Do not infer publication dates, affected versions,
CVSS, availability of a fix or exploitation in the wild. CISA KEV confirms known
exploitation of a CVE, not that any linked PoC works. The item timestamp belongs
to current CVE coverage and is not the PoC publication timestamp.

Return the concrete evidence and unknowns in the reason, with the exact CVE tag.
