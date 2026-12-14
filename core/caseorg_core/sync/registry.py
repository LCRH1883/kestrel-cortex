"""How each model syncs between a desktop (spoke) and the server (hub).

Every concrete model, including auto-created many-to-many tables, must be listed here.
``sync/tests.py`` fails when one is missing. To classify a new model, add one line below.

Classes:
- ``immutable``    created once and never edited (or guarded append-only); syncs as a union
- ``mutable``      edited in place; syncs with versions and per-field merge (S4)
- ``safety``       access and review state where the more restrictive change must win
- ``derived_kept`` derived, but synced as immutable generations (anchors point at them)
- ``rebuilt``      derived and rebuilt locally; never synced
- ``local``        belongs to this installation only (secrets, settings, sessions, queues)

Rows of immutable, mutable, safety and derived_kept tables get identity triggers (sync_identity).
Entries naming models that don't exist (yet) are ignored.
"""

IMMUTABLE = "immutable"
MUTABLE = "mutable"
SAFETY = "safety"
DERIVED_KEPT = "derived_kept"
REBUILT = "rebuilt"
LOCAL = "local"

CLASSES = (IMMUTABLE, MUTABLE, SAFETY, DERIVED_KEPT, REBUILT, LOCAL)
IDENTITY_CLASSES = frozenset({IMMUTABLE, MUTABLE, SAFETY, DERIVED_KEPT})

REGISTRY: dict[str, str] = {
    # Django and the task queue: per installation. auth.User is local for now; mapping users
    # between replicas comes with sync pairing (S3), multi-user later.
    "auth.Permission": LOCAL,
    "auth.Group": LOCAL,
    "auth.Group_permissions": LOCAL,
    "auth.User": LOCAL,
    "auth.User_groups": LOCAL,
    "auth.User_user_permissions": LOCAL,
    "contenttypes.ContentType": LOCAL,
    "sessions.Session": LOCAL,
    "django_q.Task": LOCAL,
    "django_q.Schedule": LOCAL,
    "django_q.OrmQ": LOCAL,
    "core.AppUpgrade": LOCAL,
    "core.BackupSchedule": LOCAL,
    "core.BackupRecord": LOCAL,
    # activity log: append-only (save/delete guards and a database trigger); every replica's events are kept
    "audit.AuditEvent": IMMUTABLE,
    # sync itself: identities and blocks are exchanged by the sync protocol, not as records.
    "sync.Replica": LOCAL,
    "sync.SyncIdentity": LOCAL,
    "sync.LabelCounter": LOCAL,
    "sync.LabelBlock": LOCAL,
    "sync.SyncChange": LOCAL,  # the outbox other replicas pull from
    "sync.SyncDevice": LOCAL,  # hub: paired desktops and their token hashes
    "sync.SyncPairingCode": LOCAL,
    "sync.SyncPeer": LOCAL,  # spoke: the hub it syncs with
    "sync.SyncCasePolicy": LOCAL,  # what may leave this installation, per case
    "sync.SyncBlobUpload": LOCAL,
    "sync.SyncConflict": LOCAL,  # hub: a desktop's pushed edit that met a concurrent server edit (S4)
    # cases
    "cases.Proceeding": MUTABLE,
    "cases.Party": MUTABLE,
    "cases.ProceedingParty": MUTABLE,
    "cases.PleadingVersion": IMMUTABLE,  # filed versions are never edited; amendments supersede
    "cases.PleadingParagraph": IMMUTABLE,
    "cases.ClaimIssue": MUTABLE,
    "cases.ClaimParagraph": MUTABLE,
    "cases.Position": MUTABLE,
    "cases.ProceedingCodeAlias": MUTABLE,  # earlier codes keep links working after a rename
    "cases.PartyIdentifier": MUTABLE,
    "cases.PartyAddress": MUTABLE,
    "cases.PartyLink": MUTABLE,
    "cases.PartyGroup": MUTABLE,
    "cases.PartyGroupMember": MUTABLE,
    "cases.ClaimParty": MUTABLE,
    "cases.ProceedingLink": MUTABLE,
    "cases.PartyMerge": IMMUTABLE,  # merges and their undoing are new rows, never edits
    "cases.NameRejection": IMMUTABLE,  # "never match this name to this person"; allowed again by a new row
    "cases.NameRejectionWithdrawal": IMMUTABLE,
    # documents and the vault
    "documents.Blob": IMMUTABLE,  # content-addressed, write-once
    "documents.EvidenceItem": MUTABLE,
    "documents.LabelAlias": IMMUTABLE,  # an item's old label; never changes
    "documents.NumberPrefix": MUTABLE,  # Settings → Numbering, the same on every copy
    "documents.Acquisition": IMMUTABLE,
    "documents.UseGrant": SAFETY,
    "documents.UseGrantChange": IMMUTABLE,  # append-only log of revoking and approving again
    "documents.DocumentVersion": IMMUTABLE,
    "documents.CaseEvidence": MUTABLE,
    "documents.EvidenceLink": MUTABLE,
    "documents.FamilyLink": IMMUTABLE,
    "documents.SavedEvidenceView": MUTABLE,  # personal and tombstoned: see PERSONAL_FIELDS and TOMBSTONE_FIELDS
    "documents.StorageVolume": LOCAL,  # an evidence drive of this machine; Blob.volume is in LOCAL_FIELDS below
    "documents.VolumeMoveJob": LOCAL,  # a run log on this machine
    "documents.BlobMove": IMMUTABLE,  # append-only log of where a blob's bytes were moved
    # extraction: generations are kept; anchors point at source blocks
    "extraction.Rendition": DERIVED_KEPT,
    "extraction.ExtractionRun": DERIVED_KEPT,
    "extraction.PdfReadingPreview": LOCAL,
    "extraction.WorkbookReview": LOCAL,  # Permission for one local worker, consumed on completion.
    "extraction.SourceBlock": DERIVED_KEPT,
    # citations
    "citations.Anchor": IMMUTABLE,
    "citations.SourceComment": MUTABLE,
    "citations.AnchorTag": MUTABLE,
    "citations.AnchorCarry": IMMUTABLE,
    # arguments
    "arguments.EvidenceUse": MUTABLE,
    "arguments.Argument": MUTABLE,
    "arguments.ArgumentEvidence": MUTABLE,
    "arguments.RecordLink": MUTABLE,
    # binders: frozen editions are guarded by a database trigger; drafts are editable
    "binders.CaseAlias": MUTABLE,
    "binders.Binder": MUTABLE,
    "binders.BinderEdition": MUTABLE,
    "binders.BinderLeaf": MUTABLE,
    "binders.BinderPlacement": MUTABLE,
    "binders.CourtExhibit": MUTABLE,
    "binders.ChatExhibit": MUTABLE,  # a frozen record; only its excerpt link is cleared if the excerpt is deleted
    "binders.ChatExhibitSource": IMMUTABLE,
    # drafts: revisions are immutable; a conflicting save becomes a copy
    "drafts.WorkingDocument": MUTABLE,
    "drafts.WorkingRevision": IMMUTABLE,
    "drafts.DocumentSourceLink": MUTABLE,
    "drafts.RevisionRendition": DERIVED_KEPT,
    "drafts.DerivedUseApproval": IMMUTABLE,
    "drafts.NoteBlockLink": MUTABLE,
    # review: decisions and assessments are append-only; grants and restrictions are safety state
    "review.ImportBatch": MUTABLE,
    "review.InboxEntry": SAFETY,
    "review.ReviewDecision": IMMUTABLE,
    "review.PrivilegeAssessment": IMMUTABLE,
    "review.Restriction": SAFETY,
    "review.Restriction_proceedings": SAFETY,
    "review.RestrictionChange": IMMUTABLE,  # append-only log of creating and lifting restrictions
    "review.Tag": MUTABLE,
    "review.ItemTag": MUTABLE,
    # correspondence: imported mail is never edited; accounts and cursors stay on their device
    "correspondence.Correspondence": MUTABLE,
    "correspondence.Conversation": MUTABLE,
    "correspondence.EmailMessage": IMMUTABLE,
    "correspondence.CorrespondenceParticipant": MUTABLE,
    "correspondence.MimePart": IMMUTABLE,
    "correspondence.ConversationLink": MUTABLE,
    "correspondence.SourceMessageOccurrence": IMMUTABLE,
    "correspondence.MailAccount": LOCAL,
    "correspondence.MailSyncState": LOCAL,
    "correspondence.MailSyncRun": LOCAL,
    "correspondence.InboxColumnPreferences": LOCAL,
    "correspondence.MailArchivedMessage": LOCAL,
    "correspondence.CorrespondenceReceiptSettings": LOCAL,
    # chat exports: the source and its settings are edited; parses are kept generations
    "chats.ChatSource": MUTABLE,
    "chats.ChatFormatProfile": MUTABLE,
    "chats.ChatFormatProfileVersion": IMMUTABLE,  # every edit is a new version
    "chats.ChatParseSettings": DERIVED_KEPT,
    "chats.ChatParticipant": DERIVED_KEPT,
    "chats.ChatMessage": DERIVED_KEPT,
    "chats.ParticipantMapping": MUTABLE,
    "chats.ClockCorrection": IMMUTABLE,  # append-only log of clock offset changes
    "chats.ChatTimelineView": MUTABLE,
    "chats.ChatExcerpt": MUTABLE,
    "chats.ChatExcerptPart": MUTABLE,
    "chats.ChatAssistRun": LOCAL,  # a run log on this machine; an accepted proposal is a profile version
    "chats.ChatGroup": MUTABLE,  # case work: chats named as one conversation (or as not the same)
    "chats.ChatGroupMember": MUTABLE,
    "chats.ChatMention": MUTABLE,  # case work: a name found in a message, and your decision on it
    "chats.ChatMentionDecision": IMMUTABLE,  # append-only log of those decisions
    "chats.TranslationLayer": MUTABLE,  # case work: one translation of a chat into one language
    "chats.ChatTranslation": MUTABLE,  # the translated text of one message, and its review status
    "chats.TranslationReview": IMMUTABLE,  # append-only log of decisions and edits
    "chats.TranslationJob": LOCAL,  # a batch run log on this machine; its results are ChatTranslation rows
    "chats.ChatComparison": IMMUTABLE,  # a saved comparison is never edited; comparing again is a new one
    "chats.ChatComparisonRow": IMMUTABLE,
    "chats.ChatMatchReview": IMMUTABLE,  # append-only reviews of a row; the newest is its state
    "chats.ChatMediaFile": MUTABLE,  # a file inside a chat export; case work once it is added as evidence
    "chats.ChatMediaLink": MUTABLE,  # which message sent a file, and your decision on a suggestion
    "chats.ChatMediaIndex": LOCAL,  # a run log on this machine; its results are ChatMediaFile rows
    "chats.ChatPrivilegeMark": SAFETY,  # not-for-court message mark; stricter (marked) wins in sync (removal keeps the row)
    "chats.ChatPrivilegeMarkLog": IMMUTABLE,  # append-only log of every setting and removal
    "chats.ChatReview": LOCAL,  # private drafts before evidence intake
    "chats.ChatReviewPerson": LOCAL,
    "chats.ChatReviewBookmark": LOCAL,
    "chats.ChatReviewLink": LOCAL,
    "chats.ChatPersonColour": MUTABLE,
    "chats.ChatTranscript": MUTABLE,  # what a local speech model heard in a voice note, and its review status
    "chats.TranscriptReview": IMMUTABLE,  # append-only log of decisions and corrections
    "chats.TranscriptJob": LOCAL,  # a run log on this machine; its results are ChatTranscript rows
    "chats.SpeechModel": LOCAL,  # a speech model downloaded to this machine's models folder
    "chats.MessageLanguage": REBUILT,  # what the local language detector said per message; worked out again anywhere
    "chats.TranscriptTranslation": MUTABLE,  # a checked transcript's text in a translation layer, and its review status
    "chats.TranscriptTranslationReview": IMMUTABLE,  # append-only log of decisions and edits
    "chats.ChatLanguageSetting": LOCAL,  # this machine's choice of languages for its detector (its rows are REBUILT)
    # chronology
    "chronology.Event": MUTABLE,
    "chronology.EventLink": MUTABLE,
    "chronology.ClaimEvent": MUTABLE,
    "chronology.EventAccount": MUTABLE,
    "chronology.EventRole": MUTABLE,
    "chronology.EventRelation": MUTABLE,
    "chronology.RelationSource": MUTABLE,
    # authorities
    "authorities.Authority": MUTABLE,
    "authorities.AuthorityNote": MUTABLE,
    "authorities.AuthorityPinpoint": MUTABLE,
    "authorities.PinpointUse": MUTABLE,
    # ai: provider settings and tokens are per device; embeddings are rebuilt
    "ai.AiProfile": LOCAL,
    "ai.Snippet": MUTABLE,
    "ai.SnippetAnchor": MUTABLE,
    "ai.SnippetReview": IMMUTABLE,
    "ai.PassageEmbedding": REBUILT,
    "ai.AiQuestion": IMMUTABLE,
    "ai.AgentPrivilegeOverride": IMMUTABLE,  # append-only log of per-run cloud privilege overrides
    "ai.McpToken": LOCAL,
    "ai.AgentRun": LOCAL,
    "ai.AgentEvent": LOCAL,
    "ai.Proposal": MUTABLE,
    "ai.AgentRuntimeConfig": LOCAL,
    "search.ChunkEmbedding": REBUILT,
    # tasks
    "tasks.Task": MUTABLE,
    # analysis: graph layouts are per device for now
    "analysis.DocumentJob": LOCAL,
    "analysis.DocumentJobItem": LOCAL,
    "analysis.DocumentRow": LOCAL,
    "analysis.MentionRow": LOCAL,  # names and dates a scan found; review decisions are the case data
    "analysis.TransactionDecision": IMMUTABLE,
    "analysis.ReviewedInvoice": LOCAL,
    "analysis.PaymentAllocation": LOCAL,
    "analysis.MentionDecision": IMMUTABLE,  # who a name is, or which date was meant: append-only reviews
    "analysis.LegalElement": MUTABLE,
    "analysis.FactualProposition": MUTABLE,
    "analysis.PropositionPosition": MUTABLE,
    "analysis.ElementProposition": MUTABLE,
    "analysis.Incident": MUTABLE,
    "analysis.IncidentEvent": MUTABLE,
    "analysis.GraphView": LOCAL,
    "analysis.GraphLayoutPosition": LOCAL,
    "analysis.InferenceStep": MUTABLE,
    "analysis.PremiseGroup": MUTABLE,
    "analysis.InferencePremise": MUTABLE,
    "analysis.InferenceChallenge": MUTABLE,
    "analysis.ReasoningSource": MUTABLE,
    "analysis.KeyEventReview": MUTABLE,
    "analysis.KeyEventReview_elements": MUTABLE,
    "analysis.SourceOriginGroup": MUTABLE,
    "analysis.SourceOriginMember": MUTABLE,
    "analysis.GraphSuggestion": MUTABLE,  # case data: a proposed/accepted/rejected suggestion
    "analysis.SuggestionCitation": MUTABLE,
    "analysis.SuggestionReview": IMMUTABLE,  # append-only review history
    "analysis.SearchTerm": MUTABLE,
    "analysis.SuggestionRun": LOCAL,  # a run log on this machine; its suggestions are the case data
    "analysis.GraphSnapshot": MUTABLE,  # a frozen export; status moves queued -> ready, data never changes after
    "analysis.GraphSnapshotFile": IMMUTABLE,  # rendered bytes, never rewritten
    "analysis.PatternHypothesis": MUTABLE,
    "analysis.PatternMember": MUTABLE,
    # research: the outbound-network switch and its request log belong to this installation
    "research.ResearchSettings": LOCAL,
    "research.ResearchRequestLog": LOCAL,
    "research.AuthorityProposal": MUTABLE,  # case data: a pending/accepted/rejected AI suggestion
    "research.TreatmentCheck": MUTABLE,  # a recorded citing-cases check (mutable until the research app guarantees no edits)
    "research.CitingCaseReview": MUTABLE,  # the user's reading of how a later case treated an authority
    # legislation (public Acts/Regulations; Instrument/Section need stable ids because case notes and uses point at them)
    "legislation.LegislationSource": LOCAL,  # an import job and its progress on this machine
    "legislation.Instrument": MUTABLE,
    "legislation.Section": MUTABLE,  # the importer updates rows in place by (instrument, label)
    "legislation.SectionNote": MUTABLE,
    "legislation.SectionUse": MUTABLE,  # case data; text_snapshot keeps what was pinned
    "legislation.ProvincialCatalogueEntry": LOCAL,  # a downloaded copy of a provincial law list, for offline browsing; each replica fetches its own
    # lawcite (citations in drafts carry ids in link text; see the sync plan)
    "lawcite.ResearchMemoRun": LOCAL,  # an AI memo run log on this machine; the generated draft is the case data
    # register (BC civil document register, procedural events, pleading paragraph anchors & response matches)
    "register.DocumentType": MUTABLE,
    "register.DocumentFamily": MUTABLE,
    "register.DocumentFiler": MUTABLE,
    "register.DocumentFamilyVersion": MUTABLE,
    "register.VersionFile": MUTABLE,
    "register.DocumentDraft": MUTABLE,
    "register.DeletedPleading": MUTABLE,
    "register.ProceduralEvent": MUTABLE,
    "register.ProceduralRecipient": MUTABLE,
    "register.ParagraphAnchor": MUTABLE,
    "register.ParagraphClaimLink": MUTABLE,
    "register.ResponseMatch": MUTABLE,
    "register.ParagraphMapping": MUTABLE,
    "register.ReviewQueueItem": MUTABLE,
    "register.LetterTemplate": MUTABLE,
    "register.CorrespondenceEntry": MUTABLE,
    "register.CorrespondenceEntryVersion": MUTABLE,
    # applications (interlocutory applications, relief requests, hearings, determinations & order terms)
    "applications.Application": MUTABLE,
    "applications.Application_respondents": MUTABLE,
    "applications.ApplicationRespondent": MUTABLE,
    "applications.ApplicationRequest": MUTABLE,
    "applications.RequestResponsePosition": MUTABLE,
    "applications.ApplicationMaterial": MUTABLE,
    "applications.HearingOccurrence": MUTABLE,
    "applications.CourtDetermination": MUTABLE,
    "applications.OrderTerm": MUTABLE,
    # court & trial dates + local external calendar sync accounts/ledgers
    "court_calendar.CourtDate": MUTABLE,
    "court_calendar.CalendarAccount": LOCAL,
    "court_calendar.ProceedingCalendarTarget": LOCAL,
    "court_calendar.CalendarSyncEvent": LOCAL,
    # relief (relief sought, linked to claims or general, with parties and responses)
    "relief.ReliefSought": MUTABLE,
    "relief.ReliefClaim": MUTABLE,
    "relief.ReliefParty": MUTABLE,
    "relief.ReliefResponse": MUTABLE,
    # people (lawyers, witnesses and others in a case, beside the parties)
    "people.CaseRole": MUTABLE,
    "people.CaseRole_acts_for": MUTABLE,
    # intake (our pleading drafts: register entry + Word working document)
    "intake.PleadingDraft": MUTABLE,
    "intake.PleadingDraftParty": MUTABLE,
}


def all_models():
    """Every concrete, managed model, including auto-created many-to-many tables."""
    from django.apps import apps

    return [
        m
        for m in apps.get_models(include_auto_created=True)
        if m._meta.managed and not m._meta.proxy and not m._meta.swapped
    ]


def classify(model) -> str | None:
    return REGISTRY.get(model._meta.label)


def unclassified() -> list[str]:
    return sorted(m._meta.label for m in all_models() if m._meta.label not in REGISTRY)


def identity_models():
    """Models whose rows get a sync identity, sorted by table name."""
    return sorted(
        (m for m in all_models() if REGISTRY.get(m._meta.label) in IDENTITY_CLASSES),
        key=lambda m: m._meta.db_table,
    )


# --------------------------------------------------------------------------- per-machine fields

# A field of a synced model that points at a LOCAL model says something about this machine only: which drive holds a
# blob's bytes, which AI profile of this installation made a translation. The row syncs; the field does not. A future
# sync must NEITHER SEND these fields NOR OVERWRITE them with what another replica has: an incoming row is written
# without them (empty for a new row, the local value kept for a known one). So each must be nullable.
# ``sync/tests.py`` fails when a synced model points at a LOCAL model through a field that is not listed here.
LOCAL_FIELDS: dict[str, set[str]] = {
    "documents.Blob": {"volume"},  # the evidence drive of this machine that holds the bytes; empty = the main vault
    "chats.TranslationLayer": {"ai_profile"},  # this installation's AI profile; provider and model are kept as text
    "ai.AiQuestion": {"profile"},  # this installation's AI profile
    "ai.Proposal": {"run"},  # this installation's managed agent run log; provider/model are kept as text
}

# LOCAL for now, but meant to be mapped between replicas when they are paired (S3): a reference to one of these is
# sent as the mapped row, so it is not a per-machine field and is not listed above.
MAPPED_LOCAL = frozenset({"auth.User"})


# Rows that two copies may each have created on their own (a public Act imported on both, the same file
# imported on both). On a first pull the spoke adopts its own row with this key instead of adding a duplicate:
# the row keeps its local id and takes the hub's sync uuid. Foreign keys in a key travel as "<name>_uuid".
NATURAL_KEYS: dict[str, tuple[str, ...]] = {
    "documents.Blob": ("sha256",),
    "documents.NumberPrefix": ("area",),
    "documents.EvidenceLink": ("proceeding", "first", "second"),
    "documents.SavedEvidenceView": ("proceeding", "owner", "client_key"),  # the same view saved on two copies
    "review.Tag": ("name",),  # the same tag typed on two copies while apart
    "review.ItemTag": ("item", "tag", "proceeding"),  # no case = everywhere; matched as such, never as any case
    "legislation.Instrument": ("jurisdiction", "kind", "code"),
    "legislation.Section": ("instrument", "label"),
}

# Natural keys the hub never adopts: its row keeps its uuid, and a desktop adopts the hub's row when it pulls. Other
# desktops may already hold the hub's uuid, and a key can change (a tag's name), so re-keying the hub's row could
# split it between copies or skip its conflict checks. What the hub does with a pushed twin (a new uuid whose key
# matches a hub row the device may receive; a twin of a held-back row gets the usual held-back refusal):
#   None: applies it as an edit of the hub's row under the hub's uuid, with the usual scope and deletion checks; a
#         twin never saw the hub's row, so any real difference is a conflict. A copy deleted or changed on the
#         desktop before its first sync is not lost. Only for rows nothing else references.
#   text: refuses it with this wording (kept to retry), for rows others reference: an item tag in the same batch
#         names the desktop's tag, which the hub cannot resolve until the desktop has adopted the hub's tag.
# The desktop receives the hub's row on its pull because the row is newer than its cursor. A row held back from it
# until a case policy changed is not sent again until it next changes there (as for any row held back then).
PULL_ONLY_NATURAL_KEYS: dict[str, str | None] = {
    "documents.SavedEvidenceView": None,
    "review.Tag": "a tag with this name",
    "review.ItemTag": "this tag on this item",
}


# Rows that belong to one person (field = the owning user). Only that person's devices receive them: the hub exports
# them to a device paired by their owner, and a desktop pushes only its own. A pushed row always belongs to the
# device's paired user, whatever the desktop calls its local account, and cannot change another person's row.
PERSONAL_FIELDS: dict[str, str] = {
    "documents.SavedEvidenceView": "owner",
}

# Mutable rows deleted by setting a field rather than removing the row. Once set it stays set on every copy: a sync
# edit never clears it (the stricter state wins, as for ``safety`` rows), and setting it is never a conflict.
# Keeping the row also keeps its natural key, so a later import or retry of the same thing cannot bring it back.
TOMBSTONE_FIELDS: dict[str, str] = {
    "documents.SavedEvidenceView": "deleted_at",
}


def personal_field(model) -> str | None:
    return PERSONAL_FIELDS.get(model._meta.label)


def keep_tombstone(model, current: dict, values: dict) -> dict:
    """``values`` for writing over ``current`` (attname -> value) without clearing the row's tombstone."""
    name = TOMBSTONE_FIELDS.get(model._meta.label)
    if name is None:
        return values
    attname = model._meta.get_field(name).attname
    if current.get(attname) is not None and attname in values:
        values = {**values, attname: current[attname]}
    return values


def local_references(models=None) -> dict[str, set[str]]:
    """{model label: field names} for every foreign key (one-to-one included) from a synced model to a LOCAL model
    that is not mapped between replicas. Many-to-many links are covered through their own tables."""
    found: dict[str, set[str]] = {}
    for model in all_models() if models is None else models:
        if REGISTRY.get(model._meta.label) not in IDENTITY_CLASSES:
            continue  # local and rebuilt tables never leave this machine
        for field in model._meta.concrete_fields:
            target = field.related_model._meta.label if field.is_relation and field.related_model else None
            if target is not None and REGISTRY.get(target) == LOCAL and target not in MAPPED_LOCAL:
                found.setdefault(model._meta.label, set()).add(field.name)
    return found


def undeclared_local_fields(models=None, declared: dict[str, set[str]] | None = None) -> list[str]:
    """"app.Model.field" for each per-machine field that LOCAL_FIELDS does not list."""
    declared = LOCAL_FIELDS if declared is None else declared
    return sorted(f"{label}.{name}" for label, names in local_references(models).items()
                  for name in names - declared.get(label, set()))


def is_local_field(model, name: str) -> bool:
    return name in LOCAL_FIELDS.get(model._meta.label, ())
