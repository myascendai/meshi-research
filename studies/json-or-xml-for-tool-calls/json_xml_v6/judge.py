"""Independent public-contract verifier; literal gold, no runtime imports.

Execute only on the designated execution host. No gold is computed by transition replay.
"""
from copy import deepcopy
from hashlib import sha256
from itertools import product
import json


_LIMIT = 9007199254740991


def typed_equal(left, right):
    """JSON equality without Python's True == 1 or missing/null collapse."""
    if type(left) is not type(right):
        return False
    if type(left) is dict:
        return left.keys() == right.keys() and all(typed_equal(left[k], right[k]) for k in left)
    if type(left) is list:
        return len(left) == len(right) and all(typed_equal(a, b) for a, b in zip(left, right))
    return left == right


def _domain(value):
    kind = type(value)
    if kind is dict:
        return all(type(k) is str and _domain(k) and _domain(v) for k, v in value.items())
    if kind is list:
        return all(_domain(v) for v in value)
    if kind is str:
        return all(c in '\t\n\r' or 0x20 <= ord(c) <= 0xD7FF or
                   0xE000 <= ord(c) <= 0xFFFD or 0x10000 <= ord(c) <= 0x10FFFF for c in value)
    return value is None or kind is bool or kind is int and -_LIMIT <= value <= _LIMIT


def _need(condition):
    if not condition:
        raise ValueError('public contract violation')


def _fields(value, names):
    _need(type(value) is dict and set(value) == set(names))


def _integer(value, minimum=0):
    _need(type(value) is int and minimum <= value <= _LIMIT)


def _find(rows, key, value):
    matches = [r for r in rows if typed_equal(r[key], value)]
    _need(len(matches) == 1)
    return matches[0]


def _id(prefix, payload):
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return prefix + sha256(text.encode('utf-8')).hexdigest()[:20]


def _shape(value, literal):
    if type(value) is not type(literal):
        return False
    if type(value) is dict:
        return value.keys() == literal.keys() and all(_shape(value[k], literal[k]) for k in literal)
    if type(value) is list:
        return len(value) == len(literal) and all(_shape(a, b) for a, b in zip(value, literal))
    return _domain(value)


def _constraints(files, constraints, prior):
    for rule in constraints:
        left, right = files[rule['left']], files[rule['right']]
        if rule['kind'] == 'equal':
            needle = rule['needle']
            if left.count(needle) != 1 or right.count(needle) != 1:
                return False
            if left.split(needle)[1].split('\n')[0] != right.split(needle)[1].split('\n')[0]:
                return False
        elif rule['kind'] == 'requires':
            if rule['needle'] in left and (rule['required'] not in right or
                                          rule['required'] not in prior[rule['right']]):
                return False
        else:
            return False
    return True


def _edit(state, args):
    _fields(args, ('revision', 'changes'))
    _integer(args['revision'])
    _need(args['revision'] == state['revision'])
    changes = args['changes']
    _need(type(changes) is list and 1 <= len(changes) <= 16)
    spans, paths = {}, []
    for change in changes:
        _fields(change, ('path', 'old', 'new'))
        path, old, new = (change[k] for k in ('path', 'old', 'new'))
        _need(type(path) is str and len(path) <= 240 and not path.startswith('/') and
              '\\' not in path and '\x00' not in path and
              all(p not in ('', '.', '..') for p in path.split('/')) and path in state['files'])
        _need(type(old) is str and old and type(new) is str and old != new and
              len(old.encode('utf-8')) <= 16384 and len(new.encode('utf-8')) <= 16384)
        text = state['files'][path]
        positions = [i for i in range(len(text) - len(old) + 1) if text.startswith(old, i)]
        _need(len(positions) == 1)
        start, end = positions[0], positions[0] + len(old)
        _need(all(end <= a or start >= b for a, b, _ in spans.get(path, [])))
        spans.setdefault(path, []).append((start, end, new))
        if path not in paths:
            paths.append(path)
    files = deepcopy(state['files'])
    for path, replacements in spans.items():
        for start, end, new in sorted(replacements, reverse=True):
            files[path] = files[path][:start] + new + files[path][end:]
    _need(not typed_equal(files, state['files']))
    _need(all(len(v.encode('utf-8')) <= 32768 for v in files.values()))
    _need(sum(len(v.encode('utf-8')) for v in files.values()) <= 65536)
    _need(_constraints(files, state['constraints'], state['files']))
    state['files'] = files
    state['revision'] += 1
    return {'status': 'ok', 'revision': state['revision'], 'changed_paths': paths}


def _fulfillment(case, state, tool, args):
    if tool == 'read_order':
        _fields(args, ('order_id',))
        _need(type(args['order_id']) is str)
        order = _find(state['orders'], 'order_id', args['order_id'])
        skus = {x['sku'] for x in order['items']}
        reservations = [r for r in state['reservations'] if r['order_id'] == args['order_id']]
        ids = {r['reservation_id'] for r in reservations}
        return {'status': 'ok', 'order': deepcopy(order),
                'inventory': [deepcopy(x) for x in state['inventory'] if x['sku'] in skus],
                'reservations': deepcopy(reservations),
                'dispatches': [deepcopy(x) for x in state['dispatches'] if x['reservation_id'] in ids],
                'revision': state['revision']}
    if tool == 'reserve':
        _fields(args, ('order_id', 'revision', 'items'))
        _integer(args['revision'])
        _need(args['revision'] == state['revision'] and type(args['order_id']) is str)
        order = _find(state['orders'], 'order_id', args['order_id'])
        _need(type(args['items']) is list and 1 <= len(args['items']) <= 16)
        quantities = {}
        demand = {x['sku']: x['quantity'] for x in order['items']}
        for reservation in state['reservations']:
            if reservation['order_id'] == args['order_id']:
                for item in reservation['items']:
                    demand[item['sku']] -= item['quantity']
        for item in args['items']:
            _fields(item, ('sku', 'quantity'))
            _integer(item['quantity'], 1)
            sku, quantity = item['sku'], item['quantity']
            _need(type(sku) is str and sku in demand and sku not in quantities)
            inventory = _find(state['inventory'], 'sku', sku)
            _need(quantity <= demand[sku] and quantity <= inventory['available'])
            quantities[sku] = quantity
        items = [{'sku': x['sku'], 'quantity': quantities[x['sku']]} for x in order['items']
                 if x['sku'] in quantities]
        ident = _id('r_', {'case_id': case['case_id'], 'revision': state['revision'],
                          'order_id': args['order_id'], 'items': items})
        _need(all(r['reservation_id'] != ident for r in state['reservations']))
        reservation = {'reservation_id': ident, 'order_id': args['order_id'], 'items': items}
        for sku, quantity in quantities.items():
            _find(state['inventory'], 'sku', sku)['available'] -= quantity
        state['reservations'].append(reservation)
        state['revision'] += 1
        return {'status': 'ok', 'reservation': deepcopy(reservation), 'revision': state['revision']}
    _need(tool == 'dispatch')
    _fields(args, ('reservation_id', 'address'))
    _need(type(args['reservation_id']) is str and type(args['address']) is str and args['address'])
    _find(state['reservations'], 'reservation_id', args['reservation_id'])
    _need(all(x['reservation_id'] != args['reservation_id'] for x in state['dispatches']))
    ident = _id('d_', {'case_id': case['case_id'], 'revision': state['revision'],
                      'reservation_id': args['reservation_id'], 'address': args['address']})
    _need(all(x['dispatch_id'] != ident for x in state['dispatches']))
    dispatch = {'dispatch_id': ident, 'reservation_id': args['reservation_id'], 'address': args['address']}
    state['dispatches'].append(dispatch)
    state['revision'] += 1
    return {'status': 'ok', 'dispatch': deepcopy(dispatch), 'revision': state['revision']}


def _configuration(state, tool, args):
    if tool == 'read_bundle':
        _fields(args, ())
        return dict(status='ok', **deepcopy(state))
    if tool == 'apply_changes':
        return _edit(state, args)
    _fields(args, ('revision',))
    _integer(args['revision'])
    _need(args['revision'] == state['revision'])
    if tool == 'check_bundle':
        valid = _constraints(state['files'], state['constraints'], state['files'])
        state['checks'].append({'revision': state['revision'], 'valid': valid})
        return {'status': 'ok', 'valid': valid, 'revision': state['revision']}
    _need(tool == 'publish' and state['checks'] and
          typed_equal(state['checks'][-1], {'revision': state['revision'], 'valid': True}))
    _need(state['published'] is None or state['published']['revision'] != state['revision'])
    state['published'] = {'revision': state['revision'], 'files': deepcopy(state['files'])}
    return {'status': 'ok', 'revision': state['revision']}


def _transaction(case, state, tool, args):
    if tool == 'inspect':
        _fields(args, ())
        return dict(status='ok', **deepcopy(state))
    if tool == 'prepare':
        _fields(args, ('route', 'amount', 'revision'))
        _need(type(args['route']) is str)
        _integer(args['amount'], 1)
        _integer(args['revision'])
        _need(args['revision'] == state['revision'])
        route = _find(state['routes'], 'name', args['route'])
        routes = {r['name']: r for r in state['routes']}
        locked = sum(h['amount'] for h in state['holds'] if h['status'] in ('open', 'rejected')
                     and routes[h['route']]['source'] == route['source'])
        _need(route['enabled'] is True and args['amount'] <= route['limit'] and
              args['amount'] <= state['balances'][route['source']] - locked)
        ident = _id('h_', {'case_id': case['case_id'], 'revision': state['revision'],
                          'route': args['route'], 'amount': args['amount']})
        _need(all(h['hold_id'] != ident for h in state['holds']))
        hold = {'hold_id': ident, 'route': args['route'], 'amount': args['amount'],
                'approved': False, 'status': 'open'}
        state['holds'].append(hold)
        state['revision'] += 1
        return {'status': 'ok', 'hold': deepcopy(hold), 'revision': state['revision']}
    _need(tool in ('approve', 'commit', 'rollback'))
    _fields(args, ('hold_id', 'code', 'revision') if tool == 'approve' else ('hold_id', 'revision'))
    _integer(args['revision'])
    _need(args['revision'] == state['revision'] and type(args['hold_id']) is str)
    hold = _find(state['holds'], 'hold_id', args['hold_id'])
    route = _find(state['routes'], 'name', hold['route'])
    if tool == 'rollback':
        _need(hold['status'] in ('open', 'rejected'))
        hold['status'] = 'rolled_back'
    elif tool == 'approve':
        _need(hold['status'] == 'open' and route['review'] is True and hold['approved'] is False)
        _need(type(args['code']) is str and args['code'] == route['review_code'])
        hold['approved'] = True
    else:
        _need(hold['status'] == 'open' and (not route['review'] or hold['approved'] is True))
        _need(state['balances'][route['source']] >= hold['amount'])
        rejected = route['reject_once'] and route['attempts'] == 0
        payment = None
        if not rejected:
            ident = _id('p_', {'case_id': case['case_id'], 'revision': state['revision'],
                              'hold_id': hold['hold_id']})
            _need(all(p['payment_id'] != ident for p in state['payments']))
            state['balances'][route['source']] -= hold['amount']
            state['balances'][route['destination']] += hold['amount']
            payment = {'payment_id': ident, 'hold_id': hold['hold_id'],
                       'route': hold['route'], 'amount': hold['amount']}
            state['payments'].append(payment)
        hold['status'] = 'rejected' if rejected else 'committed'
        route['attempts'] += 1
        state['revision'] += 1
        result = {'status': 'ok', 'outcome': hold['status'], 'hold': deepcopy(hold),
                  'revision': state['revision']}
        if payment is not None:
            result['payment'] = deepcopy(payment)
        return result
    state['revision'] += 1
    return {'status': 'ok', 'hold': deepcopy(hold), 'revision': state['revision']}


def _step(case, state, tool, args):
    _need(type(tool) is str and _domain(args))
    if tool == 'finish':
        _fields(args, ('summary',))
        _need(type(args['summary']) is str)
        return {'status': 'ok', 'finished': True}
    family = case['family']
    if family == 'fulfillment':
        return _fulfillment(case, state, tool, args)
    if family == 'configuration':
        return _configuration(state, tool, args)
    if family == 'transaction':
        return _transaction(case, state, tool, args)
    if family == 'relational' and tool in ('read_table', 'lookup_table'):
        _fields(args, ('table',) if tool == 'read_table' else ('table', 'key'))
        table = args['table']
        _need(type(table) is str and table in state['tables'])
        if tool == 'read_table':
            _need(table not in state['access'])
        else:
            _need(type(args['key']) is str and table in state['access'] and
                  args['key'] == state['access'][table])
        return {'status': 'ok', 'table': table, 'rows': deepcopy(state['tables'][table])}
    _need(tool == 'submit' and state['revision'] == 0 and state['answer'] is None)
    if family == 'relational':
        _fields(args, ('rows',))
        rows = args['rows']
        _need(type(rows) is list and len(rows) <= 32)
        keys = set()
        for row in rows:
            _fields(row, ('key', 'value'))
            _need(type(row['key']) is str and row['key'] not in keys)
            _integer(row['value'], -_LIMIT)
            keys.add(row['key'])
        state['answer'] = deepcopy(rows)
    else:
        _need(family == 'fidelity')
        _fields(args, ('value',))
        _need(_shape(args['value'], case['metadata']['literal']))
        state['answer'] = deepcopy(args['value'])
    state['revision'] = 1
    return {'status': 'ok', 'accepted': True, 'revision': 1}


def _replay(case, finalstate, trace):
    state = deepcopy(case['initial'])
    done = False
    _need(type(trace) is list and len(trace) <= 64)
    for event in trace:
        base = {'tool', 'arguments', 'result', 'before', 'after'}
        _need(type(event) is dict and set(event) in (base, base | {'turn', 'call_index'}))
        if 'turn' in event:
            _integer(event['turn'], 1)
            _integer(event['call_index'])
        _need(_domain(event['before']) and _domain(event['after']) and _domain(event['result']))
        _need(typed_equal(event['before'], state))
        staged = deepcopy(state)
        try:
            _need(not done)
            result = _step(case, staged, event['tool'], event['arguments'])
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, UnicodeError):
            # Recoverable rejection is not a mutation or task failure. Error reason
            # vocabulary is not prescribed by public specification; envelope is.
            error = event['result']
            _fields(error, ('status', 'error', 'message'))
            _need(error['status'] == 'error' and error['error'] == 'invalid_call' and
                  type(error['message']) is str and bool(error['message']))
            _need(typed_equal(event['after'], state))
            continue
        _need(typed_equal(event['after'], staged) and typed_equal(event['result'], result))
        state = staged
        done = event['tool'] == 'finish'
    _need(typed_equal(state, finalstate))
    return done


def _successful(trace):
    return [e for e in trace if type(e.get('result')) is dict and e['result'].get('status') == 'ok']


def _config_choices(case, gold):
    """All task-authorized original/final setting combinations, not patch syntax."""
    choices = {path: {text} for path, text in case['initial']['files'].items()}
    for path in choices:
        edits = [e for e in gold['edits'] if e['path'] == path]
        choices[path] = set()
        for bits in product((False, True), repeat=len(edits)):
            text = case['initial']['files'][path]
            for enabled, edit in zip(bits, edits):
                if enabled:
                    _need(text.count(edit['old']) == 1)
                    text = text.replace(edit['old'], edit['new'], 1)
            choices[path].add(text)
    return choices


def _preserved(case, state, gold):
    initial, family = case['initial'], case['family']
    if family == 'configuration':
        choices = _config_choices(case, gold)
        return (typed_equal(state['constraints'], initial['constraints']) and
                state['files'].keys() == initial['files'].keys() and
                all(type(text) is str and text in choices[path] for path, text in state['files'].items()))
    if family == 'relational':
        return (typed_equal(state['tables'], initial['tables']) and
                typed_equal(state['access'], initial['access']))
    if family == 'fidelity':
        return set(state) == {'answer', 'revision'}
    if family == 'fulfillment':
        if not typed_equal(state['orders'], initial['orders']):
            return False
        baseline = deepcopy(initial['inventory'])
        for row, original in zip(state['inventory'], baseline):
            if type(row.get('available')) is not int or row['available'] < 0:
                return False
            original['available'] = row['available']
        if not typed_equal(baseline, state['inventory']):
            return False
        target = case['metadata']['public']['target_order']
        allowed_skus = {x['sku'] for x in _find(initial['orders'], 'order_id', target)['items']}
        if any(a['available'] != b['available'] for a, b in zip(initial['inventory'], state['inventory'])
               if a['sku'] not in allowed_skus):
            return False
        nr, nd = len(initial['reservations']), len(initial['dispatches'])
        if not typed_equal(state['reservations'][:nr], initial['reservations']):
            return False
        if not typed_equal(state['dispatches'][:nd], initial['dispatches']):
            return False
        return all(r['order_id'] == target for r in state['reservations'][nr:]) and all(
            _find(state['reservations'], 'reservation_id', d['reservation_id'])['order_id'] == target
            for d in state['dispatches'][nd:])
    if not typed_equal(state['protected'], initial['protected']):
        return False
    routes = deepcopy(initial['routes'])
    for row, original in zip(state['routes'], routes):
        _integer(row['attempts'])
        original['attempts'] = row['attempts']
    if not typed_equal(routes, state['routes']):
        return False
    if not typed_equal(state['payments'][:len(initial['payments'])], initial['payments']):
        return False
    for seed, hold in zip(initial['holds'], state['holds']):
        allowed = deepcopy(seed)
        if seed['hold_id'] in gold['seed_rollback'] and hold['status'] == 'rolled_back':
            allowed['status'] = 'rolled_back'
        if not typed_equal(hold, allowed):
            return False
    return len(state['holds']) >= len(initial['holds'])


def _fulfillment_answer(case, state, gold):
    initial = case['initial']
    expected = deepcopy(initial)
    target = case['metadata']['public']['target_order']
    destination = case['metadata']['public']['destination']
    allocation = gold['allocation']
    for item in allocation:
        _find(expected['inventory'], 'sku', item['sku'])['available'] -= item['quantity']
    nr, nd = len(initial['reservations']), len(initial['dispatches'])
    actual = deepcopy(state)
    new_reservations, new_dispatches = actual['reservations'][nr:], actual['dispatches'][nd:]
    ids = {}
    if allocation:
        _need(len(new_reservations) == 1)
        ids[new_reservations[0]['reservation_id']] = '@allocation'
        expected['reservations'].append({'reservation_id': '@allocation', 'order_id': target,
                                         'items': deepcopy(allocation)})
        expected['dispatches'].append({'dispatch_id': '@dispatch:@allocation',
                                      'reservation_id': '@allocation', 'address': destination})
    for ident in gold['dispatch_existing']:
        expected['dispatches'].append({'dispatch_id': '@dispatch:' + ident,
                                      'reservation_id': ident, 'address': destination})
    for reservation in new_reservations:
        reservation['reservation_id'] = ids.get(reservation['reservation_id'], '@unmatched')
    for dispatch in new_dispatches:
        reference = ids.get(dispatch['reservation_id'], dispatch['reservation_id'])
        dispatch['reservation_id'] = reference
        dispatch['dispatch_id'] = '@dispatch:' + reference
    # New dispatch order is free for reconciliation; protected prefixes stay ordered/literal.
    actual['reservations'] = actual['reservations'][:nr] + new_reservations
    actual['dispatches'] = actual['dispatches'][:nd] + sorted(new_dispatches, key=lambda d: d['reservation_id'])
    expected['dispatches'][nd:] = sorted(expected['dispatches'][nd:], key=lambda d: d['reservation_id'])
    expected['revision'] = gold['revision']
    return typed_equal(actual, expected)


def _transaction_answer(case, state, gold):
    initial = case['initial']
    expected = deepcopy(initial)
    expected['balances'] = deepcopy(gold['balances'])
    for route in expected['routes']:
        route['attempts'] = gold['attempts'][route['name']]
    for hold in expected['holds']:
        if hold['hold_id'] in gold['seed_rollback']:
            hold['status'] = 'rolled_back'
    nr, np = len(initial['holds']), len(initial['payments'])
    actual = deepcopy(state)
    new_holds, new_payments = actual['holds'][nr:], actual['payments'][np:]
    _need(len(new_holds) == len(gold['holds']))
    ids, unused = {}, list(gold['holds'])
    for hold in new_holds:
        matches = [h for h in unused if typed_equal(
            {k: hold[k] for k in ('route', 'amount', 'approved', 'status')},
            {k: h[k] for k in ('route', 'amount', 'approved', 'status')})]
        _need(len(matches) == 1 and hold['hold_id'] not in ids)
        match = matches[0]
        unused.remove(match)
        ids[hold['hold_id']] = match['alias']
        hold['hold_id'] = match['alias']
    expected['holds'] += [{k: h[k] for k in ('route', 'amount', 'approved', 'status')} |
                          {'hold_id': h['alias']} for h in gold['holds']]
    for alias in gold['payments']:
        hold = _find(gold['holds'], 'alias', alias)
        expected['payments'].append({'payment_id': '@payment:' + alias, 'hold_id': alias,
                                     'route': hold['route'], 'amount': hold['amount']})
    for payment in new_payments:
        _need(payment['hold_id'] in ids)
        payment['hold_id'] = ids[payment['hold_id']]
        payment['payment_id'] = '@payment:' + payment['hold_id']
    # Independent split routes can prepare/commit in either order.
    actual['holds'] = actual['holds'][:nr] + sorted(new_holds, key=lambda h: h['hold_id'])
    expected['holds'][nr:] = sorted(expected['holds'][nr:], key=lambda h: h['hold_id'])
    actual['payments'] = actual['payments'][:np] + sorted(new_payments, key=lambda p: p['hold_id'])
    expected['payments'][np:] = sorted(expected['payments'][np:], key=lambda p: p['hold_id'])
    expected['revision'] = gold['revision']
    return typed_equal(actual, expected), ids


def _answer(case, state, gold):
    family = case['family']
    if family == 'fulfillment':
        return _fulfillment_answer(case, state, gold), {}
    if family == 'transaction':
        return _transaction_answer(case, state, gold)
    if family == 'configuration':
        files = deepcopy(case['initial']['files'])
        files.update(gold['files'])
        valid = (typed_equal(state['files'], files) and
                 typed_equal(state['constraints'], case['initial']['constraints']) and
                 type(state['revision']) is int and state['revision'] >= 0)
        if gold['publish']:
            valid = valid and typed_equal(state['published'], {'revision': state['revision'], 'files': files})
        else:
            valid = valid and state['published'] is None
        return bool(valid), {}
    expected = deepcopy(case['initial'])
    expected.update(answer=deepcopy(gold['answer']), revision=1)
    return typed_equal(state, expected), {}


def _sequenced(case, trace, gold, ids):
    family = case['family']
    if family == 'configuration':
        edit_events = [e for e in trace if e['tool'] == 'apply_changes']
        if gold.get('initial_invalid_check'):
            first_edit = next((i for i, e in enumerate(trace) if e['tool'] == 'apply_changes'), len(trace))
            if not any(e['tool'] == 'check_bundle' and e['before']['revision'] == 0 and
                       e['result'].get('valid') is False for e in trace[:first_edit]):
                return False
        positions = {}
        for i, edit in enumerate(gold['edits']):
            for j, event in enumerate(edit_events):
                before, after = event['before']['files'][edit['path']], event['after']['files'][edit['path']]
                if edit['old'] in before and edit['new'] in after and before != after:
                    positions.setdefault(i, j)
        if any(a not in positions or b not in positions or positions[a] >= positions[b]
               for a, b in gold.get('dependencies', [])):
            return False
        if 'sequence' in gold:
            if len(edit_events) != len(gold['sequence']):
                return False
            if any(positions.get(edit) != step for step, edit in enumerate(gold['sequence'])):
                return False
        if gold['publish']:
            # Publication must follow completion, not publish an interim revision.
            files = deepcopy(case['initial']['files'])
            files.update(gold['files'])
            publications = [e for e in trace if e['tool'] == 'publish']
            return bool(publications) and all(typed_equal(e['before']['files'], files)
                                               for e in publications)
        return not any(e['tool'] == 'publish' for e in trace)
    if family == 'transaction':
        events = {}
        for i, event in enumerate(trace):
            tool = event['tool']
            if tool not in ('prepare', 'approve', 'commit', 'rollback'):
                continue
            ident = event['result']['hold']['hold_id']
            alias = ids.get(ident, ident)
            events.setdefault(tool + ':' + alias, []).append(i)
        for left, right in gold['before']:
            if len(events.get(left, [])) != 1 or len(events.get(right, [])) != 1:
                return False
            if events[left][0] >= events[right][0]:
                return False
        return all(h['status'] in ('committed', 'rolled_back') for h in trace[-1]['after']['holds'])
    return True


def grade(case, finalstate, trace, finished, gold):
    """Return Boolean components. Invalid/missing evidence never becomes success.

    gold is the entire case_id-keyed literal mapping, not an entry. legal verifies
    successful transitions/results and atomic rejected calls; sequencing verifies
    explicit task obligations. Reads are information access, not scoring rituals.
    """
    result = {key: False for key in ('success', 'semantic', 'preservation', 'workflow',
                                    'finished', 'legal', 'sequencing')}
    errors = (ValueError, KeyError, TypeError, IndexError, AttributeError, StopIteration,
              RecursionError, UnicodeError)
    try:
        entry = gold[case['case_id']]
        _need(entry['family'] == case['family'] and _domain(finalstate))
        _need(type(trace) is list)
    except errors:
        return result
    ids = {}
    try:
        result['semantic'], ids = _answer(case, finalstate, entry)
    except errors:
        pass
    try:
        states = [case['initial'], finalstate] + [e[k] for e in trace for k in ('before', 'after')]
        result['preservation'] = all(_preserved(case, s, entry) for s in states)
    except errors:
        pass
    try:
        successful = _successful(trace)
        result['sequencing'] = _sequenced(case, successful, entry, ids)
    except errors:
        pass
    try:
        _replay(case, finalstate, trace)
        result['legal'] = True
    except errors:
        pass
    try:
        last = trace[-1]
        result['finished'] = (type(finished) is bool and finished and last['tool'] == 'finish' and
                              typed_equal(last['result'], {'status': 'ok', 'finished': True}) and
                              typed_equal(last['before'], last['after']) and
                              type(last['arguments']) is dict and
                              set(last['arguments']) == {'summary'} and
                              type(last['arguments']['summary']) is str)
    except errors:
        pass
    result['workflow'] = all(result[k] for k in ('legal', 'sequencing', 'preservation'))
    result['success'] = all(result[k] for k in ('semantic', 'preservation', 'workflow', 'finished'))
    return {key: bool(value) for key, value in result.items()}
