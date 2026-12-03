export const glossary: [string, string][] = [
  ["Data lifecycle governance", "The rules that decide how data is classified, kept, held and disposed of, and the evidence that each step happened."],
  ["Sensitivity label", "One of four levels: public, internal, confidential or restricted. A dataset carries the highest label of its items."],
  ["Deterministic classification", "Rules that always give the same label for the same text. Each label names the rule that assigned it, so a reviewer can check the decision."],
  ["Luhn checksum", "A check digit test used by payment card numbers. A 13 to 19 digit string that fails it is not treated as a card."],
  ["Declared label", "A label supplied by the source system. It can raise a label but never lower the one the rules detect."],
  ["Retention schedule", "A versioned maximum period per label. A dataset is kept no longer than its shortest-lived item."],
  ["Retention end", "The date a dataset becomes eligible for disposal. The boundary day counts as expired."],
  ["Legal hold", "An order that freezes one dataset. While it is active, disposal and sweeps skip the dataset. Releasing it deletes nothing."],
  ["Disposal gate", "The single decision point for disposal. It checks disposed, then hold, then retention, and deletes nothing itself."],
  ["Derived artifact", "A copy computed from source items, such as a redacted excerpt or a digest. Derived copies are personal data too."],
  ["Lineage edge", "A recorded link from the source to an item (ingested) or from an item to a derived artifact (derived)."],
  ["Lineage completeness", "A check that every item and artifact traces back to the source. An incomplete lineage blocks the write."],
  ["Residue", "Rows that still belong to a dataset after deletion. Disposal is proven only when residue is zero in every store."],
  ["Disposal certificate", "A receipt listing what was removed and what remains, with a hash over the whole payload. It never contains content."],
  ["Receipt hash", "A SHA-256 hash of the certificate payload. Any later edit to the stored payload breaks the match."],
  ["Hash-chained audit", "Each audit event stores the hash of the event before it in the same tenant. Editing or removing one breaks every later link."],
  ["Simulated clock", "A lab-only evaluation date. It is recorded on every decision so a reviewer can see the date that was used."],
  ["Tenant isolation", "Every query is bound to the tenant in the credential. Another tenant gets not found, never another tenant's data."],
];

export const tools: [string, string, string][] = [
  ["Python 3.11 + FastAPI", "Typed HTTP contracts, OpenAPI generated from the code, and dependency-based authentication.", "Runtime"],
  ["Pydantic v2", "Strict request models that forbid extra fields, so tenant identity cannot be smuggled through the body.", "Contracts"],
  ["PostgreSQL 16", "Datasets, items, derived artifacts, lineage edges, holds, schedules, certificates and the audit chain in one durable store.", "Persistence"],
  ["SQLAlchemy 2 async + asyncpg", "One transaction per lifecycle operation. A failed disposal rolls back every delete it made.", "Persistence"],
  ["Governance rules as files", "One file per rule: classification, redaction, retention schedule, legal hold, disposal gate, residue, lineage and audit.", "Architecture"],
  ["Lifecycle stages as files", "One file per stage: ingested, classified, retained, held and disposed, each with its own tests.", "Architecture"],
  ["SHA-256 hash chain", "Per-tenant tamper evidence for audit events, verified by recomputation.", "Governance"],
  ["OpenTelemetry + Prometheus", "Spans around ingest and disposal, counters for policy denials and stage transitions.", "Observability"],
  ["React 19 + Vite + TypeScript", "The console. Animated lifecycle track, lineage graph and certificate views, with reduced-motion support.", "Frontend"],
  ["Nginx", "Serves the console and proxies /api to the backend in Compose.", "Delivery"],
];

export interface Question {
  prompt: string;
  options: [string, string, string];
  correct: 0 | 1 | 2;
  explanation: string;
}

export const quizzes: Record<string, Question[]> = {
  "Classification and Labels": [
    {
      prompt: "A text holds a Luhn-valid card number, and the source declares the item public. What label is stored?",
      options: ["Public, as declared", "Restricted, because a declared label cannot lower the detected one", "Confidential, as a compromise"],
      correct: 1,
      explanation: "The card rule detects restricted. A declared label may raise the label but never lower it, so restricted is kept and the reason records the override.",
    },
    {
      prompt: "What does the card rule use to tell a real card number from a random 16 digit string?",
      options: ["Length alone", "The Luhn checksum over the digits", "A lookup in a bank table"],
      correct: 1,
      explanation: "The Luhn checksum is a fixed arithmetic test. It needs no external lookup, so classification stays offline and repeatable.",
    },
    {
      prompt: "How is a dataset's label chosen when its items have different labels?",
      options: ["The average of the item labels", "The highest label among its items", "The label the source system sent"],
      correct: 1,
      explanation: "A dataset is only as public as its most sensitive item. Taking the highest label prevents a mixed dataset from looking safe.",
    },
    {
      prompt: "Why is a national ID written as 123-45-6789 not also counted as a phone number?",
      options: ["The phone rule is switched off", "Spans already matched by a stronger rule are excluded", "Phone numbers need twenty digits"],
      correct: 1,
      explanation: "Each identifier is counted once. The phone rule skips any span that overlaps a card or national ID match, so the same digits are not double counted.",
    },
    {
      prompt: "A text contains only an email address. Which label does the rule set assign?",
      options: ["Public", "Confidential", "Restricted"],
      correct: 1,
      explanation: "An email address identifies a person directly, so the email rule assigns confidential. It is not restricted because it is not a financial or national identifier.",
    },
    {
      prompt: "Which text is matched by the internal keyword rule?",
      options: ["Thanks for the reply about the layout", "Q3 roadmap for the pricing tier", "Invoice 2026 has been sent"],
      correct: 1,
      explanation: "The keyword rule matches whole words such as roadmap, salary and headcount. The other two texts contain no listed keyword.",
    },
    {
      prompt: "A text matches no rule. What does the classifier return?",
      options: ["An unknown label that blocks ingestion", "Public, with no matched rules", "Restricted, by default"],
      correct: 1,
      explanation: "No match means public with an empty rule list. The empty list is itself evidence that nothing sensitive was found.",
    },
  ],
  "Retention and Legal Holds": [
    {
      prompt: "In the default schedule, which label has the shortest retention period?",
      options: ["Public", "Internal", "Restricted"],
      correct: 2,
      explanation: "Restricted data is kept for the shortest period. This is data minimisation: the most sensitive material is retained for the least time.",
    },
    {
      prompt: "A dataset holds public and restricted items. Which period applies to the whole dataset?",
      options: ["The longest period among its labels", "The shortest period among its labels", "The average of the periods"],
      correct: 1,
      explanation: "The dataset is kept no longer than its shortest-lived item. Keeping the restricted item longer would breach its own schedule.",
    },
    {
      prompt: "The retention end date is inclusive. On the day equal to retain_until, is the dataset eligible for disposal?",
      options: ["No, only the day after", "Yes, the boundary counts as expired", "Only if a hold is active"],
      correct: 1,
      explanation: "The gate uses as_of greater than or equal to the retention end. The boundary is inclusive, and the test suite checks the instant before and at the end.",
    },
    {
      prompt: "A new retention schedule version is published. What happens to a dataset ingested earlier?",
      options: ["It moves to the new period immediately", "It keeps the schedule version recorded when it was retained", "It is disposed at once"],
      correct: 1,
      explanation: "Each dataset stores the schedule version it was retained under. A later change does not silently move an existing end date.",
    },
    {
      prompt: "What does an active legal hold block?",
      options: ["Only the user interface", "Disposal and retention sweeps for that dataset", "New ingestion into the tenant"],
      correct: 1,
      explanation: "The disposal gate checks holds before retention. A held dataset is refused by hand and skipped by every sweep.",
    },
    {
      prompt: "A legal hold is released. What happens to the data?",
      options: ["It is deleted at once", "Nothing is deleted and the dataset returns to retained", "It is disposed if it is past retention"],
      correct: 1,
      explanation: "Release only ends the freeze. Deletion is a separate decision that still needs the retention period to have ended and no other hold to be active.",
    },
    {
      prompt: "How many active legal holds can one dataset have at a time?",
      options: ["One", "Two", "As many as needed"],
      correct: 0,
      explanation: "The placement rule refuses a second active hold on the same dataset with HOLD_ALREADY_ACTIVE, so the freeze has one clear owner.",
    },
  ],
  "Disposal and Evidence": [
    {
      prompt: "What is the deletion order during disposal?",
      options: ["Items, then artifacts, then lineage edges", "Derived artifacts, lineage edges, then items", "Lineage edges first, items last, artifacts never"],
      correct: 1,
      explanation: "Copies go first so nothing outlives its source. The source items are removed last, after the artifacts and edges that point at them.",
    },
    {
      prompt: "After deletion, what proves that disposal is complete?",
      options: ["The step results reported by the deletes", "A residue count per store for the dataset id", "The number of API calls made"],
      correct: 1,
      explanation: "A delete reply is not proof. Residue is counted after the deletes, and disposal stands only when every store reports zero.",
    },
    {
      prompt: "If residue is still present after the deletes, what happens?",
      options: ["The dataset is tombstoned anyway", "The transaction rolls back, so nothing is half deleted", "Only the items are restored"],
      correct: 1,
      explanation: "The whole disposal is one transaction. A non-zero recount raises an error, and every delete in that transaction is undone.",
    },
    {
      prompt: "What does a disposal certificate contain?",
      options: ["The raw item text, for the record", "Counts, decisions and a receipt hash, with no content", "The API key of the caller"],
      correct: 1,
      explanation: "The certificate is evidence without personal data. It names counts, the policy version and the evaluated date, and it never stores item text.",
    },
    {
      prompt: "Why is the receipt hash recomputed during verification?",
      options: ["To refresh the timestamp", "To detect any edit to the stored certificate payload", "To rotate the signing keys"],
      correct: 1,
      explanation: "The hash covers the full payload. If a stored field changes, the recomputed hash no longer matches and the certificate is not valid.",
    },
    {
      prompt: "A sweep reaches a dataset that is under legal hold. What is the result?",
      options: ["It is disposed anyway", "It is skipped with LEGAL_HOLD_ACTIVE", "The whole sweep fails with an error"],
      correct: 1,
      explanation: "A sweep records each dataset separately. A held dataset is skipped with its reason, and the other datasets are still evaluated.",
    },
    {
      prompt: "Which status code signals a policy block, such as an active hold or an unexpired retention period?",
      options: ["409 Conflict", "423 Locked", "500 Internal error"],
      correct: 1,
      explanation: "423 marks a governance rule that refuses the action. The request is valid but blocked by policy, and nothing is deleted.",
    },
  ],
  "Lineage and Audit": [
    {
      prompt: "Which two relations does the lineage graph record?",
      options: ["Read and write", "Ingested and derived", "Parent and child"],
      correct: 1,
      explanation: "Ingested links the source to each item. Derived links an item to a copy computed from it. Together they trace any artifact back to its source.",
    },
    {
      prompt: "Is a redacted excerpt exempt from disposal because its identifiers are masked?",
      options: ["Yes, redaction removes the data", "No, it is a derived copy and is deleted with the dataset", "Only when the item is public"],
      correct: 1,
      explanation: "Redaction lowers what an excerpt reveals, but it is still a copy of personal data. It belongs to the lifecycle and is removed at disposal.",
    },
    {
      prompt: "What makes a dataset's lineage complete?",
      options: [
        "Every item has an ingested edge and a derived artifact, and every artifact traces to an item",
        "The graph contains exactly ten edges",
        "An administrator signs the graph",
      ],
      correct: 0,
      explanation: "Completeness is a structural rule. The check reports every missing ingest edge, uncovered item and orphan artifact by name.",
    },
    {
      prompt: "What does each audit event store to link into the chain?",
      options: ["The hash of the next event", "The hash of the previous event in the same tenant", "A random identifier only"],
      correct: 1,
      explanation: "Each event carries the previous event's hash, and its own hash covers that link. Removing or editing an event breaks every later hash.",
    },
    {
      prompt: "Someone edits the payload of one stored audit event. What does verification report?",
      options: ["valid: true, because the timestamps still match", "The first broken sequence number", "Nothing, because edits cannot be detected"],
      correct: 1,
      explanation: "Verification recomputes every link from the start. The first sequence number whose recomputed hash differs is reported as the break.",
    },
    {
      prompt: "Why are refused disposals written to the audit chain?",
      options: ["They are not; only successes are logged", "The refusal is evidence that the governance rule acted", "To make sweeps run faster"],
      correct: 1,
      explanation: "A reviewer needs to see the hold or retention block as well as the deletion. Recording refusals proves the rule worked when it had to.",
    },
    {
      prompt: "Which part of an audit event is covered by its event hash?",
      options: ["The outcome field, included in the digest", "Nothing, the hash is a comment", "Only the actor name"],
      correct: 0,
      explanation: "The digest covers every stored field, including outcome, actor, resource, payload and the previous hash. Changing any of them is detectable.",
    },
  ],
};

export const sourceCaptions: Record<string, string> = {
  contracts: "Versioned Pydantic contracts. Extra fields are forbidden, and labels are one fixed set of four.",
  db: "ORM models for datasets, items, derived artifacts, lineage, holds, schedules, certificates and the audit chain.",
  service: "Orchestration. Each operation is one transaction; refusals are audited before the error is raised.",
  lifecycle_ingested: "Stage 1. Items enter with their content hash and no label yet.",
  lifecycle_classified: "Stage 2. Every item gets a label, its matched rules and a reason. The dataset takes the highest label.",
  lifecycle_retained: "Stage 3. The retention end comes from the shortest period among the item labels.",
  lifecycle_held: "Stage 4a. Placing or releasing a legal hold. Neither deletes anything.",
  lifecycle_disposed: "Stage 4b. Copies, then lineage, then items are deleted; residue is recounted; the transaction rolls back on failure.",
  lifecycle_lineage: "Source to item to artifact edges, and the redacted excerpt and digest derived from the items.",
  lifecycle_certificate: "The certificate payload, its receipt hash and the pseudonymous dataset reference.",
  classification_rules: "The deterministic rules, their labels and the decision that never lowers a declared label.",
  redaction: "Replaces identifier spans with labelled placeholders before any excerpt is produced.",
  retention_schedule: "Built-in defaults, the boundary rule and the shortest-period calculation.",
  legal_hold: "One active hold per dataset. Placement and release rules, with their error codes.",
  disposal_gate: "The single decision point: disposed, then hold, then retention. Returns a code and a status.",
  residue_check: "Counts rows that still belong to a dataset in each content-bearing table.",
  lineage_completeness: "The structural rule that every node traces back to the source.",
  audit_chain: "The per-tenant SHA-256 hash chain and the verification that reports the first broken link.",
  main: "FastAPI routes, authentication, the governance role check and the allowlisted source endpoint.",
};
