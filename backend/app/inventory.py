"""Stock API adapter. Never writes generic stock objects or shopping/recipe records."""
import asyncio
import hashlib
import json
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from fastapi import HTTPException
from app.calendar_config import household_calendar
from app.dashboard import rows, optional_id, done_flag
from app.groceries import object_row
from app.grocy_client import GrocyUnavailable
from app.inventory_models import (
    InventoryOverview,
    StockDetails,
    StockEntry,
    StockProduct,
    StockTransferPreview,
    StockTransferResult,
)
from app.product_models import NamedOption

NEVER = date(2999, 12, 31)

def reject(code, message, status=409):
    raise HTTPException(status, {'code': code, 'message': message})

def calendar(value):
    if value in (None, ''):
        return None
    return date.fromisoformat(value)


def optional_days(value):
    if value in (None, ''):
        return 0
    if isinstance(value, bool):
        raise ValueError('Invalid days setting')
    text = str(value).strip()
    if text.startswith('-'):
        if not text[1:].isascii() or not text[1:].isdigit():
            raise ValueError('Invalid days setting')
    elif not text.isascii() or not text.isdigit():
        raise ValueError('Invalid days setting')
    return int(text)

class InventoryService:
    def __init__(self, client):
        self.client = client

    async def context(self):
        products, units, locations, config = await asyncio.gather(*[self.client.get(path) for path in
            ('objects/products', 'objects/quantity_units', 'objects/locations', 'system/config')])
        config = object_row(config)
        def flag(name):
            values = [done_flag(config[key]) for key in (name, f'GROCY_{name}') if key in config]
            if not values or any(value != values[0] for value in values):
                raise ValueError('Unsupported feature settings')
            return values[0]
        def optional_flag(name):
            values = [done_flag(config[key]) for key in (name, f'GROCY_{name}') if key in config]
            if not values:
                return None
            if any(value != values[0] for value in values):
                raise ValueError('Unsupported feature settings')
            return values[0]
        if not flag('FEATURE_FLAG_STOCK'):
            reject('configuration', 'Inventory is disabled in Grocy.')
        return (rows(products), {int(u['id']): u['name'] for u in rows(units)}, rows(locations), {
            'track_dates': flag('FEATURE_FLAG_STOCK_BEST_BEFORE_DATE_TRACKING'),
            'track_locations': flag('FEATURE_FLAG_STOCK_LOCATION_TRACKING'),
            'track_freezing': optional_flag('FEATURE_FLAG_STOCK_PRODUCT_FREEZING'),
        })

    async def snapshot(self, product, units, locations, flags):
        product_id = int(product['id'])
        raw_entries = rows(await self.client.get(f'stock/products/{product_id}/entries', params={'include_sub_products': 'false'}))
        by_location = {int(l['id']): l['name'] for l in locations}
        groups = Counter((r.get('stock_id'), optional_id(r.get('location_id'))) for r in raw_entries)
        entries, seen = [], set()
        for entry in raw_entries:
            if int(entry['product_id']) != product_id or int(entry['id']) in seen:
                raise ValueError('Unexpected stock entry')
            seen.add(int(entry['id']))
            location_id = optional_id(entry.get('location_id'))
            batch = entry.get('stock_id')
            due = calendar(entry.get('best_before_date'))
            entries.append(StockEntry(id=entry['id'], amount=entry['amount'], location_id=location_id,
                location_name=by_location.get(location_id), due_date=None if due == NEVER else due,
                never_expires=due == NEVER, opened=done_flag(entry['open']), purchased_date=calendar(entry.get('purchased_date')),
                note=entry.get('note'), selectable=isinstance(batch, str) and bool(batch) and batch != 'default'
                and location_id in by_location and groups[(batch, location_id)] == 1))
        unit = optional_id(product.get('qu_id_stock'))
        reason = None
        try:
            if not done_flag(product['active']):
                reason = 'This product is inactive. Manage its stock in Grocy.'
            elif done_flag(product['enable_tare_weight_handling']) or done_flag(product['no_own_stock']):
                reason = 'This product needs special quantity handling. Manage its stock in Grocy.'
        except (KeyError, ValueError):
            reason = 'This product configuration needs review in Grocy before changing stock here.'
        if unit not in units:
            reason = 'Set up a measurement unit in Grocy before changing this product.'
        snapshot = {'product': {k: v for k, v in product.items() if k != 'userfields'},
                    'entries': sorted(raw_entries, key=lambda r: int(r['id'])), 'flags': flags,
                    'locations': sorted(locations, key=lambda r: int(r['id'])), 'unit_name': units.get(unit)}
        version = hashlib.sha256(json.dumps(snapshot, sort_keys=True, default=str).encode()).hexdigest()
        amount = sum((Decimal(str(e.amount)) for e in entries), Decimal(0))
        model = StockProduct(id=product_id, name=product['name'], amount=float(amount), unit_id=unit, unit_name=units.get(unit),
            default_location_id=optional_id(product.get('location_id')), running_low=False,
            due_type=optional_id(product.get('due_type')), entries=entries, version=version, manage_reason=reason)
        return model, raw_entries

    async def overview(self):
        context, stock, volatile = await asyncio.gather(self.context(), self.client.get('stock'), self.client.get('stock/volatile'))
        missing_ids = {int(row['id']) for row in rows(object_row(volatile)['missing_products'])}
        products, units, locations, flags = context
        ids = {int(r['product_id']) for r in rows(stock)}
        catalog = {int(p['id']): p for p in products}
        if not ids.issubset(catalog):
            raise ValueError('Unknown stocked product')
        result = []
        for identifier in sorted(ids):
            product, _ = await self.snapshot(catalog[identifier], units, locations, flags)
            if product.entries:
                product.running_low = product.id in missing_ids
                result.append(product)
        today, _ = household_calendar()
        return InventoryOverview(
            today=today,
            products=sorted(result, key=lambda p: (p.name.casefold(), p.id)),
            track_dates=flags['track_dates'],
            track_locations=flags['track_locations'],
        )

    async def _details_full(self, product_id):
        context, volatile = await asyncio.gather(self.context(), self.client.get('stock/volatile'))
        products, units, locations, flags = context
        missing_ids = {int(row['id']) for row in rows(object_row(volatile)['missing_products'])}
        raw_product = next((p for p in products if int(p['id']) == product_id), None)
        if raw_product is None:
            reject('stale', 'This product is no longer available. Refresh inventory.', 404)
        product, entries = await self.snapshot(raw_product, units, locations, flags)
        product.running_low = product.id in missing_ids
        details = StockDetails(
            product=product,
            locations=[NamedOption(id=r['id'], name=r['name']) for r in locations],
            track_dates=flags['track_dates'],
            track_locations=flags['track_locations'],
        )
        return details, entries, raw_product, locations, flags

    async def details(self, product_id):
        details, entries, raw_product, _, _ = await self._details_full(product_id)
        return details, entries, raw_product

    async def preflight(self, product_id, change, *, purchase):
        details, entries, raw_product = await self.details(product_id)
        product = details.product
        if product.manage_reason:
            reject('unsupported', product.manage_reason)
        if change.unit_id != product.unit_id or change.expected_version != product.version:
            reject('stale', 'This product or its stock changed. Refresh inventory and review the change again.')
        settings = object_row(await self.client.get('user/settings'))
        if done_flag(settings['shopping_list_auto_add_below_min_stock_amount']):
            reject('configuration', 'Automatic shopping additions are enabled in Grocy. Turn them off for the connected Grocy user before changing inventory here.')
        if change.measurement:
            await change.measurement.verify(self.client, raw_product, change.unit_id, change.amount, purchase=purchase)
        return details, entries

    async def write(self, product_id, action, payload):
        try:
            result = await self.client.post(f'stock/products/{product_id}/{action}', payload)
            if not rows(result) or any(int(r['product_id']) != product_id or not r.get('transaction_id') or int(r['location_id']) != payload['location_id'] for r in result):
                raise ValueError('Unconfirmed stock response')
            delta = sum((Decimal(str(r['amount'])) for r in result), Decimal(0))
            expected = Decimal(str(payload['amount'])) * (-1 if action == 'consume' else 1)
            if not delta.is_finite() or delta != expected:
                raise ValueError('Unexpected quantity recorded')
            if action == 'consume' and any(r.get('stock_id') != payload['stock_entry_id'] for r in result):
                raise ValueError('Unexpected batch recorded')
        except (GrocyUnavailable, ValueError, TypeError, KeyError, InvalidOperation):
            reject('uncertain', 'This change may have been saved. Refresh inventory and check the quantities before recording another change.', 502)

    async def add(self, product_id, change):
        details, _ = await self.preflight(product_id, change, purchase=True)
        if not any(l.id == change.location_id for l in details.locations):
            reject('validation', 'Choose an available storage location.', 422)
        if not details.track_locations and change.location_id != details.product.default_location_id:
            reject('validation', 'Use the product location configured in Grocy.', 422)
        payload = {'amount': change.amount, 'transaction_type': 'purchase', 'location_id': change.location_id,
                   'stock_label_type': 0, 'note': change.note}
        if details.track_dates:
            if not change.never_expires and change.best_before_date is None:
                reject('validation', 'Enter the package date or choose no expiry date.', 422)
            payload['best_before_date'] = (NEVER if change.never_expires else change.best_before_date).isoformat()
        elif change.best_before_date is not None or change.never_expires:
            reject('validation', 'Date tracking is disabled in Grocy. Refresh the form.', 422)
        await self.write(product_id, 'add', payload)

    async def consume(self, product_id, change):
        details, entries = await self.preflight(product_id, change, purchase=False)
        entry = next((e for e in details.product.entries if e.id == change.entry_id), None)
        if entry is None:
            reject('stale', 'That batch is no longer available. Refresh inventory and choose again.')
        if not entry.selectable:
            reject('unsupported', 'This batch needs a more detailed selection in Grocy. No stock was used.')
        if Decimal(str(change.amount)) > Decimal(str(entry.amount)):
            reject('insufficient', 'There is not enough in the selected batch. Choose a smaller quantity.', 422)
        if change.recipe_review:
            await change.recipe_review.verify(self.client, product_id, change.unit_id, change.amount)
        raw = next(r for r in entries if int(r['id']) == change.entry_id)
        # The upstream parameter resolves stock_id, not the numeric database row id.
        await self.write(product_id, 'consume', {'amount': change.amount, 'stock_entry_id': raw['stock_id'],
            'location_id': entry.location_id, 'spoiled': False, 'allow_subproduct_substitution': False})

    async def _prepare_transfer(self, product_id, change):
        details, entries, raw_product, raw_locations, flags = await self._details_full(product_id)
        product = details.product
        if not details.track_locations:
            reject('configuration', 'Location tracking is disabled in Grocy. Enable location tracking before transferring stock.')
        if product.manage_reason:
            reject('unsupported', product.manage_reason)
        if change.unit_id != product.unit_id or change.expected_version != product.version:
            reject('stale', 'This product or its stock changed. Refresh inventory and review the transfer again.')

        by_location_id = {int(loc['id']): loc for loc in raw_locations}
        source_loc = by_location_id.get(change.source_location_id)
        dest_loc = by_location_id.get(change.destination_location_id)
        if source_loc is None:
            reject('validation', 'Choose an available source storage location.', 422)
        if dest_loc is None:
            reject('validation', 'Choose an available destination storage location.', 422)
        if not done_flag(dest_loc.get('active', 1)):
            reject('validation', 'Choose an active destination storage location.', 422)
        if not done_flag(source_loc.get('active', 1)):
            reject(
                'unsupported',
                'Grocy does not support transferring stock out of an inactive location. Reactivate the location in Grocy before transferring.',
            )

        entry = next((e for e in product.entries if e.id == change.entry_id), None)
        if entry is None:
            reject('stale', 'That batch is no longer available. Refresh inventory and choose again.')
        if entry.location_id != change.source_location_id:
            reject('stale', 'That batch is no longer at the selected source location. Refresh inventory and review the transfer again.')
        if not entry.selectable:
            reject('unsupported', 'This batch cannot be uniquely selected for transfer in Grocy. Manage it directly in Grocy.')

        requested = Decimal(str(change.amount))
        available = Decimal(str(entry.amount))
        if requested > available:
            reject('insufficient', 'There is not enough in the selected batch. Choose a smaller quantity.', 422)
        remaining = available - requested
        full_batch = remaining == 0

        source_freezer = done_flag(source_loc.get('is_freezer', 0))
        dest_freezer = done_flag(dest_loc.get('is_freezer', 0))
        crosses_freezer = source_freezer != dest_freezer
        if crosses_freezer and flags['track_freezing'] is None:
            reject(
                'unsupported',
                'Grocy freezer date-adjustment settings could not be verified. Manage this freezer transfer in Grocy.',
            )

        freezer_effect = 'none'
        date_will_change = False
        date_change_days = None
        expected_due_date = entry.due_date
        expected_never_expires = entry.never_expires
        should_not_be_frozen = False
        date_note = None

        if flags['track_freezing'] and crosses_freezer:
            try:
                freeze_days = optional_days(raw_product.get('default_best_before_days_after_freezing'))
                thaw_days = optional_days(raw_product.get('default_best_before_days_after_thawing'))
                should_not_freeze_flag = done_flag(raw_product.get('should_not_be_frozen', 0))
            except (ValueError, TypeError):
                reject(
                    'unsupported',
                    'Product freezing settings could not be verified. Manage this freezer transfer in Grocy.',
                )

            today, _ = household_calendar()
            if not source_freezer and dest_freezer:
                freezer_effect = 'freeze'
                should_not_be_frozen = should_not_freeze_flag
                if freeze_days == -1:
                    date_will_change = not entry.never_expires
                    date_change_days = -1
                    expected_due_date = None
                    expected_never_expires = True
                    date_note = 'Moving into a freezer sets this batch to never expire according to the product freezing settings.'
                elif freeze_days > 0:
                    expected_due_date = today + timedelta(days=freeze_days)
                    expected_never_expires = False
                    date_will_change = entry.never_expires or entry.due_date != expected_due_date
                    date_change_days = freeze_days
                    date_note = (
                        f"Moving into a freezer adjusts the transferred batch's date to {freeze_days} days from Grocy's current date "
                        f'(expected {expected_due_date.isoformat()}).'
                    )
                else:
                    date_note = 'Moving into a freezer keeps the current package date.'
            else:
                freezer_effect = 'thaw'
                if thaw_days > 0:
                    expected_due_date = today + timedelta(days=thaw_days)
                    expected_never_expires = False
                    date_will_change = entry.never_expires or entry.due_date != expected_due_date
                    date_change_days = thaw_days
                    date_note = (
                        f"Moving out of a freezer adjusts the transferred batch's date to {thaw_days} days from Grocy's current date "
                        f'(expected {expected_due_date.isoformat()}).'
                    )
                else:
                    date_note = 'Moving out of a freezer keeps the current package date.'

        preview = StockTransferPreview(
            product_id=product.id,
            product_name=product.name,
            entry_id=entry.id,
            unit_id=product.unit_id,
            unit_name=product.unit_name,
            source_location_id=change.source_location_id,
            source_location_name=source_loc['name'],
            destination_location_id=change.destination_location_id,
            destination_location_name=dest_loc['name'],
            available_amount=float(available),
            transfer_amount=float(requested),
            remaining_source_amount=float(remaining),
            full_batch=full_batch,
            current_due_date=entry.due_date,
            current_never_expires=entry.never_expires,
            freezer_effect=freezer_effect,
            date_will_change=date_will_change,
            date_change_days=date_change_days,
            expected_due_date=expected_due_date,
            expected_never_expires=expected_never_expires,
            should_not_be_frozen=should_not_be_frozen,
            date_note=date_note,
            expected_version=product.version,
        )
        raw_entry = next(r for r in entries if int(r['id']) == change.entry_id)
        return preview, entries, raw_entry, requested, available, remaining

    async def preview_transfer(self, product_id, change):
        preview, *_ = await self._prepare_transfer(product_id, change)
        return preview

    async def transfer(self, product_id, change):
        preview, before_entries, raw_entry, requested, available, remaining = await self._prepare_transfer(product_id, change)
        raw_stock_id = raw_entry['stock_id']
        before_due_raw = calendar(raw_entry.get('best_before_date'))
        before_total = sum((Decimal(str(r['amount'])) for r in before_entries), Decimal(0))
        before_source_total = sum(
            (Decimal(str(r['amount'])) for r in before_entries if optional_id(r.get('location_id')) == change.source_location_id),
            Decimal(0),
        )
        before_dest_total = sum(
            (Decimal(str(r['amount'])) for r in before_entries if optional_id(r.get('location_id')) == change.destination_location_id),
            Decimal(0),
        )

        # Grocy's stock_entry_id parameter resolves stock_id (lineage), scoped to location_id_from.
        payload = {
            'amount': change.amount,
            'location_id_from': change.source_location_id,
            'location_id_to': change.destination_location_id,
            'stock_entry_id': raw_stock_id,
        }

        try:
            logs = rows(await self.client.post(f'stock/products/{product_id}/transfer', payload))
            if not logs:
                raise ValueError('Empty transfer transaction log')
            tx_ids = {r.get('transaction_id') for r in logs}
            if len(tx_ids) != 1:
                raise ValueError('Inconsistent transfer transaction id')
            transaction_id = tx_ids.pop()
            if not isinstance(transaction_id, str) or not transaction_id.strip():
                raise ValueError('Missing transfer transaction id')

            from_rows, to_rows = [], []
            for row in logs:
                if int(row['product_id']) != product_id or row.get('stock_id') != raw_stock_id:
                    raise ValueError('Unexpected transfer log record')
                tx_type = row.get('transaction_type')
                if tx_type == 'transfer_from':
                    if int(row['location_id']) != change.source_location_id:
                        raise ValueError('Unexpected transfer source location')
                    from_rows.append(row)
                elif tx_type == 'transfer_to':
                    if int(row['location_id']) != change.destination_location_id:
                        raise ValueError('Unexpected transfer destination location')
                    to_rows.append(row)
                else:
                    raise ValueError('Unexpected transaction type in transfer response')

            if not from_rows or not to_rows:
                raise ValueError('Incomplete transfer log pair')
            from_delta = sum((Decimal(str(r['amount'])) for r in from_rows), Decimal(0))
            to_delta = sum((Decimal(str(r['amount'])) for r in to_rows), Decimal(0))
            if not from_delta.is_finite() or not to_delta.is_finite() or from_delta != -requested or to_delta != requested:
                raise ValueError('Transferred quantity mismatch')

            resulting_due_values = {calendar(r.get('best_before_date')) for r in to_rows}
            if len(resulting_due_values) != 1:
                raise ValueError('Inconsistent transferred due date')
            resulting_due_raw = resulting_due_values.pop()
            resulting_never = resulting_due_raw == NEVER
            resulting_due = None if resulting_never else resulting_due_raw
            if preview.date_change_days is None and resulting_due_raw != before_due_raw:
                raise ValueError('Unexpected due date change on transfer')
            if preview.freezer_effect == 'freeze' and preview.date_change_days == -1 and not resulting_never:
                raise ValueError('Expected never-expires date after freezing')

            # Authoritative read-back after confirmed transfer transaction.
            after_details, after_entries, _ = await self.details(product_id)
            after_total = sum((Decimal(str(r['amount'])) for r in after_entries), Decimal(0))
            after_source_total = sum(
                (Decimal(str(r['amount'])) for r in after_entries if optional_id(r.get('location_id')) == change.source_location_id),
                Decimal(0),
            )
            after_dest_total = sum(
                (Decimal(str(r['amount'])) for r in after_entries if optional_id(r.get('location_id')) == change.destination_location_id),
                Decimal(0),
            )
            if (
                after_total != before_total
                or after_source_total != before_source_total - requested
                or after_dest_total != before_dest_total + requested
            ):
                raise ValueError('Post-transfer stock totals could not be verified')

            source_row_after = next(
                (r for r in after_entries if int(r['id']) == change.entry_id and optional_id(r.get('location_id')) == change.source_location_id),
                None,
            )
            if preview.full_batch:
                if source_row_after is not None:
                    raise ValueError('Full-batch transfer left source row at source location')
            else:
                if (
                    source_row_after is None
                    or source_row_after.get('stock_id') != raw_stock_id
                    or Decimal(str(source_row_after['amount'])) != remaining
                ):
                    raise ValueError('Partial-batch source remainder could not be verified')

            if not any(
                optional_id(r.get('location_id')) == change.destination_location_id and r.get('stock_id') == raw_stock_id
                for r in after_entries
            ):
                raise ValueError('Transferred lineage missing at destination')

            return StockTransferResult(
                transaction_id=transaction_id,
                product_id=product_id,
                entry_id=change.entry_id,
                source_location_id=change.source_location_id,
                destination_location_id=change.destination_location_id,
                transferred_amount=float(requested),
                remaining_source_amount=float(remaining),
                full_batch=preview.full_batch,
                resulting_due_date=resulting_due,
                resulting_never_expires=resulting_never,
                date_changed=resulting_due_raw != before_due_raw,
                product=after_details.product,
            )
        except (GrocyUnavailable, ValueError, TypeError, KeyError, InvalidOperation):
            reject(
                'uncertain',
                'This transfer may have been saved. Refresh inventory and check the batch locations and quantities before trying again.',
                502,
            )
