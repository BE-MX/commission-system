import assert from "node:assert/strict";
import test from "node:test";

import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";

import { ArkClient } from "../src/ark-client.mjs";
import { createServer } from "../src/server.mjs";

test("MCP exposes only the Ark workflow and never returns the lease token", async (t) => {
  const leaseToken = "lease-secret-that-must-remain-inside-the-sidecar";
  const researchLeaseToken = "research-lease-secret-that-stays-inside-sidecar";
  let submittedLease = null;
  let submittedResearchLease = null;
  const arkClient = {
    listSearchJobs: async () => ({ items: [] }),
    getSearchJobContext: async (jobId) => ({ job: { id: jobId } }),
    claimSearchJob: async (jobId) => ({
      job_id: jobId,
      attempt_count: 1,
      lease_token: leaseToken,
      lease_expires_at: "2026-08-11T12:00:00Z",
    }),
    heartbeatSearchJob: async () => ({ renewed: true }),
    submitCandidates: async (_jobId, receivedLease) => {
      submittedLease = receivedLease;
      return { received: 1, created: 1, updated: 0, deduplicated: 0 };
    },
    completeSearchJob: async () => ({ status: "completed" }),
    failSearchJob: async () => ({ status: "failed" }),
    listKnowledgeCatalog: async () => ({
      generation: 1,
      libraries: [{ id: 1, name: "Company", nodes: [] }],
      type_counts: { product: 1 },
      truncated: false,
      next_cursor: null,
    }),
    searchKnowledge: async () => ({
      items: [{ document_id: 7, revision_id: 9, section_index: 0, title: "Target buyers", version_no: 2, content_hash: "c".repeat(64) }],
      redlines: [{ document_id: 7, revision_id: 9, section_index: 1, audience: "redline", title: "Target buyers" }],
      evidence_refs: [{ evidence_ref: "knowledge:7:9:0", content_hash: "c".repeat(64) }],
    }),
    getKnowledgeSection: async (documentId, sectionIndex) => ({
      document_id: documentId,
      revision_id: 9,
      version_no: 2,
      section_index: sectionIndex,
      content_hash: "c".repeat(64),
      section_text: "Salons section",
      redline_companions: [],
    }),
    getKnowledgeDocument: async (documentId, opts = {}) => ({
      document_id: documentId,
      title: "Target buyers",
      version_no: 2,
      content: opts?.outlineOnly ? "" : "Salons",
      outline_only: Boolean(opts?.outlineOnly),
    }),
    listResearchTasks: async () => ({ items: [] }),
    getResearchTaskContext: async (taskId) => ({ research_task_id: taskId, customer_id: 101, execution_contract: "external_research_run_v1", fact_contract: {version:"registered_research_facts_v1"} }),
    getCustomerOutreachContext: async (customerId) => ({ customer_id: customerId, current_profile_version_id: 33 }),
    claimResearchTask: async (taskId) => ({
      research_task_id: taskId,
      agent_run_id: 901,
      customer_id: 101,
      input_hash: "a".repeat(64),
      lease_token: researchLeaseToken,
      lease_expires_at: "2026-08-11T12:00:00Z",
    }),
    heartbeatResearchTask: async () => ({ renewed: true }),
    submitResearchIndustryGate: async (_taskId, receivedLease) => {
      submittedResearchLease = receivedLease;
      return { gate_status: "passed" };
    },
    appendResearchFacts: async (_taskId, receivedLease) => {
      submittedResearchLease = receivedLease;
      return { evidence_refs: [{ evidence_ref: "fact:8", evidence_content_hash: "b".repeat(64) }] };
    },
    completeResearchTask: async (_taskId, receivedLease) => {
      submittedResearchLease = receivedLease;
      return { task_status: "completed" };
    },
    failResearchTask: async () => ({ task_status: "failed" }),
  };

  const server = createServer(arkClient);
  const client = new Client({ name: "ark-sales-test", version: "1.0.0" });
  const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair();
  t.after(async () => {
    await client.close();
    await server.close();
  });
  await Promise.all([server.connect(serverTransport), client.connect(clientTransport)]);

  const listed = await client.listTools();
  assert.deepEqual(
    listed.tools.map(({ name }) => name).sort(),
    [
      "ark_append_research_facts",
      "ark_claim_research_task",
      "ark_claim_search_job",
      "ark_complete_research_task",
      "ark_complete_search_job",
      "ark_fail_research_task",
      "ark_fail_search_job",
      "ark_get_customer_outreach_context",
      "ark_get_knowledge_document",
      "ark_get_knowledge_section",
      "ark_get_research_task_context",
      "ark_get_search_job_context",
      "ark_heartbeat_research_task",
      "ark_heartbeat_search_job",
      "ark_list_knowledge_catalog",
      "ark_list_research_tasks",
      "ark_list_search_jobs",
      "ark_monid_run",
      "ark_search_knowledge",
      "ark_submit_candidates",
      "ark_submit_research_industry_gate",
      "ark_username_scan",
    ],
  );

  const claim = await client.callTool({ name: "ark_claim_search_job", arguments: { job_id: 42 } });
  assert.equal(claim.structuredContent.lease_held, true);
  assert.doesNotMatch(JSON.stringify(claim), new RegExp(leaseToken));

  await client.callTool({
    name: "ark_submit_candidates",
    arguments: {
      job_id: 42,
      request_key: "job-42-batch-1",
      candidates: [{
        score: 72,
        score_reasons: [{ dimension: "product_fit", reason: "Official catalog lists matching products", source_url: "https://example-industrial.test/about" }],
        name: "Example Industrial",
        website: "https://example-industrial.test",
        source_url: "https://example-industrial.test/about",
        captured_at: "2026-08-11T10:00:00+08:00",
      }],
    },
  });
  assert.equal(submittedLease, leaseToken);

  const researchClaim = await client.callTool({
    name: "ark_claim_research_task", arguments: { research_task_id: 7 },
  });
  assert.equal(researchClaim.structuredContent.lease_held, true);
  assert.equal(researchClaim.structuredContent.customer_id, 101);
  assert.doesNotMatch(JSON.stringify(researchClaim), new RegExp(researchLeaseToken));
  const gate = await client.callTool({
    name: "ark_submit_research_industry_gate",
    arguments: {
      research_task_id: 7,
      industry_relevance: "core",
      reason: "Official catalog match.",
      business_type: "salon",
    },
  });
  assert.equal(gate.structuredContent.gate_status, "passed");
  const outreachContext = await client.callTool({
    name: "ark_get_customer_outreach_context", arguments: { customer_id: 101 },
  });
  assert.equal(outreachContext.structuredContent.current_profile_version_id, 33);
  await client.callTool({
    name: "ark_append_research_facts",
    arguments: {
      research_task_id: 7,
      agent_run_id: 55,
      facts: [{
        fact_key: "business.industry",
        value_type: "string",
        value: "hair extensions",
        fact_layer: "source",
        confidence: 0.9,
        source_system: "public_web",
        source_entity_type: "company_page",
        external_record_id: "catalog-1",
        source_url: "https://example-industrial.test/catalog",
        observed_at: "2026-08-11T10:00:00+08:00",
      }],
    },
  });
  assert.equal(submittedResearchLease, researchLeaseToken);

  const catalogRes = await client.callTool({ name: "ark_list_knowledge_catalog", arguments: {} });
  assert.equal(catalogRes.structuredContent.type_counts.product, 1);

  const secRes = await client.callTool({ name: "ark_get_knowledge_section", arguments: { document_id: 7, section_index: 0 } });
  assert.equal(secRes.structuredContent.content_hash, "c".repeat(64));

  const docOutline = await client.callTool({ name: "ark_get_knowledge_document", arguments: { document_id: 7, outline_only: true } });
  assert.equal(docOutline.structuredContent.outline_only, true);

  // Paired section_index without content_hash must be rejected by Zod schema
  const partialRefComplete = await client.callTool({
    name: "ark_complete_research_task",
    arguments: {
      research_task_id: 7,
      result_json: {
        schema_version: "customer_research_v1",
        input_hash: "a".repeat(64),
        claims: [{ claim_id: "claim_1", section: "identity", statement: "Valid salon buyer", citation_ids: ["citation_1"] }],
        citations: [{ citation_id: "citation_1", claim_id: "claim_1", tool_call_id: "t1", evidence_ref: "fact:8", evidence_content_hash: "b".repeat(64) }],
        knowledge_references: [{ document_id: 7, revision_id: 9, version_no: 2, section_index: 0 }],
        evidence_fact_ids: [8],
      },
    },
  });
  assert.equal(partialRefComplete.isError, true);

  const fullSectionRefComplete = await client.callTool({
    name: "ark_complete_research_task",
    arguments: {
      research_task_id: 7,
      result_json: {
        schema_version: "customer_research_v1",
        input_hash: "a".repeat(64),
        claims: [{ claim_id: "claim_1", section: "identity", statement: "Valid salon buyer", citation_ids: ["citation_1"] }],
        citations: [{ citation_id: "citation_1", claim_id: "claim_1", tool_call_id: "t1", evidence_ref: "fact:8", evidence_content_hash: "b".repeat(64) }],
        knowledge_references: [{ document_id: 7, revision_id: 9, version_no: 2, section_index: 0, content_hash: "c".repeat(64) }],
        evidence_fact_ids: [8],
      },
    },
  });
  assert.equal(fullSectionRefComplete.isError, undefined);
});

test("knowledge tools describe and pass through section_text_truncated, omitted_redlines, and en_text_truncated", async (t) => {
  const searchPayload = {
    count: 4,
    items: [
      {
        document_id: 7,
        revision_id: 9,
        version_no: 2,
        library_id: 1,
        section_index: 1,
        audience: "redline",
        is_redline_companion: true,
        evidence_ref: "knowledge:7:9:1",
        section_text_truncated: true,
      },
      {
        document_id: 7,
        revision_id: 9,
        version_no: 2,
        library_id: 1,
        section_index: 4,
        audience: "redline",
        is_redline_companion: false,
        evidence_ref: "knowledge:7:9:4",
        section_text_truncated: true,
      },
    ],
    redlines: [
      {
        evidence_ref: "knowledge:7:9:1",
        title: "Redline 1",
        section_text: "Mandatory rule...",
        section_text_truncated: true,
      },
      {
        evidence_ref: "knowledge:7:9:4",
        title: "Redline 4",
        snippet: "Extra rule…",
        section_text_truncated: true,
      },
      {
        evidence_ref: "knowledge:7:9:5",
      },
    ],
    omitted_redlines: 2,
    omitted_redline_refs: ["knowledge:7:9:6", "knowledge:7:9:7"],
    truncated: true,
    generation: 2,
    evidence_refs: [
      { evidence_ref: "knowledge:7:9:1", content_hash: "a".repeat(64) },
      { evidence_ref: "knowledge:7:9:4", content_hash: "b".repeat(64) },
    ],
  };
  const sectionPayload = {
    document_id: 7,
    revision_id: 9,
    version_no: 2,
    section_index: 1,
    content_hash: "c".repeat(64),
    section_text: "Trimmed body…",
    section_text_truncated: true,
    en_text: "Trimmed English…",
    en_text_truncated: true,
    redline_companions: [],
  };

  const arkClient = new ArkClient(
    { baseUrl: "http://ark.local", token: "secret-token", agentId: "openclaw-test" },
    async (url) => {
      if (String(url).includes("/agent/knowledge/search")) {
        return new Response(JSON.stringify({ code: 200, data: searchPayload }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (String(url).includes("/agent/knowledge/sections")) {
        return new Response(JSON.stringify({ code: 200, data: sectionPayload }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      throw new Error(`Unexpected URL: ${url}`);
    },
  );

  const server = createServer(arkClient);
  const client = new Client({ name: "ark-sales-knowledge-flags-test", version: "1.0.0" });
  const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair();
  t.after(async () => {
    await client.close();
    await server.close();
  });
  await Promise.all([server.connect(serverTransport), client.connect(clientTransport)]);

  const listed = await client.listTools();
  const toolsByName = new Map(listed.tools.map((tool) => [tool.name, tool]));
  const searchDesc = toolsByName.get("ark_search_knowledge")?.description || "";
  const sectionDesc = toolsByName.get("ark_get_knowledge_section")?.description || "";
  assert.match(searchDesc, /section_text_truncated/);
  assert.match(searchDesc, /omitted_redlines/);
  assert.match(searchDesc, /omitted_redline_refs/);
  assert.match(searchDesc, /\{evidence_ref\}/);
  assert.match(sectionDesc, /section_text_truncated/);
  assert.match(sectionDesc, /en_text_truncated/);

  const searchRes = await client.callTool({
    name: "ark_search_knowledge",
    arguments: { query: "redline", limit: 10 },
  });
  assert.equal(searchRes.isError, undefined);
  assert.equal(searchRes.structuredContent.omitted_redlines, 2);
  assert.deepEqual(searchRes.structuredContent.omitted_redline_refs, ["knowledge:7:9:6", "knowledge:7:9:7"]);
  assert.equal(searchRes.structuredContent.truncated, true);
  assert.equal(searchRes.structuredContent.redlines[0].section_text_truncated, true);
  assert.equal(searchRes.structuredContent.redlines[1].section_text_truncated, true);
  assert.equal(searchRes.structuredContent.redlines[1].snippet, "Extra rule…");
  assert.deepEqual(searchRes.structuredContent.redlines[2], { evidence_ref: "knowledge:7:9:5" });
  const searchTextJson = JSON.parse(searchRes.content[0].text);
  assert.equal(searchTextJson.omitted_redlines, 2);
  assert.deepEqual(searchTextJson.omitted_redline_refs, ["knowledge:7:9:6", "knowledge:7:9:7"]);
  assert.equal(searchTextJson.redlines[0].section_text_truncated, true);
  assert.equal(searchTextJson.redlines[1].section_text_truncated, true);

  const secRes = await client.callTool({
    name: "ark_get_knowledge_section",
    arguments: { document_id: 7, section_index: 1 },
  });
  assert.equal(secRes.isError, undefined);
  assert.equal(secRes.structuredContent.section_text_truncated, true);
  assert.equal(secRes.structuredContent.en_text_truncated, true);
  const secTextJson = JSON.parse(secRes.content[0].text);
  assert.equal(secTextJson.section_text_truncated, true);
  assert.equal(secTextJson.en_text_truncated, true);
});
