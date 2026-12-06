"""Request interpretation sends a compact concept index, so a large register stays under the payload limit."""
import json

from backend.ai.review import interpret_request


class Recorder:
    def __init__(self, answer):
        self.answer, self.payloads = answer, []

    def complete(self, stage, payload, schema):
        self.payloads.append((stage, payload))
        return self.answer

    def accept(self):
        pass


def test_interpretation_payload_omits_provenance_and_fits_a_large_register():
    concepts = [{'id': f'c{i:03d}', 'name': f'Concept {i}', 'category': 'label', 'aliases': [f'C{i}'], 'confirmed': True,
                 'definition': 'A document-defined label.', 'evidence': 'x' * 200, 'definition_source': {'quote': 'y' * 150},
                 'note': 'z' * 80, 'review_origin': 'model'} for i in range(400)]
    assert len(json.dumps({'concepts': concepts})) > 170000  # The full records would be refused.
    client = Recorder({'concept_id': 'c007', 'mappings': [{'old': 'C7', 'new': 'K7'}], 'reason': 'Named.', 'semantic_risk': False})
    result = interpret_request({'concepts': concepts}, 'Rename C7 to K7.', client)
    (stage, payload), = client.payloads
    assert stage == 'interpretation' and result['concept_id'] == 'c007'
    assert len(json.dumps(payload, ensure_ascii=False)) < 100000
    assert payload['concepts'][7] == {'id': 'c007', 'name': 'Concept 7', 'category': 'label', 'aliases': ['C7'],
                                      'definition': 'A document-defined label.'}
