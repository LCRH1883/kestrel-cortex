"""Every action the activity log records, with the plain words the Activity screen shows.

Action codes are stored in rows forever: never rename one. Add core codes here; a product module registers its own
with ``register`` (from its AppConfig.ready). An unknown code still records, and is shown by its code.
"""

SIGN_IN = "auth.sign_in"
SIGN_OUT = "auth.sign_out"
SIGN_IN_FAILED = "auth.sign_in_failed"
SIGN_IN_WAIT = "auth.sign_in_wait"
ACCOUNT_USERNAME = "auth.username_changed"
ACCOUNT_PASSWORD = "auth.password_changed"
SETUP_OWNER = "auth.setup_owner"
SIGN_IN_CODE_FAILED = "auth.sign_in_code_failed"
SESSION_ENDED = "auth.session_ended"
SESSION_TIMES = "auth.session_times_changed"
TWO_STEP_ON = "auth.two_step_on"
TWO_STEP_OFF = "auth.two_step_off"
TWO_STEP_CODES = "auth.two_step_codes_replaced"
TWO_STEP_RECOVERY = "auth.two_step_recovery_used"

EVIDENCE_IMPORTED = "evidence.imported"
RECORD_LINKED = "record.linked"
RECORD_UNLINKED = "record.unlinked"
EVIDENCE_LINKED = "evidence.linked"
EVIDENCE_LINK_CHANGED = "evidence.link_changed"
WORKBOOK_REVIEWED = "extraction.workbook_reviewed"
PDF_REVIEW_STARTED = "extraction.pdf_review_started"
PDF_REVIEW_DISCARDED = "extraction.pdf_review_discarded"
PDF_REVIEW_PROMOTED = "extraction.pdf_review_promoted"
PDF_REVIEW_RESTORED = "extraction.pdf_review_restored"
CSV_SETTINGS_APPLIED = "extraction.csv_settings_applied"
EVIDENCE_UNLINKED = "evidence.unlinked"
EVIDENCE_VIEW_SAVED = "evidence.view_saved"
EVIDENCE_VIEW_CHANGED = "evidence.view_changed"
EVIDENCE_VIEW_DELETED = "evidence.view_deleted"
EVIDENCE_VIEWS_IMPORTED = "evidence.views_imported"
EVIDENCE_CODED = "evidence.coded"

NAME_REJECTED = "people.name_rejected"
NAME_REJECTION_WITHDRAWN = "people.name_rejection_withdrawn"

EXPORT_DRAFT_PDF = "export.draft_pdf"

PRIVILEGE_SET = "privilege.assessed"
CHAT_MARK_SET = "privilege.chat_mark_set"
CHAT_MARK_REMOVED = "privilege.chat_mark_removed"
CHAT_MARK_RENAMED = "privilege.chat_mark_renamed"
CHAT_CONFIDENTIAL_FILED = "privilege.chat_confidential_filed"
RESTRICTION_ADDED = "restriction.added"
RESTRICTION_LIFTED = "restriction.lifted"
GRANT_REVOKED = "grant.revoked"
GRANT_APPROVED = "grant.approved"
EVIDENCE_PLACED = "evidence.placed"
EVIDENCE_MOVED = "evidence.moved"
EVIDENCE_SENT_TO_CASE = "evidence.sent_to_case"
EVIDENCE_RECEIVED_FROM_CASE = "evidence.received_from_case"
CORRESPONDENCE_CUSTODIAN = "correspondence.custodian_changed"
EVIDENCE_TRASHED = "evidence.trashed"
EVIDENCE_RESTORED = "evidence.restored"
EVIDENCE_ERASED = "evidence.erased"
EVIDENCE_REPLACED = "evidence.replaced"
EVIDENCE_PASSAGES_CARRIED = "evidence.passages_carried"
CITATION_OCR_REVIEWED = "citations.ocr_reviewed"
CITATION_FOLLOWED = "citations.followed"
EVIDENCE_DETAILS_CHANGED = "evidence.details_changed"
EVIDENCE_PLACEHOLDER_ADDED = "evidence.placeholder_added"
EVIDENCE_ARCHIVE_IMPORTED = "evidence.archive_imported"
CASE_TRASHED = "case.trashed"
CASE_RESTORED = "case.restored"
CASE_ERASED = "case.erased"
CASE_STAGE_CHANGED = "case.stage_changed"
CASE_STAGES_CHANGED = "case.stages_changed"

AI_QUESTION = "ai.question"
AI_RUN = "ai.run"
AGENT_RUN_STARTED = "ai.agent_run_started"
AGENT_RUN_FINISHED = "ai.agent_run_finished"
AGENT_RUN_CANCELLED = "ai.agent_run_cancelled"
AGENT_PRIVILEGE_OVERRIDE = "ai.agent_privilege_override"
AI_PROPOSAL_CREATED = "ai.proposal_created"
AI_PROPOSAL_ACCEPTED = "ai.proposal_accepted"
AI_PROPOSAL_REJECTED = "ai.proposal_rejected"

BACKUP_MADE = "backup.made"
BACKUP_FAILED = "backup.failed"
BACKUP_DELETED = "backup.deleted"
BACKUP_DOWNLOADED = "backup.downloaded"
BACKUP_RESTORED = "backup.restored"
BACKUP_CHECKED = "backup.checked"
UPGRADE = "app.upgrade"

SYNC_DEVICE_PAIRED = "sync.device_paired"
SYNC_DEVICE_REVOKED = "sync.device_revoked"
SYNC_POLICY_CHANGED = "sync.policy_changed"
SYNC_PULL_COMPLETED = "sync.pull_completed"
SYNC_DISCONNECTED = "sync.disconnected"
SYNC_REJOINED = "sync.rejoined"
SYNC_PAUSED = "sync.paused"
SYNC_RESUMED = "sync.resumed"
SYNC_PUSH_RECEIVED = "sync.push_received"
SYNC_CONFLICT_RESOLVED = "sync.conflict_resolved"

SETTINGS_AI = "settings.ai"
SETTINGS_STORAGE = "settings.storage"
SETTINGS_SPEECH = "settings.speech"
SETTINGS_CHAT_LANGUAGES = "settings.chat_languages"
SETTINGS_BACKUPS = "settings.backups"

EVENTS_CHANGED = "chronology.events_changed"
EVENTS_CHANGE_UNDONE = "chronology.events_change_undone"
EVENTS_ARCHIVED = "chronology.events_archived"
EVENTS_RESTORED = "chronology.events_restored"
EVENTS_MERGED = "chronology.events_merged"
EVENTS_MERGE_UNDONE = "chronology.events_merge_undone"
EVENT_COPIED = "chronology.event_copied"

LABELS: dict[str, str] = {
    SIGN_IN: "Signed in",
    SIGN_OUT: "Signed out",
    SIGN_IN_FAILED: "Sign-in failed (wrong name or password)",
    SIGN_IN_WAIT: "Made to wait after too many failed attempts",
    ACCOUNT_USERNAME: "Changed the sign-in name",
    ACCOUNT_PASSWORD: "Changed the password",
    SETUP_OWNER: "Created the owner account during setup",
    SIGN_IN_CODE_FAILED: "Typed a wrong sign-in code",
    SESSION_ENDED: "Signed out automatically",
    SESSION_TIMES: "Changed when to sign out automatically",
    TWO_STEP_ON: "Turned on two-step sign-in",
    TWO_STEP_OFF: "Turned off two-step sign-in",
    TWO_STEP_CODES: "Made new recovery codes",
    TWO_STEP_RECOVERY: "Used a recovery code",
    EVIDENCE_IMPORTED: "Imported evidence",
    RECORD_LINKED: "Linked case records",
    RECORD_UNLINKED: "Removed a link between case records",
    EVIDENCE_LINKED: "Linked two evidence items",
    EVIDENCE_LINK_CHANGED: "Changed the relationship between evidence items",
    WORKBOOK_REVIEWED: "Reviewed hidden workbook content for a new reading",
    PDF_REVIEW_STARTED: "Requested a PDF reading preview",
    PDF_REVIEW_DISCARDED: "Discarded a PDF reading preview",
    PDF_REVIEW_PROMOTED: "Promoted a reviewed PDF reading",
    PDF_REVIEW_RESTORED: "Restored an earlier PDF reading as a new generation",
    CSV_SETTINGS_APPLIED: "Applied reviewed CSV settings to a new reading",
    EVIDENCE_UNLINKED: "Removed a link between evidence items",
    EVIDENCE_VIEW_SAVED: "Saved an evidence view",
    EVIDENCE_VIEW_CHANGED: "Renamed or updated a saved evidence view",
    EVIDENCE_VIEW_DELETED: "Deleted a saved evidence view",
    EVIDENCE_VIEWS_IMPORTED: "Moved saved evidence views from this browser into the case",
    EVIDENCE_CODED: "Tagged or set relevance for several evidence items",
    NAME_REJECTED: "Chose never to match a name to a person in a case",
    NAME_REJECTION_WITHDRAWN: "Allowed a name to match a person again",
    EXPORT_DRAFT_PDF: "Exported a draft as PDF",
    PRIVILEGE_SET: "Changed privilege (not for court)",
    CHAT_MARK_SET: "Marked chat messages not for court",
    CHAT_MARK_REMOVED: "Removed a not-for-court mark from chat messages",
    CHAT_MARK_RENAMED: "Renamed a not-for-court mark on chat messages",
    CHAT_CONFIDENTIAL_FILED: "Chose to file Confidential messages of a private chat as evidence",
    RESTRICTION_ADDED: "Added a restriction or sealing",
    RESTRICTION_LIFTED: "Lifted a restriction or sealing",
    GRANT_REVOKED: "Withdrew permission to use an item in a case",
    GRANT_APPROVED: "Approved permission to use an item in a case",
    EVIDENCE_PLACED: "Moved an item between evidence, court documents and correspondence",
    EVIDENCE_MOVED: "Moved an item to another case or the Inbox",
    EVIDENCE_SENT_TO_CASE: "Sent a copy of an item to another case",
    EVIDENCE_RECEIVED_FROM_CASE: "Received a copy of an item from another case",
    CORRESPONDENCE_CUSTODIAN: "Changed whose mailbox an email came from",
    EVIDENCE_TRASHED: "Moved an item to the Trash",
    EVIDENCE_RESTORED: "Restored an item from the Trash",
    EVIDENCE_ERASED: "Erased an item and its files for good",
    EVIDENCE_REPLACED: "Replaced an item's file with a new version",
    EVIDENCE_PASSAGES_CARRIED: "Moved passages onto a replaced file's new version",
    CITATION_OCR_REVIEWED: "Reviewed a citation after OCR changed",
    CITATION_FOLLOWED: "Checked a citation against a new reading: same words",
    EVIDENCE_DETAILS_CHANGED: "Changed an item's details (date, type, author)",
    EVIDENCE_PLACEHOLDER_ADDED: "Added a physical item with no file",
    EVIDENCE_ARCHIVE_IMPORTED: "Imported the files in a ZIP archive",
    CASE_TRASHED: "Moved a case to the Trash",
    CASE_RESTORED: "Restored a case from the Trash",
    CASE_ERASED: "Erased a case and everything in it for good",
    CASE_STAGE_CHANGED: "Moved a case to another stage",
    CASE_STAGES_CHANGED: "Changed the case stages",
    AI_QUESTION: "Asked AI a question",
    AI_RUN: "Sent an AI task",
    AGENT_RUN_STARTED: "Started an AI agent run",
    AGENT_RUN_FINISHED: "Finished an AI agent run",
    AGENT_RUN_CANCELLED: "Cancelled an AI agent run",
    AGENT_PRIVILEGE_OVERRIDE: "Allowed privileged items for one AI agent run",
    AI_PROPOSAL_CREATED: "Created an AI proposal for review",
    AI_PROPOSAL_ACCEPTED: "Accepted and applied an AI proposal",
    AI_PROPOSAL_REJECTED: "Rejected an AI proposal",
    BACKUP_MADE: "Made a backup",
    BACKUP_FAILED: "A backup failed",
    BACKUP_DELETED: "Deleted a backup",
    BACKUP_DOWNLOADED: "Downloaded a backup",
    BACKUP_RESTORED: "Restored a backup",
    BACKUP_CHECKED: "Checked a backup",
    UPGRADE: "Updated the app's data",
    SYNC_DEVICE_PAIRED: "Paired a desktop for sync",
    SYNC_DEVICE_REVOKED: "Removed a desktop's sync access",
    SYNC_POLICY_CHANGED: "Changed what a case may sync",
    SYNC_PULL_COMPLETED: "Synced changes from the server",
    SYNC_DISCONNECTED: "Disconnected this computer from the server",
    SYNC_REJOINED: "Compared this computer with a server restored from a backup",
    SYNC_PAUSED: "Paused sync on this computer",
    SYNC_RESUMED: "Resumed sync on this computer",
    SYNC_PUSH_RECEIVED: "Received changes from a desktop",
    SYNC_CONFLICT_RESOLVED: "Resolved a sync conflict",
    SETTINGS_AI: "Changed AI settings",
    SETTINGS_STORAGE: "Changed storage settings",
    SETTINGS_SPEECH: "Changed speech settings",
    SETTINGS_CHAT_LANGUAGES: "Changed chat language settings",
    SETTINGS_BACKUPS: "Changed backup settings",
    EVENTS_CHANGED: "Changed issues, tags or people on several chronology events",
    EVENTS_CHANGE_UNDONE: "Undid a change to several chronology events",
    EVENTS_ARCHIVED: "Archived chronology events",
    EVENTS_RESTORED: "Restored archived chronology events",
    EVENTS_MERGED: "Merged chronology events",
    EVENTS_MERGE_UNDONE: "Undid a merge of chronology events",
    EVENT_COPIED: "Copied a chronology event",
}

# Groups for the Activity screen's action filter: "area" matches every code starting with "<area>.".
AREAS: dict[str, str] = {
    "auth": "Sign-in",
    "evidence": "Imports",
    "citations": "Citations",
    "extraction": "File processing",
    "export": "Exports",
    "privilege": "Privilege",
    "restriction": "Restrictions and sealing",
    "grant": "Permissions to use",
    "ai": "AI",
    "backup": "Backups",
    "app": "Updates",
    "sync": "Sync",
    "settings": "Settings",
    "people": "People",
    "chronology": "Chronology",
}


def register(action: str, words: str, *, area: str | None = None, area_words: str | None = None) -> None:
    """A product module's own action (e.g. freezing a binder edition), with its plain words."""
    LABELS[action] = words
    if area and area_words:
        AREAS.setdefault(area, area_words)


def label(action: str) -> str:
    return LABELS.get(action, action)
