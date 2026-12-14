"""离线工作台与候选、建库之间的接口测试。无需浏览器、模型或正式审定记录。"""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from gold_fixture import write_candidates

from experiments.expkit.gold import load_gold
from experiments.expkit.goldbuild.build_tables import build_gold
from experiments.expkit.goldbuild.sentences import split_sentences
from experiments.expkit.text_windows import load_pages

ROOT = Path(__file__).resolve().parents[1] / "experiments"
HTML = (ROOT / "review/实体与断言校验.html").read_text(encoding="utf-8")
PAYLOAD = json.loads(HTML.split('<script id="payload" type="application/json">')[1].split("</script>")[0])
CORE = HTML.split('<script id="core">')[1].split("</script>")[0]


def fingerprint(p):
    fields = [p[k] for k in ("segment_id", "chapter", "source_file", "line_start", "line_end", "text", "sentences")]
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def test_offline_sources_and_dictionary_still_match():
    windows = load_pages(ROOT / "data/windows")
    for doc in windows.values():
        spans = split_sentences(doc["text"])
        doc["sentences"] = [{"id": f"{doc['page']}:s{i}", "start": start, "end": end}
                            for i, (start, end) in enumerate(spans, 1)]
    assert PAYLOAD["windows"] == {key: fingerprint(doc) for key, doc in windows.items()}
    vocab = json.loads((ROOT / "configs/predicates.json").read_text(encoding="utf-8"))
    assert PAYLOAD["predicates"] == {k: v["gloss_zh"] for k, v in vocab["domain_range"].items()}
    assert PAYLOAD["dataset"]["practice"]
    for doc in PAYLOAD["dataset"]["docs"]:
        page = windows[doc["page"]]
        assert doc["text"] == page["text"]
        assert all(s in page["sentences"] for s in doc["sentences"])


def test_student_teacher_round_trip_and_gold_build(tmp_path):
    node = shutil.which("node")
    if not node or int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"])) < 18:
        pytest.skip("离线校验界面数据层测试使用 Node 18+")
    windows, candidates = write_candidates(tmp_path)
    fake = {f.relative_to(candidates).as_posix(): f.read_text(encoding="utf-8")
            for f in candidates.rglob("*.json*")}
    pages = [json.loads(body) for path, body in fake.items() if path.startswith("ch")]
    hashes = {p["page"]: fingerprint(p) for p in pages}
    spec = tmp_path / "fixture.json"
    spec.write_text(json.dumps([fake, hashes, PAYLOAD["dataset"]]), encoding="utf-8")
    script = tmp_path / "review.cjs"
    script.write_text(CORE + r"""
const assert = require('node:assert/strict');
const fs = require('node:fs'), crypto = require('node:crypto').webcrypto;
const [files, sources, demo] = JSON.parse(fs.readFileSync('fixture.json','utf8'));
const inputs = () => Object.keys(files).map(k => ({webkitRelativePath:'candidates/'+k,text:async()=>files[k]}));
(async()=>{
  assert.throws(()=>adjudicate(workspace(demo)), /练习/);
  const teacher=workspace(await readCandidates(inputs(), sources));
  teacher.person='教师';
  const pid='c7-01', doc=documentOf(teacher,pid);
  const pack=taskData(teacher,[pid],'第一组','t1');
  assert.equal(pack.docs.length,1);
  assert(!JSON.stringify(pack).includes('annot_a'));
  teacher.issued.push({id:'t1',ids:[pid]});
  const student=workspace(pack);
  student.person='甲';
  const page=student.pages[pid];
  page.checked.push(doc.sentences[0].id);
  page.statements[0].decision='yes';
  page.statements[0].qualifiers={time:'1660',modality:'uncertain'};
  const work=response(student);
  assert.throws(()=>adjudicate(student),/学生/);
  assert.throws(()=>receive(teacher,{...work,task:'wrong'}),/不一致/);
  const broken=copy(work);
  broken.pages[pid].statements.pop();
  assert.throws(()=>receive(teacher,broken),/缺少/);
  receive(teacher,work);
  assert.throws(()=>receive(teacher,work),/已经/);
  assert.equal(teacher.pages[pid].statements[0].decision,undefined);
  adopt(teacher,work,pid);
  assert.deepEqual(teacher.pages[pid].checked,[]);
  assert.throws(()=>adjudicate(teacher),/未确认/);
  for(const d of teacher.data.docs){
    const p=teacher.pages[d.page];
    p.checked=d.sentences.map(x=>x.id);
    for(const e of p.entities)if(!e.type)e.type='person';
    for(const s of p.statements)s.decision='yes';
  }
  const g=groups(teacher);
  assert(g.pending.length>0);
  assert.throws(()=>adjudicate(teacher),/身份/);
  for(const k of g.pending)teacher.pairs[k]='apart';
  teacher.pairs[keyOf('c7-01:e5','c7-01:e8')]='c7-01:e5';
  // 两页的 Pietro Tacca 已默认同组，不能一边合并 Tacca，另一边坚持两者不同。
  assert.throws(()=>adjudicate(teacher),/冲突/);
  for(const k of groups(teacher).conflict)delete teacher.pairs[k];
  const p=teacher.pages[pid];
  p.entities[3].name='King Charles I';p.entities[3].type='other';
  p.statements[1].decision='drop';
  const start=doc.text.lastIndexOf('London');
  p.entities.push({id:pid+':ne1',type:'place',name:'second London'});
  p.mentions.push({id:pid+':nm1',owner:pid+':ne1',start,end:start+6});
  const quote='the King admired it', at=doc.text.indexOf(quote);
  p.statements.push({id:pid+':n1',kind:'attribute',subject:pid+':e4',predicate:'admired',object:'it',
    qualifiers:{polarity:'negated',scope:'test'},evidence:{start:at,end:at+quote.length,quote},decision:'yes'});
  const records=adjudicate(teacher);
  assert(records.some(r=>r.action==='merge'));
  assert(records.some(r=>r.mention?.context?.includes('London')));
  fs.writeFileSync('adjudication-record.jsonl',records.map(x=>JSON.stringify(x)).join('\n')+'\n');
  entityChanged(teacher,new Set([p.statements[0].subject]));
  assert.equal(p.statements[0].decision,undefined);
  assert(!p.checked.includes(doc.sentences[0].id));
  assert.throws(()=>adjudicate(teacher),/未确认/);
  files['ch7/01.json']=JSON.stringify({...doc,text:'wrong'});
  await assert.rejects(readCandidates(inputs(),sources),/冻结窗口/);
})().catch(err=>{console.error(err);process.exitCode=1});
""", encoding="utf-8")
    subprocess.run([node, script], cwd=tmp_path, check=True)
    out = tmp_path / "output"
    result = build_gold(candidates, out, mode="adjudicated", windows_dir=windows, record_dir=tmp_path)
    gold = load_gold(out)
    assert result["merges"] == 1
    assert result["statements"]["added"] == result["statements"]["edited"] == result["statements"]["dropped"] == 1
    assert gold.entity("c7-01:e4")["name"] == "King Charles I"
    assert gold.entity("c7-01:e4")["type"] == "other"
    page = next(p for p in pages if p["page"] == "c7-01")
    assert gold.entity("c7-01:ne1")["mentions"][0]["start"] == page["text"].rindex("London")
    added = next(s for s in gold.statements if s["id"] == "c7-01:n1")
    assert added["qualifiers"] == {"polarity": "negated", "scope": "test"}
