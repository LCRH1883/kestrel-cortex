"""Seed invented proceedings for development and acceptance tests.

    python manage.py seed_demo           # create if missing (idempotent)
    python manage.py seed_demo --reset   # remove synthetic proceedings, then create

Everything here is fictional. Only proceedings flagged is_synthetic are removed.
"""

import os
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.db.models import ProtectedError, Q

from caseorg_core.cases.models import (
    ClaimIssue,
    ClaimParagraph,
    Party,
    PleadingParagraph,
    PleadingVersion,
    Position,
    Proceeding,
    ProceedingLink,
    ProceedingParty,
)

COURT = "Supreme Court of British Columbia (synthetic)"

# (title, allegation template). {a} = alleging party, {r} = responding party.
TOPICS = [
    ("Approval request submitted", "{a} submitted a written request to {r} for approval of the proposed renovation work."),
    ("Approval request still pending", "{r} had not decided the approval request, which remained pending."),
    ("Notice of breach delivered", "{r} delivered a notice alleging a breach of the occupancy agreement."),
    ("Repair work not completed", "{r} did not complete the repair work to the balcony membrane within the agreed time."),
    ("Inspection access refused", "{r} refused a reasonable request for access to inspect the unit."),
    ("Payment withheld", "{r} withheld a payment of $4,200 that was due under the services agreement."),
    ("Fees charged without authority", "{r} charged administrative fees that no bylaw or agreement authorized."),
    ("Complaint filed", "{a} filed a written complaint about noise from the mechanical room."),
    ("Meeting minutes inaccurate", "The minutes of the meeting held on {d} did not record the vote accurately."),
    ("Deposit not returned", "{r} did not return the security deposit within the required period."),
    ("Insurance claim not reported", "{r} did not report the water-damage incident to its insurer."),
    ("Contractor told to stop work", "{r} instructed the contractor to stop work without giving written reasons."),
    ("Records request ignored", "{r} did not respond to a written request for copies of its records."),
    ("Warning letter sent", "{r} sent a warning letter that relied on facts it knew to be incorrect."),
    ("Agreement varied by email", "The parties varied the services agreement by an exchange of emails."),
]

RESPONSES = [
    (Position.Stance.DENIES, "{r} denies the facts alleged in paragraph {n} of Part 1 of the notice of civil claim."),
    (Position.Stance.ADMITS, "{r} admits the facts alleged in paragraph {n} of Part 1 of the notice of civil claim."),
    (Position.Stance.PARTLY, "{r} admits the date alleged in paragraph {n} but denies the remaining facts alleged in it."),
    (Position.Stance.NO_KNOWLEDGE, "The facts alleged in paragraph {n} are outside the knowledge of {r}."),
    (Position.Stance.DENIES, "{r} denies paragraph {n} and says the request was decided in the ordinary course."),
    (Position.Stance.NOT_ANSWERED, None),
]

PROCEEDINGS = [
    {
        "code": "C1",
        "file": "S-DEMO-0001",
        "registry": "Vancouver",
        "title": "Jordan Lee v. Northgate Property Holdings Ltd.",
        "claimant": ("Jordan Lee", Party.Kind.PERSON, "Lee"),
        "respondent": ("Northgate Property Holdings Ltd.", Party.Kind.ORGANIZATION, "Northgate"),
        "claimant_role": ProceedingParty.Role.PLAINTIFF,
        "respondent_role": ProceedingParty.Role.DEFENDANT,
        "claimant_side": ProceedingParty.Side.OURS,
        "count": 50,
        "filed": date(2025, 3, 14),
        "amend": True,
    },
    {
        "code": "C2",
        "file": "S-DEMO-0002",
        "registry": "Vancouver",
        "title": "Northgate Property Holdings Ltd. v. Jordan Lee",
        "claimant": ("Northgate Property Holdings Ltd.", Party.Kind.ORGANIZATION, "Northgate"),
        "respondent": ("Jordan Lee", Party.Kind.PERSON, "Lee"),
        "claimant_role": ProceedingParty.Role.PLAINTIFF,
        "respondent_role": ProceedingParty.Role.DEFENDANT,
        "claimant_side": ProceedingParty.Side.OPPOSING,
        "count": 20,
        "filed": date(2025, 6, 2),
        "amend": False,
    },
    {
        "code": "C3",
        "file": "S-DEMO-0003",
        "registry": "New Westminster",
        "title": "Jordan Lee v. Harbourview Owners' Association",
        "claimant": ("Jordan Lee", Party.Kind.PERSON, "Lee"),
        "respondent": ("Harbourview Owners' Association", Party.Kind.ORGANIZATION, "Harbourview"),
        "claimant_role": ProceedingParty.Role.PLAINTIFF,
        "respondent_role": ProceedingParty.Role.DEFENDANT,
        "claimant_side": ProceedingParty.Side.OURS,
        "count": 40,
        "filed": date(2025, 9, 22),
        "amend": False,
    },
]


# Each feature app may provide <app>/seed.py with seed(user) -> list[str] and
# remove_synthetic() -> int. Order matters: later layers depend on earlier ones.
SEEDERS = [
    "caseorg_core.documents.seed",
    "caseorg_core.extraction.seed",
    "caseorg_core.citations.seed",
    "caseorg_legal.authorities.seed",
    "caseorg_core.chronology.seed",
    "caseorg_legal.arguments.seed",
    "caseorg_legal.analysis.seed",
    "caseorg_legal.binders.seed",
    "caseorg_core.drafts.seed",
    # Remove-only layers for records users add to demo cases. Removal runs this list backwards, so these go
    # first: applications and relief (they hold parties and groups), pleading drafts (they hold a Word document
    # and register entries), then register entries (they hold passages and document versions).
    "caseorg_legal.register.seed",
    "caseorg_legal.intake.seed",
    "caseorg_legal.relief.seed",
    "caseorg_legal.applications.seed",
    "caseorg_core.review.seed",
    "caseorg_core.correspondence.seed",
    "caseorg_core.chats.seed",
    "caseorg_legal.production.seed",
]


# People of the demo cases who are not parties (witnesses and others), seeded even with --no-files:
# <module>.seed_people() -> list[str]. Their rows go with the demo case on reset.
PEOPLE_SEEDERS = ["caseorg_legal.people.seed"]


def _seeder(module: str):
    import importlib

    try:
        return importlib.import_module(module)
    except ModuleNotFoundError as exc:
        if exc.name == module:
            return None
        raise


def _party(name: str, kind: str, short: str) -> Party:
    party, _ = Party.objects.get_or_create(name=name, defaults={"kind": kind, "short_name": short})
    return party


def _event_date(i: int) -> date:
    return date(2024, 1, 8) + timedelta(days=11 * i)


def demo_data_status() -> dict:
    """Summary of synthetic demo proceedings/evidence vs real user records."""
    from caseorg_core.documents.models import EvidenceItem

    synthetic_procs = list(
        Proceeding.all_objects.filter(is_synthetic=True)
        .order_by("code")
        .values("code", "title", "court_file_number")
    )
    synthetic_evidence_count = EvidenceItem.objects.filter(is_synthetic=True).count()
    real_proceedings_count = Proceeding.all_objects.filter(is_synthetic=False).count()
    real_evidence_count = EvidenceItem.objects.filter(is_synthetic=False).count()
    return {
        "has_demo_data": bool(synthetic_procs) or synthetic_evidence_count > 0,
        "synthetic_proceedings": synthetic_procs,
        "synthetic_evidence_count": synthetic_evidence_count,
        "real_proceedings_count": real_proceedings_count,
        "real_evidence_count": real_evidence_count,
    }


@transaction.atomic
def remove_synthetic_data() -> dict:
    """Remove all synthetic demo proceedings and evidence while keeping real records intact."""
    from io import StringIO

    before = demo_data_status()
    buf = StringIO()
    cmd = Command(stdout=buf)
    cmd._reset()
    lines = [line for line in buf.getvalue().splitlines() if line.strip()]
    after = demo_data_status()
    return {
        "removed_proceedings": len(before["synthetic_proceedings"]),
        "removed_evidence": before["synthetic_evidence_count"],
        "summary": lines,
        "status": after,
    }


class Command(BaseCommand):
    help = "Create invented proceedings, pleadings and claims for development."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete synthetic proceedings first")
        parser.add_argument("--no-files", action="store_true", help="Skip synthetic evidence files")

    @transaction.atomic
    def handle(self, *args, reset: bool = False, **options):
        if reset:
            self._reset()
        user = self._user()
        for spec in PROCEEDINGS:
            if Proceeding.all_objects.filter(code=spec["code"]).exists():
                self.stdout.write(f"{spec['code']} already exists; skipping")
                continue
            self._proceeding(spec)
        # Witnesses and other people who are not parties: the product module records them with the case's people.
        for module in PEOPLE_SEEDERS:
            seeder = _seeder(module)
            if seeder and hasattr(seeder, "seed_people"):
                for line in seeder.seed_people() or []:
                    self.stdout.write(line)
        if not options.get("no_files"):
            for module in SEEDERS:
                seeder = _seeder(module)
                if seeder and hasattr(seeder, "seed"):
                    for line in seeder.seed(user) or []:
                        self.stdout.write(line)
        for p in Proceeding.all_objects.filter(is_synthetic=True):
            self.stdout.write(f"{p.code}: {p.claims.count()} claims, {p.pleadings.count()} pleading versions")

    def _user(self):
        username = os.environ.get("DEMO_USERNAME", "demo")
        password = os.environ.get("DEMO_PASSWORD")
        User = get_user_model()
        user, created = User.objects.get_or_create(username=username)
        if not user.is_staff:  # the owner sees Settings → Activity log (staff only)
            user.is_staff = True
            user.save(update_fields=["is_staff"])
        if password:
            # Re-hashing an unchanged password would sign out every open session.
            if created or not user.check_password(password):
                user.set_password(password)
                user.save()
                self.stdout.write(f"Login '{username}' {'created' if created else 'password updated'}")
            else:
                self.stdout.write(f"Login '{username}' unchanged")
        else:
            if created:
                user.set_unusable_password()
                user.save()
            self.stdout.write("DEMO_PASSWORD not set; login has no usable password")
        return user

    def _reset(self) -> None:
        synthetic = Proceeding.all_objects.filter(is_synthetic=True)
        # Clean up AI, task, and legal-research rows referencing synthetic proceedings or
        # synthetic evidence first, because several hold PROTECT FKs to Proceeding/Anchor.
        self._cleanup_ai_synthetic(synthetic)
        self._cleanup_extra_synthetic(synthetic)
        # Feature seeders remove their own synthetic rows, newest layer first.
        for module in reversed(SEEDERS):
            seeder = _seeder(module)
            if seeder and hasattr(seeder, "remove_synthetic"):
                self.stdout.write(f"{module}: removed {seeder.remove_synthetic()} synthetic row(s)")
        # Detach any remaining PROTECT links from real (non-synthetic) records to synthetic
        # proceedings so real EvidenceItems, Acquisitions and vault Blobs remain intact.
        self._detach_synthetic_proceeding_links(synthetic)
        Position.objects.filter(claim__proceeding__in=synthetic).delete()
        ClaimParagraph.objects.filter(claim__proceeding__in=synthetic).delete()
        ClaimIssue.objects.filter(proceeding__in=synthetic).delete()
        PleadingParagraph.objects.filter(version__proceeding__in=synthetic).delete()
        # Delete newest versions first so `supersedes` never points at a deleted row.
        for version in PleadingVersion.objects.filter(proceeding__in=synthetic).order_by("-id"):
            version.delete()
        ProceedingParty.objects.filter(proceeding__in=synthetic).delete()
        # A link to a demo case goes with it; the other (real) case is untouched.
        ProceedingLink.objects.filter(Q(first__in=synthetic) | Q(second__in=synthetic)).delete()
        count = synthetic.count()
        synthetic.delete()
        # Parties left without a role. One still named by a real record (an event
        # role or account) is kept rather than breaking the reset.
        for party in Party.objects.filter(roles__isnull=True):
            try:
                with transaction.atomic():
                    party.delete()
            except ProtectedError:
                pass
        self.stdout.write(f"Removed {count} synthetic proceeding(s)")

    def _cleanup_ai_synthetic(self, synthetic) -> None:
        from django.db.models import Q

        try:
            from caseorg_core.ai.models import AiQuestion, McpToken, PassageEmbedding, Snippet, SnippetAnchor, SnippetReview
        except ImportError:
            return
        snippets = Snippet.objects.filter(
            Q(proceeding__in=synthetic) | Q(source_version__evidence_item__is_synthetic=True)
        )
        n = 0
        n += SnippetReview.objects.filter(snippet__in=snippets).delete()[0]
        n += SnippetAnchor.objects.filter(
            Q(snippet__in=snippets) | Q(anchor__version__evidence_item__is_synthetic=True)
        ).delete()[0]
        n += PassageEmbedding.objects.filter(snippet__in=snippets).delete()[0]
        n += snippets.delete()[0]
        n += AiQuestion.objects.filter(proceeding__in=synthetic).delete()[0]
        n += McpToken.objects.filter(proceeding__in=synthetic).delete()[0]
        if n:
            self.stdout.write(f"ai: removed {n} row(s) tied to synthetic proceedings/evidence")

    def _cleanup_extra_synthetic(self, synthetic) -> None:
        n = 0
        for mod_path, model_names in (
            ("caseorg_core.tasks.models", ("Task",)),
            ("caseorg_legal.research.models", ("AuthorityProposal",)),
            ("caseorg_legal.legislation.models", ("SectionUse", "SectionNote")),
            ("caseorg_legal.lawcite.models", ("ResearchMemoRun",)),
        ):
            mod = _seeder(mod_path)
            if not mod:
                continue
            for name in model_names:
                model = getattr(mod, name, None)
                if model is not None:
                    n += model.objects.filter(proceeding__in=synthetic).delete()[0]
        if n:
            self.stdout.write(f"extra: removed {n} task/research/legislation row(s) in synthetic proceedings")

    def _detach_synthetic_proceeding_links(self, synthetic) -> None:
        from caseorg_core.documents.models import Acquisition, Blob, CaseEvidence, EvidenceItem, LabelAlias, UseGrant
        from caseorg_core.drafts.models import DerivedUseApproval
        from caseorg_core.review.models import ImportBatch, ItemTag, PrivilegeAssessment, Restriction, ReviewDecision

        synthetic_ids = list(synthetic.values_list("id", flat=True))
        if not synthetic_ids:
            return

        # Track real items whose links to synthetic proceedings are detached.
        detached_labels: set[str] = set()

        ce_qs = CaseEvidence.objects.filter(proceeding_id__in=synthetic_ids)
        detached_labels.update(
            ce_qs.filter(evidence_item__is_synthetic=False).values_list("evidence_item__label", flat=True)
        )
        ce_deleted, _ = ce_qs.delete()

        grant_qs = UseGrant.objects.filter(proceeding_id__in=synthetic_ids)
        detached_labels.update(
            grant_qs.filter(acquisition__evidence_item__is_synthetic=False).values_list(
                "acquisition__evidence_item__label", flat=True
            )
        )
        grant_ids = list(grant_qs.values_list("id", flat=True))
        grant_deleted = 0
        if grant_ids:
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL caseorg.allow_synthetic_purge = 'on'")
                try:
                    cursor.execute("DELETE FROM documents_usegrantchange WHERE grant_id = ANY(%s)", [grant_ids])
                finally:
                    cursor.execute("SET LOCAL caseorg.allow_synthetic_purge = 'off'")
            grant_deleted, _ = UseGrant.objects.filter(id__in=grant_ids).delete()

        orig_qs = Acquisition.objects.filter(origin_proceeding_id__in=synthetic_ids)
        detached_labels.update(
            orig_qs.filter(evidence_item__is_synthetic=False).values_list("evidence_item__label", flat=True)
        )
        orig_cleared = orig_qs.update(origin_proceeding=None)

        review_deleted = 0
        for model in (PrivilegeAssessment, ReviewDecision):
            qs = model.objects.filter(proceeding_id__in=synthetic_ids).order_by("-id")
            detached_labels.update(
                qs.filter(item__is_synthetic=False).values_list("item__label", flat=True)
            )
            for row in qs:
                # Re-link any superseding row outside this queryset before deleting.
                model.objects.filter(supersedes_id=row.pk).update(supersedes=row.supersedes_id)
                model.objects.filter(pk=row.pk).delete()
                review_deleted += 1

        tag_deleted, _ = ItemTag.objects.filter(proceeding_id__in=synthetic_ids).delete()
        ImportBatch.objects.filter(scope_suggestion_id__in=synthetic_ids).update(scope_suggestion=None)
        for restriction in Restriction.objects.filter(proceedings__id__in=synthetic_ids).distinct():
            restriction.proceedings.remove(*synthetic_ids)
        DerivedUseApproval.objects.filter(proceeding_id__in=synthetic_ids).delete()

        # Detach any surviving real items / aliases / blobs from the synthetic proceedings so
        # real evidence remains intact and synthetic proceedings can be deleted cleanly.
        real_items = EvidenceItem.objects.filter(proceeding_id__in=synthetic_ids, is_synthetic=False)
        detached_labels.update(real_items.values_list("label", flat=True))
        real_items.update(proceeding=None)
        EvidenceItem.objects.filter(origin_proceeding_id__in=synthetic_ids).update(origin_proceeding=None)
        LabelAlias.objects.filter(proceeding_id__in=synthetic_ids).update(proceeding=None)
        from caseorg_core.documents import purge

        for blob in Blob.objects.filter(proceeding_id__in=synthetic_ids):
            if purge.still_referenced(Blob, blob.pk):
                existing_inbox = Blob.objects.filter(proceeding__isnull=True, sha256=blob.sha256).first()
                if existing_inbox is not None:
                    blob.versions.update(blob=existing_inbox)
                    blob.acquisitions.update(blob=existing_inbox)
                    if not purge.still_referenced(Blob, blob.pk):
                        blob.delete()
                        continue
                blob.proceeding = None
                blob.save(update_fields=["proceeding"])
            else:
                blob.delete()

        if detached_labels or ce_deleted or grant_deleted or orig_cleared or review_deleted or tag_deleted:
            labels = ", ".join(sorted(detached_labels))
            msg = (
                f"Detached synthetic-proceeding links ({ce_deleted} CaseEvidence, {grant_deleted} UseGrant, "
                f"{review_deleted} review row(s), {orig_cleared} origin ref(s), {tag_deleted} tag(s))"
            )
            if labels:
                msg += f" while keeping real evidence intact: {labels}"
            self.stdout.write(msg)

    def _proceeding(self, spec: dict) -> None:
        proceeding = Proceeding.objects.create(
            code=spec["code"], court_file_number=spec["file"], court=COURT,
            registry=spec["registry"], title=spec["title"], is_synthetic=True,
        )
        claimant = ProceedingParty.objects.create(
            proceeding=proceeding, party=_party(*spec["claimant"]),
            role=spec["claimant_role"], side=spec["claimant_side"],
        )
        respondent_side = (
            ProceedingParty.Side.OPPOSING
            if spec["claimant_side"] == ProceedingParty.Side.OURS
            else ProceedingParty.Side.OURS
        )
        respondent = ProceedingParty.objects.create(
            proceeding=proceeding, party=_party(*spec["respondent"]),
            role=spec["respondent_role"], side=respondent_side,
        )
        a_name, r_name = claimant.party.display_name, respondent.party.display_name

        nocc = PleadingVersion.objects.create(
            proceeding=proceeding, author=claimant,
            doc_type=PleadingVersion.DocType.NOTICE_OF_CIVIL_CLAIM,
            title="Notice of civil claim", filed_on=spec["filed"],
        )
        response = PleadingVersion.objects.create(
            proceeding=proceeding, author=respondent,
            doc_type=PleadingVersion.DocType.RESPONSE_TO_CIVIL_CLAIM,
            title="Response to civil claim", filed_on=spec["filed"] + timedelta(days=21),
        )

        nocc_paras: list[PleadingParagraph] = []
        for i in range(spec["count"]):
            n = i + 1
            title, template = TOPICS[i % len(TOPICS)]
            d = f"{_event_date(i):%B} {_event_date(i).day}, {_event_date(i).year}"
            body = template.format(a=a_name, r=r_name, d=d)
            if body.startswith("The "):
                body = "t" + body[1:]
            text = f"On or about {d}, {body}"
            para = PleadingParagraph.objects.create(
                version=nocc, label=str(n), part="Part 1: Statement of facts", order=n, text=text,
            )
            nocc_paras.append(para)
            claim = ClaimIssue.objects.create(
                proceeding=proceeding, local_id=f"A{n}", title=title, order=n, advanced_by=claimant,
            )
            ClaimParagraph.objects.create(claim=claim, paragraph=para)
            Position.objects.create(
                claim=claim, party=claimant, stance=Position.Stance.ALLEGES,
                summary=text, paragraph=para,
            )
            stance, response_text = RESPONSES[i % len(RESPONSES)]
            response_para = None
            if response_text:
                response_text = response_text.format(r=r_name, n=n)
                response_para = PleadingParagraph.objects.create(
                    version=response, label=str(n), part="Part 1: Response to facts",
                    order=n, text=response_text,
                )
                ClaimParagraph.objects.create(claim=claim, paragraph=response_para)
            if stance == Position.Stance.ADMITS:
                claim.status = ClaimIssue.Status.AGREED
                claim.save(update_fields=["status"])
            Position.objects.create(
                claim=claim, party=respondent, stance=stance,
                summary=response_text or "", paragraph=response_para,
            )

        if spec["amend"]:
            self._amend(proceeding, claimant, nocc, nocc_paras, a_name, r_name)

    def _amend(self, proceeding, claimant, nocc, nocc_paras, a_name, r_name) -> None:
        """Amended NOCC: ¶12 reworded, new ¶5.1 added. Original paragraphs stay linked."""
        amended = PleadingVersion.objects.create(
            proceeding=proceeding, author=claimant,
            doc_type=PleadingVersion.DocType.NOTICE_OF_CIVIL_CLAIM,
            title="Amended notice of civil claim", filed_on=nocc.filed_on + timedelta(days=120),
            supersedes=nocc,
        )
        order = 0
        for para in nocc_paras:
            order += 1
            text = para.text
            if para.label == "12":
                text = text.rstrip(".") + ", and the work had been completed to the standard required."
            new = PleadingParagraph.objects.create(
                version=amended, label=para.label, part=para.part, order=order, text=text,
            )
            claim = ClaimIssue.objects.get(proceeding=proceeding, local_id=f"A{para.label}")
            ClaimParagraph.objects.create(claim=claim, paragraph=new)
            if para.label == "12":
                Position.objects.filter(claim=claim, party=claimant).update(summary=text, paragraph=new)
            if para.label == "5":
                order += 1
                extra = PleadingParagraph.objects.create(
                    version=amended, label="5.1", part=para.part, order=order,
                    text=f"{a_name} followed up the approval request by email and {r_name} acknowledged receipt.",
                )
                ClaimParagraph.objects.create(claim=claim, paragraph=extra)
