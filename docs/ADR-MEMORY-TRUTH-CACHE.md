# ADR: memory truth lives in files; indexes are caches

- **Status:** accepted (2026-11-30)
- **Context:** AGENTS.md §14 requires memory that is structured, searchable,
  manageable, privacy-conscious, and separate from raw conversation history.
  The current store (`personal_agent/memory/store.py`) keeps everything in the
  main SQLite database with hash embeddings: there is no user-readable source,
  no rebuild guarantee, no provenance or supersede chain, and writes are
  scattered across callers.
- **Decision:** one Markdown file per memory is the single source of truth.
  Every index (the main `memories` table, the FTS5 search index, embeddings) is
  a disposable cache that can be rebuilt from those files.
- **Source of the pattern:** `tigerless-labs/agent-memory` (MIT), source read via
  Composio GitHub. See `docs/GITHUB_REFERENCES.md`.

## Invariants

1. **Files are truth; every index is a rebuildable cache.** Deleting the index
   and rebuilding loses no knowledge.
2. **Single write path:** validate → hash-diff → reindex. Callers never write
   the cache directly.
3. **Reads never mutate truth files.** Usage goes to an access log.
4. **Raw material is append-only.** Invalidation marks a file; superseded files
   stay available for history reads.
5. **No LLM client in the core.** Extraction stays in the caller.
6. **Manage never destroys information unattended.** Deletion is a human action
   and archives the file rather than erasing it.
7. **File boundary = invalidation atom.** A memory is active or invalid, never
   partially stale.
8. **Adapters carry zero algorithm.** API, chat loop and future CLI collapse to
   the same core calls.
9. **Keep the public contract stable.** `save_memory`, `search_memories`,
   `update_memory`, `delete_memory` and the `Memory` dataclass do not change in
   this slice.

## Layout

```
data/memory/
  preference/<id>.md      # active truth
  identity/<id>.md
  archive/<id>.md         # invalid / superseded, not in active retrieval
  .index/index.db         # disposable FTS5 + record index
```

Each file: JSON frontmatter between `---` lines (id, category, source, created,
updated, expires_at, valid_from, invalid_at, superseded_by, provenance, weight,
links), then the memory text as the body. JSON avoids a YAML dependency and is
strictly validated on read.

## Scope

MEM-0 implements the file store, the rebuildable index, and the compatibility
layer. Ranking upgrades (RRF/vector fusion), the sleep-time Manage layer, and
migration of pre-existing database-only memories are follow-up slices.
