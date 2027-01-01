-- PostgreSQL deployment migration after Alembic 0009. Execute as sentinel_migrate.
-- The application schema is private and excluded from Supabase's Data API.
SET LOCAL search_path = sentinel, pg_catalog;
REVOKE ALL ON ALL TABLES IN SCHEMA sentinel FROM PUBLIC;
GRANT USAGE ON SCHEMA sentinel TO sentinel_api;
GRANT SELECT ON alembic_version TO sentinel_api;
GRANT SELECT, INSERT ON profiles, identity_sessions, workspaces, memberships, invitations,
    security_events, telemetry_events, telemetry_services, simulation_runs, simulation_faults,
    detection_points, detection_groups, incidents, incident_events, investigation_reports,
    runbook_versions, model_decisions, prediction_points, remediations, remediation_events TO sentinel_api;
GRANT UPDATE ON simulation_runs, simulation_faults, detection_groups, incidents,
    investigation_reports, runbook_versions, remediations TO sentinel_api;
GRANT UPDATE (display_name) ON profiles TO sentinel_api;
GRANT UPDATE (revoked, expires_at) ON identity_sessions TO sentinel_api;
GRANT UPDATE (name) ON workspaces TO sentinel_api;
GRANT UPDATE (role) ON memberships TO sentinel_api;
GRANT UPDATE (feedback) ON prediction_points TO sentinel_api;
GRANT DELETE ON workspaces, memberships, invitations, security_events, identity_sessions,
    simulation_runs, telemetry_events, incidents TO sentinel_api;

DO $policy$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['profiles','memberships','identity_sessions','invitations'] LOOP
        EXECUTE format('CREATE POLICY identity_access ON %I TO sentinel_api
            USING (current_setting(''sentinel.purpose'',true) IN (''private'',''maintenance'',''admit''))
            WITH CHECK (current_setting(''sentinel.purpose'',true) = ''private'')', t);
    END LOOP;
    FOREACH t IN ARRAY ARRAY['telemetry_events','telemetry_services','simulation_runs','simulation_faults',
        'detection_points','detection_groups','incidents','incident_events','investigation_reports',
        'runbook_versions','model_decisions','prediction_points','remediations','remediation_events'] LOOP
        EXECUTE format('CREATE POLICY scoped ON %I TO sentinel_api
            USING (workspace_id = current_setting(''sentinel.workspace'',true))
            WITH CHECK (workspace_id = current_setting(''sentinel.workspace'',true))',t);
    END LOOP;
    FOREACH t IN ARRAY ARRAY['telemetry_events','simulation_runs','incidents'] LOOP
        EXECUTE format('CREATE POLICY expire ON %I TO sentinel_api
            USING (current_setting(''sentinel.purpose'',true) IN (''maintenance'',''admit''))
            WITH CHECK (false)',t);
    END LOOP;
END
$policy$;

CREATE POLICY workspace_access ON workspaces TO sentinel_api USING (
    (kind = 'private' AND current_setting('sentinel.purpose',true) = 'private') OR
    (kind = 'demo' AND (current_setting('sentinel.purpose',true) IN ('admit','maintenance')
        OR guest_digest = current_setting('sentinel.guest',true)))
) WITH CHECK (
    (kind = 'private' AND current_setting('sentinel.purpose',true) = 'private') OR
    (kind = 'demo' AND current_setting('sentinel.purpose',true) = 'admit')
);
CREATE POLICY audit_access ON security_events TO sentinel_api USING (
    workspace_id = current_setting('sentinel.workspace',true) OR
    current_setting('sentinel.purpose',true) IN ('admit','maintenance')
) WITH CHECK (
    workspace_id = current_setting('sentinel.workspace',true) OR
    current_setting('sentinel.purpose',true) IN ('private','admit')
);

-- Two fixed-purpose definer functions. No tenant payload crosses either interface.
CREATE FUNCTION sentinel.event_count() RETURNS bigint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $$ SELECT count(*) FROM sentinel.telemetry_events $$;

CREATE TABLE sentinel.admission_windows (
    bucket text PRIMARY KEY CHECK (bucket IN ('guest','account','ingest')),
    started timestamptz NOT NULL, used integer NOT NULL
);
REVOKE ALL ON sentinel.admission_windows FROM PUBLIC, sentinel_api;
CREATE FUNCTION sentinel.admit(kind text) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    stamp timestamptz := clock_timestamp();
    cap integer := CASE kind WHEN 'guest' THEN 5 WHEN 'ingest' THEN 30 WHEN 'account' THEN 120 END;
    remaining integer;
BEGIN
    INSERT INTO sentinel.admission_windows AS w VALUES (kind,stamp,1)
    ON CONFLICT (bucket) DO UPDATE SET
        used = CASE WHEN w.started + interval '60 seconds' <= stamp THEN 1
                    ELSE least(cap+1, w.used+1) END,
        started = CASE WHEN w.started + interval '60 seconds' <= stamp THEN stamp ELSE w.started END
    RETURNING CASE WHEN used <= cap THEN 0
        ELSE greatest(1,ceil(extract(epoch FROM started + interval '60 seconds' - stamp))::integer) END
        INTO remaining;
    RETURN remaining;
END $$;
REVOKE ALL ON FUNCTION sentinel.event_count(), sentinel.admit(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION sentinel.event_count(), sentinel.admit(text) TO sentinel_api;
