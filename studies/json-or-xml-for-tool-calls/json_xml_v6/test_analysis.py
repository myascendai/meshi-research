"""Finite-corpus weighting, missingness and public replay gate checks."""
from copy import deepcopy
import unittest

from . import analysis


def verified_rows():
    rows, schedule = [], []
    for family in analysis.FAMILIES:
        for template in range(2):
            for variant in ('ordinary', 'stress'):
                for condition in analysis.ARMS:
                    item = {'trial_id': f'{family}/{template}/{variant}/{condition}', 'panel': 'heldout',
                        'model': 'luna', 'family': family, 'template_id': family + str(template),
                        'variant': variant, 'repetition': 1, 'condition': condition}
                    schedule.append(item)
                    success = condition.startswith('x')
                    rows.append(dict(item, started=True, status='known', **{field: success for field in analysis.FIELDS}))
    manifest = {'phase': 'heldout', 'schedule': schedule, 'model_order': ['luna']}
    return {'verified': True, 'full_campaign_verified': True, 'prefix': False, 'index_hash': 'a' * 64,
        'manifest': manifest, 'manifest_hash': analysis.manifest_hash(manifest), 'outcomes': rows,
        'accounting': {}, 'limitations': []}


class AnalysisTests(unittest.TestCase):
    def test_output_effect_environment_interaction_and_schema(self):
        verified = verified_rows()
        result = analysis.analyze(verified)
        self.assertEqual(result['contrasts']['luna_xml_minus_json']['all_planned_estimate'], 1)
        self.assertEqual(result['contrasts']['luna_output_environment_interaction']['all_planned_estimate'], 0)
        self.assertEqual(result['contrasts']['luna_schema_minus_jj']['all_planned_estimate'], 0)
        self.assertEqual(result['contrasts']['luna_xml_minus_json']['resamples'], 10000)
        self.assertEqual(result['contrasts']['luna_xml_minus_json']['conditional_resampling_stability_95'], [1, 1])
        self.assertEqual(result, analysis.analyze(verified['manifest'], verified))

    def test_missingness_bounds_not_zero(self):
        verified = verified_rows()
        for row in verified['outcomes']:
            if row['condition'] == 'xj':
                row.update(status='unknown', **{field: None for field in analysis.FIELDS})
        result = analysis.analyze(verified)
        effect = result['contrasts']['luna_xml_minus_json']
        self.assertEqual(effect['all_planned_bounds'], [.5, 1])
        self.assertIsNone(effect['all_planned_estimate'])
        self.assertIsNone(effect['complete_pair_conditional_estimate'])
        self.assertEqual(effect['undefined_resamples'], 10000)

    def test_equal_family_template_weights_not_flat_rows(self):
        verified = verified_rows()
        # Unequal repetitions must not give the repeated template more weight.
        extra = []
        for row in verified['outcomes']:
            if row['template_id'].endswith('0'):
                row.update(**{field: False for field in analysis.FIELDS})
                for repetition in range(2, 5):
                    duplicate = deepcopy(row)
                    duplicate.update(repetition=repetition, trial_id=row['trial_id'] + str(repetition))
                    extra.append(duplicate)
        verified['outcomes'].extend(extra)
        verified['manifest']['schedule'].extend({key: row[key] for key in verified['manifest']['schedule'][0]} for row in extra)
        verified['manifest_hash'] = analysis.manifest_hash(verified['manifest'])
        result = analysis.analyze(verified)
        effect = result['contrasts']['luna_xml_minus_json']
        self.assertEqual(effect['all_planned_estimate'], .5)

    def test_prefix_rejected_and_recipe_fidelity_separate(self):
        for change in ({'full_campaign_verified': False}, {'prefix': True}, {'index_hash': None}):
            with self.assertRaises(ValueError):
                analysis.analyze(dict(verified_rows(), **change))
        for phase in ('recipe', 'fidelity'):
            verified = verified_rows()
            verified['manifest']['phase'] = phase
            verified['manifest_hash'] = analysis.manifest_hash(verified['manifest'])
            result = analysis.analyze(verified)
            self.assertFalse(result['scientific_claims'])
            self.assertTrue(result['descriptive_panel'])
            self.assertEqual(result['contrasts'], {})


if __name__ == '__main__':
    unittest.main()
