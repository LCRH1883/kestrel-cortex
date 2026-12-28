//! Background evidence matching survives abrupt restarts of the packaged desktop runtime.
//!
//! The test stages the checkout backend onto an extracted app's bundled Python, PostgreSQL, tools and web app, like
//! CASEORG_UPGRADE_TEST_STAGED in desktop_upgrade.rs, and runs it in a disposable profile with synthetic data only.
//! The supervisor's watchdog restarts what is killed, and the real Django Q cluster resumes from the durable work items:
//!   A. the worker dies after a publication batch commits and before its cursor is recorded (row locks pin the moment);
//!   B. the worker dies mid-job, then one job is cancelled over HTTP and another loses its grant while it is down;
//!   C. the local server dies mid-job; the Inbox API answers plain JSON or nothing, never an error page;
//!   D. both die at once.
//! Recovery waits for the real five-minute lease and reconcile schedule, so one run takes up to about 40 minutes.
//!
//!   CASEORG_MATCHING_TEST_APP=/tmp/extracted/Cortex\ Case.app \
//!     cargo test --test matching_restart -- --ignored --nocapture
//!
//! CASEORG_MATCHING_TEST_PHASES=B,D runs a subset while investigating.

#![cfg(target_os = "macos")]

mod packaged_runtime;

use cortex_case_lib::config::{load_or_create_secrets, DesktopConfig};
use cortex_case_lib::supervisor::RuntimeSupervisor;
use packaged_runtime::{available_port, bundle_config, get};
use serde_json::Value;
use std::collections::{BTreeSet, HashMap};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{channel, Receiver};
use std::time::{Duration, Instant};

const USER: &str = "m1-restart";
const FIXTURES: [&str; 3] = ["ledger.csv", "advice.pdf", "mixed.pdf"];
const RECOVERY: Duration = Duration::from_secs(16 * 60);

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../../..")
        .canonicalize()
        .unwrap()
}

fn run(cmd: &mut Command) {
    let status = cmd.status().unwrap();
    assert!(status.success(), "{cmd:?}: {status}");
}

/// A temporary bundle layout: the app's runtime resources (APFS clones) with the checkout backend, packaged the way
/// scripts/stage-desktop-resources.sh does.
fn stage(app: &Path, root: &Path) -> PathBuf {
    let staged = root.join("Cortex Case.app");
    let res = staged.join("Contents/Resources");
    std::fs::create_dir_all(res.join("backend/core")).unwrap();
    std::fs::create_dir_all(res.join("backend/modules/legal")).unwrap();
    std::fs::create_dir_all(res.join("backend/apps/legal")).unwrap();
    let packaged = app.join("Contents/Resources");
    for name in ["python", "postgres", "tools", "web-dist"] {
        run(Command::new("/bin/cp")
            .arg("-cR")
            .arg(packaged.join(name))
            .arg(&res));
    }
    let repo = repo_root();
    for (from, to) in [
        (repo.join("apps/legal/backend/"), res.join("backend/")),
        (repo.join("core/caseorg_core"), res.join("backend/core/")),
        (
            repo.join("modules/legal/caseorg_legal"),
            res.join("backend/modules/legal/"),
        ),
    ] {
        run(Command::new("/usr/bin/rsync")
            .args(["-a", "--exclude=__pycache__", "--exclude=*.pyc"])
            .args(["--exclude=.pytest_cache", "--exclude=test_*.py"])
            .args(["--exclude=tests.py", "--exclude=tests/"])
            .arg(from)
            .arg(to));
    }
    std::fs::copy(
        repo.join("apps/legal/product.toml"),
        res.join("backend/product.toml"),
    )
    .unwrap();
    std::fs::copy(
        repo.join("apps/legal/VERSION"),
        res.join("backend/apps/legal/VERSION"),
    )
    .unwrap();
    staged
}

fn django(cfg: &DesktopConfig, env: &[(&str, String)]) -> Command {
    let secrets = load_or_create_secrets(&cfg.data_dir).unwrap();
    let python_path = std::env::join_paths([
        cfg.backend_dir.join("core"),
        cfg.backend_dir.join("modules/legal"),
    ])
    .unwrap();
    let path = std::env::join_paths([
        cfg.pg_bin_dir.as_ref().unwrap().clone(),
        PathBuf::from("/usr/bin"),
        PathBuf::from("/bin"),
    ])
    .unwrap();
    let mut cmd = Command::new(&cfg.python_bin);
    cmd.current_dir(&cfg.backend_dir)
        .env_clear()
        .env("PATH", path)
        .env("LC_ALL", "en_US.UTF-8")
        .env("PYTHONPATH", python_path)
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .env("CASEORG_MODE", "desktop")
        .env("DATA_DIR", &cfg.data_dir)
        .env("DJANGO_SECRET_KEY", secrets.django_secret_key)
        .env("POSTGRES_DB", &cfg.postgres_db)
        .env("POSTGRES_USER", &cfg.postgres_user)
        .env("POSTGRES_PASSWORD", secrets.postgres_password)
        .env("POSTGRES_HOST", &cfg.postgres_host)
        .env("POSTGRES_PORT", cfg.postgres_port.to_string())
        .env("DEMO_USERNAME", USER)
        .arg("manage.py");
    for (key, value) in env {
        cmd.env(key, value);
    }
    cmd
}

/// Run a management shell script and return the JSON object it prints last.
fn shell(cfg: &DesktopConfig, script: &str, env: &[(&str, String)]) -> Value {
    let output = django(cfg, env)
        .args(["shell", "-c", script])
        .output()
        .unwrap();
    let stdout = String::from_utf8(output.stdout).unwrap();
    assert!(
        output.status.success(),
        "{stdout}\n{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let last = stdout
        .lines()
        .rev()
        .find(|l| l.starts_with('{'))
        .expect("JSON");
    serde_json::from_str(last).unwrap()
}

/// One PostgreSQL session held open through a management shell, one JSON-encoded statement per line.
struct Sql {
    child: Child,
    stdin: Option<ChildStdin>,
    replies: Receiver<Value>,
}

const SQL_LOOP: &str = r#"
import json, sys
from django.db import connection
connection.ensure_connection()
raw = connection.connection
raw.autocommit = True
print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    try:
        with raw.cursor() as cursor:
            cursor.execute(json.loads(line))
            rows = cursor.fetchall() if cursor.description else []
        print(json.dumps({"rows": rows}, default=str), flush=True)
    except Exception as error:
        print(json.dumps({"error": str(error)}), flush=True)
"#;

impl Sql {
    fn open(cfg: &DesktopConfig) -> Self {
        let mut child = django(cfg, &[])
            .args(["shell", "-c", SQL_LOOP])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let stdout = child.stdout.take().unwrap();
        let (tx, replies) = channel();
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                if let Ok(value) = serde_json::from_str::<Value>(&line) {
                    if tx.send(value).is_err() {
                        break;
                    }
                }
            }
        });
        let stdin = child.stdin.take();
        let sql = Sql {
            child,
            stdin,
            replies,
        };
        assert_eq!(sql.reply(Duration::from_secs(60))["ready"], true);
        sql
    }

    fn send(&mut self, statement: &str) {
        let stdin = self.stdin.as_mut().unwrap();
        writeln!(stdin, "{}", serde_json::to_string(statement).unwrap()).unwrap();
        stdin.flush().unwrap();
    }

    fn reply(&self, timeout: Duration) -> Value {
        let value = self.replies.recv_timeout(timeout).expect("SQL reply");
        assert!(value.get("error").is_none(), "SQL failed: {value}");
        value
    }

    fn rows(&mut self, statement: &str) -> Value {
        self.send(statement);
        self.reply(Duration::from_secs(60))["rows"].clone()
    }

    fn int(&mut self, statement: &str) -> i64 {
        self.rows(statement)[0][0].as_i64().unwrap()
    }
}

impl Drop for Sql {
    fn drop(&mut self) {
        self.stdin.take();
        let deadline = Instant::now() + Duration::from_secs(5);
        while Instant::now() < deadline {
            if let Ok(Some(_)) = self.child.try_wait() {
                return;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

/// Stops the runtime even when an assertion fails, so no PostgreSQL or qcluster process outlives the test.
struct Runtime(RuntimeSupervisor);

impl Drop for Runtime {
    fn drop(&mut self) {
        self.0.stop();
    }
}

const SEED: &str = r#"
import hashlib, io, json, os
from pathlib import Path
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from caseorg_core.cases.models import (
    ClaimIssue, ClaimParagraph, Party, PleadingParagraph, PleadingVersion, Position, Proceeding, ProceedingParty,
)
from caseorg_core.documents.intake import import_file
from caseorg_legal.analysis.link_models import LinkAutomation, LinkWorkItem
from caseorg_legal.analysis.models import ElementProposition, FactualProposition, LinkBasis, PropositionPosition
from caseorg_legal.analysis.services import link_jobs

assert not Proceeding.objects.filter(is_synthetic=False).exists(), "synthetic profile only"
user = get_user_model().objects.get(username=os.environ["DEMO_USERNAME"])
case = Proceeding.objects.get(code="C1", is_synthetic=True)
with transaction.atomic():  # The R-1709 register from analysis/test_evidence_matching.py.
    parties = [
        ProceedingParty.objects.create(
            proceeding=case, party=Party.objects.create(name=name, kind=Party.Kind.ORGANIZATION),
            role=role, side=side,
        )
        for name, role, side in (("Orchard Buyer", "plaintiff", "ours"), ("Orchard Supplier", "defendant", "opposing"))
    ]
    allegation = "The supplier received R-1709 before noon on 8 May 2026."
    pleading = PleadingVersion.objects.create(
        proceeding=case, author=parties[0], doc_type=PleadingVersion.DocType.NOTICE_OF_CIVIL_CLAIM,
        title="Notice of Civil Claim",
    )
    response = PleadingVersion.objects.create(
        proceeding=case, author=parties[1], doc_type=PleadingVersion.DocType.RESPONSE_TO_CIVIL_CLAIM,
        title="Response to Civil Claim",
    )
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1709", title="Timing of payment")
    pleaded = PleadingParagraph.objects.create(version=pleading, part="Part 1", label="7", order=1, text=allegation)
    answered = PleadingParagraph.objects.create(
        version=response, part="Part 1", label="7", order=1, text="Submission is admitted. Receipt is disputed.",
    )
    for paragraph in (pleaded, answered):
        ClaimParagraph.objects.create(claim=claim, paragraph=paragraph)
    Position.objects.create(
        claim=claim, party=parties[1], stance=Position.Stance.PARTLY, paragraph=answered, summary=answered.text,
    )
    for local_id, wording, stance in (
        ("P1708", "The buyer submitted R-1709 on 8 May 2026.", Position.Stance.ADMITS),
        ("P1709", allegation, Position.Stance.DENIES),
    ):
        proposition = FactualProposition.objects.create(
            proceeding=case, local_id=local_id, text=wording, original_text=allegation, paragraph=pleaded,
            created_by=user,
        )
        ElementProposition.objects.create(claim=claim, proposition=proposition, created_by=user)
        PropositionPosition.objects.create(
            proposition=proposition, party=parties[1], stance=stance, paragraph=answered, created_by=user,
        )
link_jobs.set_enabled(case, user, True)
fixtures = Path(os.environ["MATCHING_FIXTURES"])
for name in os.environ["MATCHING_FILES"].split(","):
    data = (fixtures / name).read_bytes()
    import_file(user=user, stream=io.BytesIO(data), filename=name, proceeding=case, synthetic=True,
                request_id=hashlib.sha256(name.encode() + data[:64]).hexdigest()[:40])
client = Client()
client.force_login(user)
print(json.dumps({
    "proceeding": case.pk,
    "session": f"{settings.SESSION_COOKIE_NAME}={client.cookies[settings.SESSION_COOKIE_NAME].value}",
    "tables": {"proceeding": Proceeding._meta.db_table, "item": LinkWorkItem._meta.db_table,
               "basis": LinkBasis._meta.db_table},
}))
"#;

const ADD_SOURCES: &str = r#"
import json, os
from django.contrib.auth import get_user_model
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_legal.analysis.link_models import LinkWorkItem

user = get_user_model().objects.get(username=os.environ["DEMO_USERNAME"])
case = Proceeding.objects.get(code="C1", is_synthetic=True)
out = {}
for spec in os.environ["MATCHING_SOURCES"].split(","):
    label, pages = spec.split(":")
    _, version, copy = make_source(user, case, label, [
        (f"R-1709 credit entry on page {page}.", "embedded") for page in range(1, int(pages) + 1)
    ])
    out[label] = {"item": LinkWorkItem.objects.get(reading__version=version).pk, "acquisition": copy.pk}
print(json.dumps(out))
"#;

const REVOKE: &str = r#"
import json, os
from django.contrib.auth import get_user_model
from caseorg_core.documents.models import UseGrant
from caseorg_core.review import grants

user = get_user_model().objects.get(username=os.environ["DEMO_USERNAME"])
grant = UseGrant.objects.get(acquisition_id=int(os.environ["MATCHING_ACQUISITION"]), proceeding__code="C1")
print(json.dumps({"still_in_case": grants.revoke(grant, reason="Synthetic restart test", user=user)["still_in_case"]}))
"#;

const SNAPSHOT: &str = r#"
import json
from django.db.models import Count
from caseorg_core.ai.models import Proposal
from caseorg_core.cases.models import Proceeding
from caseorg_core.extraction.models import ExtractionRun
from caseorg_legal.analysis.link_models import LinkWorkItem
from caseorg_legal.analysis.models import LinkBasis
from caseorg_legal.arguments.models import EvidenceUse

case = Proceeding.objects.get(code="C1", is_synthetic=True)
items = {}
for item in LinkWorkItem.objects.filter(automation__proceeding=case).select_related("reading__version__evidence_item"):
    label = item.reading.version.evidence_item.label if item.reading_id else f"target-{item.target_id}"
    items[label] = {"id": item.pk, "state": item.state, "reason": item.reason, "cursor": item.cursor,
                    "block": item.block_cursor, "leased": item.lease_until is not None, "attempts": item.attempts}
basis = {}
for label, proposal in LinkBasis.objects.filter(proceeding=case).values_list(
        "acquisition__evidence_item__label", "proposal_id").order_by("proposal_id"):
    basis.setdefault(label, []).append(proposal)
duplicates = LinkBasis.objects.filter(proceeding=case).values(
    "proposition_id", "anchor__run__version_id", "anchor__page_start").annotate(n=Count("pk")).filter(n__gt=1).count()
proposals = Proposal.objects.filter(proceeding=case, kind=Proposal.Kind.EVIDENCE_USE)
print(json.dumps({
    "items": items, "basis": basis, "duplicates": duplicates,
    "proposals": proposals.count(), "without_basis": proposals.filter(evidence_link_basis__isnull=True).count(),
    "statuses": dict(proposals.values_list("status").annotate(n=Count("pk")).values_list("status", "n")),
    "uses": EvidenceUse.objects.filter(proceeding=case).count(),
    "readings_pending": ExtractionRun.objects.filter(
        version__evidence_item__cases__proceeding=case,
        status__in=[ExtractionRun.Status.PENDING, ExtractionRun.Status.RUNNING]).count(),
}))
"#;

struct Case {
    url: String,
    cfg: DesktopConfig,
    data: PathBuf,
    session: String,
    proceeding: i64,
    tables: Value,
}

impl Case {
    fn snapshot(&self) -> Value {
        shell(&self.cfg, SNAPSHOT, &[])
    }

    fn add_sources(&self, specs: &str) -> Value {
        shell(
            &self.cfg,
            ADD_SOURCES,
            &[("MATCHING_SOURCES", specs.to_string())],
        )
    }

    fn table(&self, name: &str) -> String {
        self.tables[name].as_str().unwrap().to_string()
    }

    fn basis_count(&self, sql: &mut Sql) -> i64 {
        sql.int(&format!(
            "SELECT count(*) FROM {} WHERE proceeding_id = {}",
            self.table("basis"),
            self.proceeding
        ))
    }

    fn pid(&self, file: &str) -> String {
        std::fs::read_to_string(self.data.join(file))
            .unwrap()
            .trim()
            .to_string()
    }

    fn request(&self, method: &str, path: &str) -> (u16, String) {
        self.request_within(method, path, Duration::from_secs(20))
    }

    fn request_within(&self, method: &str, path: &str, timeout: Duration) -> (u16, String) {
        let agent: ureq::Agent = ureq::Agent::config_builder()
            .http_status_as_error(false)
            .timeout_global(Some(timeout))
            .build()
            .into();
        let url = format!("{}{path}", self.url);
        let csrf = "m1restartcsrftokenm1restartcsrf0";
        let cookie = format!("{}; csrftoken={csrf}", self.session);
        let result = if method == "POST" {
            agent
                .post(&url)
                .header("Cookie", &cookie)
                .header("X-CSRFToken", csrf)
                .send_empty()
        } else {
            agent.get(&url).header("Cookie", &cookie).call()
        };
        match result {
            Ok(mut r) => {
                let status = r.status().as_u16();
                (status, r.body_mut().read_to_string().unwrap_or_default())
            }
            Err(e) => (0, e.to_string()),
        }
    }

    /// Nothing answering (the server is down) or plain JSON. Never an HTML error page or a traceback.
    fn assert_plain(&self, path: &str) -> (u16, Value) {
        let (status, body) = self.request("GET", path);
        assert!(
            !body.contains("<html") && !body.contains("Traceback"),
            "{path}: {status} {body}"
        );
        if status == 0 {
            return (0, Value::String(body));
        }
        assert!(matches!(status, 200 | 503), "{path}: {status} {body}");
        let json: Value = serde_json::from_str(&body).unwrap_or_else(|_| panic!("{path}: {body}"));
        if status == 503 {
            assert_eq!(json["code"], "database_unavailable", "{body}");
        }
        (status, json)
    }

    /// Ok when every Inbox read answered 200; otherwise what each other answer was (all of them plain JSON).
    fn inbox_is_plain(&self) -> Result<(), String> {
        let mut other = Vec::new();
        for path in [
            "/api/inbox?count_only=1",
            // Not ai/proposals: its pending count serializes every suggestion and takes over 20 seconds with
            // ~800 of them, so it is timed once at the end instead.
            "/api/proceedings/C1/intelligence/link-settings",
        ] {
            let (status, body) = self.assert_plain(path);
            if status != 200 {
                other.push(format!("{path}: {status} {body}"));
            }
        }
        if other.is_empty() {
            Ok(())
        } else {
            Err(other.join("\n"))
        }
    }

    fn assert_answers(&self, context: &str) {
        if let Err(other) = self.inbox_is_plain() {
            let errors =
                std::fs::read_to_string(self.data.join("logs/errors.jsonl")).unwrap_or_default();
            panic!("{context}:\n{other}\nerrors.jsonl:\n{errors}");
        }
    }
}

fn kill(target: &str) {
    run(Command::new("/bin/kill").args(["-KILL", target]));
}

fn group_gone(pid: &str) -> bool {
    Command::new("/usr/bin/pgrep")
        .args(["-g", pid])
        .output()
        .unwrap()
        .stdout
        .is_empty()
}

fn heal_until_ready(sup: &mut RuntimeSupervisor, case: &Case) {
    let deadline = Instant::now() + Duration::from_secs(90);
    loop {
        assert!(sup.heal(), "the watchdog gave up");
        if get(&format!("{}/api/health/ready", case.url)).0 == 200 {
            return;
        }
        assert!(Instant::now() < deadline, "did not come back");
        let _ = case.inbox_is_plain();
        std::thread::sleep(Duration::from_millis(500));
    }
}

const ACTIVE: [&str; 2] = ["queued", "running"];

/// The app's watchdog keeps healing while the listed jobs settle; returns the final snapshot.
fn settle(sup: &mut RuntimeSupervisor, case: &Case, labels: &[&str], timeout: Duration) -> Value {
    let started = Instant::now();
    loop {
        assert!(sup.heal(), "the watchdog gave up");
        let snap = case.snapshot();
        let active: Vec<_> = labels
            .iter()
            .filter(|l| ACTIVE.contains(&snap["items"][**l]["state"].as_str().unwrap_or("missing")))
            .collect();
        if active.is_empty() && snap["readings_pending"] == 0 {
            println!("  settled after {:?}", started.elapsed());
            return snap;
        }
        assert!(
            started.elapsed() < timeout,
            "still active after {:?}: {active:?}\n{snap:#}",
            started.elapsed()
        );
        std::thread::sleep(Duration::from_secs(5));
    }
}

fn ids(snap: &Value, label: &str) -> BTreeSet<i64> {
    snap["basis"][label]
        .as_array()
        .map(|a| a.iter().map(|v| v.as_i64().unwrap()).collect())
        .unwrap_or_default()
}

/// No duplicate suggestions, every suggestion has its basis, and nothing became an evidence use without review.
fn assert_reviewable(snap: &Value) {
    let basis: usize = snap["basis"]
        .as_object()
        .unwrap()
        .values()
        .map(|v| v.as_array().unwrap().len())
        .sum();
    assert_eq!(snap["duplicates"], 0, "{snap:#}");
    assert_eq!(
        snap["proposals"].as_u64().unwrap() as usize,
        basis,
        "{snap:#}"
    );
    assert_eq!(snap["without_basis"], 0, "{snap:#}");
    assert!(snap["statuses"].get("accepted").is_none(), "{snap:#}");
    assert_eq!(snap["uses"], 0, "{snap:#}");
}

fn assert_complete(snap: &Value, label: &str, pages: usize, kept: &BTreeSet<i64>) {
    let item = &snap["items"][label];
    assert_eq!(item["state"], "complete", "{label}: {item}");
    assert_eq!(item["leased"], false, "{label}: {item}");
    let found = ids(snap, label);
    assert_eq!(found.len(), pages * 2, "{label}: two propositions per page");
    assert!(
        kept.is_subset(&found),
        "{label}: proposals created before the kill were replaced"
    );
}

#[test]
#[ignore = "requires an extracted Cortex Case.app"]
fn matching_survives_killed_desktop_processes() {
    let app = PathBuf::from(
        std::env::var_os("CASEORG_MATCHING_TEST_APP").expect("set CASEORG_MATCHING_TEST_APP"),
    );
    for name in [
        "VAULT_DIR",
        "BACKUP_DIR",
        "AGENT_DATA_DIR",
        "RESTORE_POINT_DIR",
    ] {
        assert!(
            std::env::var_os(name).is_none_or(|value| value.is_empty()),
            "unset {name} before starting the isolated runtime"
        );
    }
    let staging = tempfile::tempdir().unwrap();
    let profile = tempfile::tempdir().unwrap();
    let staged = stage(&app, staging.path());
    let cfg = bundle_config(&staged, profile.path(), available_port());
    let mut rt = Runtime(RuntimeSupervisor::new(cfg.clone()));
    let url =
        rt.0.start()
            .map_err(|e| {
                format!(
                    "{}\n{}",
                    e.message,
                    std::fs::read_to_string(cfg.logs_dir().join("desktop.log")).unwrap_or_default()
                )
            })
            .expect("staged runtime starts");
    let url = url.trim_end_matches('/').to_string();
    let sup = &mut rt.0;

    let output = django(
        &cfg,
        &[("DEMO_PASSWORD", "m1-restart-synthetic-only".into())],
    )
    .args(["seed_demo", "--no-files"])
    .output()
    .unwrap();
    assert!(output.status.success(), "{output:?}");
    let seeded = shell(
        &cfg,
        SEED,
        &[
            (
                "MATCHING_FIXTURES",
                repo_root()
                    .join("tests/fixtures/evidence-linking")
                    .to_string_lossy()
                    .into(),
            ),
            ("MATCHING_FILES", FIXTURES.join(",")),
        ],
    );
    let case = Case {
        url,
        cfg: cfg.clone(),
        data: profile.path().to_path_buf(),
        session: seeded["session"].as_str().unwrap().into(),
        proceeding: seeded["proceeding"].as_i64().unwrap(),
        tables: seeded["tables"].clone(),
    };
    case.assert_answers("signed-in API answers");

    // The packaged worker reads the R-1709 fixtures, then matches them in the background.
    let fixtures = settle(sup, &case, &[], Duration::from_secs(600));
    let labels: Vec<String> = fixtures["items"]
        .as_object()
        .unwrap()
        .keys()
        .cloned()
        .collect();
    let refs: Vec<&str> = labels.iter().map(String::as_str).collect();
    let fixtures = settle(sup, &case, &refs, Duration::from_secs(600));
    assert!(
        !fixtures["basis"].as_object().unwrap().is_empty(),
        "the fixtures produced no suggestions\n{fixtures:#}"
    );
    assert_reviewable(&fixtures);
    println!("Fixtures matched: {}", fixtures["items"]);

    // CASEORG_MATCHING_TEST_PHASES=B,D reruns a subset while investigating; the default runs all four.
    let phases = std::env::var("CASEORG_MATCHING_TEST_PHASES").unwrap_or_else(|_| "A,B,C,D".into());
    let selected = |phase: &str| phases.split(',').any(|p| p.trim() == phase);
    if selected("A") {
        phase_after_commit_before_cursor(sup, &case);
    }
    if selected("B") {
        phase_worker_down_cancel_and_revoke(sup, &case);
    }
    if selected("C") {
        phase_server_or_both(sup, &case, false);
    }
    if selected("D") {
        phase_server_or_both(sup, &case, true);
    }

    let snap = case.snapshot();
    assert_reviewable(&snap);
    for label in fixtures["basis"].as_object().unwrap().keys() {
        assert_eq!(ids(&snap, label), ids(&fixtures, label), "{label} changed");
    }
    let log = std::fs::read_to_string(profile.path().join("logs/desktop.log")).unwrap();
    if selected("A") || selected("B") || selected("D") {
        assert!(
            log.contains("[watchdog] The background worker stopped"),
            "{log}"
        );
    }
    if selected("C") || selected("D") {
        assert!(log.contains("[watchdog] The local server stopped"), "{log}");
    }
    println!(
        "Final: {} suggestions, statuses {}",
        snap["proposals"], snap["statuses"]
    );
    let started = Instant::now();
    let (status, body) = case.request_within(
        "GET",
        "/api/proceedings/C1/ai/proposals",
        Duration::from_secs(300),
    );
    assert_eq!(status, 200, "{}", &body[..body.len().min(500)]);
    let listed = serde_json::from_str::<Value>(&body).unwrap()["proposals"]
        .as_array()
        .map_or(0, Vec::len);
    println!(
        "Full suggestions list: {listed} items in {:?}",
        started.elapsed()
    );
    drop(rt);
    assert!(!profile.path().join("db/postmaster.pid").exists());
}

/// A. Row locks pin the worker after its sixteenth publication commits and before `_finish` records the cursor.
fn phase_after_commit_before_cursor(sup: &mut RuntimeSupervisor, case: &Case) {
    println!("A. Worker killed after a batch commits, before its cursor is saved");
    let (proc_table, item_table, basis_table) = (
        case.table("proceeding"),
        case.table("item"),
        case.table("basis"),
    );
    let p = case.proceeding;
    let mut gate = Sql::open(&case.cfg);
    let before = case.basis_count(&mut gate);
    gate.send("BEGIN");
    gate.reply(Duration::from_secs(10));
    // Hold the case row so each publication waits; let one through at a time until 15 are committed.
    gate.send(&format!(
        "DO $$ DECLARE n bigint; deadline timestamptz := clock_timestamp() + interval '10 minutes'; BEGIN LOOP BEGIN \
         PERFORM 1 FROM {proc_table} WHERE id = {p} FOR NO KEY UPDATE; \
         LOOP PERFORM pg_stat_clear_snapshot(); EXIT WHEN EXISTS (SELECT 1 FROM pg_stat_activity WHERE pg_backend_pid() = ANY(pg_blocking_pids(pid)) \
           AND query LIKE 'SELECT \"{proc_table}\".%' AND wait_event_type = 'Lock'); \
           IF clock_timestamp() > deadline THEN RAISE EXCEPTION USING ERRCODE = 'M1TMO', MESSAGE = 'no publication'; END IF; \
           PERFORM pg_sleep(0.01); END LOOP; \
         SELECT count(*) INTO n FROM {basis_table} WHERE proceeding_id = {p}; \
         IF n - {before} >= 15 THEN RETURN; END IF; \
         RAISE EXCEPTION USING ERRCODE = 'M1STP'; \
         EXCEPTION WHEN SQLSTATE 'M1STP' THEN NULL; END; END LOOP; END $$"
    ));
    let sources = case.add_sources("EV-M1-A1:40");
    let item = sources["EV-M1-A1"]["item"].as_i64().unwrap();
    gate.reply(Duration::from_secs(660));

    // The sixteenth publication holds the work item and waits for the case row. Queue behind it for the item.
    let mut hold = Sql::open(&case.cfg);
    let hold_pid = hold.int("SELECT pg_backend_pid()");
    hold.rows("BEGIN");
    hold.send(&format!(
        "SELECT 1 FROM {item_table} WHERE id = {item} FOR UPDATE"
    ));
    gate.rows(&format!(
        "DO $$ DECLARE deadline timestamptz := clock_timestamp() + interval '1 minute'; BEGIN \
         LOOP PERFORM pg_stat_clear_snapshot(); EXIT WHEN (SELECT wait_event_type FROM pg_stat_activity WHERE pid = {hold_pid}) = 'Lock'; \
         IF clock_timestamp() > deadline THEN RAISE EXCEPTION 'the item lock was never requested'; END IF; \
         PERFORM pg_sleep(0.01); END LOOP; END $$"
    ));
    gate.rows("ROLLBACK");
    hold.reply(Duration::from_secs(60));
    // `_finish` now waits for the item behind this session: the batch is committed, the cursor is not.
    hold.rows(&format!(
        "DO $$ DECLARE deadline timestamptz := clock_timestamp() + interval '1 minute'; BEGIN \
         LOOP PERFORM pg_stat_clear_snapshot(); EXIT WHEN EXISTS (SELECT 1 FROM pg_stat_activity WHERE {hold_pid} = ANY(pg_blocking_pids(pid)) \
           AND query LIKE 'SELECT \"{item_table}\".%' AND wait_event_type = 'Lock'); \
         IF clock_timestamp() > deadline THEN RAISE EXCEPTION 'the cursor update never waited'; END IF; \
         PERFORM pg_sleep(0.01); END LOOP; END $$"
    ));
    assert_eq!(case.basis_count(&mut gate) - before, 16);
    let at_kill = case.snapshot();
    let state = &at_kill["items"]["EV-M1-A1"];
    assert_eq!(
        (
            state["state"].as_str(),
            state["cursor"].as_i64(),
            state["block"].as_i64()
        ),
        (Some("running"), Some(0), None),
        "{state}"
    );
    let kept = ids(&at_kill, "EV-M1-A1");
    assert_eq!(kept.len(), 16);

    let worker = case.pid("worker.pid");
    kill(&format!("-{worker}"));
    hold.rows("ROLLBACK");
    drop(hold);
    drop(gate);
    std::thread::sleep(Duration::from_millis(500));
    assert!(group_gone(&worker), "worker processes left");
    let after = case.snapshot();
    assert_eq!(
        after["items"]["EV-M1-A1"]["cursor"], 0,
        "the dead worker recorded its cursor"
    );
    assert_eq!(ids(&after, "EV-M1-A1"), kept);
    case.assert_answers("the server answers while the worker is down");

    heal_until_ready(sup, case);
    let snap = settle(sup, case, &["EV-M1-A1"], RECOVERY);
    assert_complete(&snap, "EV-M1-A1", 40, &kept);
    assert_reviewable(&snap);
}

/// B. Kill the whole worker mid-job, then cancel one job over HTTP and revoke another's grant before it restarts.
fn phase_worker_down_cancel_and_revoke(sup: &mut RuntimeSupervisor, case: &Case) {
    println!("B. Worker killed mid-job; a job is cancelled and a grant revoked while it is down");
    let mut watch = Sql::open(&case.cfg);
    let before = case.basis_count(&mut watch);
    let sources = case.add_sources("EV-M1-B1:64,EV-M1-B2:160,EV-M1-B3:160");
    wait_for_progress(&mut watch, case, before);
    let worker = case.pid("worker.pid");
    kill(&format!("-{worker}"));
    std::thread::sleep(Duration::from_millis(500));
    assert!(group_gone(&worker), "worker processes left");
    let at_kill = case.snapshot();
    for label in ["EV-M1-B1", "EV-M1-B2", "EV-M1-B3"] {
        let state = at_kill["items"][label]["state"].as_str().unwrap();
        assert!(
            ACTIVE.contains(&state),
            "{label} already {state}; enlarge the job"
        );
    }
    println!("  at kill: {}", at_kill["items"]);

    let b2 = sources["EV-M1-B2"]["item"].as_i64().unwrap();
    let (status, body) = case.request(
        "POST",
        &format!("/api/proceedings/C1/intelligence/link-runs/{b2}/cancel"),
    );
    assert_eq!(status, 200, "{body}");
    assert_eq!(
        serde_json::from_str::<Value>(&body).unwrap()["state"],
        "cancelled",
        "{body}"
    );
    let revoked = shell(
        &case.cfg,
        REVOKE,
        &[(
            "MATCHING_ACQUISITION",
            sources["EV-M1-B3"]["acquisition"].to_string(),
        )],
    );
    println!("  revoked: {revoked}");
    case.assert_answers("the server answers while the worker is down");
    let stopped = case.snapshot();
    drop(watch);

    heal_until_ready(sup, case);
    let snap = settle(sup, case, &["EV-M1-B1", "EV-M1-B2", "EV-M1-B3"], RECOVERY);
    assert_complete(&snap, "EV-M1-B1", 64, &ids(&at_kill, "EV-M1-B1"));
    let b2 = &snap["items"]["EV-M1-B2"];
    assert_eq!(
        (b2["state"].as_str(), b2["reason"].as_str()),
        (Some("cancelled"), Some("user_cancelled")),
        "{b2}"
    );
    assert_eq!(
        snap["items"]["EV-M1-B3"]["state"], "cancelled",
        "{}",
        snap["items"]["EV-M1-B3"]
    );
    for label in ["EV-M1-B2", "EV-M1-B3"] {
        assert_eq!(
            ids(&snap, label),
            ids(&stopped, label),
            "{label} kept publishing after it was stopped"
        );
    }
    println!(
        "  B3 stopped with reason {}",
        snap["items"]["EV-M1-B3"]["reason"]
    );
    assert_reviewable(&snap);
}

/// C/D. Kill the local server (and, for D, the worker too) mid-job.
fn phase_server_or_both(sup: &mut RuntimeSupervisor, case: &Case, both: bool) {
    let prefix = if both { "EV-M1-D" } else { "EV-M1-C" };
    println!(
        "{}. {} killed mid-job",
        if both { "D" } else { "C" },
        if both { "Server and worker" } else { "Server" }
    );
    let mut watch = Sql::open(&case.cfg);
    let before = case.basis_count(&mut watch);
    let (one, two) = (format!("{prefix}1"), format!("{prefix}2"));
    case.add_sources(&format!("{one}:160,{two}:160"));
    wait_for_progress(&mut watch, case, before);
    let django = case.pid("django.pid");
    let worker = case.pid("worker.pid");
    kill(&django);
    if both {
        kill(&format!("-{worker}"));
    }
    let at_kill = case.snapshot();
    let mut down = 0;
    for _ in 0..6 {
        down += usize::from(case.inbox_is_plain().is_err());
        std::thread::sleep(Duration::from_millis(250));
    }
    assert!(down > 0, "the server never went down");
    drop(watch);
    heal_until_ready(sup, case);
    case.assert_answers("the Inbox API answers after the restart");
    if both {
        assert!(group_gone(&worker), "old worker processes left");
    }
    let mut kept: HashMap<&str, BTreeSet<i64>> = HashMap::new();
    kept.insert(&one, ids(&at_kill, &one));
    kept.insert(&two, ids(&at_kill, &two));
    let snap = settle(sup, case, &[one.as_str(), two.as_str()], RECOVERY);
    for label in [&one, &two] {
        assert_complete(&snap, label, 160, &kept[label.as_str()]);
    }
    assert_reviewable(&snap);
}

/// Wait until the background job has published at least twenty new suggestions.
fn wait_for_progress(watch: &mut Sql, case: &Case, before: i64) {
    let deadline = Instant::now() + Duration::from_secs(300);
    while case.basis_count(watch) - before < 20 {
        assert!(Instant::now() < deadline, "matching did not start");
        std::thread::sleep(Duration::from_millis(50));
    }
}
