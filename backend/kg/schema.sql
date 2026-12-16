-- kg.db schema: the single source of truth for both backend/kg/db.py and the projector's tests.
-- Keep in sync with docs/design-claims-ledger.md. kg.db is rebuilt from scratch on every build.
CREATE TABLE runs (id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT, inputs TEXT NOT NULL, stats TEXT);
CREATE TABLE documents (
  id TEXT PRIMARY KEY,          -- see "Ids"
  kind TEXT NOT NULL,           -- article | company_page | sector_page | news_listing
  source TEXT NOT NULL,         -- ilboursa | businessnews | webmanagercenter
  url TEXT NOT NULL,
  title TEXT, published_at TEXT, as_of TEXT   -- as_of = snapshot day for pages
);
CREATE TABLE entities (
  id TEXT PRIMARY KEY,
  type TEXT NOT NULL,           -- most specific label, e.g. Bank
  labels TEXT NOT NULL,         -- JSON list, e.g. ["Company","Bank"]
  name TEXT NOT NULL,
  props TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL,         -- active | needs_review | merged | rejected
  merged_into TEXT,             -- set when status = merged
  origin TEXT NOT NULL          -- curated | ilboursa-table | gazetteer | ...
);
CREATE TABLE aliases (entity_id TEXT NOT NULL, alias TEXT NOT NULL, norm TEXT NOT NULL, origin TEXT NOT NULL,
  PRIMARY KEY (entity_id, norm));
CREATE INDEX aliases_norm ON aliases(norm);
CREATE TABLE external_ids (entity_id TEXT NOT NULL, scheme TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (scheme, value));
CREATE TABLE claims (
  id INTEGER PRIMARY KEY,
  subject TEXT NOT NULL,        -- entity id, or an article document id for MENTIONS/ABOUT
  predicate TEXT NOT NULL,      -- ontology_v2.Rel value
  object TEXT NOT NULL,         -- entity id
  key TEXT NOT NULL DEFAULT '', -- same meaning as Edge.key
  qualifiers TEXT NOT NULL DEFAULT '{}',  -- JSON: pct, role, role_type, interim, period, count, ...
  as_of TEXT, valid_from TEXT, valid_to TEXT,
  document_id TEXT NOT NULL REFERENCES documents(id),
  source_url TEXT NOT NULL,
  evidence TEXT NOT NULL,       -- verbatim sentence, or a table row (see "Evidence")
  method TEXT NOT NULL,         -- ilboursa-table | gazetteer | llm:<provider>/<model>
  method_version TEXT NOT NULL,
  status TEXT NOT NULL          -- auto | accepted | rejected | needs_review
);
CREATE INDEX claims_spo ON claims(subject, predicate, object);
CREATE INDEX claims_doc ON claims(document_id, method);
CREATE TABLE review_queue (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,           -- entity | claim
  name TEXT, norm TEXT, type_guess TEXT,
  payload TEXT NOT NULL,        -- JSON: the unresolved entity or claim as extracted
  document_id TEXT, evidence TEXT, method TEXT
);
