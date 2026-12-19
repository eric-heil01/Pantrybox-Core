"""In-memory Grocy HTTP fixture: no network, credentials, or real household data."""
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
import json
import httpx


class MockGrocy:
    def __init__(self):
        self.info = {'grocy_version': {'Version': '4.5.0'}}
        self.lists = [{'id': '2', 'name': 'Weekly shop'}, {'id': '3', 'name': 'Supplies'}]
        self.products = [
            {'id': '10', 'name': 'Milk', 'qu_id_stock': '5', 'qu_id_purchase': '6', 'active': '1'},
            {'id': '11', 'name': 'Tea', 'qu_id_stock': '5', 'qu_id_purchase': '5',
             'qu_id_consume': '5', 'qu_id_price': '5', 'active': '1'},
            {'id': '12', 'name': 'Inactive product', 'qu_id_stock': '5', 'active': '0'},
        ]
        self.units = [{'id': '5', 'name': 'bottle'}, {'id': '6', 'name': 'pack'}]
        self.conversions = []
        self.resolved_conversions = None
        self.barcodes = []
        self.locations = [{'id': '1', 'name': 'Fridge'}, {'id': '2', 'name': 'Cupboard'}]
        self.settings = {'shopping_list_auto_add_below_min_stock_amount': '0', 'stock_decimal_places_amounts': '4'}
        for product in self.products:
            product.update(location_id='1', min_stock_amount='0', default_best_before_days='0', userfields={'keep': 'yes'})
        self.items = [{'id': 101, 'shopping_list_id': 2, 'product_id': 10, 'amount': 2,
                       'qu_id': 6, 'note': 'Whole milk', 'done': 0, 'userfields': {'keep': 'value'}},
                      {'id': 102, 'shopping_list_id': 3, 'product_id': None, 'amount': 1,
                       'qu_id': None, 'note': 'Paper bags', 'done': 1}]
        self.recipes = [{'id': '20', 'name': 'Pasta', 'type': 'normal', 'base_servings': '2',
                         'description': '<p>Warm the milk.</p><p>Toss with pasta.</p>', 'desired_servings': '8'},
                        {'id': '21', 'name': 'Curry', 'type': 'normal', 'base_servings': '4'},
                        {'id': '22', 'name': '2026-12-31', 'type': 'mealplan-day', 'base_servings': '1'},
                        {'id': '23', 'name': '2026-53', 'type': 'mealplan-week', 'base_servings': '1'},
                        {'id': '24', 'name': '2026-12-31#7', 'type': 'mealplan-shadow', 'base_servings': '1'}]
        self.recipe_positions = [
            {'id': '301', 'recipe_id': '20', 'product_id': '10', 'amount': '0.5', 'qu_id': '6',
             'only_check_single_unit_in_stock': '0', 'note': 'For the sauce', 'variable_amount': ''},
            {'id': '302', 'recipe_id': '24', 'product_id': '11', 'amount': '1', 'qu_id': '5',
             'only_check_single_unit_in_stock': '0'},
        ]
        self.nestings = []
        for row in self.recipe_positions:
            row.update(round_up=0, not_check_stock_fulfillment=0)
        self.sections = [{'id': '1', 'name': 'Dinner'}, {'id': '2', 'name': 'Lunch'}]
        self.meals = []
        self.requests = []
        self.failure = None
        self.next_id = 103
        self.config = {
            'FEATURE_FLAG_STOCK': True,
            'FEATURE_FLAG_STOCK_LOCATION_TRACKING': True,
            'FEATURE_FLAG_STOCK_BEST_BEFORE_DATE_TRACKING': True,
            'FEATURE_FLAG_STOCK_PRODUCT_FREEZING': True,
        }
        self.stock = [
            {'id': 201, 'product_id': 10, 'amount': 2, 'location_id': 1, 'best_before_date': '2030-12-01', 'purchased_date': '2026-01-01', 'stock_id': 'batch-fridge', 'open': 0, 'opened_date': None, 'price': 3.5, 'shopping_location_id': None, 'note': 'First batch'},
            {'id': 202, 'product_id': 10, 'amount': 1, 'location_id': 2, 'best_before_date': '2031-01-01', 'purchased_date': '2026-02-01', 'stock_id': 'batch-cupboard', 'open': 1, 'opened_date': '2026-02-05', 'price': 4.0, 'shopping_location_id': None, 'note': 'Second batch'},
        ]
        self.stock_log = []
        for product in self.products:
            product.update(
                enable_tare_weight_handling=0,
                no_own_stock=0,
                due_type=1,
                not_check_stock_fulfillment_for_recipes=0,
                default_best_before_days_after_freezing=0,
                default_best_before_days_after_thawing=0,
                should_not_be_frozen=0,
            )

    def __call__(self, request):
        path = request.url.path.removeprefix('/api/')
        payload = json.loads(request.content) if request.content else None
        self.requests.append((request.method, path, payload))
        if self.failure == 'timeout':
            raise httpx.ReadTimeout('SECRET upstream body', request=request)
        if self.failure == 'malformed':
            return httpx.Response(200, text='not json SECRET')
        if self.failure:
            return httpx.Response(self.failure, json={'error_message': 'SECRET upstream body'})
        if path == 'system/info':
            return httpx.Response(200, json=self.info)
        if path == 'system/config':
            return httpx.Response(200, json=self.config)
        if path == 'objects/stock' and request.method == 'GET':
            return httpx.Response(200, json=self.stock)
        if path == 'stock':
            return httpx.Response(200, json=self._current_stock_rows())
        if path.startswith('stock/products/'):
            identifier = int(path.split('/')[2])
            entries = [r for r in self.stock if r['product_id'] == identifier]
            if path.endswith('/entries'):
                return httpx.Response(200, json=entries)
            if request.method == 'POST' and path.endswith('/add'):
                record = dict(id=self.next_id, product_id=identifier, amount=payload['amount'], location_id=payload['location_id'], best_before_date=payload.get('best_before_date', '2026-01-01'), purchased_date='2026-01-01', stock_id=f'batch-{self.next_id}', open=0, note=payload.get('note'))
                self.stock.append(record)
                self.next_id += 1
                return httpx.Response(200, json=[dict(record, transaction_id='mock-add', transaction_type='purchase')])
            if request.method == 'POST' and path.endswith('/consume'):
                matching = [r for r in entries if r['stock_id'] == payload['stock_entry_id'] and r['location_id'] == payload['location_id']]
                if len(matching) != 1 or payload['amount'] > matching[0]['amount']:
                    return httpx.Response(400, text='Not enough in this batch')
                record = matching[0]
                record['amount'] -= payload['amount']
                if record['amount'] == 0:
                    self.stock.remove(record)
                return httpx.Response(200, json=[dict(product_id=identifier, transaction_id='mock-consume', transaction_type='consume', amount=-payload['amount'], stock_id=payload['stock_entry_id'], location_id=payload['location_id'])])
            if request.method == 'POST' and path.endswith('/transfer'):
                return self._transfer_stock(identifier, payload)
        if path == 'objects/shopping_lists':
            return httpx.Response(200, json=self.lists)
        if path == 'user/settings':
            return httpx.Response(200, json=self.settings)
        if path == 'objects/locations':
            if request.method == 'GET':
                return httpx.Response(200, json=self.locations)
            if request.method == 'POST':
                if any(r['name'] == payload['name'] for r in self.locations):
                    return httpx.Response(400, json={'error_message': 'UNIQUE constraint failed: locations.name'})
                record = {
                    'id': self.next_id,
                    'name': payload['name'],
                    'description': payload.get('description'),
                    'is_freezer': payload.get('is_freezer', 0),
                    'active': payload.get('active', 1),
                }
                self.next_id += 1
                self.locations.append(record)
                return httpx.Response(200, json={'created_object_id': record['id']})
        if path.startswith('objects/locations/') and request.method in ('GET', 'PUT'):
            location = next((l for l in self.locations if str(l['id']) == path.split('/')[-1]), None)
            if request.method == 'GET':
                return httpx.Response(200, json=location) if location else httpx.Response(404)
            if not location:
                return httpx.Response(400, json={'error_message': 'Object not found'})
            if 'name' in payload and any(r is not location and r['name'] == payload['name'] for r in self.locations):
                return httpx.Response(400, json={'error_message': 'UNIQUE constraint failed: locations.name'})
            location.update(payload)
            return httpx.Response(204)
        if path == 'objects/products':
            if request.method == 'GET':
                records = self.products
                for query in request.url.params.get_list('query[]'):
                    if query.startswith('parent_product_id='):
                        parent = query.removeprefix('parent_product_id=')
                        records = [r for r in records if str(r.get('parent_product_id') or '') == parent]
                return httpx.Response(200, json=records)
            if request.method == 'POST':
                required = {'name', 'location_id', 'qu_id_stock', 'qu_id_purchase', 'qu_id_consume', 'qu_id_price'}
                assert required <= payload.keys(), 'Missing required fields'
                record = dict(payload, id=self.next_id)
                self.next_id += 1
                record.update(enable_tare_weight_handling=0, no_own_stock=0, due_type=1, not_check_stock_fulfillment_for_recipes=0)
                self.products.append(record)
                return httpx.Response(200, json={'created_object_id': record['id']})
        if path == 'objects/quantity_units':
            if request.method == 'GET':
                return httpx.Response(200, json=self.units)
            if request.method == 'POST':
                self.units.append(dict(payload, id=self.next_id))
                self.next_id += 1
                return httpx.Response(200, json={'created_object_id': self.next_id - 1})
        if path.startswith('objects/quantity_units/') and request.method == 'GET':
            unit = next((u for u in self.units if str(u['id']) == path.split('/')[-1]), None)
            return httpx.Response(200, json=unit) if unit else httpx.Response(404)
        if path == 'objects/quantity_unit_conversions':
            if request.method == 'GET':
                return httpx.Response(200, json=self.conversions)
            if request.method == 'POST':
                fwd = dict(payload, id=self.next_id)
                self.next_id += 1
                self.conversions.append(fwd)
                rev_factor = float(1 / Fraction(str(payload['factor'])))
                rev = {
                    'id': self.next_id,
                    'from_qu_id': payload['to_qu_id'],
                    'to_qu_id': payload['from_qu_id'],
                    'factor': rev_factor,
                    'product_id': payload.get('product_id'),
                }
                self.next_id += 1
                self.conversions.append(rev)
                return httpx.Response(200, json={'created_object_id': fwd['id']})
        if path.startswith('objects/quantity_unit_conversions/') and request.method == 'GET':
            row = next((c for c in self.conversions if str(c['id']) == path.split('/')[-1]), None)
            return httpx.Response(200, json=row) if row else httpx.Response(404)
        if path == 'objects/quantity_unit_conversions_resolved' and request.method == 'GET':
            product_query = next((q.removeprefix('product_id=') for q in request.url.params.get_list('query[]') if q.startswith('product_id=')), None)
            if self.resolved_conversions is not None:
                rows = [r for r in self.resolved_conversions if not product_query or str(r.get('product_id')) == product_query]
                return httpx.Response(200, json=rows)
            pid = int(product_query) if product_query else None
            effective = {}
            for scoped in (False, True):
                for conv in self.conversions:
                    conv_pid = conv.get('product_id')
                    if scoped and (pid is None or conv_pid is None or int(conv_pid) != pid):
                        continue
                    if not scoped and conv_pid is not None:
                        continue
                    pair = (int(conv['from_qu_id']), int(conv['to_qu_id']))
                    effective[pair] = {
                        'product_id': pid,
                        'from_qu_id': pair[0],
                        'to_qu_id': pair[1],
                        'factor': conv['factor'],
                        'path': f'/{pair[0]}/{pair[1]}/',
                    }
            return httpx.Response(200, json=list(effective.values()))
        if path == 'objects/product_barcodes' and request.method == 'GET':
            product_query = next((q.removeprefix('product_id=') for q in request.url.params.get_list('query[]') if q.startswith('product_id=')), None)
            return httpx.Response(200, json=[r for r in self.barcodes if not product_query or str(r.get('product_id')) == product_query])
        if path.startswith('objects/products/'):
            product = next((p for p in self.products if int(p['id']) == int(path.split('/')[-1])), None)
            if not product:
                return httpx.Response(404)
            if request.method == 'GET':
                return httpx.Response(200, json=product)
            if request.method == 'PUT':
                product.update(payload)
                return httpx.Response(204)
        if path == 'objects/shopping_list':
            if request.method == 'GET':
                records = self.items
                for query in request.url.params.get_list('query[]'):
                    if query.startswith('shopping_list_id='):
                        records = [r for r in records if r['shopping_list_id'] == int(query.removeprefix('shopping_list_id='))]
                    elif query.startswith('product_id='):
                        records = [r for r in records if str(r.get('product_id') or '') == query.removeprefix('product_id=')]
                return httpx.Response(200, json=records)
            if request.method == 'POST':
                record = dict(payload, id=self.next_id)
                self.next_id += 1
                self.items.append(record)
                return httpx.Response(200, json={'created_object_id': record['id']})
        if path.startswith('objects/shopping_list/'):
            record = next((r for r in self.items if r['id'] == int(path.split('/')[-1])), None)
            if not record:
                return httpx.Response(404)
            if request.method == 'GET':
                return httpx.Response(200, json=record)
            if request.method == 'PUT':
                record.update(payload)
                return httpx.Response(204)
            if request.method == 'DELETE':
                self.items.remove(record)
                return httpx.Response(204)
        if path == 'stock/volatile':
            return httpx.Response(200, json={'missing_products': [dict(id=int(p['id']), name=p['name'], amount_missing=float(p['min_stock_amount']) - sum(float(r['amount']) for r in self.stock if r['product_id'] == int(p['id']))) for p in self.products if float(p['min_stock_amount']) > sum(float(r['amount']) for r in self.stock if r['product_id'] == int(p['id']))]})
        if path in ('objects/recipes', 'objects/recipes_pos') and request.method == 'POST':
            record = dict(payload, id=self.next_id)
            self.next_id += 1
            if path == 'objects/recipes':
                # Model v4.5.0's final entity replacements on our plain-text description.
                record['description'] = record['description'].replace('&amp;', '&').replace('&gt;', '>').replace('&lt;', '<')
                self.recipes.append(record)
            else:
                # The object API persists the supplied amount verbatim. The native form has
                # already converted normal positions to stock units before this POST.
                record.update(round_up=0, not_check_stock_fulfillment=0)
                self.recipe_positions.append(record)
            return httpx.Response(200, json={'created_object_id': record['id']})
        if path == 'objects/recipes' and request.method == 'GET':
            records = self.recipes
            if 'type=normal' in request.url.params.get_list('query[]'):
                records = [r for r in records if isinstance(r, dict) and r.get('type') == 'normal']
            return httpx.Response(200, json=records)
        if path == 'objects/recipes_nestings' and request.method == 'GET':
            parent = request.url.params['query[]'].removeprefix('recipe_id=')
            return httpx.Response(200, json=[r for r in self.nestings if str(r['recipe_id']) == parent])
        if path.startswith('objects/recipes/') and request.method in ('GET', 'PUT'):
            identifier = path.split('/')[-1]
            record = next((r for r in self.recipes if isinstance(r, dict) and str(r.get('id')) == identifier), None)
            if record and request.method == 'PUT':
                record.update(payload)
                if 'description' in payload:
                    record['description'] = payload['description'].replace('&amp;', '&').replace('&gt;', '>').replace('&lt;', '<')
                return httpx.Response(204)
            return httpx.Response(200, json=record) if record else httpx.Response(404)
        if path == 'objects/recipes_pos' and request.method == 'GET':
            records = self.recipe_positions
            for query in request.url.params.get_list('query[]'):
                if query.startswith('recipe_id='):
                    records = [r for r in records if str(r.get('recipe_id')) == query.removeprefix('recipe_id=')]
                elif query.startswith('product_id='):
                    records = [r for r in records if str(r.get('product_id')) == query.removeprefix('product_id=')]
            return httpx.Response(200, json=records)
        if path.startswith('objects/recipes_pos/') and request.method in ('GET', 'PUT', 'DELETE'):
            identifier = path.split('/')[-1]
            record = next((r for r in self.recipe_positions if str(r.get('id')) == identifier), None)
            if record and request.method == 'PUT':
                record.update(payload)
                return httpx.Response(204)
            if record and request.method == 'DELETE':
                self.recipe_positions.remove(record)
                return httpx.Response(204)
            return httpx.Response(200, json=record) if record else httpx.Response(404)
        if path == 'objects/meal_plan_sections':
            return httpx.Response(200, json=self.sections)
        if path == 'objects/meal_plan':
            if request.method == 'GET':
                entries = self.meals
                for query in request.url.params.get_list('query[]'):
                    if query.startswith('day>='):
                        entries = [r for r in entries if r['day'] >= query[5:]]
                    elif query.startswith('day<='):
                        entries = [r for r in entries if r['day'] <= query[5:]]
                return httpx.Response(200, json=entries)
            if request.method == 'POST':
                record = dict(payload, id=self.next_id)
                self.next_id += 1
                self.meals.append(record)
                return httpx.Response(200, json={'created_object_id': record['id']})
        if path.startswith('objects/meal_plan/'):
            record = next((r for r in self.meals if r['id'] == int(path.split('/')[-1])), None)
            if not record:
                return httpx.Response(404)
            if request.method == 'GET':
                return httpx.Response(200, json=record)
            if request.method == 'PUT':
                record.update(payload)
                return httpx.Response(204)
            if request.method == 'DELETE':
                self.meals.remove(record)
                return httpx.Response(204)
        raise AssertionError(f'Unexpected upstream call: {request.method} {path}')

    def _transfer_stock(self, product_id: int, payload: dict):
        """Mirror Grocy v4.5.0 StockService::TransferProduct faithfully."""
        product = next(
            (p for p in self.products if int(p['id']) == product_id and str(p.get('active', 1)) in ('1', 'True', 'true')),
            None,
        )
        if product is None:
            return httpx.Response(400, json={'error_message': 'Product does not exist or is inactive'})
        if str(product.get('enable_tare_weight_handling', 0)) in ('1', 'True', 'true'):
            return httpx.Response(400, json={'error_message': 'Transferring tare weight enabled products is not yet possible'})

        loc_from_id = int(payload['location_id_from'])
        loc_to_id = int(payload['location_id_to'])
        loc_from = next(
            (l for l in self.locations if int(l['id']) == loc_from_id and str(l.get('active', 1)) in ('1', 'True', 'true')),
            None,
        )
        if loc_from is None:
            return httpx.Response(400, json={'error_message': 'Source location does not exist'})
        loc_to = next(
            (l for l in self.locations if int(l['id']) == loc_to_id and str(l.get('active', 1)) in ('1', 'True', 'true')),
            None,
        )
        if loc_to is None:
            return httpx.Response(400, json={'error_message': 'Destination location does not exist'})

        remaining = Decimal(str(payload['amount']))
        at_source = [r for r in self.stock if int(r['product_id']) == product_id and r.get('location_id') == loc_from_id]
        total_at_source = sum((Decimal(str(r['amount'])) for r in at_source), Decimal(0))
        if remaining > total_at_source:
            return httpx.Response(
                400,
                json={'error_message': 'Amount to be transferred cannot be > current stock amount at the source location'},
            )

        specific_id = payload.get('stock_entry_id') or 'default'
        potential = [r for r in at_source if r.get('stock_id') == specific_id] if specific_id != 'default' else list(at_source)

        transaction_id = f'mock-transfer-{self.next_id}'
        self.next_id += 1
        logs = []
        freezing_enabled = bool(self.config.get('FEATURE_FLAG_STOCK_PRODUCT_FREEZING', False))
        from_freezer = str(loc_from.get('is_freezer', 0)) in ('1', 'True', 'true')
        to_freezer = str(loc_to.get('is_freezer', 0)) in ('1', 'True', 'true')
        freeze_days = int(product.get('default_best_before_days_after_freezing', 0) or 0)
        thaw_days = int(product.get('default_best_before_days_after_thawing', 0) or 0)
        today = date.today()

        for entry in potential:
            if remaining == 0:
                break
            entry_amount = Decimal(str(entry['amount']))
            new_bbd = entry.get('best_before_date')
            if freezing_enabled:
                if not from_freezer and to_freezer and (freeze_days > 0 or freeze_days == -1):
                    new_bbd = '2999-12-31' if freeze_days == -1 else (today + timedelta(days=freeze_days)).isoformat()
                elif from_freezer and not to_freezer and thaw_days > 0:
                    new_bbd = (today + timedelta(days=thaw_days)).isoformat()

            correlation_id = f'corr-{self.next_id}'
            self.next_id += 1
            moved = entry_amount if remaining >= entry_amount else remaining
            log_from = {
                'id': self.next_id,
                'product_id': product_id,
                'amount': float(-moved),
                'best_before_date': entry.get('best_before_date'),
                'purchased_date': entry.get('purchased_date'),
                'stock_id': entry.get('stock_id'),
                'transaction_type': 'transfer_from',
                'price': entry.get('price'),
                'opened_date': entry.get('opened_date'),
                'location_id': loc_from_id,
                'shopping_location_id': entry.get('shopping_location_id'),
                'correlation_id': correlation_id,
                'transaction_id': transaction_id,
                'note': entry.get('note'),
            }
            self.next_id += 1
            log_to = {
                'id': self.next_id,
                'product_id': product_id,
                'amount': float(moved),
                'best_before_date': new_bbd,
                'purchased_date': entry.get('purchased_date'),
                'stock_id': entry.get('stock_id'),
                'transaction_type': 'transfer_to',
                'price': entry.get('price'),
                'opened_date': entry.get('opened_date'),
                'location_id': loc_to_id,
                'shopping_location_id': entry.get('shopping_location_id'),
                'correlation_id': correlation_id,
                'transaction_id': transaction_id,
                'note': entry.get('note'),
            }
            self.next_id += 1
            logs.extend([log_from, log_to])
            self.stock_log.extend([log_from, log_to])

            if remaining >= entry_amount:
                entry['location_id'] = loc_to_id
                entry['best_before_date'] = new_bbd
                remaining -= entry_amount
            else:
                entry['amount'] = float(entry_amount - remaining)
                new_row = {
                    'id': self.next_id,
                    'product_id': product_id,
                    'amount': float(remaining),
                    'best_before_date': new_bbd,
                    'purchased_date': entry.get('purchased_date'),
                    'stock_id': entry.get('stock_id'),
                    'price': entry.get('price'),
                    'location_id': loc_to_id,
                    'shopping_location_id': entry.get('shopping_location_id'),
                    'open': entry.get('open', 0),
                    'opened_date': entry.get('opened_date'),
                    'note': entry.get('note'),
                }
                self.next_id += 1
                self.stock.append(new_row)
                remaining = Decimal(0)

        if not logs:
            return httpx.Response(400, json={'error_message': 'No transaction was found by the given transaction id'})
        return httpx.Response(200, json=logs)

    def _current_stock_rows(self):
        """Mirror Grocy 4.5.0 GET /api/stock (stock_current / products_resolved)."""
        own_totals: dict[int, Decimal] = {}
        for row in self.stock:
            pid = int(row['product_id'])
            own_totals[pid] = own_totals.get(pid, Decimal(0)) + Decimal(str(row['amount']))

        active_products: dict[int, dict] = {}
        children_by_parent: dict[int, list[int]] = {}
        for prod in self.products:
            if str(prod.get('active', 1)) not in ('1', 'True', 'true'):
                continue
            pid = int(prod['id'])
            active_products[pid] = prod
            parent_raw = prod.get('parent_product_id')
            if parent_raw not in (None, '', 0, '0'):
                children_by_parent.setdefault(int(parent_raw), []).append(pid)

        rows_out = []
        candidate_ids = sorted(set(own_totals) | set(active_products))
        for pid in candidate_ids:
            own = own_totals.get(pid, Decimal(0))
            child_sum = sum(
                (own_totals.get(cid, Decimal(0)) for cid in children_by_parent.get(pid, ())),
                Decimal(0),
            ) if pid in active_products else Decimal(0)
            agg = own + child_sum
            if agg > 0:
                rows_out.append({
                    'product_id': pid,
                    'amount': str(own),
                    'amount_aggregated': str(agg),
                    'is_aggregated_amount': 1 if child_sum > 0 else 0,
                })
        return rows_out
