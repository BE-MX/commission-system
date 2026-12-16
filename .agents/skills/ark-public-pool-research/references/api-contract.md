# Ark unified research MCP contract

Use only these `ark-sales` tools for public-pool-style research:

- `ark_list_knowledge_catalog(...)`, `ark_search_knowledge(query, limit)` (`/agent/knowledge/search` returns `{items, redlines, evidence_refs, generation}`), `ark_get_knowledge_section(document_id, section_index, revision_id?)`, and `ark_get_knowledge_document(document_id, outline_only?)` read ACL-authorized published non-managed company knowledge.
- `ark_list_research_tasks(page, page_size)` lists claimable unified tasks.
- `ark_get_research_task_context(research_task_id)` returns the Ark `customer_id`, frozen input hash, task type, tier, policy, and research rules.
- `ark_claim_research_task(research_task_id)` acquires an in-process lease and server-owned Run.
- `ark_heartbeat_research_task(research_task_id)` renews it.
- `ark_submit_research_industry_gate(research_task_id, industry_relevance, reason, business_type?)` submits the gate. `gate_status=stopped` is terminal. `gate_status=passed` with `task_status=awaiting_user` means the task is paused until a person triggers detailed research; release the lease and stop. `business_type` is one of `hair_stylist`, `salon`, `wholesaler`, `retailer`, `other`, `unknown`.
- `ark_append_research_facts(research_task_id, facts)` writes atomic evidence inside the task/Run/customer scope and returns a server-generated `tool_call_id` and canonical `evidence_refs`. MCP injects the Run ID.
- `ark_complete_research_task(...)` submits `customer_research_v1` for review.
- `ark_fail_research_task(research_task_id, error_code)` records an operational failure.

The sidecar injects Agent identity and holds the lease. Never request, include, log, or disclose either secret. Task completion returns `research_task_id`, `customer_id`, task status, result review status, and evidence fact IDs. It does not qualify the customer or send a message.

Every final claim must cite a same-Run evidence envelope returned for the task's `customer_id` and frozen `input_hash`. Published company-knowledge references contain only document, immutable revision, version IDs, and optional paired `section_index` and `content_hash`; they do not become customer facts.

## Registered facts

Before constructing facts, read the current task context or claim `fact_contract`. Choose only a listed source/key/value-type combination; the server registry is authoritative. Do not invent fields such as `company.name`. Public company statements must be grounded in that company's official website. Unsupported evidence, third-party registry/social sources and unresolved identity/risk conclusions belong in evidence gaps unless a matching source policy is available. Inferred facts require previously returned supporting fact IDs and a rule version; never relabel inference as source.

If facts are rejected, correct only a specific schema/contract error using the published contract. Never try completion without successful fact receipts, and never substitute unrelated industry facts for identity/contact claims. Stop and fail safely on persistent operational errors; do not consume more tasks.
