import pytest

from ozma_sdk.ozmapack_snap_base import validated_chains, validated_commands


def test_snap_commands_are_simple_relative_paths():
    assert validated_commands({'apps': {'demo': {'command': 'bin/demo'}}}) == ['bin/demo']
    assert validated_commands({'apps': {'demo': {'command': 'bin/demo/runner'}}}) == ['bin/demo/runner']


@pytest.mark.parametrize('doc', [
    {'apps': {'demo': {'command': '../demo'}}},
    {'apps': {'demo': {'command': '/bin/demo'}}},
    {'apps': {'demo': {'command': 'bin/demo --privileged'}}},
    {'apps': {'demo': {'command': 'bin/demo'}}, 'plugs': {'network': {}}},
    {'confinement': 'classic', 'apps': {'demo': {'command': 'bin/demo'}}},
    {'apps': {'demo': {'command': 'bin/demo', 'daemon': 'simple'}}},
])
def test_snap_commands_reject_unsafe_properties_or_paths(doc):
    assert validated_commands(doc) == []


def test_snap_command_chain_is_admitted_with_base():
    doc = {'base': 'core22', 'apps': {'demo': {
        'command-chain': ['bin/setup', 'bin/wrapper'], 'command': 'bin/demo'}}}
    assert validated_commands(doc) == []
    assert validated_chains(doc) == {'bin/demo': ['bin/setup', 'bin/wrapper']}

def test_snapcraft_runner_does_not_grant_alternate_or_interfaces():
    chain = ['snap/command-chain/snapcraft-runner']
    doc = {'base':'core20', 'assumes':['command-chain'], 'apps':{
        'hello':{'command':'bin/hello','command-chain':chain},
        'universe':{'command':'bin/hello -g $SAY','environment':{'SAY':'hi'},'command-chain':chain}}}
    assert validated_chains(doc) == {'bin/hello':chain}
    assert validated_chains(dict(doc,assumes=['arbitrary'])) == {}
    doc['apps']['universe']['plugs'] = ['home']
    assert validated_chains(doc) == {}


def test_snap_chains_accept_only_literal_declarative_environment():
    doc = {'base': 'core22', 'apps': {'demo': {
        'command-chain': ['bin/setup'], 'command': 'bin/demo',
        'environment': {'LANG': 'C.UTF-8', 'MODE': 'demo_1'}}}}
    assert validated_chains(doc) == {'bin/demo': ['bin/setup']}
    for value in ({'APP_X': '$HOME'}, {'APP_X': '`id`'}, {'APP_X': '$(id)'}, {'LD_PRELOAD':'evil.so'},
                  {'bad-name': 'value'}, {'X': 'x' * 257}, ['X=value']):
        doc['apps']['demo']['environment'] = value
        assert validated_chains(doc) == {}


@pytest.mark.parametrize('doc', [
    {'base': '../core', 'apps': {'demo': {'command-chain': ['bin/setup'], 'command': 'bin/demo'}}},
    {'base': 'core22', 'plugs': {'network': {}}, 'apps': {'demo': {'command-chain': ['bin/setup'], 'command': 'bin/demo'}}},
    {'base': 'core22', 'apps': {'demo': {'command-chain': ['../setup'], 'command': 'bin/demo'}}},
    {'base': 'core22', 'apps': {'demo': {'command-chain': ['bin/setup'], 'command': 'bin/demo', 'daemon': 'simple'}}},
])
def test_snap_command_chain_rejects_unsafe_definitions(doc):
    assert validated_chains(doc) == {}

def test_pinned_pair_staging(tmp_path, monkeypatch):
    from ozma_sdk.ozmapack import Package
    from ozma_sdk.ozmapack_snap_base import stage_extended
    from ozma_sdk import ozmapack_assertions
    def bundle(name, metadata):
        path = tmp_path / name
        with Package.create(path) as pack:
            with pack.workspace(expected=pack.head) as workspace:
                workspace.put('compat:snap', name.encode(), kind='org.ozma.snap/1', metadata=metadata)
            return path, pack.head
    app, head = bundle('app', {'guest_chains': {'bin/test': ['bin/wrapper']}, 'guest_base': 'core22'})
    base, pin = bundle('base', {})
    args = dict(pack_path=base, generation=pin, expected_name='core22', expected_snap_id='A'*32, assertions='test')
    dest = tmp_path / 'guest'
    with pytest.raises(ValueError):
        stage_extended(app, head, dest, 'bin/test', base=dict(args, expected_name='core24'))
    def verify(image, assertions, **kwargs):
        assert image.read_bytes() == b'base' and kwargs['expected_snap_id'] == 'A'*32
        return {'name': kwargs['expected_name']}
    monkeypatch.setattr(ozmapack_assertions, 'verify_snap_assertions', verify)
    assert stage_extended(app, head, dest, 'bin/test', base=args) == ['/tmp/snap/bin/wrapper','/tmp/snap/bin/test']
    assert (dest / 'image.snap').read_bytes() == b'app'
    assert (dest / 'base/base.snap').read_bytes() == b'base'
    literal, version = bundle('literal',{'guest_chains':{'bin/test':['bin/wrapper']},'guest_base':'core22',
                                        'guest_environment':{'bin/test':{'LANG':'C','APP_MODE':'test'}}})
    env = {}
    with pytest.raises(ValueError,match='environment'):
        stage_extended(literal,version,tmp_path/'no-env','bin/test',base=args)
    stage_extended(literal,version,tmp_path/'with-env','bin/test',base=args,environment=env)
    assert env=={'LANG':'C','APP_MODE':'test'}
