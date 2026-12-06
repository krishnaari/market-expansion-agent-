-- =====================================================================
-- Market Expansion Agent: target cloud database, core model
-- Portable ANSI SQL: runs on PostgreSQL-compatible cloud databases and on
-- SQLite for local development and CI. Grain is documented on each table.
-- =====================================================================

-- One row per county in scope.
CREATE TABLE IF NOT EXISTS county (
    county_fips      CHAR(5)      PRIMARY KEY,
    state_code       CHAR(2)      NOT NULL,
    county_name      VARCHAR(64)  NOT NULL
);

-- One row per H3 hexagon (resolution 8, about 0.74 sq km).
-- is_serviceable = our network already passes locations in this hexagon.
CREATE TABLE IF NOT EXISTS hexagon (
    hex_id               VARCHAR(16)  PRIMARY KEY,
    county_fips          CHAR(5)      NOT NULL REFERENCES county(county_fips),
    state_code           CHAR(2)      NOT NULL,
    center_lat           DECIMAL(9,6) NOT NULL,
    center_lon           DECIMAL(9,6) NOT NULL,
    bsl_count            INTEGER      NOT NULL,   -- broadband serviceable locations (FCC fabric)
    households           INTEGER      NOT NULL,
    median_income_k      DECIMAL(6,1) NOT NULL,
    is_serviceable       SMALLINT     NOT NULL CHECK (is_serviceable IN (0, 1)),
    our_passings         INTEGER      NOT NULL DEFAULT 0
);

-- One row per hexagon, provider and technology (FCC Broadband Data Collection,
-- aggregated from location level to hexagon).
CREATE TABLE IF NOT EXISTS fcc_availability (
    hex_id               VARCHAR(16)  NOT NULL REFERENCES hexagon(hex_id),
    provider_id          VARCHAR(12)  NOT NULL,
    provider_name        VARCHAR(64)  NOT NULL,
    technology_code      SMALLINT     NOT NULL,   -- 10 copper, 40 cable, 50 fiber, 70 fixed wireless, 60 satellite
    technology_name      VARCHAR(24)  NOT NULL,
    max_down_mbps        INTEGER      NOT NULL,
    max_up_mbps          INTEGER      NOT NULL,
    locations_served     INTEGER      NOT NULL,
    is_our_network       SMALLINT     NOT NULL CHECK (is_our_network IN (0, 1)),
    PRIMARY KEY (hex_id, provider_id, technology_code)
);

-- One row per candidate hexagon after the expansion filters, with the reason it passed.
CREATE TABLE IF NOT EXISTS hex_candidate (
    hex_id                   VARCHAR(16)  PRIMARY KEY REFERENCES hexagon(hex_id),
    distance_to_footprint_mi DECIMAL(5,2) NOT NULL,
    competitor_count         INTEGER      NOT NULL,
    best_competitor_mbps     INTEGER      NOT NULL,
    best_competitor_tech     VARCHAR(24),
    hex_score                DECIMAL(6,2) NOT NULL
);

-- One row per planning area: a connected group of 1 to 9 candidate hexagons in one county.
CREATE TABLE IF NOT EXISTS planning_area (
    planning_area_id         VARCHAR(16)  PRIMARY KEY,
    county_fips              CHAR(5)      NOT NULL REFERENCES county(county_fips),
    hex_count                SMALLINT     NOT NULL CHECK (hex_count BETWEEN 1 AND 9),
    total_bsl                INTEGER      NOT NULL,
    total_households         INTEGER      NOT NULL,
    avg_distance_mi          DECIMAL(5,2) NOT NULL,
    competitor_count_max     INTEGER      NOT NULL,
    best_competitor_mbps     INTEGER      NOT NULL,
    est_build_cost_usd       DECIMAL(14,2) NOT NULL,
    est_cost_per_passing     DECIMAL(10,2) NOT NULL,
    expected_penetration_pct DECIMAL(5,2) NOT NULL,
    score                    DECIMAL(6,2) NOT NULL,
    county_rank              INTEGER      NOT NULL,
    score_breakdown          VARCHAR(400) NOT NULL,
    model_version            VARCHAR(16)  NOT NULL
);

-- Which hexagons belong to which planning area.
CREATE TABLE IF NOT EXISTS planning_area_hex (
    planning_area_id VARCHAR(16)  NOT NULL REFERENCES planning_area(planning_area_id),
    hex_id           VARCHAR(16)  NOT NULL REFERENCES hexagon(hex_id),
    PRIMARY KEY (planning_area_id, hex_id)
);

-- One row per comment from market expansion, engineering or construction teams.
-- The agent reads these and can add new ones, always attributed to a person.
CREATE TABLE IF NOT EXISTS planning_area_comment (
    comment_id       VARCHAR(36)  PRIMARY KEY,
    planning_area_id VARCHAR(16)  NOT NULL REFERENCES planning_area(planning_area_id),
    author           VARCHAR(64)  NOT NULL,
    author_role      VARCHAR(32)  NOT NULL,   -- market_expansion, engineering, construction, permitting
    created_ts       TIMESTAMP    NOT NULL,
    comment_text     VARCHAR(2000) NOT NULL,
    source           VARCHAR(16)  NOT NULL DEFAULT 'app'   -- app, agent, import
);

-- One row per construction project launched for a planning area.
CREATE TABLE IF NOT EXISTS construction_project (
    project_id           VARCHAR(16)  PRIMARY KEY,
    planning_area_id     VARCHAR(16)  NOT NULL REFERENCES planning_area(planning_area_id),
    stage                VARCHAR(16)  NOT NULL CHECK (stage IN ('approved', 'design', 'permitting', 'make_ready', 'construction', 'activation', 'complete', 'on_hold')),
    pct_complete         DECIMAL(5,2) NOT NULL,
    start_date           DATE         NOT NULL,
    target_complete_date DATE         NOT NULL,
    forecast_complete_date DATE       NOT NULL,
    passings_planned     INTEGER      NOT NULL,
    passings_built       INTEGER      NOT NULL,
    budget_usd           DECIMAL(14,2) NOT NULL,
    spend_to_date_usd    DECIMAL(14,2) NOT NULL,
    project_manager      VARCHAR(64)  NOT NULL,
    last_update_ts       TIMESTAMP    NOT NULL,
    blocker              VARCHAR(200)
);

-- Completed builds with actual results, used to backtest the scoring model.
CREATE TABLE IF NOT EXISTS build_outcome (
    planning_area_id         VARCHAR(16)  PRIMARY KEY REFERENCES planning_area(planning_area_id),
    completed_date           DATE         NOT NULL,
    passings_built           INTEGER      NOT NULL,
    subscribers_12m          INTEGER      NOT NULL,
    penetration_12m_pct      DECIMAL(5,2) NOT NULL
);

-- One row per agent request, for audit and observability.
CREATE TABLE IF NOT EXISTS agent_interaction (
    interaction_id   VARCHAR(36)  PRIMARY KEY,
    created_ts       TIMESTAMP    NOT NULL,
    user_role        VARCHAR(32)  NOT NULL,
    question         VARCHAR(1000) NOT NULL,
    tools_called     VARCHAR(400) NOT NULL,
    answer           TEXT         NOT NULL,
    backend          VARCHAR(16)  NOT NULL,
    latency_ms       INTEGER      NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_hex_county   ON hexagon (county_fips);
CREATE INDEX IF NOT EXISTS ix_fcc_hex      ON fcc_availability (hex_id);
CREATE INDEX IF NOT EXISTS ix_pa_county    ON planning_area (county_fips, county_rank);
CREATE INDEX IF NOT EXISTS ix_comment_pa   ON planning_area_comment (planning_area_id, created_ts);
CREATE INDEX IF NOT EXISTS ix_project_pa   ON construction_project (planning_area_id);
