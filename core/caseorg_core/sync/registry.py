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
    # sync itself: identities and blocks are exchanged by the sync protocol, not as records.
    "sync.Replica": LOCAL,
    "sync.SyncIdentity": LOCAL,
    "sync.LabelCounter": LOCAL,
    "sync.LabelBlock": LOCAL,
    # cases
    "cases.Proceeding": MUTABLE,
    "cases.Party": MUTABLE,
    "cases.ProceedingParty": MUTABLE,
    "cases.PleadingVersion": IMMUTABLE,  # filed versions are never edited; amendments supersede
    "cases.PleadingParagraph": IMMUTABLE,
    "cases.ClaimIssue": MUTABLE,
    "cases.ClaimParagraph": MUTABLE,
    "cases.Position": MUTABLE,
    # documents and the vault
    "documents.Blob": IMMUTABLE,  # content-addressed, write-once
    "documents.EvidenceItem": MUTABLE,
    "documents.Acquisition": IMMUTABLE,
    "documents.UseGrant": SAFETY,
    "documents.DocumentVersion": IMMUTABLE,
    "documents.CaseEvidence": MUTABLE,
    "documents.FamilyLink": IMMUTABLE,
    # extraction: generations are kept; anchors point at source blocks
    "extraction.Rendition": DERIVED_KEPT,
    "extraction.ExtractionRun": DERIVED_KEPT,
    "extraction.SourceBlock": DERIVED_KEPT,
    # citations
    "citations.Anchor": IMMUTABLE,
    "citations.SourceComment": MUTABLE,
    # arguments
    "arguments.EvidenceUse": MUTABLE,
    "arguments.Argument": MUTABLE,
    "arguments.ArgumentEvidence": MUTABLE,
    # binders: frozen editions are guarded by a database trigger; drafts are editable
    "binders.CaseAlias": MUTABLE,
    "binders.Binder": MUTABLE,
    "binders.BinderEdition": MUTABLE,
    "binders.BinderLeaf": MUTABLE,
    "binders.BinderPlacement": MUTABLE,
    "binders.CourtExhibit": MUTABLE,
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
    # chat exports: the source and its settings are edited; parses are kept generations
    "chats.ChatSource": MUTABLE,
    "chats.ChatParseSettings": DERIVED_KEPT,
    "chats.ChatParticipant": DERIVED_KEPT,
    "chats.ChatMessage": DERIVED_KEPT,
    "chats.ParticipantMapping": MUTABLE,
    "chats.ClockCorrection": IMMUTABLE,  # append-only log of clock offset changes
    "chats.ChatTimelineView": MUTABLE,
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
    "ai.McpToken": LOCAL,
    "ai.AgentRuntimeConfig": LOCAL,
    # tasks
    "tasks.Task": MUTABLE,
    # analysis: graph layouts are per device for now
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
    "register.DocumentFamilyVersion": MUTABLE,
    "register.ProceduralEvent": MUTABLE,
    "register.ProceduralRecipient": MUTABLE,
    "register.ParagraphAnchor": MUTABLE,
    "register.ParagraphClaimLink": MUTABLE,
    "register.ResponseMatch": MUTABLE,
    "register.ParagraphMapping": MUTABLE,
    "register.ReviewQueueItem": MUTABLE,
    # applications (interlocutory applications, relief requests, hearings, determinations & order terms)
    "applications.Application": MUTABLE,
    "applications.Application_respondents": MUTABLE,
    "applications.ApplicationRequest": MUTABLE,
    "applications.RequestResponsePosition": MUTABLE,
    "applications.ApplicationMaterial": MUTABLE,
    "applications.HearingOccurrence": MUTABLE,
    "applications.CourtDetermination": MUTABLE,
    "applications.OrderTerm": MUTABLE,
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
