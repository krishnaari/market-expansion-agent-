# Architecture and design decisions

## Production deployment on AWS

| Layer | Service | Notes |
|---|---|---|
| Landing | Amazon S3 | FCC Broadband Data Collection releases, footprint extracts, construction system exports |
| Ingestion and data quality | Scheduled jobs | Validate and load into the cloud database; reject an FCC batch if more than 1% of rows fail checks |
| Spatial index | H3 (resolution 8) | Locations and FCC availability aggregated to hexagons |
| Planning engine | Batch job after each data refresh | Filters, planning-area grouping, scoring, ranking |
| Target store | Cloud database (PostgreSQL-compatible) | Hexagons, planning areas, comments, construction, eval store, audit |
| Embeddings | Amazon Bedrock (Titan Text Embeddings) | Team comments, refreshed on insert |
| Reasoning | Amazon Bedrock (foundation model) via LangChain `ChatBedrockConverse` | Temperature 0 |
| Agent runtime | Containerized service behind an internal API | LangChain `create_agent` with scoped tools |
| Identity | IAM role per component | Agent role: read serving views, insert comments only |
| Observability | CloudWatch plus the `agent_interaction` table | Latency, tool usage, answers |

## Decisions

### ADR-1: H3 hexagons as the planning grid
**Decision.** Use H3 resolution 8 (about 0.74 sq km). Planning areas are connected groups of 1 to 9 hexagons, a center plus its ring with up to two more.
**Why.** Hexagons have equal area and uniform neighbors, so distance and passings compare fairly. Nine hexagons is roughly one construction project.

### ADR-2: Hard filters before scoring
1. Not already serviceable by our network.
2. Hexagon center within 2 miles of the nearest footprint hexagon (great-circle distance).
3. Has serviceable locations.
4. No competitor at or above 1,000 Mbps download in FCC data.

These rules are non-negotiable, so they are filters, not score weights. An eval checks every planning area against them.

### ADR-3: Grouping
Seed from the highest-scoring unassigned candidate hexagon, then grow by adding the best-scoring adjacent candidate until the area reaches 9 hexagons or runs out of neighbors. Areas never cross county lines.

### ADR-4: Score and estimates
Score = 30 passings + 30 competitive gap + 20 proximity + 20 demand. Expected penetration uses household-weighted competitor speed and count, plus income. Cost uses a per-passing base, uplifted by distance, plus backbone miles. All of it is deterministic, stored with a breakdown, and versioned (`model_version`).

### ADR-5: Comments as data
Comments are attributed, timestamped and tagged by role and source. The agent can add one only when asked, under the user's name. Markup is stripped and length is capped.

### ADR-6: Evals by planning area
Business-rule checks, a backtest against past build outcomes, comment-search recall, golden Q&A, groundedness and injection tests. All results are keyed by planning area, and CI blocks a release that falls below threshold.
