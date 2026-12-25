"""Run the production workspace in a DOM-free runtime."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize("kind", ["notes", "markdown"])
def test_text_save_policy(kind):
    app = dict(id=kind, kind=kind, title=kind.title())
    prior = records(app, save_intent=None)
    custom = {
        **DEFAULT_SAVE,
        "trigger": {"afterIdleMs": 1500, "maxWaitMs": 4000},
        "recovery": None,
    }
    current = records(app, save_intent=custom)
    assert current["intent"]["extensions"][SAVE_INTENT] == custom
    assert current["application"]["revision"] != prior["application"]["revision"]
    assert verify({**app, **current}) == verify({**app, **prior})


from ozma_sdk.delivery_intent import (
    records,
    verify,
    WORKSPACE,
    DEFAULT_SAVE,
    SAVE_INTENT,
)


def test_save_intent_revision_and_safety():
    base = dict(id="writer", kind="writer", title="Writer")
    original = records(base)
    altered = records(
        base,
        save_intent={
            **DEFAULT_SAVE,
            "recovery": None,
            "trigger": {"afterIdleMs": 2000, "maxWaitMs": 3000},
        },
    )
    assert verify({**base, **altered}) == verify({**base, **original})
    assert original["application"]["revision"] != altered["application"]["revision"]
    altered["intent"]["extensions"][SAVE_INTENT]["trigger"]["afterIdleMs"] = 1500
    with pytest.raises(ValueError):
        verify({**base, **altered})
    for invalid in [
        {"task": "delete"},
        {"conflict": "overwrite"},
        {"flushOn": []},
        {"retryOn": ["always"]},
        {"recovery": {"storage": "automatic", "afterIdleMs": 100}},
        {"trigger": {"afterIdleMs": 0, "maxWaitMs": 10}},
    ]:
        with pytest.raises(ValueError):
            records(base, save_intent={**DEFAULT_SAVE, **invalid})


def test_workspace_profile_and_prior_revision():
    base = dict(id="writer", title="Writer", kind="writer")
    previous = records(base, workspace=False)
    current = records(base)
    assert previous["application"]["revision"] != current["application"]["revision"]
    assert verify({**base, **previous}) == verify({**base, **current})
    current["intent"]["extensions"][WORKSPACE]["picker"] = "delete"
    with pytest.raises(ValueError):
        verify({**base, **current})


@pytest.mark.skipif(not shutil.which("node"), reason="node required")
def test_document_transitions():
    source = (
        Path(__file__).resolve().parents[3]
        / "python/ozma_sdk/delivery_assets/workspace.js"
    )
    script = r"""
    const assert=require('node:assert/strict');
    require(process.argv[1]);
    const saveIntent=JSON.parse(process.argv[2]);
    const text=createOzmaWorkspace();
    const raw='{"files":[]}';
    const textView=text({type:'load',textOnly:true,title:'Text',raw,saveIntent});
    assert.equal(textView.data,raw);
    assert.equal(text({type:'edit',id:textView.selected,data:'行\n🌐'}).saveAfter,saveIntent.trigger.afterIdleMs);
    assert.equal(text({type:'save'}).payload,'行\n🌐');
    const linked=createOzmaWorkspace();
    const primary=linked({type:'load',title:'Source',slot:'primary',saveIntent}).selected;
    linked({type:'rename',id:primary,name:'Renamed'});
    linked({type:'new'});
    const exported=linked({type:'export'}).payload;
    assert.equal(JSON.parse(exported).files[0].slot,'primary');
    const restored=createOzmaWorkspace();
    const original=restored({type:'load',raw:exported,title:'Source',slot:'primary',saveIntent}).selected;
    restored({type:'delete',id:original,confirmed:true});
    assert.equal(JSON.parse(restored({type:'save'}).payload).files[0].slot,undefined);
    const custom=createOzmaWorkspace();
    custom({type:'load',title:'Custom',saveIntent:{...saveIntent,trigger:{afterIdleMs:1900,maxWaitMs:2500},recovery:null,retryOn:['explicit']}});
    const edited=custom({type:'new'});
    assert.equal(edited.saveAfter,1900);
    assert.equal(edited.checkpointAfter,null);
    const attempt=custom({type:'save'});
    custom({type:'receipt',ticket:attempt.ticket,ok:false});
    assert.equal(custom({type:'new'}).saveAfter,null);
    const run=createOzmaWorkspace();
    let clock=1000;
    Date.now=()=>clock;
    const continuous=createOzmaWorkspace();
    const id=continuous({type:'load',title:'Continuous',saveIntent}).selected;
    for(let i=0;i<=10;i++) {
      clock=1000+i*500;
      assert.equal(continuous({type:'edit',id,data:i}).saveAfter,Math.min(600,6000-clock));
    }
    const write=continuous({type:'save'});
    assert.equal(write.saveAfter,null);
    continuous({type:'receipt',ticket:write.ticket,ok:false,conflict:true});
    assert.equal(continuous({type:'edit',id,data:11}).saveAfter,null);
    assert.throws(()=>run({type:'load',raw:'{}',saveIntent}));
    const first=run({type:'load',raw:'',title:'Test',saveIntent}).selected;
    run({type:'edit',id:first,data:'early'});
    const sent=run({type:'save'});
    assert.throws(()=>run({type:'save'}));
    run({type:'edit',id:first,data:'late'});
    assert.throws(()=>run({type:'receipt',ticket:12,ok:true}));
    assert.equal(run({type:'receipt',ticket:sent.ticket,ok:true}).dirty,true);
    assert.throws(()=>run({type:'receipt',ticket:sent.ticket,ok:true}));
    const other=run({type:'new'}).selected;
    run({type:'rename',id:other,name:'Test document'});
    assert.throws(()=>run({type:'edit',id:first,data:null}));
    run({type:'select',id:first});
    assert.equal(run({type:'undo',id:first}).data,'early');
    assert.equal(run({type:'select',id:other}).canRedo,false);
    assert.throws(()=>run({type:'delete',id:other}));
    assert.equal(run({type:'delete',id:other,confirmed:true}).selected,first);
    assert.throws(()=>run({type:'select',id:other}));
    assert.equal(run({type:'redo',id:first}).data,'late');
    const retry=run({type:'save'});
    const failed=run({type:'receipt',ticket:retry.ticket,ok:false,conflict:true});
    assert.ok(failed.dirty && failed.status.includes('Conflict'));
    for(let i=0;i<60;i++)run({type:'edit',id:first,data:i});
    for(let i=0;i<50;i++)run({type:'undo',id:first});
    assert.equal(run({type:'snapshot'}).canUndo,false);
    console.log(sent.payload);
    """
    value = subprocess.check_output(
        ["node", "-e", script, source, json.dumps(DEFAULT_SAVE)], text=True
    )
    assert json.loads(value) == {"files": [{"name": "Test document", "data": "early"}]}


@pytest.mark.skipif(not shutil.which("node"), reason="node required")
def test_autosave_does_not_flush_newer_edits_on_receipt():
    source = Path(__file__).resolve().parents[3] / "python/ozma_sdk/delivery_assets/workspace.js"
    script = r"""
    const assert = require('node:assert/strict');
    require(process.argv[1]);
    const policy = JSON.parse(process.argv[2]);
    let clock = 0, timer;
    Date.now = () => clock;
    global.setTimeout = (fn, ms) => timer = {fn, due: clock + ms};
    global.clearTimeout = handle => { if (handle === timer) timer = null; };
    async function exercise(textOnly, idle, leave, duringCheckpoint = false) {
      const machine = createOzmaWorkspace(), writes = [];
      let finish, view, release;
      const api = {
        pending() {},
        save(payload) {
          writes.push(payload);
          if (writes.length === 1) return new Promise(resolve => finish = resolve);
          return {ok:true};
        }
      };
      function apply(event) {
        view = machine(event);
        driver.update(view);
        return view;
      }
      const driver = ozmaSaveDriver(api, () => true, apply, async () => {
        if (duringCheckpoint && writes.length === 1 && !release)
          await new Promise(resolve => release = resolve);
      });
      const saveIntent = {...policy, trigger:{...policy.trigger, afterIdleMs:idle}};
      const {selected:id} = apply({type:'load', title:'Test', raw:'', textOnly, saveIntent});
      apply({type:'edit', id, data:'first'});
      clock = timer.due;
      const saving = timer.fn();
      await Promise.resolve();
      apply({type:'edit', id, data:'later'});
      let due = clock + idle;
      const departure = leave && driver.flush('leave');
      clock += 25;
      finish({ok:true});
      if (duringCheckpoint) {
        await new Promise(resolve => setImmediate(resolve));
        clock = due;
        const expired = timer.fn();
        apply({type:'edit', id, data:'latest'});
        due = clock + idle;
        release();
        await expired;
      }
      await saving;
      if (leave) assert.equal(await departure, true);
      else {
        assert.equal(writes.length, 1);
        assert.equal(view.dirty, true);
        assert.equal(timer.due, due);
        clock = due;
        await timer.fn();
      }
      assert.equal(view.dirty, false);
      assert.deepEqual(writes.map(p => textOnly ? p : JSON.parse(p).files[0].data),
                       ['first',duringCheckpoint ? 'latest' : 'later']);
    }
    (async () => {
      await exercise(false,600,false,true);
      for (const text of [false,true])
        for (const idle of [600,1500])
          for (const leave of [false,true]) await exercise(text,idle,leave);
    })().catch(error => {console.error(error); process.exitCode = 1;});
    """
    subprocess.run(["node", "-e", script, source, json.dumps(DEFAULT_SAVE)], check=True)
