import asyncio
import copy
from datetime import date, timedelta
import os
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from mock_grocy import MockGrocy


class InventoryTransferTests(unittest.TestCase):
    def setUp(self):
        self.fixture = MockGrocy()
        self.fixture.locations.append(
            {'id': '3', 'name': 'Garage Freezer', 'description': 'Chest freezer', 'is_freezer': '1', 'active': '1'}
        )
        self.fixture.locations.append(
            {'id': '4', 'name': 'Retired Shed', 'description': 'Inactive place', 'is_freezer': '0', 'active': '0'}
        )
        self.app = create_app()
        self.app.state.grocy_transport = httpx.MockTransport(self.fixture)
        self.env = patch.dict(
            os.environ,
            {'GROCY_URL': 'http://mock', 'GROCY_API_KEY': 'test-secret-key', 'HOUSEHOLD_TIMEZONE': 'UTC'},
            clear=True,
        )
        self.env.start()
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.env.stop()

    def detail(self, product_id=10):
        response = self.client.get(f'/api/inventory/products/{product_id}')
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def payload(self, product_id=10, **overrides):
        current = self.detail(product_id)['product']
        base = {
            'entry_id': 201,
            'source_location_id': 1,
            'destination_location_id': 2,
            'amount': 2,
            'unit_id': 5,
            'expected_version': current['version'],
        }
        return base | overrides

    def writes(self):
        return [r for r in self.fixture.requests if r[0] != 'GET']

    def test_full_batch_transfer_preserves_totals_metadata_and_avoids_unrelated_mutations(self):
        items_before = copy.deepcopy(self.fixture.items)
        meals_before = copy.deepcopy(self.fixture.meals)
        products_before = copy.deepcopy(self.fixture.products)
        other_batch_before = copy.deepcopy(self.fixture.stock[1])

        req = self.payload(amount=2)
        preview = self.client.post('/api/inventory/products/10/transfer/preview', json=req)
        self.assertEqual(preview.status_code, 200, preview.text)
        preview_body = preview.json()
        self.assertEqual(preview_body['product_name'], 'Milk')
        self.assertEqual((preview_body['source_location_name'], preview_body['destination_location_name']), ('Fridge', 'Cupboard'))
        self.assertEqual((preview_body['available_amount'], preview_body['transfer_amount'], preview_body['remaining_source_amount']), (2.0, 2.0, 0.0))
        self.assertTrue(preview_body['full_batch'])
        self.assertEqual(preview_body['freezer_effect'], 'none')
        self.assertFalse(preview_body['date_will_change'])
        self.assertEqual(self.writes(), [])

        response = self.client.post('/api/inventory/products/10/transfer', json=req)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body['ok'])
        self.assertTrue(body['transaction_id'].startswith('mock-transfer-'))
        self.assertEqual((body['transferred_amount'], body['remaining_source_amount'], body['full_batch']), (2.0, 0.0, True))
        self.assertFalse(body['date_changed'])
        self.assertEqual(body['resulting_due_date'], '2030-12-01')
        self.assertEqual(body['product']['amount'], 3.0)

        # Native transfer endpoint called once with stock_id lineage, never purchase/consume.
        self.assertEqual(
            self.writes(),
            [('POST', 'stock/products/10/transfer', {'amount': 2.0, 'location_id_from': 1, 'location_id_to': 2, 'stock_entry_id': 'batch-fridge'})],
        )
        self.assertEqual([log['transaction_type'] for log in self.fixture.stock_log], ['transfer_from', 'transfer_to'])

        # Full-batch moves row 201 in place preserving metadata; unrelated batch/items/meals/products untouched.
        moved_row = next(r for r in self.fixture.stock if r['id'] == 201)
        self.assertEqual(moved_row['location_id'], 2)
        self.assertEqual(moved_row['stock_id'], 'batch-fridge')
        self.assertEqual(moved_row['purchased_date'], '2026-01-01')
        self.assertEqual(moved_row['price'], 3.5)
        self.assertEqual(moved_row['note'], 'First batch')
        self.assertEqual(self.fixture.stock[1], other_batch_before)
        self.assertEqual((self.fixture.items, self.fixture.meals, self.fixture.products), (items_before, meals_before, products_before))

    def test_partial_and_fractional_transfers_preserve_totals_lineage_and_batch_metadata(self):
        # Set batch 201 to fractional quantity 1.75 with opened_date, price, and note.
        self.fixture.stock[0].update(amount=1.75, open=1, opened_date='2026-02-10', price=5.25, note='Partial milk')

        req = self.payload(amount=0.5)
        preview = self.client.post('/api/inventory/products/10/transfer/preview', json=req)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual((preview.json()['available_amount'], preview.json()['transfer_amount'], preview.json()['remaining_source_amount']), (1.75, 0.5, 1.25))
        self.assertFalse(preview.json()['full_batch'])

        result = self.client.post('/api/inventory/products/10/transfer', json=req)
        self.assertEqual(result.status_code, 200, result.text)
        body = result.json()
        self.assertEqual((body['transferred_amount'], body['remaining_source_amount'], body['full_batch']), (0.5, 1.25, False))
        # Total household stock (1.75 + 1 = 2.75) is preserved exactly.
        self.assertEqual(body['product']['amount'], 2.75)

        source_row = next(r for r in self.fixture.stock if r['id'] == 201)
        dest_row = next(r for r in self.fixture.stock if r['id'] != 201 and r['stock_id'] == 'batch-fridge')
        self.assertEqual((source_row['location_id'], source_row['amount']), (1, 1.25))
        self.assertEqual((dest_row['location_id'], dest_row['amount']), (2, 0.5))
        # Partial split preserves lineage stock_id and batch metadata at destination.
        self.assertEqual(dest_row['stock_id'], 'batch-fridge')
        self.assertEqual(dest_row['purchased_date'], '2026-01-01')
        self.assertEqual(dest_row['open'], 1)
        self.assertEqual(dest_row['opened_date'], '2026-02-10')
        self.assertEqual(dest_row['price'], 5.25)
        self.assertEqual(dest_row['note'], 'Partial milk')

        # Both split rows in different locations remain uniquely selectable by (stock_id, location_id)!
        refreshed = self.detail(10)['product']['entries']
        entry_source = next(e for e in refreshed if e['id'] == 201)
        entry_dest = next(e for e in refreshed if e['id'] == dest_row['id'])
        self.assertTrue(entry_source['selectable'])
        self.assertTrue(entry_dest['selectable'])

        # Second fractional transfer (0.25) from the remaining source row works cleanly;
        # afterwards destination has TWO rows with the same (stock_id, location_id=2), so those two become non-selectable.
        second = self.client.post('/api/inventory/products/10/transfer', json=self.payload(amount=0.25))
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(second.json()['remaining_source_amount'], 1.0)
        self.assertEqual(second.json()['product']['amount'], 2.75)

        after_second = self.detail(10)['product']['entries']
        dup_dest_entries = [e for e in after_second if e['location_id'] == 2 and e['id'] != 202]
        self.assertEqual(len(dup_dest_entries), 2)
        self.assertTrue(all(not e['selectable'] for e in dup_dest_entries))
        # Attempting to transfer one of the ambiguous destination rows is rejected before writing.
        ambiguous = self.client.post(
            '/api/inventory/products/10/transfer',
            json=self.payload(entry_id=dup_dest_entries[0]['id'], source_location_id=2, destination_location_id=1, amount=0.25),
        )
        self.assertEqual(ambiguous.status_code, 409)
        self.assertEqual(ambiguous.json()['detail']['code'], 'unsupported')

    def test_multiple_batches_and_shared_lineage_in_same_location_blocked(self):
        # Add another distinct batch at Fridge (id=205) -> transferring 201 leaves 205 untouched.
        self.fixture.stock.append(
            {'id': 205, 'product_id': 10, 'amount': 4, 'location_id': 1, 'best_before_date': '2031-05-01',
             'purchased_date': '2026-03-01', 'stock_id': 'batch-fridge-2', 'open': 0, 'opened_date': None,
             'price': 3.0, 'shopping_location_id': None, 'note': 'Separate batch'}
        )
        other = copy.deepcopy(self.fixture.stock[-1])
        ok = self.client.post('/api/inventory/products/10/transfer', json=self.payload(entry_id=201, amount=1))
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(next(r for r in self.fixture.stock if r['id'] == 205), other)

        # Two rows sharing the same stock_id in the SAME location (id=1) are ambiguous and blocked.
        self.fixture.stock.append(dict(self.fixture.stock[0], id=206, open=1))
        blocked = self.client.post('/api/inventory/products/10/transfer', json=self.payload(entry_id=201, amount=0.5))
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()['detail']['code'], 'unsupported')
        self.assertEqual(len(self.writes()), 1)

    def test_validation_rejects_invalid_locations_inactive_locations_quantities_and_disabled_tracking(self):
        # Identical source & destination -> 422
        self.assertEqual(
            self.client.post('/api/inventory/products/10/transfer', json=self.payload(source_location_id=1, destination_location_id=1)).status_code,
            422,
        )
        # Nonexistent destination or source -> 422
        self.assertEqual(
            self.client.post('/api/inventory/products/10/transfer', json=self.payload(destination_location_id=999)).status_code,
            422,
        )
        self.assertEqual(
            self.client.post('/api/inventory/products/10/transfer', json=self.payload(source_location_id=999)).status_code,
            422,
        )
        # Inactive destination (id=4) -> 422
        inactive_dest = self.client.post('/api/inventory/products/10/transfer', json=self.payload(destination_location_id=4))
        self.assertEqual(inactive_dest.status_code, 422)
        self.assertEqual(inactive_dest.json()['detail']['code'], 'validation')

        # Stock currently in an inactive source location (id=4) -> explicit 409 unsupported
        # (verified from Grocy v4.5.0 StockService::LocationExists requiring active=1 on both from and to).
        self.fixture.stock.append(
            {'id': 209, 'product_id': 10, 'amount': 1, 'location_id': 4, 'best_before_date': '2030-12-01',
             'purchased_date': '2026-01-01', 'stock_id': 'batch-retired', 'open': 0, 'opened_date': None,
             'price': None, 'shopping_location_id': None, 'note': None}
        )
        inactive_src = self.client.post(
            '/api/inventory/products/10/transfer',
            json=self.payload(entry_id=209, source_location_id=4, destination_location_id=2, amount=1),
        )
        self.assertEqual(inactive_src.status_code, 409)
        self.assertEqual(inactive_src.json()['detail']['code'], 'unsupported')
        self.fixture.stock.pop()

        # Insufficient quantity -> 422 insufficient
        too_much = self.client.post('/api/inventory/products/10/transfer', json=self.payload(amount=2.5))
        self.assertEqual(too_much.status_code, 422)
        self.assertEqual(too_much.json()['detail']['code'], 'insufficient')

        # Invalid numeric values, booleans, extra fields -> 422
        for bad in (
            {'amount': 0},
            {'amount': -1},
            {'amount': True},
            {'amount': '1'},
            {'stock_id': 'batch-fridge'},
            {'stock_entry_id': 'batch-fridge'},
        ):
            self.assertEqual(
                self.client.post('/api/inventory/products/10/transfer', json=self.payload(**bad)).status_code,
                422,
                bad,
            )

        # Missing product / wrong product for entry / wrong source location for entry / stale version
        self.assertEqual(
            self.client.post('/api/inventory/products/999/transfer', json=self.payload()).status_code,
            404,
        )
        self.assertEqual(
            self.client.post('/api/inventory/products/11/transfer', json=self.payload(product_id=11, entry_id=201)).status_code,
            409,
        )
        self.assertEqual(
            self.client.post('/api/inventory/products/10/transfer', json=self.payload(entry_id=202, source_location_id=1, destination_location_id=3)).status_code,
            409,
        )
        stale_req = self.payload(amount=1)
        self.fixture.stock[0]['amount'] = 1.5
        stale = self.client.post('/api/inventory/products/10/transfer', json=stale_req)
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()['detail']['code'], 'stale')

        # Location tracking disabled -> 409 configuration
        self.fixture.config['FEATURE_FLAG_STOCK_LOCATION_TRACKING'] = False
        disabled = self.client.post('/api/inventory/products/10/transfer', json=self.payload(amount=1))
        self.assertEqual(disabled.status_code, 409)
        self.assertEqual(disabled.json()['detail']['code'], 'configuration')
        self.assertEqual(self.writes(), [])

    def test_freezer_transfer_preview_and_date_adjustments(self):
        # 1. Freeze with positive days (180) + should_not_be_frozen warning.
        self.fixture.products[0].update(
            default_best_before_days_after_freezing=180,
            default_best_before_days_after_thawing=3,
            should_not_be_frozen=1,
        )
        freeze_req = self.payload(entry_id=201, source_location_id=1, destination_location_id=3, amount=1)
        freeze_preview = self.client.post('/api/inventory/products/10/transfer/preview', json=freeze_req)
        self.assertEqual(freeze_preview.status_code, 200, freeze_preview.text)
        fp = freeze_preview.json()
        expected_freeze_date = (date.today() + timedelta(days=180)).isoformat()
        self.assertEqual(fp['freezer_effect'], 'freeze')
        self.assertTrue(fp['date_will_change'])
        self.assertEqual(fp['date_change_days'], 180)
        self.assertEqual(fp['expected_due_date'], expected_freeze_date)
        self.assertTrue(fp['should_not_be_frozen'])

        frozen = self.client.post('/api/inventory/products/10/transfer', json=freeze_req)
        self.assertEqual(frozen.status_code, 200, frozen.text)
        self.assertTrue(frozen.json()['date_changed'])
        self.assertEqual(frozen.json()['resulting_due_date'], expected_freeze_date)

        # 2. Thaw the newly frozen batch (location 3 -> location 1) adjusts date to +3 days.
        frozen_entry = next(e for e in frozen.json()['product']['entries'] if e['location_id'] == 3)
        thaw_req = self.payload(entry_id=frozen_entry['id'], source_location_id=3, destination_location_id=1, amount=1)
        thaw_preview = self.client.post('/api/inventory/products/10/transfer/preview', json=thaw_req)
        self.assertEqual(thaw_preview.status_code, 200, thaw_preview.text)
        expected_thaw_date = (date.today() + timedelta(days=3)).isoformat()
        self.assertEqual(thaw_preview.json()['freezer_effect'], 'thaw')
        self.assertTrue(thaw_preview.json()['date_will_change'])
        self.assertEqual(thaw_preview.json()['expected_due_date'], expected_thaw_date)
        self.assertFalse(thaw_preview.json()['should_not_be_frozen'])

        thawed = self.client.post('/api/inventory/products/10/transfer', json=thaw_req)
        self.assertEqual(thawed.status_code, 200, thawed.text)
        self.assertTrue(thawed.json()['date_changed'])
        self.assertEqual(thawed.json()['resulting_due_date'], expected_thaw_date)

        # 3. Freeze with default_best_before_days_after_freezing == -1 sets never expires (2999-12-31).
        self.fixture.products[0]['default_best_before_days_after_freezing'] = -1
        never_req = self.payload(entry_id=202, source_location_id=2, destination_location_id=3, amount=1)
        never_preview = self.client.post('/api/inventory/products/10/transfer/preview', json=never_req).json()
        self.assertTrue(never_preview['expected_never_expires'])
        self.assertIsNone(never_preview['expected_due_date'])
        never_res = self.client.post('/api/inventory/products/10/transfer', json=never_req)
        self.assertEqual(never_res.status_code, 200, never_res.text)
        self.assertTrue(never_res.json()['resulting_never_expires'])
        self.assertIsNone(never_res.json()['resulting_due_date'])

        # 4. Missing FEATURE_FLAG_STOCK_PRODUCT_FREEZING blocks freezer-boundary transfers conservatively,
        #    while non-freezer transfers still succeed.
        del self.fixture.config['FEATURE_FLAG_STOCK_PRODUCT_FREEZING']
        blocked_freezer = self.client.post(
            '/api/inventory/products/10/transfer/preview',
            json=self.payload(entry_id=202, source_location_id=3, destination_location_id=2, amount=1),
        )
        self.assertEqual(blocked_freezer.status_code, 409)
        self.assertEqual(blocked_freezer.json()['detail']['code'], 'unsupported')

    def test_concurrent_inventory_operations_serialize_and_write_once(self):
        # Concurrent transfer + consume using the same expected_version serialize via per-product inventory_lock.
        detail = self.detail(10)['product']
        transfer_body = {
            'entry_id': 201,
            'source_location_id': 1,
            'destination_location_id': 2,
            'amount': 1,
            'unit_id': 5,
            'expected_version': detail['version'],
        }
        consume_body = {
            'entry_id': 201,
            'amount': 1,
            'unit_id': 5,
            'expected_version': detail['version'],
        }
        original = self.fixture.__call__

        async def delayed(request):
            if request.method == 'POST':
                await asyncio.sleep(0.02)
            return original(request)

        self.app.state.grocy_transport = httpx.MockTransport(delayed)

        async def race():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://test') as ac:
                return await asyncio.gather(
                    ac.post('/api/inventory/products/10/transfer', json=transfer_body),
                    ac.post('/api/inventory/products/10/consume', json=consume_body),
                )

        first, second = asyncio.run(race())
        self.assertEqual(sorted([first.status_code, second.status_code]), [200, 409])
        self.assertEqual(len(self.writes()), 1)

    def test_grocy_unavailability_and_uncertain_outcomes_never_retry_or_leak_secrets(self):
        req = self.payload(amount=1)
        # 1. Grocy unreachable before write -> sanitized 502.
        self.fixture.failure = 500
        down = self.client.post('/api/inventory/products/10/transfer', json=req)
        self.assertEqual(down.status_code, 502)
        self.assertNotIn('SECRET', down.text)
        self.assertNotIn('test-secret-key', down.text)
        self.fixture.failure = None

        # 2. Timeout after upstream commits -> 502 uncertain, single POST, zero retries.
        original = self.fixture.__call__

        def timeout_after_commit(request):
            resp = original(request)
            if request.method == 'POST':
                raise httpx.ReadTimeout('SECRET after transfer commit', request=request)
            return resp

        self.app.state.grocy_transport = httpx.MockTransport(timeout_after_commit)
        timed_out = self.client.post('/api/inventory/products/10/transfer', json=req)
        self.assertEqual(timed_out.status_code, 502)
        self.assertEqual(timed_out.json()['detail']['code'], 'uncertain')
        self.assertNotIn('SECRET', timed_out.text)
        self.assertEqual(len(self.writes()), 1)

        # 3. Simulated silent partial under-transfer from competing Grocy writer -> detected and reported as 502 uncertain!
        self.app.state.grocy_transport = httpx.MockTransport(self.fixture)
        # Add another batch at Fridge so Grocy's total-at-location check passes even when batch 201 is shrunk to 0.5.
        self.fixture.stock.append(
            {'id': 210, 'product_id': 10, 'amount': 5, 'location_id': 1, 'best_before_date': '2031-01-01',
             'purchased_date': '2026-01-01', 'stock_id': 'batch-other', 'open': 0, 'opened_date': None,
             'price': None, 'shopping_location_id': None, 'note': None}
        )
        req_under = self.payload(entry_id=201, amount=1)

        def shrink_before_transfer(request):
            if request.method == 'POST' and request.url.path.endswith('/transfer'):
                # External writer consumes 0.5 from batch 201 right before Grocy runs TransferProduct.
                self.fixture.stock[0]['amount'] = 0.5
            return original(request)

        self.app.state.grocy_transport = httpx.MockTransport(shrink_before_transfer)
        under = self.client.post('/api/inventory/products/10/transfer', json=req_under)
        self.assertEqual(under.status_code, 502)
        self.assertEqual(under.json()['detail']['code'], 'uncertain')
        self.assertEqual(len(self.writes()), 2)

        # 4. Failed authoritative read-back after successful transfer POST -> 502 uncertain without retry.
        self.app.state.grocy_transport = httpx.MockTransport(self.fixture)
        req_readback = self.payload(entry_id=210, source_location_id=1, destination_location_id=2, amount=1)
        saw_post = {'done': False}

        def fail_readback(request):
            if request.method == 'POST' and request.url.path.endswith('/transfer'):
                saw_post['done'] = True
                return original(request)
            if saw_post['done']:
                return httpx.Response(500, text='SECRET readback error')
            return original(request)

        self.app.state.grocy_transport = httpx.MockTransport(fail_readback)
        rb_fail = self.client.post('/api/inventory/products/10/transfer', json=req_readback)
        self.assertEqual(rb_fail.status_code, 502)
        self.assertEqual(rb_fail.json()['detail']['code'], 'uncertain')
        self.assertNotIn('SECRET', rb_fail.text)
        self.assertEqual(len(self.writes()), 3)

    def test_compatibility_with_locations_rename_and_existing_inventory_endpoints(self):
        # Create a new location via F1A, transfer batch 201 into it, then rename it and verify inventory reflects it.
        created = self.client.post('/api/locations', json={'name': 'Basement Cooler', 'is_freezer': False})
        self.assertEqual(created.status_code, 201, created.text)
        loc = created.json()

        moved = self.client.post(
            '/api/inventory/products/10/transfer',
            json=self.payload(entry_id=201, source_location_id=1, destination_location_id=loc['id'], amount=2),
        )
        self.assertEqual(moved.status_code, 200, moved.text)
        overview = self.client.get('/api/inventory').json()
        milk = overview['products'][0]
        moved_entry = next(e for e in milk['entries'] if e['id'] == 201)
        self.assertEqual((moved_entry['location_id'], moved_entry['location_name']), (loc['id'], 'Basement Cooler'))

        renamed = self.client.patch(
            f"/api/locations/{loc['id']}",
            json={'expected_version': loc['version'], 'name': 'Cellar Cooler'},
        )
        self.assertEqual(renamed.status_code, 200, renamed.text)
        after = self.client.get('/api/inventory/products/10').json()['product']
        renamed_entry = next(e for e in after['entries'] if e['id'] == 201)
        self.assertEqual((renamed_entry['location_id'], renamed_entry['location_name']), (loc['id'], 'Cellar Cooler'))


if __name__ == '__main__':
    unittest.main()
