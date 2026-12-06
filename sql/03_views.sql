-- =====================================================================
-- Serving views for the agent and dashboards.
-- =====================================================================

-- How the filters narrow each county: hexagons -> candidates -> planning areas.
DROP VIEW IF EXISTS v_county_funnel;
CREATE VIEW v_county_funnel AS
SELECT c.county_fips, c.state_code, c.county_name,
       COUNT(h.hex_id)                                       AS total_hexagons,
       SUM(h.is_serviceable)                                 AS serviceable_hexagons,
       (SELECT COUNT(*) FROM hex_candidate hc JOIN hexagon x ON x.hex_id = hc.hex_id
         WHERE x.county_fips = c.county_fips)                AS candidate_hexagons,
       (SELECT COUNT(*) FROM planning_area p WHERE p.county_fips = c.county_fips) AS planning_areas
FROM county c
JOIN hexagon h ON h.county_fips = c.county_fips
GROUP BY c.county_fips, c.state_code, c.county_name;

-- Ranked planning areas with county and latest construction status.
DROP VIEW IF EXISTS v_planning_area_ranked;
CREATE VIEW v_planning_area_ranked AS
SELECT p.*, c.county_name, c.state_code,
       cp.project_id, cp.stage AS construction_stage, cp.pct_complete
FROM planning_area p
JOIN county c ON c.county_fips = p.county_fips
LEFT JOIN construction_project cp ON cp.planning_area_id = p.planning_area_id;

-- Construction portfolio rollup by county and stage.
DROP VIEW IF EXISTS v_construction_portfolio;
CREATE VIEW v_construction_portfolio AS
SELECT c.state_code, c.county_name, cp.stage,
       COUNT(*)                     AS projects,
       SUM(cp.passings_planned)     AS passings_planned,
       SUM(cp.passings_built)       AS passings_built,
       SUM(cp.budget_usd)           AS budget_usd,
       SUM(cp.spend_to_date_usd)    AS spend_to_date_usd,
       SUM(CASE WHEN cp.forecast_complete_date > cp.target_complete_date THEN 1 ELSE 0 END) AS projects_late
FROM construction_project cp
JOIN planning_area p ON p.planning_area_id = cp.planning_area_id
JOIN county c ON c.county_fips = p.county_fips
GROUP BY c.state_code, c.county_name, cp.stage;
