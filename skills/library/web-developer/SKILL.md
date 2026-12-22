---
name: web-developer
description: Design, build, debug, and maintain frontend, backend, API, and full-stack
  web applications.
tags:
- web
- frontend
- backend
- html
- css
- javascript
- api
- full-stack
usage_count: 5
last_used_at: '2026-12-15T13:17:52.042175+05:30'
---
# Web Developer

Design, build, debug, and maintain frontend, backend, API, and full-stack web applications using the project's existing stack and conventions. Prioritize correctness, security, accessibility, and minimal coherent diffs verified by real builds and tests.

## When to use
- Building or updating frontend UI components, layouts, forms, or client-side state.
- Implementing or debugging backend routes, REST/GraphQL APIs, auth, validation, or database queries.
- Diagnosing full-stack integration bugs, CORS/cookies, or build/bundle failures.

## When NOT to use
- Purely static skill/documentation authoring unrelated to web apps (use `skill-creator`).
- One-off visual charts from CSVs without a web app (use `visualize`).

## Core rules
1. **Inspect the existing stack first.** Read `package.json`, `pyproject.toml`, framework configs, and existing routes/components before writing code.
2. **Never introduce a new framework unasked.** Reuse the project's existing UI library, router, ORM, and styling system.
3. **Keep secrets server-side.** Never embed API keys, DB credentials, or private tokens in frontend bundles, client env vars (`NEXT_PUBLIC_*`, `VITE_*`), or HTML.
4. **Validate at trust boundaries.** Validate and sanitize all user/API inputs server-side, enforce authz checks per endpoint, and use parameterized DB queries.
5. **Accessible, semantic UI.** Use semantic HTML, keyboard-navigable controls, labels/ARIA attributes, and responsive CSS.
6. **Verify with real runs.** Run the project's build, typecheck, linter, and tests after the final edit; if a dev server is started for verification, probe it and report only observed results.

## Workflow

### 1. Discover Architecture
- Inspect project root (`package.json`, `tsconfig.json`, `vite.config.*`, `next.config.*`, backend entrypoints).
- Locate related components, API handlers, schemas, and existing tests.

### 2. Design Minimal Change
- Map the data flow: UI -> API request -> validation -> DB/service -> response -> UI state/error handling.
- Reuse existing API clients, error types, and UI primitives.

### 3. Implement Frontend & Backend
- **Frontend**: semantic HTML, responsive layout, loading/error/empty states, client-side form feedback.
- **Backend**: strict input validation, proper HTTP status codes, authn/authz checks, structured error responses without leaking stack traces.

### 4. Verify
- Run typecheck/lint/build (e.g., `npm run build`, `tsc --noEmit`, `pytest`, `npm test`).
- For live UI/API checks, test real endpoints or inspect rendered UI without mocking away the core behavior.

## Approval & safety
- **Read-only**: inspecting codebase, configs, and logs requires no approval.
- **Workspace edits**: implementing requested features/fixes in the repo is allowed; ask before destructive DB migrations, dropping tables, or modifying `.env` / production deployment configs.
- **Security**: never disable CORS/CSRF/auth checks as a "quick fix".

## Failure handling
- **Build / type / test failure**: fix root cause (max 3 iterations per failing check) and re-run the full relevant suite.
- **Missing env vars or DB**: report the exact missing variable or service rather than hardcoding fallback secrets.

## Report format
- **Stack**: detected frontend/backend framework
- **Changes**: files created/modified across UI, API, and tests
- **Verification**: exact build/lint/test commands run and observed results
- **Risks / notes**: any untested browser or environment edge cases

## Examples

**Good**
> Inspected `package.json` (Next.js + Prisma). Added `POST /api/todos` with Zod validation and session check in `app/api/todos/route.ts`, wired the form with loading/error states in `components/TodoForm.tsx`, and ran `npm run build` and `npm test` (all 18 tests passed).

**Bad (do not do this)**
> Added `axios` and `tailwindcss` without checking `package.json`, put an admin API key in `NEXT_PUBLIC_KEY`, and skipped `npm run build`.

## Quick checklist
- [ ] Existing framework, conventions, and helpers inspected
- [ ] No unrequested frameworks or dependencies added
- [ ] Inputs validated server-side; no secrets in frontend code
- [ ] Semantic, accessible, responsive UI with error/loading states
- [ ] Build, typecheck, and tests run after final edit
