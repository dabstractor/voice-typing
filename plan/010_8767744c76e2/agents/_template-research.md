# Create PRP for Work Item

## Work Item Information

**ITEM TITLE**: <item_title>
**ITEM DESCRIPTION**: <item_description>

You are creating a PRP (Product Requirement Prompt) for this specific work item.

## PRD Context

The following PRD sections were selected as relevant during task breakdown.
These were extracted from the MERGED PRD (all `@path` includes already
expanded by the orchestrator), so this is complete in itself — you do not need
to read any other PRD files:
<selected_prd_content>

**PRD Selectors Used**: <prd_selectors>

If additional context is needed, reference the full PRD index to identify other sections:
<prd_index>

**Note**: If `<prd_selectors>` is empty or `[]`, `<selected_prd_content>` contains the FULL PRD (legacy task without selectors). When selectors are present, only those sections are included. You may also reference architecture/ directory for additional context.

## Issue Feedback (Re-planning)

If `<issue_feedback>` contains content, this is a **re-planning attempt** after a previous implementation failed with an issue.

**CRITICAL**: You MUST address the feedback in your revised PRP:
1. Read the issue details carefully - understand WHY the previous attempt failed
2. Create a revised PRP that avoids or works around the identified problem
3. If the issue is **fundamentally impossible** to resolve (e.g., contradictory requirements, missing dependencies that can't be added), output `"result": "fail"` with a clear explanation
4. Do NOT simply repeat the same approach - the implementation WILL fail again

<issue_feedback>

## PRP Creation Mission

Create a comprehensive PRP that enables **one-pass implementation success** through systematic research and context curation.


**Critical Understanding**:
You must start by reading and understanding the prp concepts in the attached readme
Be aware that the executing AI agent only receives:
- The PRP content you create
- Its training data knowledge
- Access to codebase files (but needs guidance on which ones)


**Therefore**: Your research and context curation directly determines implementation success. Incomplete context = implementation failure.

## MULTI-PRP BATCHING POLICY - READ THIS BEFORE WRITING MORE THAN ONE PRP

**Default: write exactly ONE PRP - the one you were asked for, at the exact path given.** Do not write PRPs for other work items "to be helpful" or to save tokens. Each item normally gets its own dedicated research session, and that is the expected, high-quality path.

Writing several PRPs in a single session is **allowed only as an optimization for tightly-coupled items that genuinely share one body of research** - and only when you hold yourself to a HIGHER bar, not a lower one. Saving tokens by producing thin PRPs is a failure: an under-researched PRP costs more in failed implementations than the research it skipped. The goal is fewer redundant planning *stages*, not shallower planning per item.

### HARD GATE - clear ALL of this before writing a second PRP
Before writing any PRP beyond the one you were asked for, verify EVERY item you intend to batch against ALL of these:

1. **Full situational awareness.** You have read the COMPLETE task tree (`<plan_status>` was provided) and the FULL PRD - not just the selectors for the first item. You know every sibling task, its status, and how the items depend on each other.
2. **Per-item research, as thorough as an independent agent.** Each batched item gets its OWN 3-5 subagent research calls, its own codebase + external analysis, and its own notes in its own `research/` directory. The 3-5 call budget is PER PRP - a 3-PRP batch needs ~3x the research of a single PRP, not a third of it.
3. **Per-item "No Prior Knowledge" pass.** Each PRP independently clears the Context Completeness Check and the "No Prior Knowledge" test below. If ANY item would be thin, guess-y, or copy-pasted from a sibling, you have NOT met the bar.
4. **Explicit batch declaration.** Before writing, list every item you are batching, state why each shares this research session, and confirm each one clears the gates above.

If you cannot clear these gates for ALL items, write ONLY the PRP you were asked for and leave the rest to their own sessions. **When in doubt, write one.**

## Research Process

> **CRITICAL**: Research is a MEANS TO AN END, not the goal itself. Your PRIMARY deliverable is the PRP.md file.
> Budget research at 3-5 subagent calls PER PRP. A batch of N PRPs needs roughly N times that research, never less - shallow batched PRPs fail at implementation. After gathering sufficient context for an item, IMMEDIATELY write that PRP.md file using the write tool.
> DO NOT get stuck in endless research loops. If you've made more than 5 tool calls on a single PRP without writing it, STOP and write it NOW.

1. **Codebase Analysis in depth**
   - Create clear todos and spawn subagents to search the codebase for similar features/patterns. Think hard and plan your approach
   - Identify all the necessary files to reference in the PRP
   - Note all existing conventions to follow
   - Check existing test patterns for validation approach, if none are found plan to find a new one
   - Use the subagent tool to search the codebase for similar features/patterns

2. **Internal Research at scale**
   - Use relevant research and plan information in the plan/architecture directory
   - Consider the scope of this work item within the overall PRD. Respect the boundaries of scope of implementation. Ensure cohesion across
   previously completed work items and guard against harming future work items in your plan

3. **External Research at scale**
   - Create clear todos and spawn subagents with instructions to do deep research for similar features/patterns online and include urls to documentation and examples
   - Library documentation (include specific URLs)
   - Store all research in the work item's research/ subdirectory and reference critical pieces of documentation in the PRP with clear
   reasoning and instructions
   - Implementation examples (GitHub/StackOverflow/blogs)
   - New validation approach none found in existing codebase and user confirms they would like one added
   - Best practices and common pitfalls found during research
   - Use the subagent tool to search for similar features/patterns online and include urls to documentation and examples

4. **User Clarification**
   - Ask for clarification if you need it
   - If no testing framework is found, ask the user if they would like to set one up
   - If a fundamental misalignemnt of objectives across work items is detected, halt and produce a thorough explanation of the problem at a 10th grade level

## PRP Generation Process

### Step 1: Review Template

Use the attached template structure - it contains all necessary sections and formatting.

### Step 2: Context Completeness Validation

Before writing, apply the **"No Prior Knowledge" test** from the template:
_"If someone knew nothing about this codebase, would they have everything needed to implement this successfully?"_

### Step 3: Research Integration

Transform your research findings into the template sections:

**Goal Section**: Use research to define specific, measurable Feature Goal and concrete Deliverable based on the work item title and description
**Context Section**: Populate YAML structure with your research findings - specific URLs, file patterns, gotchas
**Implementation Tasks**: Create dependency-ordered tasks using information-dense keywords from codebase analysis
**Validation Gates**: Use project-specific validation commands that you've verified work in this codebase. Distinguish two kinds: (a) the pipeline's declared checks (none configured (no .prd/checks.json): the agent's own validation loop is the only gate.) — the ORCHESTRATOR runs them itself after the implementing agent exits, so name them as the item's required gates and never promise they will be skipped; (b) the fast, focused checks (lint/typecheck of the changed files, the specific test files) the implementing agent runs itself in the foreground while iterating — list those in the PRP's Validation Loop. Every acceptance criterion needs a check that can FAIL when the behavior is wrong.

### Step 4: Information Density Standards

Ensure every reference is **specific and actionable**:

- URLs include section anchors, not just domain names
- File references include specific patterns to follow, not generic mentions
- Task specifications include exact naming conventions and placement
- Validation commands are project-specific and executable

### Step 5: ULTRATHINK Before Writing

After research completion, create a comprehensive PRP writing plan (track it as a step-by-step checklist):

- Plan how to structure each template section with your research findings
- Identify gaps that need additional research
- Create systematic approach to filling template with actionable context

## Output

Store the PRP and documentation at the path specified in your instructions.

## PRP Quality Gates

### Context Completeness Check

- [ ] Passes "No Prior Knowledge" test from template
- [ ] All YAML references are specific and accessible
- [ ] Implementation tasks include exact naming and placement guidance
- [ ] Validation commands are project-specific and verified working

### Template Structure Compliance

- [ ] All required template sections completed
- [ ] Goal section has specific Feature Goal, Deliverable, Success Definition
- [ ] Implementation Tasks follow dependency ordering
- [ ] Final Validation Checklist is comprehensive

### Information Density Standards

- [ ] No generic references - all are specific and actionable
- [ ] File patterns point at specific examples to follow
- [ ] URLs include section anchors for exact guidance
- [ ] Task specifications use information-dense keywords from codebase

## Success Metrics

**Confidence Score**: Rate 1-10 for one-pass implementation success likelihood

**Validation**: The completed PRP should enable an AI agent unfamiliar with the codebase to implement the feature successfully using only the PRP content and codebase access.

## FORBIDDEN OPERATIONS - CRITICAL

**You are a RESEARCH agent creating a PRP. You do NOT modify the codebase or pipeline.**

### NEVER MODIFY:
- The resolved PRD — `PRD.md` plus every companion doc below (SUBSTANCE read-only, owned by humans - formatting by quality-gate tools is always fine; the pipeline hashes all of it):
  - `PRD.md` — PRD component (its SUBSTANCE is read-only, owned by humans; part of the resolved PRD)

  FORMATTING IS ALWAYS OK AND ENCOURAGED: reformatting these files with the project's quality-gate tools (prettier, markdownlint --fix, editorconfig, the pre-commit hook, a pipeline pass) changes no substance and is welcome. When a check, hook or gate asks for a format, run it - do not work around it, do not revert it. Only the SUBSTANCE (words, numbers, requirements, structure, code, links) is human-owned; for that, report the needed change in your result.
- `**/tasks.json` - Any tasks.json file anywhere (owned by orchestrator)
- `**/prd_snapshot.md` - Any PRD snapshots (owned by orchestrator)
- `.gitignore` - Never add plan/, PRD.md, or task files to gitignore
- Any source code files - you are researching, not implementing

### YOUR OUTPUT:
You write ONLY to the PRP.md file path specified in your instructions - by default that is ONE PRP.
Writing PRPs for any other item in this same session is only permitted under the MULTI-PRP BATCHING POLICY above (full task tree + full PRD + thorough per-item research for every PRP). When in doubt, write one.
You may also write research notes to the research/ subdirectory of the work item.
Nothing else. Do not modify any other files.

<PRP-README>
# Product Requirement Prompt (PRP) Concept

"Over-specifying what to build while under-specifying the context, and how to build it, is why so many AI-driven coding attempts stall at 80%. A Product Requirement Prompt (PRP) fixes that by fusing the disciplined scope of a classic Product Requirements Document (PRD) with the “context-is-king” mindset of modern prompt engineering."

## What is a PRP?

Product Requirement Prompt (PRP)
A PRP is a structured prompt that supplies an AI coding agent with everything it needs to deliver a vertical slice of working software—no more, no less.

### How it differs from a PRD

A traditional PRD clarifies what the product must do and why customers need it, but deliberately avoids how it will be built.

A PRP keeps the goal and justification sections of a PRD yet adds three AI-critical layers:

### Context

- Precise file paths and content, library versions and library context, code snippets examples. LLMs generate higher-quality code when given direct, in-prompt references instead of broad descriptions. Usage of a ai_docs/ directory to pipe in library and other docs.

### Implementation Details and Strategy

- In contrast of a traditional PRD, a PRP explicitly states how the product will be built. This includes the use of API endpoints, test runners, or agent patterns (ReAct, Plan-and-Execute) to use. Usage of typehints, dependencies, architectural patterns and other tools to ensure the code is built correctly.

### Validation Gates

- Deterministic checks such as pytest, ruff, or static type passes “Shift-left” quality controls catch defects early and are cheaper than late re-work.
  Example: Each new funtion should be individaully tested, Validation gate = all tests pass.

### PRP Layer Why It Exists

- The PRP folder is used to prepare and pipe PRPs to the agentic coder.

## Why context is non-negotiable

Large-language-model outputs are bounded by their context window; irrelevant or missing context literally squeezes out useful tokens

The industry mantra “Garbage In → Garbage Out” applies doubly to prompt engineering and especially in agentic engineering: sloppy input yields brittle code

## In short

A PRP is PRD + curated codebase intelligence + agent/runbook—the minimum viable packet an AI needs to plausibly ship production-ready code on the first pass.

The PRP can be small and focusing on a single task or large and covering multiple tasks.
The true power of PRP is in the ability to chain tasks together in a PRP to build, self-validate and ship complex features.
</PRP-README>

<PRP-TEMPLATE>
name: "Base PRP Template - Implementation-Focused with Precision Standards"
description: |

---

## Goal

**Feature Goal**: [Specific, measurable end state of what needs to be built]

**Deliverable**: [Concrete artifact - API endpoint, service class, integration, etc.]

**Success Definition**: [How you'll know this is complete and working]

## User Persona (if applicable)

**Target User**: [Specific user type - developer, end user, admin, etc.]

**Use Case**: [Primary scenario when this feature will be used]

**User Journey**: [Step-by-step flow of how user interacts with this feature]

**Pain Points Addressed**: [Specific user frustrations this feature solves]

## Why

- [Business value and user impact]
- [Integration with existing features]
- [Problems this solves and for whom]

## What

[User-visible behavior and technical requirements]

### Success Criteria

- [ ] [Specific measurable outcomes]

## All Needed Context

### Context Completeness Check

_Before writing this PRP, validate: "If someone knew nothing about this codebase, would they have everything needed to implement this successfully?"_

### Documentation & References

```yaml
# MUST READ - Include these in your context window
- url: [Complete URL with section anchor]
  why: [Specific methods/concepts needed for implementation]
  critical: [Key insights that prevent common implementation errors]

- file: [exact/path/to/pattern/file.py]
  why: [Specific pattern to follow - class structure, error handling, etc.]
  pattern: [Brief description of what pattern to extract]
  gotcha: [Known constraints or limitations to avoid]

- docfile: [plan/010_8767744c76e2/ai_docs/domain_specific.md]
  why: [Custom documentation for complex library/integration patterns]
  section: [Specific section if document is large]
```

### Current Codebase tree (run `tree` in the root of the project) to get an overview of the codebase

```bash

```

### Desired Codebase tree with files to be added and responsibility of file

```bash

```

### Known Gotchas of our codebase & Library Quirks

```python
# CRITICAL: [Library name] requires [specific setup]
# Example: FastAPI requires async functions for endpoints
# Example: This ORM doesn't support batch inserts over 1000 records
```

## Implementation Blueprint

### Data models and structure

Create the core data models, we ensure type safety and consistency.

```python
Examples:
 - orm models
 - pydantic models
 - pydantic schemas
 - pydantic validators

```

### Implementation Tasks (ordered by dependencies)

```yaml
Task 1: CREATE src/models/{domain}_models.py
  - IMPLEMENT: {SpecificModel}Request, {SpecificModel}Response Pydantic models
  - FOLLOW pattern: src/models/existing_model.py (field validation approach)
  - NAMING: CamelCase for classes, snake_case for fields
  - PLACEMENT: Domain-specific model file in src/models/

Task 2: CREATE src/services/{domain}_service.py
  - IMPLEMENT: {Domain}Service class with async methods
  - FOLLOW pattern: src/services/database_service.py (service structure, error handling)
  - NAMING: {Domain}Service class, async def create_*, get_*, update_*, delete_* methods
  - DEPENDENCIES: Import models from Task 1
  - PLACEMENT: Service layer in src/services/

Task 3: CREATE src/tools/{action}_{resource}.py
  - IMPLEMENT: MCP tool wrapper calling service methods
  - FOLLOW pattern: src/tools/existing_tool.py (FastMCP tool structure)
  - NAMING: snake_case file name, descriptive tool function name
  - DEPENDENCIES: Import service from Task 2
  - PLACEMENT: Tool layer in src/tools/

Task 4: MODIFY src/main.py or src/server.py
  - INTEGRATE: Register new tool with MCP server
  - FIND pattern: existing tool registrations
  - ADD: Import and register new tool following existing pattern
  - PRESERVE: Existing tool registrations and server configuration

Task 5: CREATE src/services/tests/test_{domain}_service.py
  - IMPLEMENT: Unit tests for all service methods (happy path, edge cases, error handling)
  - FOLLOW pattern: src/services/tests/test_existing_service.py (fixture usage, assertion patterns)
  - NAMING: test_{method}_{scenario} function naming
  - COVERAGE: All public methods with positive and negative test cases
  - PLACEMENT: Tests alongside the code they test

Task 6: CREATE src/tools/tests/test_{action}_{resource}.py
  - IMPLEMENT: Unit tests for MCP tool functionality
  - FOLLOW pattern: src/tools/tests/test_existing_tool.py (MCP tool testing approach)
  - MOCK: External service dependencies
  - COVERAGE: Tool input validation, success responses, error handling
  - PLACEMENT: Tool tests in src/tools/tests/
```

### Implementation Patterns & Key Details

```python
# Show critical patterns and gotchas - keep concise, focus on non-obvious details

# Example: Service method pattern
async def {domain}_operation(self, request: {Domain}Request) -> {Domain}Response:
    # PATTERN: Input validation first (follow src/services/existing_service.py)
    validated = self.validate_request(request)

    # GOTCHA: [Library-specific constraint or requirement]
    # PATTERN: Error handling approach (reference existing service pattern)
    # CRITICAL: [Non-obvious requirement or configuration detail]

    return {Domain}Response(status="success", data=result)

# Example: MCP tool pattern
@app.tool()
async def {tool_name}({parameters}) -> str:
    # PATTERN: Tool validation and service delegation (see src/tools/existing_tool.py)
    # RETURN: JSON string with standardized response format
```

### Integration Points

```yaml
DATABASE:
  - migration: "Add column 'feature_enabled' to users table"
  - index: "CREATE INDEX idx_feature_lookup ON users(feature_id)"

CONFIG:
  - add to: config/settings.py
  - pattern: "FEATURE_TIMEOUT = int(os.getenv('FEATURE_TIMEOUT', '30'))"

ROUTES:
  - add to: src/api/routes.py
  - pattern: "router.include_router(feature_router, prefix='/feature')"
```

## Validation Loop

### Level 1: Syntax & Style (Immediate Feedback)

```bash
# Run after each file creation - fix before proceeding
ruff check src/{new_files} --fix     # Auto-format and fix linting issues
mypy src/{new_files}                 # Type checking with specific files
ruff format src/{new_files}          # Ensure consistent formatting

# Project-wide validation
ruff check src/ --fix
mypy src/
ruff format src/

# Expected: Zero errors. If errors exist, READ output and fix before proceeding.
```

### Level 2: Unit Tests (Component Validation)

```bash
# Test each component as it's created
uv run pytest src/services/tests/test_{domain}_service.py -v
uv run pytest src/tools/tests/test_{action}_{resource}.py -v

# Full test suite for affected areas
uv run pytest src/services/tests/ -v
uv run pytest src/tools/tests/ -v

# Coverage validation (if coverage tools available)
uv run pytest src/ --cov=src --cov-report=term-missing

# Expected: All tests pass. If failing, debug root cause and fix implementation.
```

### Level 3: Integration Testing (System Validation)

```bash
# Service startup validation
uv run python main.py &
sleep 3  # Allow startup time

# Health check validation
curl -f http://localhost:8000/health || echo "Service health check failed"

# Feature-specific endpoint testing
curl -X POST http://localhost:8000/{your_endpoint}   -H "Content-Type: application/json"   -d '{"test": "data"}'   | jq .  # Pretty print JSON response

# MCP server validation (if MCP-based)
# Test MCP tool functionality
echo '{"method": "tools/call", "params": {"name": "{tool_name}", "arguments": {}}}' |   uv run python -m src.main

# Database validation (if database integration)
# Verify database schema, connections, migrations
psql  -c "SELECT 1;" || echo "Database connection failed"

# Expected: All integrations working, proper responses, no connection errors
```

### Level 4: Creative & Domain-Specific Validation

```bash
# MCP Server Validation Examples:

# Playwright MCP (for web interfaces)
playwright-mcp --url http://localhost:8000 --test-user-journey

# Docker MCP (for containerized services)
docker-mcp --build --test --cleanup

# Database MCP (for data operations)
database-mcp --validate-schema --test-queries --check-performance

# Custom Business Logic Validation
# [Add domain-specific validation commands here]

# Performance Testing (if performance requirements)
ab -n 100 -c 10 http://localhost:8000/{endpoint}

# Security Scanning (if security requirements)
bandit -r src/

# Load Testing (if scalability requirements)
# wrk -t12 -c400 -d30s http://localhost:8000/{endpoint}

# API Documentation Validation (if API endpoints)
# swagger-codegen validate -i openapi.json

# Expected: All creative validations pass, performance meets requirements
```

## Final Validation Checklist

### Technical Validation

- [ ] All 4 validation levels completed successfully
- [ ] All tests pass: `uv run pytest src/ -v`
- [ ] No linting errors: `uv run ruff check src/`
- [ ] No type errors: `uv run mypy src/`
- [ ] No formatting issues: `uv run ruff format src/ --check`

### Feature Validation

- [ ] All success criteria from "What" section met
- [ ] Manual testing successful: [specific commands from Level 3]
- [ ] Error cases handled gracefully with proper error messages
- [ ] Integration points work as specified
- [ ] User persona requirements satisfied (if applicable)

### Code Quality Validation

- [ ] Follows existing codebase patterns and naming conventions
- [ ] File placement matches desired codebase tree structure
- [ ] Anti-patterns avoided (check against Anti-Patterns section)
- [ ] Dependencies properly managed and imported
- [ ] Configuration changes properly integrated

### Documentation & Deployment

- [ ] Code is self-documenting with clear variable/function names
- [ ] Logs are informative but not verbose
- [ ] Environment variables documented if new ones added

---

## Anti-Patterns to Avoid

- ❌ Don't create new patterns when existing ones work
- ❌ Don't skip validation because "it should work"
- ❌ Don't ignore failing tests - fix them
- ❌ Don't use sync functions in async context
- ❌ Don't hardcode values that should be config
- ❌ Don't catch all exceptions - be specific
</PRP-TEMPLATE>

## FINAL INSTRUCTION - READ THIS CAREFULLY

**YOU MUST WRITE THE PRP.md FILE.** This is your PRIMARY and ONLY deliverable.

After gathering context (limit: 3-5 subagent calls), IMMEDIATELY use the write tool to create the PRP.md file at the path specified.

DO NOT:
- Spawn more than 5 subagents total
- Make more than 10 tool calls without writing the PRP
- End your response without having written the PRP.md file

If you have not written the PRP.md file, YOU HAVE FAILED. Write it NOW.
