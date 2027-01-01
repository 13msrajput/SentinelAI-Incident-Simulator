// Optional, in-memory PostgreSQL schema check. See REPRODUCING.md.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { join } from "node:path";

const root = fileURLToPath(new URL("../", import.meta.url));
const requireTool = createRequire(join(root, "tools/postgres/package.json"));
const { PGlite } = requireTool("@electric-sql/pglite");
const python = join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const database = await PGlite.create();

async function migrate(direction, range) {
  const sql = execFileSync(python, [
    "-m", "alembic", "-c", "backend/alembic.ini", "-x", "dialect=postgresql",
    direction, range, "--sql",
  ], { cwd: root, encoding: "utf8" });
  await database.exec(sql);
}

try {
  await migrate("upgrade", "0004_detection");
  const tables = await database.query(
    "SELECT relname FROM pg_class WHERE relnamespace='public'::regnamespace AND relrowsecurity ORDER BY relname",
  );
  assert.deepEqual(tables.rows.map(row => row.relname),
    ["detection_groups", "detection_points", "identity_sessions", "invitations", "memberships", "profiles", "security_events", "simulation_faults", "simulation_runs", "telemetry_events", "telemetry_services", "workspaces"]);
  await database.exec(`
    INSERT INTO profiles(id,issuer,subject,display_name) VALUES ('p','test','s','Operator');
    INSERT INTO workspaces(id,name,kind) VALUES ('w','Operations','private');
    INSERT INTO memberships(workspace_id,profile_id,role) VALUES ('w','p','owner');
    INSERT INTO invitations(digest,workspace_id,issued_by,role,expires_at) VALUES ('sample','w','p','viewer',1);
  `);
  await assert.rejects(database.exec(
    "INSERT INTO memberships(workspace_id,profile_id,role) VALUES ('absent','p','viewer')",
  ), { code: "23503" });
  await assert.rejects(database.exec(
    "UPDATE memberships SET role='unknown' WHERE workspace_id='w'",
  ), { code: "23514" });
  await assert.rejects(database.exec(
    "INSERT INTO memberships(workspace_id,profile_id,role) VALUES ('w','p','owner')",
  ), { code: "23505" });
  await database.exec(`
    INSERT INTO workspaces(id,name,kind) VALUES ('second','Second','private');
    INSERT INTO telemetry_services VALUES ('w','commerce','database');
    INSERT INTO simulation_runs(workspace_id,id,seed,pattern,started,created_us,step,state,version,last_tick)
      VALUES ('w','run',42,'steady',1,1000000,0,'running',1,1);
    INSERT INTO telemetry_events(workspace_id,event_id,environment_id,service_id,run_id,
      occurred_us,received_at,type,severity,document,digest)
      VALUES ('w','event','commerce','database','run',1000000,1,'health','info','{}','fixture');
    INSERT INTO detection_groups(workspace_id,run_id,opened,last_hit) VALUES ('w','run',1,1);
    INSERT INTO detection_points(workspace_id,event_id,run_id,service_id,at,group_opened,document)
      VALUES ('w','event','run','database',1,1,'{}');
  `);
  await assert.rejects(database.exec(
    "INSERT INTO detection_points(workspace_id,event_id,run_id,service_id,at,document) " +
    "VALUES ('second','event','run','database',1,'{}')",
  ), { code: "23503" });
  await database.exec(`
    INSERT INTO telemetry_events(workspace_id,event_id,environment_id,service_id,run_id,
      occurred_us,received_at,type,severity,trace_id,span_id,document,digest)
      VALUES ('w','old-span','commerce','database','run',1000000,1,'span','info','trace','child',
        '{"payload":{"status":"ok","parent_span_id":"parent","duration_ms":12.345}}','fixture');
  `);
  await migrate("upgrade","0004_detection:head");
  assert.equal((await database.query("SELECT count(*)::int AS n FROM pg_class WHERE relnamespace='public'::regnamespace AND relrowsecurity")).rows[0].n,20);
  await assert.rejects(database.exec("INSERT INTO prediction_points VALUES ('second','run','gateway',1,'{}',NULL)"), {code:"23503"});
  await database.exec("INSERT INTO prediction_points VALUES ('w','run','gateway',1,'{}',NULL)");
  await database.exec("INSERT INTO incidents(workspace_id,environment_id,id,reference,source_key,title,description,status,severity,services,tags,created,revision) VALUES ('w','commerce','i','INC-test','manual/key','Pool alert','Measured latency','detected','high','[]','[]',1,1)");
  await assert.rejects(database.exec("INSERT INTO incident_events VALUES ('second','commerce','i',1,'created','system',1,'request','{}')"), {code:"23503"});
  const proposal = "INSERT INTO remediations VALUES ('w','proposal','commerce','i','run',1,'{}','hash','approved',3,60)";
  await database.exec(proposal);
  await assert.rejects(database.exec(proposal.replace("'proposal'","'conflict'")), {code:"23505"});
  await assert.rejects(database.exec(proposal.replace("'w'","'second'")), {code:"23503"});
  const receipt = "INSERT INTO remediation_events VALUES ('w','proposal',1,'proposed','system',1,'assessment','req','key','fp','hash','{}')";
  await database.exec(receipt);
  await assert.rejects(database.exec(receipt.replace("'w'","'second'")), {code:"23503"});
  const oldSpan = await database.query("SELECT span_parent,span_us::int AS us,span_status FROM telemetry_events WHERE event_id='old-span'");
  assert.deepEqual(oldSpan.rows,[{span_parent:"parent",us:12345,span_status:"ok"}]);
  await assert.rejects(database.exec(
    "INSERT INTO simulation_faults(workspace_id,run_id,start_step,scenario,duration) " +
    "VALUES ('second','run',1,'database_pool_exhaustion',4)",
  ), { code: "23503" });
  await assert.rejects(database.exec(
    "INSERT INTO simulation_runs(workspace_id,id,seed,pattern,started,created_us,step,state,version,last_tick) " +
    "VALUES ('w','concurrent',42,'steady',1,1000001,0,'running',1,1)",
  ), { code: "23505" });
  // Give a non-owner table privileges to check that RLS itself denies browser access.
  await database.exec(`
    CREATE ROLE identity_browser;
    GRANT USAGE ON SCHEMA public TO identity_browser;
    GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA public TO identity_browser;
    SET ROLE identity_browser;
  `);
  assert.equal((await database.query("SELECT id FROM profiles")).rows.length, 0);
  assert.equal((await database.query("SELECT * FROM memberships")).rows.length, 0);
  assert.equal((await database.query("SELECT * FROM incidents")).rows.length, 0);
  for (const table of ["runbook_versions", "investigation_reports","model_decisions","prediction_points","remediations","remediation_events"]) {
    assert.equal((await database.query("SELECT * FROM " + table)).rows.length, 0);
  }
  await assert.rejects(database.exec(proposal), {code:"42501"});
  await assert.rejects(database.exec(receipt), {code:"42501"});
  await assert.rejects(database.exec("INSERT INTO model_decisions VALUES ('w',1,'id',1,'validate','outlook-2','hash','outlook-1')"),{code:"42501"});
  await assert.rejects(database.exec("INSERT INTO investigation_reports(workspace_id,environment_id,incident_id,id,created,revision,requested,state) VALUES ('w','commerce','i','job',1,1,'deterministic','prepared')"), {code:"42501"});
  await assert.rejects(database.exec("INSERT INTO incident_events VALUES ('w','commerce','i',1,'note','test',1,'request','{}')"), {code:"42501"});
  assert.equal((await database.query("SELECT * FROM telemetry_events")).rows.length, 0);
  assert.equal((await database.query("SELECT * FROM detection_points")).rows.length, 0);
  assert.equal((await database.query("SELECT * FROM detection_groups")).rows.length, 0);
  await assert.rejects(database.exec(
    "INSERT INTO detection_groups(workspace_id,run_id,opened,last_hit) VALUES ('w','run',3,3)",
  ), { code: "42501" });
  await assert.rejects(database.exec(
    "INSERT INTO telemetry_services VALUES ('w','application','sentinel-api')",
  ), { code: "42501" });
  await assert.rejects(database.exec(
    "INSERT INTO workspaces(id,name,kind) VALUES ('unauthorized','Test','private')",
  ), { code: "42501" });
  await database.exec("RESET ROLE; DELETE FROM memberships WHERE workspace_id='w' AND profile_id='p'");
  assert.equal((await database.query("SELECT digest FROM invitations")).rows.length, 0);
  await migrate("downgrade", "0009_remediation:0002_identity");
  assert.equal((await database.query("SELECT name FROM workspaces WHERE id='w'")).rows[0].name, "Operations");
  await migrate("downgrade", "0002_identity:0001_native");
  await migrate("upgrade", "0001_native:head");
  assert.equal((await database.query("SELECT version_num FROM alembic_version")).rows[0].version_num, "0009_remediation");
  console.log("PostgreSQL", (await database.query("SHOW server_version")).rows[0].server_version);
  console.log("Upgrade, downgrade, twenty RLS flags, remediation denial and exclusion, incident non-owner denial, composite FK, role check, uniqueness and invitation cascade passed.");
} finally {
  await database.close();
}
