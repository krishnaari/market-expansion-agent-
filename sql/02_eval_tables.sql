-- =====================================================================
-- Evaluation store, recorded per planning area.
-- =====================================================================

CREATE TABLE IF NOT EXISTS eval_run (
    run_id           VARCHAR(36)  PRIMARY KEY,
    started_ts       TIMESTAMP    NOT NULL,
    backend          VARCHAR(16)  NOT NULL,
    model_id         VARCHAR(80),
    model_version    VARCHAR(16)  NOT NULL,
    passed_gate      SMALLINT     NOT NULL
);

CREATE TABLE IF NOT EXISTS eval_result (
    run_id           VARCHAR(36)  NOT NULL REFERENCES eval_run(run_id),
    case_id          VARCHAR(40)  NOT NULL,
    planning_area_id VARCHAR(16),
    metric           VARCHAR(32)  NOT NULL,
    value            DECIMAL(8,4) NOT NULL,
    detail           VARCHAR(400),
    PRIMARY KEY (run_id, case_id, metric)
);
