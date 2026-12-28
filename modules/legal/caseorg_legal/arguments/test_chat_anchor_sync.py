import pytest

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.chats.tests import samples
from caseorg_core.chats.tests.test_api import VAN, process, source_for, upload
from caseorg_core.chats.tests.test_anchors import anchor, annotations
from caseorg_core.chronology.models import EventAccount
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Blob
from caseorg_core.sync import client as sync
from caseorg_core.sync import applier
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncDevice
from caseorg_core.sync.s3_testing import HubTransport, ReplayTransport, wipe_synced_rows
from caseorg_core.sync.test_sync_s3 import _hub_token, _pair_spoke, staff
from caseorg_core.sync.test_sync_s4 import BLOCK, HELLO_OK, HUB_URL, OTHER_DESKTOP, V1, CaptureTransport, _peer, _push
from caseorg_core.sync.transport import upload_blob
from caseorg_legal.arguments.models import EvidenceUse


@pytest.mark.parametrize('direction', ['pull', 'push', 'pull_late_blocks'])
@pytest.mark.django_db
def test_chat_claim_and_event_source_round_trip(staff, tmp_path, direction):
    client, user = staff, staff.user
    proceeding = Proceeding.objects.create(code='C1', title='Synthetic chat case')
    ClaimIssue.objects.create(proceeding=proceeding, local_id='A2', title='Synthetic claim')
    label = upload(client, samples.WHATSAPP_ANDROID_CA, timezone=VAN, self_name='Sam Lee')['label']
    assert process(source_for(label)).generation == 1
    pinned = anchor(client, label, from_seq=2, to_seq=4).json()
    assert pinned['alignment']['status'] == 'resolved'
    response = client.patch(f'/api/proceedings/C1/chats/{label}/settings', {'timezone': 'Asia/Seoul'}, format='json')
    assert response.status_code == 200, response.content
    assert process(source_for(label)).generation == 2
    use_response = client.post('/api/proceedings/C1/evidence-uses', {
        'claim': 'A2', 'direction': 'supports', 'anchor_id': pinned['id'],
    }, format='json')
    assert use_response.status_code == 201, use_response.content
    event_response = client.post('/api/proceedings/C1/events', {
        'description': 'Synthetic chat event', 'precision': 'unknown',
        'claim': 'A2', 'source': {'anchor_id': pinned['id'], 'source_text': 'Synthetic chat'},
    }, format='json')
    assert event_response.status_code == 201, event_response.content
    event_id = event_response.json()['id']
    via_use = client.post(f'/api/proceedings/C1/events/{event_id}/accounts', {
        'relation': 'later_account', 'use_id': use_response.json()['id'],
    }, format='json')
    assert via_use.status_code == 201, via_use.content
    assert annotations(client, label, gen=1).json()[0]['from_seq'] == 2
    expected_anchor = uuid_for(Anchor.objects.get(pk=pinned['id']))
    expected_use = uuid_for(EvidenceUse.objects.get(pk=use_response.json()['id']))
    expected_event = uuid_for(EventAccount.objects.get(pk=event_response.json()['accounts'][0]['id']))
    original_ids = [s['block_id'] for s in pinned['segments']]
    if direction.startswith('pull'):
        token = _hub_token(client)
        status, batch = HubTransport().request_json('GET', f'{HUB_URL}{V1}/changes?since=0&limit=500', token=token)
        assert status == 200 and not batch['has_more'], batch
        files = {b.sha256: b.path.read_bytes() for b in Blob.objects.filter(sha256__in=batch['blob_hashes'])}
        wire = batch['changes']
        wipe_synced_rows()
        _pair_spoke(user)
        if direction == 'pull_late_blocks':
            deferred_models = {'extraction.SourceBlock', 'chats.ChatMessage'}
            unblocked = [row for row in wire if row['model'] not in deferred_models]
            first = applier.apply_batch(list(reversed(unblocked)), default_user=user)
            assert not first['errors'] and not first['integrity_alarms'], first
            partial = Anchor.objects.get()
            assert all(segment['block_id'] is None for segment in partial.segments)
            batch = {**batch, 'changes': [row for row in wire if row['model'] in deferred_models]}
        replay = ReplayTransport({f'POST {V1}/hello': HELLO_OK, f'GET {V1}/changes': (200, batch),
                                  f'POST {V1}/labels/reserve': BLOCK}, files=files)
        result = sync.pull_once(user=user, transport=replay)
        assert result['status'] == 'synced' and not result['errors'] and not result['integrity_alarms'], result
    else:
        token = _hub_token(client)
        _peer()
        capture = CaptureTransport()
        result = sync.push_once(user=user, transport=capture)
        assert result['status'] == 'synced', result
        wire = [c for body in capture.pushed for c in body['changes']]
        media_types = dict(Blob.objects.filter(sha256__in=capture.uploads).values_list('sha256', 'media_type'))
        wipe_synced_rows()
        for digest, contents in capture.uploads.items():
            file_path = tmp_path / digest
            file_path.write_bytes(contents)
            upload_blob(HubTransport(), f'{HUB_URL}{V1}', digest, file_path, media_types[digest], token)
        for body in capture.pushed:
            status, result = _push(token, list(reversed(body['changes'])), body['last_pulled_cursor'])
            assert status == 200 and not result['errors'] and not result['integrity_alarms'] and not result['conflicts'], result
    (anchor_wire,) = [row for row in wire if row['uuid'] == str(expected_anchor)]
    use = EvidenceUse.objects.get(explanation='', claim__local_id='A2')
    account = EventAccount.objects.get(event__description='Synthetic chat event', relation='original')
    via_use = EventAccount.objects.get(event__description='Synthetic chat event', relation='later_account')
    assert via_use.evidence_use == use
    assert uuid_for(use) == expected_use and uuid_for(account) == expected_event
    assert use.anchor == account.anchor and uuid_for(use.anchor) == expected_anchor
    assert use.anchor.pk != pinned['id']
    assert use.anchor.run.generation == 1
    assert source_for(label).current_run.generation == 2
    local_ids = [use.anchor.run.blocks.get(block_key=s['block_key']).pk for s in pinned['segments']]
    assert set(local_ids).isdisjoint(original_ids)
    listed, = client.get('/api/proceedings/C1/claims/A2/evidence-uses').json()
    assert listed['anchor_id'] == use.anchor.pk and listed['claim'] == 'A2'
    event, = client.get('/api/proceedings/C1/chronology').json()['events']
    assert len(event['accounts']) == 2
    assert {a['source']['anchor_id'] for a in event['accounts']} == {use.anchor.pk}
    received = client.get(f'/api/proceedings/C1/anchors/{use.anchor.pk}').json()
    assert received['run']['generation'] == 1
    assert [s['block_key'] for s in received['segments']] == ['m2', 'm3', 'm4']
    msg = client.get(f'/api/proceedings/C1/chats/{label}/messages', {'gen': 1, 'after': 1, 'limit': 3}).json()
    assert [m['seq'] for m in msg['messages']] == [2, 3, 4]
    assert received['quote'] == pinned['quote']
    assert received['alignment']['status'] == 'resolved', received['alignment']
    assert [s['block_id'] for s in received['segments']] == local_ids
    annotation, = annotations(client, label, gen=1, anchors=use.anchor.pk).json()
    assert (annotation['from_seq'], annotation['to_seq']) == (2, 4)
    assert annotation['events'][0]['id'] == account.event_id
    again = anchor(client, label, from_seq=2, to_seq=4, gen=1)
    assert again.status_code == 200 and again.json()['id'] == use.anchor.pk

    if direction == 'push':
        _, second_token = SyncDevice.mint('Synthetic second desktop', OTHER_DESKTOP, user)
        status, second_batch = HubTransport().request_json(
            'GET', f'{HUB_URL}{V1}/changes?since=0&limit=500', token=second_token,
        )
        assert status == 200, second_batch
        (reexported,) = [row for row in second_batch['changes'] if row['uuid'] == str(expected_anchor)]
        assert [s['block_id'] for s in reexported['fields']['segments']] == local_ids
    # Both the old producer's numbers and the re-exported numbers describe the same immutable anchor.
    replay = applier.apply_batch([anchor_wire], default_user=user)
    assert replay['applied'] == 1 and not replay['integrity_alarms'], replay
    replayed = Anchor.objects.get(pk=use.anchor.pk)
    assert replayed.quote == pinned['quote']
    assert [segment['block_id'] for segment in replayed.segments] == local_ids
