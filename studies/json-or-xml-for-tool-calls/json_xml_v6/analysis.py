"""Finite-corpus analysis; fully pinned raw replay required. No capacity selection."""
from collections import defaultdict
import hashlib
import json
import random

ARMS = ("jj", "xj", "jx", "xx", "sj")
FAMILIES = ("fulfillment", "configuration", "relational", "transaction")
RESAMPLES = 10000
FIELDS = ("success", "parse", "semantic", "preservation", "workflow", "finished")

def manifest_hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()

def _require(ok, message):
    if not ok:
        raise ValueError(message)


def validate_rows(manifest, verified):
    _require(verified.get('verified') is True and
        verified.get('manifest_hash') == manifest_hash(manifest), 'verified manifest lineage required')
    schedule, rows = manifest['schedule'], verified['outcomes']
    plans = {x['trial_id']: x for x in schedule}
    _require(len(plans) == len(schedule) == len(rows) and
        len({r['trial_id'] for r in rows}) == len(rows) and
        set(plans) == {r['trial_id'] for r in rows}, 'full planned outcome coverage')
    for row in rows:
        item = plans[row['trial_id']]
        for key, value in item.items():
            _require(type(row.get(key)) is type(value) and row.get(key) == value,
                'outcome schedule metadata: ' + key)
        for key in FIELDS:
            _require(row.get(key) is None or type(row[key]) is bool, 'typed outcome: ' + key)
        _require(row.get('status') in ('known', 'unknown', 'unsupported', 'unstarted'),
            'explicit missingness status required')
        _require((row['success'] is not None) == (row['status'] == 'known'),
            'knowledge/success mismatch')
    return rows


def _mean(values):
    return sum(values) / len(values) if values else None


def _quantiles(samples):
    if not samples:
        return None
    samples = sorted(samples)
    return [samples[249], samples[9749]]


def _contrast(rows, model, coefficients):
    """Primary pairs share one environment/variant/repetition; others jointly pair arms.

    Pair means nested inside templates, templates inside equally weighted families.
    A missing arm affects only that contrast. Whole-template bootstrap draws later
    share exactly the same template IDs across all models/conditions/variants/reps.
    """
    primary = coefficients == {'xj': .5, 'jj': -.5, 'xx': .5, 'jx': -.5}
    cells = defaultdict(dict)
    for row in rows:
        if row['model'] == model and row['condition'] in coefficients:
            environment = ('j' if row['condition'] in ('jj', 'xj') else 'x') if primary else 'joint'
            key = (row['family'], row['template_id'], row['variant'], row['repetition'], environment)
            _require(row['condition'] not in cells[key], 'duplicate contrast cell')
            cells[key][row['condition']] = row['success']
    templates = defaultdict(list)
    complete_pairs = 0
    for (family, template, variant, rep, environment), conditions in cells.items():
        required = ({'jj', 'xj'} if environment == 'j' else {'jx', 'xx'}) if primary else set(coefficients)
        _require(set(conditions) == required, 'missing planned contrast arm')
        pair_coefficients = {k: coefficients[k] * (2 if primary else 1) for k in required}
        low = high = 0.0
        for arm, coefficient in pair_coefficients.items():
            value = conditions[arm]
            if value is None:
                low += min(0, coefficient)
                high += max(0, coefficient)
            else:
                low += coefficient * value
                high += coefficient * value
        complete = all(v is not None for v in conditions.values())
        complete_pairs += complete
        templates[(family, template)].append((low, high, low if complete else None, environment, variant))
    result = {}
    for key, pairs in templates.items():
        environments = ('j', 'x') if primary else ('joint',)
        variants = sorted({x[4] for x in pairs})
        observed = []
        for env in environments:
            # Equal variant weight; repetitions only average within their variant.
            # Missing an entire variant makes that template conditional undefined.
            nested = [_mean([x[2] for x in pairs if x[3] == env and x[4] == variant and x[2] is not None])
                for variant in variants]
            observed.append(_mean(nested) if all(x is not None for x in nested) else None)
        result[key] = (_mean([x[0] for x in pairs]), _mean([x[1] for x in pairs]),
            _mean(observed) if all(x is not None for x in observed) else None)
    return result, len(cells), complete_pairs


def _average(values, index, selected, families):
    family_means = []
    for family in families:
        group = [values[(family, tid)][index] for tid in selected[family]
            if values[(family, tid)][index] is not None]
        if not group:
            return None
        family_means.append(_mean(group))
    return _mean(family_means)


def _statistics(rows, models, seed):
    specs = {}
    for model in models:
        specs[model + '_xml_minus_json'] = (model, {'xj': .5, 'jj': -.5, 'xx': .5, 'jx': -.5})
        specs[model + '_output_environment_interaction'] = (model, {'xx': 1, 'jx': -1, 'xj': -1, 'jj': 1})
        specs[model + '_schema_minus_jj'] = (model, {'sj': 1, 'jj': -1})
    families = sorted({r['family'] for r in rows})
    _require(set(families) == set(FAMILIES), 'four main families required')
    templates = {f: sorted({r['template_id'] for r in rows if r['family'] == f}) for f in families}
    values, result, samples = {}, {}, {}
    for name, (model, coefficients) in specs.items():
        cells, planned, complete = _contrast(rows, model, coefficients)
        values[name] = cells
        conditional = _average(cells, 2, templates, families)
        result[name] = {'model': model, 'coefficients': coefficients,
            'planned_pairs': planned, 'complete_pairs': complete,
            'missing_pairs': planned - complete, 'planned_templates': len(cells),
            'complete_templates': sum(all(x['success'] is not None for x in rows
                if x['model'] == model and x['condition'] in coefficients and
                (x['family'], x['template_id']) == key) for key in cells),
            'all_planned_bounds': [_average(cells, i, templates, families) for i in (0, 1)],
            'all_planned_estimate': _average(cells, 2, templates, families) if complete == planned else None,
            'complete_pair_conditional_estimate': conditional,
            'conditional_supported_templates': sum(v[2] is not None for v in cells.values()),
            'conditional_missing_variant_policy': 'A wholly missing variant/environment excludes that template; equal observed repetitions within each retained variant, equal variants/environments/templates/families.',
            'conditional_resampling_stability_95': None, 'resamples': 0}
        samples[name] = []
    rng = random.Random(seed)
    # Every draw includes entire planned templates, even if missing in one model.
    # No per-arm/model RNG, no independently resampled variants/repetitions.
    for _ in range(RESAMPLES):
        selected = {f: [rng.choice(templates[f]) for _ in templates[f]] for f in families}
        for name, cells in values.items():
            estimate = _average(cells, 2, selected, families)
            samples[name].append(estimate)
    for name, draws in samples.items():
        # Do not silently condition bootstrap on draws retaining observed families.
        if all(x is not None for x in draws):
            result[name]['conditional_resampling_stability_95'] = _quantiles(draws)
            result[name]['resamples'] = RESAMPLES
        result[name]['undefined_resamples'] = sum(x is None for x in draws)
    return result


def _groups(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[(row['model'], row['family'], row['condition'])].append(row)
    result = []
    for (model, family, condition), group in sorted(groups.items()):
        rates = {}
        for field in FIELDS:
            known = [r[field] for r in group if r.get(field) is not None]
            rates[field] = {'numerator': sum(known), 'known_denominator': len(known),
                'planned_denominator': len(group), 'rate_known': _mean(known)}
        result.append({'model': model, 'family': family, 'condition': condition,
            'planned': len(group), 'started': sum(r.get('started') is True for r in group),
            **{k: sum(r['status'] == k for r in group) for k in ('known', 'unknown', 'unsupported', 'unstarted')},
            'rates': rates})
    return result


def _nested_rate(rows, field):
    cells = defaultdict(list)
    for row in rows:
        cells[(row['family'], row['template_id'], row['variant'], row['repetition'])].append(row[field])
    variants = defaultdict(list)
    for (family, template, variant, repetition), values in cells.items():
        variants[(family, template, variant)].append(values)
    templates = defaultdict(list)
    for (family, template, variant), repetitions in variants.items():
        templates[(family, template)].append([
            _mean([_mean([float(v) if v is not None else bound for v in values]) for values in repetitions])
            for bound in (0.0, 1.0)])
    families = defaultdict(list)
    for (family, template), values in templates.items():
        families[family].append([_mean([v[i] for v in values]) for i in (0, 1)])
    bounds = [_mean([_mean([v[i] for v in values]) for values in families.values()]) for i in (0, 1)]
    return {'all_planned_bounds': bounds, 'all_planned_estimate': bounds[0] if all(r[field] is not None for r in rows) else None}


def _weighted_rates(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[(row['model'], row['condition'])].append(row)
    return [{'model': model, 'condition': condition,
        'rates': {field: _nested_rate(group, field) for field in FIELDS}}
        for (model, condition), group in sorted(groups.items())]


def analyze(verified, verified_result=None):
    """analyze(verified), or v5-compatible analyze(manifest, verified)."""
    manifest = verified if verified_result is not None else verified['manifest']
    verified = verified_result if verified_result is not None else verified
    _require(verified.get('verified') is True and verified.get('full_campaign_verified') is True and
        verified.get('prefix') is False and type(verified.get('index_hash')) is str and len(verified['index_hash']) == 64,
        'full externally pinned raw campaign replay required; operational prefix is not scientific evidence')
    phase = manifest['phase']
    if phase in ('capability', 'diagnostic', 'pilot'):
        return {'manifest_hash': verified['manifest_hash'], 'phase': phase, 'scientific_claims': False,
            'resource_only': True, 'accounting': verified['accounting'],
            'operational_summary': verified['operational_summary'],
            'reason': 'Resource-only capability/pilot summary; correctness never selects capacity or roster.'}
    rows = validate_rows(manifest, verified)
    result = {'manifest_hash': verified['manifest_hash'], 'phase': phase,
        'accounting': verified['accounting'], 'groups': _groups(rows), 'weighted_rates': _weighted_rates(rows),
        'scientific_claims': False, 'contrasts': {}, 'limitations': verified.get('limitations', [])}
    if phase == 'heldout':
        models = manifest['model_order']
        result['contrasts'] = _statistics(rows, models, manifest.get('bootstrap_seed', 20261028))
        result['scientific_claims'] = True
    elif phase in ('recipe', 'fidelity'):
        result['descriptive_panel'] = True
        result['reason'] = 'Recipe workflow panel and one-generation/no-repair fidelity panel remain separate from main and each other.'
    else:
        raise ValueError('unsupported phase')
    result['interpretation'] = ('Finite constructed corpus. Equal families/templates/environments, nested '
        'variants/repetitions. Whole-template family-stratified 10000 seeded draws describe conditional '
        'resampling stability, not population confidence. Unknown/unsupported/unstarted are not failures. '
        'All-planned missingness bounds remain primary; complete-pair estimates are conditional. '
        'No p-values, equivalence or universal superiority. Per-model output XML-minus-JSON averages '
        'both environments; interaction and requested-schema deployment-control contrasts separate. '
        'Observed schema adherence does not establish strict enforcement. Luna output caps are stripped; '
        'no equal-cap claim or cap-based scientific superiority. All 140 literal gold entries '
        'machine-authored/reviewed, not human expert validated.')
    return result


