"use strict";
const $ = id => document.getElementById(id);
const encoded = $("dataset").textContent;
const DATA = JSON.parse(encoded);
const portable = DATA.assignment;
const blank = document.documentElement.cloneNode(true);
blank.querySelector("#dataset").textContent = "";
const byId = new Map(DATA.rows.map(r => [r.id, r]));
const layers = {statements:"断言", relations:"关系", entities:"实体", decisions:"身份", fields:"属性"};
const typeNames = {person:"人物",institution:"机构",family:"家族",place:"地点",work:"作品",event:"事件",term:"术语",archive:"文献",procedure:"技法与流程"};
const yes = {yes:"是",no:"否"}, ok = {ok:"正确",wrong:"有误"};
const questions = {
 statements:[
   ["claim_faithful","原文支持这条说法吗？",{yes:"完全支持",partial:"部分支持",no:"不支持"}],
   ["qualifiers_ok","语气和限定条件保留了吗？",{ok:"保留了",wrong:"有偏差",na:"不涉及"}],
   ["span_ok","引文范围合适吗？",{ok:"合适",wrong:"需调整"}]],
 relations:[
   ["endpoints_ok","关系两端的对象都对吗？",ok],["predicate_ok","关系类型正确吗？",ok],
   ["direction_ok","关系方向正确吗？",ok],["corrected_direction","应当采用的方向",{"->":"从左到右","<-":"从右到左"}],
   ["qualifiers_ok","时间、角色等限定准确吗？",{...ok,na:"不涉及"}],["evidence_ok","证据足以支持这条关系吗？",{ok:"足够",wrong:"不足"}],
   ["verdict","综合判断",{accept:"接受",fix:"需修订",reject:"不接受"}]],
 entities:[
   ["type_ok","对象分类正确吗？",ok],["corrected_type","建议分类",typeNames],
   ["boundary_verdict","如何处理这个对象？",{ok:"保持独立",merge:"应合并",split:"应拆分"}],
   ["merge_target","建议并入哪个对象？",null]],
 decisions:[["identity_ok","对象的身份判断正确吗？",ok],["verdict","你认可这次处理吗？",{agree:"认可",disagree:"不认可"}]],
 fields:[["value_supported","出处支持这个属性值吗？",yes],["origin_correct","书内与外部来源的区分对吗？",yes]]
};
const active = (k,v) => ({corrected_type:v.type_ok==="wrong",merge_target:v.boundary_verdict==="merge",corrected_direction:v.direction_ok==="wrong"}[k] ?? true);
const keysFor = r => DATA.enums[r.layer];
const FOCUS = "st-chp17-p382-correr-bequeathed-collections-to-venice";
const statusNames = {empty:"未开始",draft:"草稿",submitted:"已提交",ask:"请老师复核",pending:"待复核",conflict:"有分歧",agreed:"判断一致",final:"已复核",changed:"需重审"};
const uuid = () => Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,"0")).join("");
const now = () => new Date().toISOString();
const short = text => String(text||"").replace(/\s+/g," ").slice(0,112);
const el = (tag,cls="",str="") => {const e=document.createElement(tag); if(cls)e.className=cls; if(str!==null)e.textContent=str;return e};
function place(parent,...items){for(const item of items)if(item!=null && item!==false)parent.append(item);return parent}
const box = (cls,...items) => place(el("div",cls),...items);
const p = (txt,cls="") => el("p",cls,txt);
const button = (txt,fn,cls="") => {const b=el("button",cls,txt); b.type="button"; b.onclick=fn;return b};
function btnActive(b,sel){b.setAttribute("aria-pressed",String(sel));return b}
function optionList(opts,value,change,label){
 const s=el("select");s.setAttribute("aria-label",label);
 for(const [k,t] of opts)s.add(new Option(t,k,false,k===value));
 s.onchange=()=>change(s.value);return s
}
function input(label,placeholder="",value=""){
 const e=el("input");e.placeholder=placeholder;e.value=value;e.setAttribute("aria-label",label);return e
}
function fold(title,...children){return place(el("details"),el("summary","",title),...children)}
function modal(title,...parts){
 $("dialogTitle").textContent=title;$("inside").replaceChildren(...parts);
 if(!$("dialog").open)$("dialog").showModal()
}
const closeModal = ()=>$("dialog").close();
$("close").onclick=closeModal;
let timer;
function toast(msg){clearTimeout(timer);$("toast").textContent=msg;$("toast").hidden=false;timer=setTimeout(()=>$("toast").hidden=true,3400)}
function warn(msg){$("message").hidden=false;$("message").textContent=msg}
function fail(msg){modal("操作未完成",p(msg,"warning"),button("我知道了",closeModal,"primary"))}
function ensure(condition,message){if(!condition)throw Error(message)}
function download(name,content,type){
 const a=el("a");a.download=name;a.href=URL.createObjectURL(new Blob([content],{type}));
 document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),15000);
}
const jsonFile=(name,data)=>download(name+".json",JSON.stringify(data),"application/json;charset=utf-8");
const safeName=s=>s.replace(/[^a-z0-9\u3400-\u9fff_.-]/gi,"_").slice(0,45);
const stamped=()=>new Date().toISOString().replace(/[-:T.]/g,"").slice(0,14);
function csvFile(name,rows,originalColumns=new Set()){
 const cell=(x,col)=>{let t=String(x??"");if(!originalColumns.has(col)&&/^\s*[=+@＝＋＠-]/.test(t))t="'"+t;
 return '"'+t.replace(/"/g,'""')+'"'};
 download(name+".csv","\uFEFF"+rows.map(r=>r.map(cell).join(",")).join("\r\n")+"\r\n","text/csv;charset=utf-8")
}

const defaultPerson = portable||{id:"local",name:"本机校验",ids:DATA.rows.map(r=>r.id)};
const scope = DATA.dataset+"-"+defaultPerson.id;
const initial = ()=>({people:[defaultPerson],answers:{[defaultPerson.id]:{}},finals:{},focus:{},who:defaultPerson.id,rev:0});
let state=initial(),db=null,writing=false,dirty=false,blocked=false,mode="student",current=null,filter="all";
const who = ()=>state.people.find(s=>s.id===state.who);
const mine = ()=>state.answers[state.who];
const assigned = ()=>mode==="student"?who().ids.map(id=>byId.get(id)):DATA.rows;
function openStorage(){
 return new Promise((ok,bad)=>{
   const req=indexedDB.open("pnp-e2-review-v1",1);
   req.onupgradeneeded=()=>req.result.createObjectStore("work");
   req.onerror=()=>bad(req.error);req.onsuccess=()=>{
    db=req.result;
    const read=db.transaction("work").objectStore("work").get(scope);
    read.onsuccess=()=>{if(read.result)state=read.result;ok()};
    read.onerror=()=>bad(read.error)
   }
 })
}
function unsaved(message){
 blocked=true;writing=false;$("persist").textContent="请先导出备份";
 warn(message+" 当前更改只在本页，请先导出备份。")
}
function store(){
 dirty=true;if(writing||blocked)return;
 if(!db){unsaved("此浏览器无法本地保存。");return}
 writing=true;dirty=false;$("persist").textContent="正在保存…";
 const expected=state.rev, snapshot=structuredClone(state);
 snapshot.rev++;
 const tx=db.transaction("work","readwrite"), table=tx.objectStore("work");
 const query=table.get(scope);
 let clash=false;
 query.onsuccess=()=>{
   if((query.result?.rev||0)!==expected){clash=true;tx.abort();return}
   table.put(snapshot,scope)
 };
 tx.oncomplete=()=>{
   state.rev=snapshot.rev;writing=false;
   $("persist").textContent="✓ 已保存到本机";
   if(dirty)store()
 };
 tx.onabort=()=>unsaved(clash?"另一个窗口修改了同一份记录。请备份后刷新，避免覆盖。":"保存失败。");
}
window.addEventListener("beforeunload",e=>{if(writing||dirty){e.preventDefault();e.returnValue=""}});
function checked(r,v,full=false){
 const fields=keysFor(r);ensure(v&&typeof v==="object"&&!Array.isArray(v),"答卷缺少判定内容。");
 for(const [key,value] of Object.entries(v)){
  ensure(Object.hasOwn(fields,key)&&typeof value==="string"&&value.length<=1500,"含未知字段或过长文字。");
  const allowed=fields[key];ensure(allowed.length===1&&allowed[0]===""||allowed.includes(value),"选项取值错误。");
  ensure(active(key,v),"包含与主选项冲突的补充内容。")
 }
 if(full){
  for(const [key,text] of questions[r.layer])if(active(key,v))ensure(v[key]?.trim(),"还需要回答「"+text+"」")
 }
}
function allResponses(r){
 const submitted=[];
 for(const person of state.people){
  const resp=state.answers[person.id][r.id];
  if(resp&&["submitted","ask"].includes(resp.status))submitted.push({person,...resp})
 }
 return submitted
}
function signature(r){return allResponses(r).map(a=>a.person.id+"."+a.version).join("/")}
function differences(r,entries){
 const votes=entries.filter(a=>a.status==="submitted");
 return questions[r.layer].filter(([k])=>new Set(votes.map(s=>s.values[k]||"")).size>1)
}
function teacherStatus(r){
 const done=state.finals[r.id];
 if(done?.status==="final")return done.seen===signature(r)?"final":"changed";
 const a=allResponses(r);
 if(a.length===0)return done?"draft":"empty";
 if(differences(r,a).length)return "conflict";
 if(a.some(x=>x.status==="ask"))return "ask";
 return a.length>1?"agreed":"pending"
}
const status=r=>mode==="teacher"?teacherStatus(r):mine()[r.id]?.status||"empty";
const isOpen=s=>mode==="teacher"?s!=="final"&&s!=="empty":s==="empty"||s==="draft";
const visible = (r,f=filter)=>f==="all"||(f==="open"?isOpen(status(r)):status(r)===f);
const listLayer=k=>assigned().filter(r=>r.layer===k);
const focusKey=()=>mode==="teacher"?"teacher":state.who;
function firstItem(){
 const rows=assigned();
 return rows.find(r=>r.id===state.focus[focusKey()])||(mode==="teacher"&&rows.find(r=>isOpen(status(r))))||rows.find(r=>r.id===FOCUS)||rows[0]
}
function go(r){
 if(!r)return;
 current=r;state.focus[focusKey()]=r.id;store();closeModal();render();scrollTo(0,0)
}
function switchTo(target){
 mode=target;filter="all";current=firstItem();closeModal();render();scrollTo(0,0)
}
function nextOpen(){
 const rows=assigned(),idx=rows.indexOf(current);
 return [...rows.slice(idx+1),...rows.slice(0,idx)].find(r=>isOpen(status(r))&&visible(r))
}
function badge(s){return el("span","badge "+s,statusNames[s])}
function summary(r){
 let v=r.raw;
 return short(r.zh||r.claim||(r.left?r.left+" → "+r.right:r.layer==="fields"?r.name+" · "+v.field:r.name))
}
function resultsText(r,values){
 return questions[r.layer].filter(([k])=>values[k]).map(([k,t,options])=>options?.[values[k]]||values[k]).join(" · ")
}

const titles={statement_id:"断言编号",source_span:"原文定位",source_file:"来源路径",candidate_id:"候选编号",relation_id:"关系编号",predicate:"关系类型",alignment_id:"对齐编号",ku_id:"知识元路径",occurrence_id:"字段定位编号",subject_ku_id:"起点",object_ku_id:"终点",source_ref:"出处",evidence:"证据说明",resolution_note:"判断依据",time:"时间",note:"原始备注",scope:"适用范围",role:"角色",chapter:"章节",origin:"来源类型",value:"属性内容",field:"字段名"};
function rawData(r){
 const dl=el("dl","raw");
 for(const [k,v] of Object.entries(r.raw))if(v)dl.append(el("dt","",titles[k]||k),el("dd","",v));
 return fold("查看源表记录",dl)
}
function showQuote(text,highlight){
 const block=el("blockquote",text.length>450?"dense":"");
 if(!highlight||!text.includes(highlight)){block.textContent=text;return block}
 const i=text.indexOf(highlight);
 block.append(text.slice(0,i),el("mark","",highlight),text.slice(i+highlight.length));return block
}
function evidence(r){
 const row=r.raw, col=box("paper");
 const isClaim=r.layer==="statements", isIndex=(r.cite||"").startsWith("原书索引"),isCard=(r.cite||"").startsWith("知识元");
 let loc=[r.chapter&&r.chapter!=="?"?"第 "+r.chapter+" 章":"",r.page?"第 "+r.page+" 页":""].filter(Boolean).join("　·　");
 col.append(box("bar",el("h2","",isIndex?"原书索引":isCard?"登记记录":r.excerpt?"原文摘录":"出处与依据"),el("span","muted",loc)));
 if(r.excerpt){
   if(!isIndex&&!isCard)col.append(p("Francis Haskell, Patrons and Painters","book"));
   col.append(showQuote(r.excerpt,r.cue||r.name));
   for(const ref of r.extra||[]){
     col.append(p("关联引文　"+ref.file+" · "+ref.lines,"locator"),showQuote(ref.text))
   }
   if(isClaim&&r.match===false)col.append(p("摘录与标定行未完全匹配，请核对上下文。","warning"));
   if(r.translation)col.append(fold("查看参考译文",p(r.translation)));
   if(r.context&&r.context!==r.excerpt)col.append(fold("展开上下文",showQuote(r.context,r.excerpt)));
   if(isClaim&&r.scope)col.append(fold("查看原记录中的限定说明",p(r.scope,"english")));
 }
 if(r.cite)col.append(p(r.cite,"locator"));
 if(r.layer==="decisions"||r.layer==="entities"){
   if(r.detail)col.append(p(r.detail,"english"));
   if(r.ref&&!r.cite)col.append(p(r.ref,"locator"));
   if(r.layer==="decisions"&&row.resolution_note)col.append(fold("查看原来的身份判断依据",p(row.resolution_note)));
 }
 if(r.layer==="fields"){
   if(row.evidence)col.append(p("证据标记　"+row.evidence));
   for(const ref of r.refs){
     col.append(p(ref.label+"　"+ref.location,"emphasis"));
     if(ref.text)col.append(showQuote(ref.text,row.value));
     else if(ref.quotes.length)col.append(p("知识卡所引文字","muted"),...ref.quotes.map(q=>showQuote(q)));
     if(ref.file)col.append(p(ref.file+"　"+ref.span,"locator"))
   }
   if(r.unresolved.length)col.append(p(r.unresolved.join("、")+" 与知识卡中的来源未能对应。请结合原记录复核。","warning"));
   for(const cite of r.citations||[])col.append(p(cite,"citation"));
 }
 for(const [i,url] of (r.urls||[]).entries()){
    try{
      const u=new URL(url);if(!["http:","https:"].includes(u.protocol))continue;
      const a=el("a","link","查阅来源 "+(i+1)+"　"+u.hostname+" ↗");
      a.href=u.href;a.target="_blank";a.rel="noopener noreferrer";col.append(a)
    }catch{}
 }
 if((!r.excerpt&&!r.refs?.some(x=>x.text))||isCard)col.append(p("这里提供的是查找线索。若无法核实原文，请注明缺少的证据并交给老师。","hint"));
 if(r.layer==="relations"&&row.note)col.append(fold("查看原始备注",p(row.note)));
 col.append(rawData(r));
 return col
}
function subject(r){
 const row=r.raw,b=box("subject");
 const title={statements:"待核对的说法",relations:"核对关系与方向",entities:"核对对象分类",fields:"核对属性与出处",decisions:"核对身份判断"}[r.layer];
 b.append(el("h2","",title));
 if(r.layer==="statements"){
   b.append(p(r.zh||r.claim,r.zh?"claim":"claim english"));
   if(r.zh)b.append(fold("中文仅供参考 · 查看原始说法",p(r.claim,"english")))
 }else if(r.layer==="relations"){
   b.append(p(r.left+" → "+r.right,"claim"),p(r.gloss,"emphasis"));
   for(const text of [row.role,row.scope,row.time,row.attribution])if(text)b.append(p(text,"desc"));
   b.append(p(row.origin==="external"?"来源　外部资料":"来源　书内记载","muted"))
 }else if(r.layer==="fields"){
   b.append(p(r.name+"　·　"+row.field,"claim"),
     p(row.value.replace(/\[([^\]]+)\]\([^)]+\)/g,"$1"),"emphasis"),
     p("标注的来源　"+(row.origin==="book"?"书内记载":"外部资料"),"desc"));
 }else{
   b.append(p(r.name,"claim"),p("当前分类　"+(typeNames[r.kind]||r.kind||"尚未确定"),"desc"));
   if(r.layer==="decisions"){
     const desc={new:"作为新对象登记",same:"认定为同一对象",conflict:"存在身份冲突"};
     b.append(p((desc[row.decision]||row.decision)+(r.target?"　·　"+r.target:""),"emphasis"))
   }
 }
 return b
}
function votes(r,adopt){
 const a=allResponses(r), d=differences(r,a);
 const col=box("votes",box("bar",el("h3","","学生判断 · "+a.length),badge(teacherStatus(r))));
 if(!a.length)col.append(p("还没有收到这条的判断，老师可以独立核对。","muted"));
 if(d.length)col.append(p("分歧出现在　"+d.map(x=>x[1]).join("　"),"warning"));
 for(const [i,item] of a.entries()){
  const after=box("vote",box("bar",el("strong","",item.person.name),badge(item.status)));
  const values=item.values;
  const items=questions[r.layer].filter(([k])=>values[k]);
  for(const [key,title,opts] of items){
   const name=opts?.[values[key]]||values[key];
   after.append(box("pair"+(d.some(x=>x[0]===key)?" diff":""),el("span","",title),el("b","",name)))
  }
  if(values.audit_note)after.append(p(values.audit_note,"note"));
  if(item.status==="submitted")after.append(button("采用这份判断",()=>adopt(values),"small outline"));
  col.append(after)
 }
 return col
}
function editor(r){
 const teacher=mode==="teacher", prev=teacher?state.finals[r.id]:mine()[r.id], values={...(prev?.values||{})};
 const section=box("judge",subject(r)), choices=box("choices"), formButtons=box("formBtns");
 const note=el("textarea");note.rows=2;note.maxLength=1500;note.value=values.audit_note||"";
 note.placeholder=teacher?"说明依据，或写下建议改法。":"可写下疑问、证据位置或建议改法。";
 const noteLabel=el("label","smallLabel",teacher?"教师批注":"补充说明（选填）");note.id="note";noteLabel.htmlFor="note";
 const feedback=p("","formError");feedback.setAttribute("role","alert");
 const saved=box("tools",badge(status(r)));
 const lock=prev?.status==="final"&&teacherStatus(r)==="final"||!teacher&&["submitted","ask"].includes(prev?.status);
 let editing=!lock, changed=false;
 function record(action){
    const savedRow={status:action,values:{...values},time:now(),version:uuid()};
    if(teacher){
      savedRow.seen=signature(r);state.finals[r.id]=savedRow
    }else mine()[r.id]=savedRow;
    store()
 }
 function updateDraft(){
   if(!editing)return;
   feedback.textContent="";
   if(lock&&!changed)changed=true;
   record("draft");saved.replaceChildren(badge("draft"));
   const curr=$("caseState");if(curr)curr.textContent="草稿"
 }
 note.oninput=()=>{values.audit_note=note.value;updateDraft()};
 function inputs(){
  choices.replaceChildren();let i=0;
  for(const [key,title,opts] of questions[r.layer]){
    if(!active(key,values)){delete values[key];continue}
    i++;
    const f=el("fieldset");f.disabled=!editing;
    f.append(el("legend","",i+". "+title));
    if(!opts){
      const field=input(title,"输入对应的候选编号或名称",values[key]||"");field.maxLength=160;
      field.oninput=()=>{values[key]=field.value;updateDraft()};f.append(field)
    }else{
     const grid=box("options");
     for(const [val,label] of Object.entries(opts)){
       const radio=el("input");radio.type="radio";radio.name=key;radio.value=val;
       radio.checked=values[key]===val;
       radio.onchange=()=>{
          values[key]=val;
          if(["direction_ok","type_ok","boundary_verdict"].includes(key))inputs();
          updateDraft()
       };
       const option=place(el("label"),radio,el("span","",label));grid.append(option)
     }
     f.append(grid)
    }
    choices.append(f)
  }
  note.readOnly=!editing;formButtons.replaceChildren();
  if(editing){
   if(!teacher)formButtons.append(button("请老师复核",()=>submit("ask"),"amber flag"));
   formButtons.append(button(teacher?"确认复核":"提交判断",()=>submit(teacher?"final":"submitted"),"primary"))
  }else{
   formButtons.append(button(teacher?"修订复核":"修改判断",()=>{editing=true;inputs()},"outline"),
     button("下一条",()=>advance(false),"primary"))
  }
 }
 function submit(action){
  try{checked(r,values,action!=="ask")}catch(err){feedback.textContent=err.message;return}
  record(action);advance(true,action)
 }
 function advance(savedNow,action){
   const next=nextOpen();
   const msg=action==="ask"?"已标记给老师复核":action==="final"?"已确认复核":"判断已提交";
   if(next){go(next);if(savedNow)toast(msg);return}
   render();
   if(!savedNow){directory();return}
   const any=assigned().some(row=>isOpen(status(row)));
   const end=box("stack",p(msg+"。"+(any?"当前筛选下已没有下一条，仍可在目录里查看其余任务。":teacher?"当前收到的任务已处理。":portable?"请导出答卷文件并交给老师。":"本机答卷已保存，可切换到教师端查看。")));
   end.append(box("tools",button("返回",closeModal,"outline"),button(any?"查看目录":teacher?"导出记录":portable?"导出答卷":"教师复核",()=>{closeModal();if(any)directory();else if(teacher)exportPanel();else if(portable)exportAnswers();else switchTo("teacher")},"primary")));
   modal("本条已保存",end)
 }
 if(teacher){
   const panel=votes(r,source=>{
    const keep=note.value;for(const key of Object.keys(values))delete values[key];
    Object.assign(values,source,{audit_note:keep});editing=true;inputs();updateDraft();toast("已填入选项，请核对后确认")
   });
   section.append(panel,el("h3","decisionLabel","教师判断"));
   if(teacherStatus(r)==="changed")section.append(p("收到新答卷，原结论暂不计入复核结果，请重新确认。","warning"))
 }
 inputs();section.append(choices,noteLabel,note,feedback,box("bar submitbar",saved,formButtons));
 return section
}
function directory(){
 const layer=el("select");layer.setAttribute("aria-label","筛选题型");
 layer.add(new Option("所有题型","all"));
 const rows=assigned();
 for(const k of Object.keys(layers))if(rows.some(r=>r.layer===k))layer.add(new Option(layers[k],k));
 layer.value=current.layer;
 const query=input("搜索题目","搜索名称、正文、章节或编号");query.type="search";
 const filters=mode==="teacher"?["all","open","conflict","ask","pending","agreed","changed","final","empty"]:["all","open","draft","submitted","ask"];
 const list=box("list"),count=p("","muted");
 const pick=optionList(filters.map(k=>[k,k==="all"?"全部状态":k==="open"?"待处理":statusNames[k]]),filter,refresh,"筛选状态");
 function refresh(){
  const key=query.value.trim().toLowerCase();
  const found=rows.filter(r=>(layer.value==="all"||r.layer===layer.value)&&visible(r,pick.value)&&(!key||String(r.no)===key||JSON.stringify(r).toLowerCase().includes(key)));
  list.replaceChildren();count.textContent="找到 "+found.length+" 条";
  if(!found.length)list.append(p("没有匹配的记录，可以更换筛选条件。","muted"));
  for(const r of found){
   const b=button("",()=>{filter=pick.value;go(r)},"listItem");
   b.append(el("b","",layers[r.layer]+" "+r.no),el("span","",summary(r)),badge(status(r)));list.append(b)
  }
 }
 query.oninput=refresh;layer.onchange=refresh;
 const toolbar=box("search",query,layer,pick);
 modal("任务目录",toolbar,count,list);refresh();query.focus()
}

function studentFile(person){
 const copy=blank.cloneNode(true);
 const content={assignment:person,version:DATA.version,dataset:DATA.dataset,
   enums:DATA.enums,rows:person.ids.map(id=>byId.get(id))};
 copy.querySelector("#dataset").textContent=JSON.stringify(content).replaceAll("<","\\u003c");
 copy.querySelector("title").textContent=person.name+" · 原文校验";
 download("校验任务-"+safeName(person.name)+"-"+person.id.slice(0,6)+".html",
   "<!doctype html>\n"+copy.outerHTML,"text/html;charset=utf-8")
}
function exportAnswers(){
 const person=who();
 const records=Object.entries(mine()).filter(([,r])=>r.status!=="draft");
 if(!records.length){fail("还没有提交的判断。填写后点击“提交判断”，或把疑问标记给老师。");return}
 const packet={format:"pnp-answers-1",dataset:DATA.dataset,version:DATA.version,
  person:person.id,name:person.name,answers:Object.fromEntries(records)};
 jsonFile("答卷-"+safeName(person.name)+"-"+stamped(),packet);
 toast("已导出 "+records.length+" 条，草稿未计入。请把答卷文件交给老师。")
}
function validateResponses(person,answers,finals=false,imported=false){
 ensure(answers&&typeof answers==="object"&&!Array.isArray(answers),"缺少答卷内容。");
 const keys=new Set(person.ids);
 for(const [key,ans] of Object.entries(answers)){
   ensure(keys.has(key)&&byId.has(key),"出现未分配或未知题目。");
   ensure(ans&&typeof ans==="object"&&/^[a-f0-9]{32}$/.test(ans.version)
     &&typeof ans.time==="string"&&Number.isFinite(Date.parse(ans.time)),"记录编号或日期不正确。");
   const statuses=finals?["draft","final"]:imported?["submitted","ask"]:["draft","ask","submitted"];
   ensure(statuses.includes(ans.status),"未知的提交状态。");
   if(finals)ensure(typeof ans.seen==="string","复核依据缺失。");
   checked(byId.get(key),ans.values,["final","submitted"].includes(ans.status))
 }
}
function openFiles(multiple,onRead){
 const f=el("input");f.type="file";f.accept=".json,application/json";f.multiple=multiple;
 f.onchange=async()=>{
   if(!f.files?.length)return;
   try{
     const files=[];
     for(const file of f.files){
       ensure(file.size<50000000,"文件过大。");
       let v;try{v=JSON.parse((await file.text()).replace(/^\uFEFF/,""))}catch{throw Error("文件无法读入，请选择从工作台导出的文件。")}
       ensure(v?.dataset===DATA.dataset&&v?.version===DATA.version,"数据版本不匹配，不能混用答卷。");files.push(v)
     }
     onRead(files)
   }catch(e){fail(e.message)}
 };
 f.click()
}
function importAnswers(){
 openFiles(true,files=>{
   const updates=[],seen=new Set();let same=0,modified=0;
   for(const packet of files){
     ensure(packet.format==="pnp-answers-1","请选择答卷文件，备份请用“备份与恢复”打开。");
     const person=state.people.find(s=>s.id===packet.person&&s.name===packet.name);
     ensure(person&&person.id!=="local","没有匹配的任务。请在原先分发任务的工作台上收卷。");
     validateResponses(person,packet.answers,false,true);
     for(const [id,entry] of Object.entries(packet.answers)){
       ensure(!seen.has(person.id+"/"+id),"同一份任务出现多份答卷。请一次导入一个版本。");
       seen.add(person.id+"/"+id);
       const old=state.answers[person.id][id];
       if(old?.version===entry.version){
         ensure(old.status===entry.status&&JSON.stringify(old.values)===JSON.stringify(entry.values),"同一编号的答案内容不一致。");
         same++;continue
       }
       if(old){
         ensure(Date.parse(entry.time)>Date.parse(old.time),"收到了比现有记录更早或同时修改的答案，请核对版本。");
         modified++
       }
       updates.push({person,id,entry})
     }
   }
   if(!updates.length){modal("无需更新",p("没有新记录。与已收答卷相同的有 "+same+" 条。"),button("返回",closeModal,"primary"));return}
   const intro=p("共 "+files.length+" 份答卷，新增 "+(updates.length-modified)+" 条，替换较早记录 "+modified+" 条，跳过重复记录 "+same+" 条。");
   const names=p("交卷人　"+[...new Set(updates.map(u=>u.person.name))].join("、"),"desc");
   modal("核对收卷信息",intro,names,p("已复核的题目若收到不同版本，将转为需重审。","hint"),
    box("tools",button("取消",closeModal,"outline"),button("确认收卷",()=>{
     if(modified)backup();
     for(const u of updates)state.answers[u.person.id][u.id]=u.entry;
     state.focus.teacher=updates[0].id;store();switchTo("teacher");toast("已收录 "+updates.length+" 条判断")
    },"primary")))
 })
}
function backup(){
 jsonFile("校验备份-"+safeName(defaultPerson.name)+"-"+stamped(),
   {format:"pnp-backup-1",dataset:DATA.dataset,version:DATA.version,scope,state})
}
function restore(){
 openFiles(false,([file])=>{
   ensure(file.format==="pnp-backup-1"&&file.scope===scope,"请选择同一工作台或同一份任务的备份文件。");
   const s=file.state;
   ensure(s&&Array.isArray(s.people)&&s.people.length&&s.people[0].id===defaultPerson.id&&
     (!portable||s.people.length===1)&&s.people.some(p=>p.id===s.who),"名单与原任务不匹配。");
   ensure(new Set(s.people.map(p=>p.id)).size===s.people.length,"存在重复的身份。");
   for(const [i,person] of s.people.entries()){
     ensure((i===0||/^[a-f0-9]{32}$/.test(person.id))&&typeof person.name==="string"&&person.name.trim()&&person.name.length<=40,"校验人资料有误。");
     ensure(Array.isArray(person.ids)&&person.ids.length&&new Set(person.ids).size===person.ids.length&&person.ids.every(id=>byId.has(id)),"名单里有重复或无效题目。");
     if(!i)ensure(JSON.stringify(person.ids)===JSON.stringify(defaultPerson.ids),"任务清单不一致。");
     validateResponses(person,s.answers[person.id])
   }
   validateResponses(defaultPerson,s.finals,true);
   ensure(!portable||Object.keys(s.finals).length===0,"学生任务不能包含复核资料。");
   ensure(s.focus&&typeof s.focus==="object","缺少进度信息。");
   modal("恢复备份",p("将以这份备份替换当前工作台记录。现有记录会先下载一份备份。"),
     box("tools",button("取消",closeModal,"outline"),button("备份并恢复",()=>{
       if(writing){toast("正在保存，请稍后再点。");return}
       backup();state={...s,rev:state.rev};store();switchTo("student");toast("已恢复备份")
     },"primary")))
 })
}
function backups(){
 modal("备份与恢复",p("记录保存在当前浏览器。换电脑、移动文件或清理浏览器前，请先下载备份。"),
  p(portable?"备份供自己续做。交给老师时请用“导出答卷”。":"备份包含所有人的记录与教师批注，请妥善保管。分发给学生时请用“下载任务”。","hint"),
  box("tools",button("下载备份",backup,"primary"),button("从备份恢复",restore,"outline")))
}
function exportPanel(){
 const finals=DATA.rows.filter(r=>teacherStatus(r)==="final");
 const reviewRows=[["题型","样本序号","主键","校验人","状态","判定","备注","时间","数据版本"]];
 for(const r of DATA.rows){
   for(const a of allResponses(r))reviewRows.push([layers[r.layer],r.no,r.id,a.person.name,statusNames[a.status],
       resultsText(r,a.values),a.values.audit_note,a.time,DATA.version]);
   const f=state.finals[r.id];
   if(f?.status==="final")reviewRows.push([layers[r.layer],r.no,r.id,"教师",statusNames[teacherStatus(r)],
       resultsText(r,f.values),f.values.audit_note,f.time,DATA.version]);
 }
 const body=box("stack",p("有 "+finals.length+" 条教师复核已生效。明细包含学生提交与复核历史的当前状态。"),
  button("下载收卷与复核明细（CSV）",()=>csvFile("校验明细-"+stamped(),reviewRows),"primary"),
  el("h3","","按原表字段导出教师判定"),
  p("只导出已确认且未失效的判定。仅当该类全部复核完毕，才会导出完整原表。","muted"));
 for(const k of Object.keys(layers)){
   const all=DATA.rows.filter(r=>r.layer===k);
   const selected=finals.filter(r=>r.layer===k);
   const b=button(layers[k]+"　"+selected.length+" / "+all.length+"　↓",()=>{
      const hdr=Object.keys(all[0].raw);
      const content=selected.map(r=>{
         const values=state.finals[r.id].values;
         return hdr.map(key=>Object.hasOwn(keysFor(r),key)?values[key]||"":r.raw[key])
      });
      const original=new Set(hdr.map((h,i)=>["merge_target","audit_note"].includes(h)?-1:i));
      csvFile((selected.length===all.length?"":"partial-")+k,[hdr,...content],original)
   },"outline");
   b.disabled=!selected.length;body.append(b)
 }
 body.append(button("下载原抽样信息",()=>jsonFile("_meta",DATA.meta),"linkBtn"),
   p("这些文件供项目负责人核对，不会自动改写正式数据。评分前还须确认抽样版本和实验流程。","hint"));
 modal("导出校验记录",body)
}
function manager(){
 const people=state.people.slice(1);
 const wrap=box("manage");
 const top=box("bar",el("h2","","分发与收卷"),
   box("tools",button("导入答卷",importAnswers,"primary"),button("导出记录",exportPanel,"outline")));
 wrap.append(top,p("每位学生用自己的任务文件。学生双击打开、逐条作答，再点“导出答卷”。老师在这里收卷。","desc"));
 const name=input("学生代号","填写学生代号，多人用逗号分隔");name.maxLength=400;
 const start=input("起始序号","","1"),end=input("结束序号","","10");
 for(const n of [start,end]){n.type="number";n.min="1"}
 const range=box("range",start,el("span","","至"),end);
 const info=p("","muted");
 function setRange(k){
   const n=DATA.rows.filter(r=>r.layer===k).length;
   range.hidden=k==="all";start.max=end.max=String(n);start.value="1";end.value=String(Math.min(n,10));
   info.textContent=k==="all"?"全部 "+DATA.rows.length+" 条":"按源表序号分配，可选 1 至 "+n
 }
 const layer=optionList([...Object.entries(layers),["all","五类全部"]],"statements",setRange,"分发题型");
 setRange("statements");
 const create=button("生成任务",()=>{
   const names=name.value.split(/[，,、\n]/).map(n=>n.trim()).filter(Boolean);
   if(!names.length||new Set(names).size!==names.length||names.some(n=>n.length>40)){toast("请填写不重复的学生代号，每个最多 40 个字。");return}
   const ids=DATA.rows.filter(r=>layer.value==="all"||(r.layer===layer.value&&r.no>=Number(start.value)&&r.no<=Number(end.value))).map(r=>r.id);
   if(!ids.length||(layer.value!=="all"&&(!start.checkValidity()||!end.checkValidity()||!start.value||!end.value))){toast("请输入范围内的起止整数。");return}
   if(names.some(n=>people.some(s=>s.name===n&&ids.some(id=>s.ids.includes(id)))||n===defaultPerson.name)){toast("同一代号已有重叠题目，请使用已有任务。");return}
   for(const n of names){
     const person={name:n,id:uuid(),ids};state.people.push(person);state.answers[person.id]={}
   }
   store();render();toast("已生成 "+names.length+" 份任务。请分别点击“下载任务”。")
 },"primary");
 wrap.append(box("assign",el("h3","","新建校验任务"),box("assignRow",name,layer,range,create),info));
 const cards=box("roster");
 for(const person of [...people].reverse()){
  const entries=Object.values(state.answers[person.id]);
  const n=entries.filter(x=>x.status!=="draft").length;
  const first=byId.get(person.ids[0]),last=byId.get(person.ids.at(-1));
  const title=first.layer===last.layer?layers[first.layer]+" "+first.no+"–"+last.no:"五类全部";
  const summary=box("stack",el("strong","",person.name+"　·　"+title),p("已收到 "+n+" / "+person.ids.length+" 条　·　请求复核 "+entries.filter(a=>a.status==="ask").length+" 条","muted"));
  cards.append(box("bar person",summary,box("tools",
   button("本机作答",()=>{state.who=person.id;store();switchTo("student")},"outline"),
   button("下载任务",()=>studentFile(person),"primary"))))
 }
 wrap.append(box("bar",el("h3","","任务清单 · "+people.length+" 份"),button("下载工作台备份",backup,"linkBtn")),cards);
 if(!people.length)cards.append(p("还没有分发任务。为两位学生分配相同范围，收卷后即可并排比较。","hint"));
 wrap.append(p("只把“下载任务”生成的文件发给学生。工作台由教师保管，本机作答仅供共用设备操作。","hint"));
 return wrap
}

function help(){
 const notes=box("stack",p("先看左边的出处，再判断右边的说法。长段落可展开上下文。原文为英文转录，参考译文仅在已提供时显示。"),
  el("h3","","怎样判断？"),
  p("内容　人物、行动、对象都能对上就选“完全支持”。只能证明其中一部分选“部分支持”。与原文相反或没有依据选“不支持”。"),
  p("限定　留意是谁的观点，有没有把“可能”写成“肯定”，或把“有些”写成“所有”。"),
  p("引文　检查摘录是否完整、准确，是否需要更多上下文才能辨认人物或原意。"),
  p("关系　按从左到右的顺序阅读对象。若要纠正方向，可在选择“有误”后指定。"),
  p("不确定时可写下疑问并点“请老师复核”。草稿保留在浏览器中，提交后仍可修改。"),
  el("h3","","如何交回？"),
  p(portable?"点“导出答卷”后，把下载的文件直接交给老师，无需打开或编辑。换设备前请另存备份。":
   "同一台电脑可以直接切到教师复核。异地使用时，在“分发与收卷”中为各位学生下载各自的 HTML 任务，收回学生导出的答卷文件，再点“导入答卷”。"),
  p("版本　experiments · "+DATA.version.slice(0,8)+"　全书五类抽样校验。校验记录独立保存，不自动写回知识库。","hint"));
 modal("使用说明",notes)
}
function render(){
 const teacher=mode==="teacher",student=mode==="student";
 const modes=$("modes"),identity=$("identity"),tabs=$("layers"),screen=$("surface");
 [modes,identity,tabs,screen].forEach(n=>n.replaceChildren());
 if(portable){
   modes.append(el("h2","","学生校验 · "+who().name));
   identity.append(button("导出答卷",exportAnswers,"primary"))
 }else{
   for(const [id,title] of [["student","学生校验"],["teacher","教师复核"],["manage","分发与收卷"]])
    modes.append(btnActive(button(title,()=>switchTo(id)),mode===id));
   if(student){
     identity.append(optionList(state.people.map(s=>[s.id,s.name+(s.id==="local"?"":" · "+layers[byId.get(s.ids[0]).layer]+" "+byId.get(s.ids[0]).no)]),state.who,
       v=>{state.who=v;store();switchTo("student")},"切换作答人"),
       state.who==="local"?button("导出本机明细",exportLocal,"outline"):button("导出答卷",exportAnswers,"outline"))
   }else if(teacher)identity.append(button("导入答卷",importAnswers,"outline"),button("导出记录",exportPanel,"primary"))
 }
 $("source").textContent="《赞助人与画家》 · 全书抽样校验　"+DATA.version.slice(0,8)+"　|　仅保存在本机";
 tabs.hidden=mode==="manage";
 if(mode==="manage"){screen.append(manager());return}
 const rows=assigned(),r=current;
 const types=box("types");
 for(const [key,label] of Object.entries(layers)){
    const items=rows.filter(a=>a.layer===key);
    if(!items.length)continue;
    const b=btnActive(button(label+" "+items.length,()=>{
      filter="all";go(items.find(a=>isOpen(status(a)))||items[0])
    }),r.layer===key);
    types.append(b)
 }
 tabs.append(types,button("任务目录",directory,"outline"));
 const taskRows=filter==="all"?listLayer(r.layer):rows.filter(a=>visible(a)||a.id===r.id),pos=taskRows.indexOf(r);
 const counts=rows.reduce((s,a)=>{const cat=status(a);s[cat]=(s[cat]||0)+1;return s},{});
 const done=teacher?counts.final||0:(counts.submitted||0)+(counts.ask||0);
 const progress=el("progress");progress.max=rows.length;progress.value=done;
 progress.setAttribute("aria-label",teacher?"已复核":"已提交");
 const step=(way)=>{
   const b=button(way===1?"下一条 ›":"‹ 上一条",()=>go(taskRows[pos+way]),"step");
   b.disabled=!taskRows[pos+way];return b
 };
 const tracker=box("tracker",progress,p((teacher?"已复核 ":"已提交 ")+done+" / "+rows.length,"muted"));
 const indicator=el("span","smallIndex",layers[r.layer]+" "+r.no);indicator.title="原表中的行序号";
 const activeFilter=button((filter==="open"?"待处理":statusNames[filter])+" ×",()=>{filter="all";render()},"small outline");
 const nav=box("bar controls",box("tools",step(-1),indicator,step(1),filter!=="all"?activeFilter:null),tracker);
 screen.append(nav);
 if(teacher){
   const group=box("filterRow");
   const groups=[["all","全部",rows.length],["open","待处理",rows.filter(a=>isOpen(status(a))).length],
     ["conflict","有分歧",counts.conflict],["ask","学生求助",counts.ask],["changed","需重审",counts.changed],["final","已复核",counts.final]];
   for(const [key,text,n] of groups){
     const b=btnActive(button(text+" "+(n||0),()=>{
        filter=key;go(rows.find(a=>visible(a))||current)
     },"small"),filter===key);
     b.disabled=!n;group.append(b)
   }
   screen.append(group)
 }
 screen.append(box("sheet",evidence(r),editor(r)));
 if(student&&portable)screen.append(p("完成后点“导出答卷”，将下载的文件交给老师。未提交的草稿不会交卷。","hint"));
}
function exportLocal(){
 const rows=[["题型","样本序号","主键","状态","判定","备注","时间","数据版本"]];
 for(const r of DATA.rows){
   const a=mine()[r.id];
   if(a)rows.push([layers[r.layer],r.no,r.id,statusNames[a.status],resultsText(r,a.values),a.values.audit_note,a.time,DATA.version])
 }
 if(rows.length===1){toast("本机还没有作答记录。");return}
 csvFile("本机校验-"+stamped(),rows)
}
function engraving(){
 const svg='<svg viewBox="0 0 560 92" xmlns="http://www.w3.org/2000/svg" fill="none" stroke="#18564f" stroke-width=".95" stroke-linejoin="round">';
 let s='<defs><pattern id="hatch" width="3" height="3" patternUnits="userSpaceOnUse"><path d="M0 3L3 0" stroke-width=".45"/></pattern></defs>';
 for(let i=0;i<22;i++){
  const x=12+24*i,y=63-(i*17%18);
  s+='<path fill="url(#hatch)" d="M'+x+' 76V'+y+'l12 -5 12 5V76z"/>';
  for(let j=0;j<4;j++)s+='<path d="M'+(x+4+j*5)+' '+(y+3)+'v5m0 3v4" stroke-width="2"/>';
 }
 for(const [x,y,z] of [[94,38,.78],[237,21,1.1],[284,36,.82],[430,42,.66]]){
  s+='<g transform="translate('+x+' '+y+') scale('+z+')" fill="#f9f6ec"><path d="M-24 50V23H24V50M-22 23C-22 -6 22 -6 22 23Z"/><path fill="url(#hatch)" d="M0 2Q-17 4 -17 23H0Z"/><path d="M0 3V-10m-3 4h6M-5 23Q-5 3 0 2Q7 4 7 23M-25 26H25M-16 29v13m8 -13v13m8 -13v13m8 -13v13m8 -13v13" stroke-width="1.4"/></g>'
 }
 s+='<g fill="#faf8ef"><path d="M353 75V26h-2v-9l6-16 6 16v9h-2v49Z"/><path d="M354 17h6m-6 3v4m3-4v4m3-4v4m-4 5v45m3-45v45"/></g><path d="M0 76H549M194 81h172m-237 3h114m-176-5h97m257 3h78m-259 6h103m-301-5h45m268 6h49m60-2h60"/><path fill="#18564f" d="M131 76q22 11 64 0q-4 7-30 7q-27 0-34-7Z"/><path d="M178 78l-1-10m-4 2 16 14"/>'
 $("sky").innerHTML=svg+s+"</svg>"
}
$("help").onclick=help;$("backups").onclick=backups;
async function main(){
 try{await openStorage();$("persist").textContent="已开启本机自动保存"}catch{unsaved("浏览器未允许本机存储。")}
 current=firstItem();engraving();render()
}
main().catch(e=>warn("无法加载工作台。"+e.message))
