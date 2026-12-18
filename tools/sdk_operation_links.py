# SPDX-License-Identifier: MIT
"""Offline literal-link report for service-contract inputFrom declarations."""
import sdk_record_fields

FORMAT = 'org.ozma.sdk-operation-links/1'


def _pointer(parent, *segments):
    return parent + ''.join('/' + sdk_record_fields.escape_pointer_segment(segment)
                            for segment in segments)


def _identity(operation):
    return {
        'contract': operation.get('contract_id'),
        'revision': operation.get('revision'),
        'operation': operation.get('operation'),
    }


def _unresolved(consumer, input_from_pointer, input_from, reason, producer=None):
    result = {
        'status': 'unresolved',
        'reason': reason,
        'consumer': _identity(consumer),
        'consumer_pointer': consumer.get('pointer'),
        'input_from_pointer': input_from_pointer,
        'input_from': input_from,
    }
    if producer is not None:
        result['producer'] = _identity(producer)
        result['producer_pointer'] = producer.get('pointer')
    return result


def build_report(operation_index):
    """Resolve exact operation links to direct success-output properties only."""
    if (not isinstance(operation_index, dict)
            or operation_index.get('format') != 'org.ozma.sdk-operations/1'
            or not isinstance(operation_index.get('operations'), list)):
        raise ValueError('invalid SDK operation index')
    indexed_operations = operation_index['operations']
    links = []

    producers = {}
    for item in indexed_operations:
        if (not isinstance(item, dict) or not isinstance(item.get('facts'), dict)
                or any(not isinstance(item.get(k), str) or not item[k]
                       for k in ('contract_id', 'revision', 'operation', 'schema_path'))):
            raise ValueError('invalid operation index entry')
        pointer = _pointer('/operations', item['operation'])
        if item.get('pointer') != pointer:
            raise ValueError('invalid operation pointer')
        for key in ('inputFrom', 'output'):
            fact = item['facts'].get(key)
            if not isinstance(fact, dict) or fact.get('pointer') != _pointer(pointer, key):
                raise ValueError(f'invalid {key} pointer')
        identity = (item['contract_id'], item['revision'], item['operation'])
        producers.setdefault(identity, []).append(item)

    for consumer in indexed_operations:
        input_fact = consumer['facts'].get('inputFrom')
        if input_fact.get('present') is False:
            if 'value' in input_fact:
                raise ValueError('contradictory inputFrom presence')
            continue
        input_from_pointer = input_fact.get('pointer')
        input_from = input_fact.get('value')
        identity_fields = ('contract', 'revision', 'operation', 'resultField')
        if (input_fact.get('present') is not True or not isinstance(input_from_pointer, str)
                or not isinstance(input_from, dict) or set(input_from) != set(identity_fields)
                or any(not isinstance(input_from.get(key), str) or not input_from[key]
                       for key in identity_fields)):
            links.append(_unresolved(consumer, input_from_pointer, input_from,
                                     'unsupported_input_from'))
            continue

        matches = producers.get((input_from['contract'], input_from['revision'], input_from['operation']), [])
        if not matches:
            links.append(_unresolved(consumer, input_from_pointer, input_from,
                                     'producer_operation_absent'))
            continue
        if len(matches) != 1:
            links.append(_unresolved(consumer, input_from_pointer, input_from,
                                     'producer_operation_ambiguous'))
            continue

        producer = matches[0]
        facts = producer.get('facts')
        output = facts.get('output') if isinstance(facts, dict) else None
        if (not isinstance(output, dict) or output.get('present') is not True
                or not isinstance(output.get('pointer'), str)
                or not isinstance(output.get('schema'), dict)
                or not isinstance(output['schema'].get('source'), dict)):
            links.append(_unresolved(consumer, input_from_pointer, input_from,
                                     'unsupported_success_output_schema', producer))
            continue

        output_schema = output['schema']['source']
        properties = output_schema.get('properties')
        required = output_schema.get('required', [])
        if (output_schema.get('type') != 'object' or not isinstance(properties, dict)
                or not isinstance(required, list)
                or any(not isinstance(name, str) for name in required)
                or len(required) != len(set(required))):
            links.append(_unresolved(consumer, input_from_pointer, input_from,
                                     'unsupported_success_output_shape', producer))
            continue

        result_field = input_from['resultField']
        if result_field not in properties:
            links.append(_unresolved(consumer, input_from_pointer, input_from,
                                     'success_output_property_absent', producer))
            continue
        if properties[result_field] is not True and not isinstance(properties[result_field], dict):
            links.append(_unresolved(consumer, input_from_pointer, input_from,
                                     'unsupported_success_property_schema', producer))
            continue
        links.append({
            'status': 'resolved',
            'consumer_path': consumer['schema_path'],
            'producer_path': producer['schema_path'],
            'consumer': _identity(consumer),
            'consumer_pointer': consumer.get('pointer'),
            'input_from_pointer': input_from_pointer,
            'input_from': input_from,
            'producer': _identity(producer),
            'producer_pointer': producer.get('pointer'),
            'output_pointer': output['pointer'],
            'result_field': result_field,
            'result_field_pointer': _pointer(output['pointer'], 'properties', result_field),
            'required': result_field in required,
        })

    return {'format': FORMAT, 'links': links}
