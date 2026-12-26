"""새 화면의 꾸밈(CSS)과 손놀림(JS). 한 파일씩 주소로 내준다 — 밖의 글꼴·라이브러리를 부르지 않는다."""

CSS = r"""
:root{--bg:#f6f7f9;--card:#fff;--ink:#1c2430;--soft:#5f6b7a;--line:#e3e7ec;--accent:#2f6fed;--accent-soft:#e8f0fe;
--ok:#199e70;--ok-soft:#e5f6ef;--warn:#b7791f;--warn-soft:#fdf3dc;--bad:#d14b2a;--bad-soft:#fde9e3;--r:14px}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;font:16px/1.55 system-ui,-apple-system,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;color:var(--ink);background:var(--bg)}
a{color:var(--accent);text-decoration:none}button,input,select,textarea{font:inherit;color:inherit}
.shell{display:flex;min-height:100vh}
.menu{width:200px;flex:none;background:#fff;border-right:1px solid var(--line);padding:16px 10px;position:sticky;top:0;height:100vh;display:flex;flex-direction:column;gap:4px}
.menu .brand{font-weight:800;padding:6px 10px 14px;font-size:17px}
.menu a{display:flex;align-items:center;gap:10px;padding:10px 12px;border-radius:10px;color:var(--ink);font-weight:600}
.menu a .ic{font-size:19px;width:24px;text-align:center}
.menu a.on{background:var(--accent-soft);color:var(--accent)}
.menu a .n{margin-left:auto;background:var(--bad);color:#fff;border-radius:20px;font-size:12px;padding:0 7px;min-width:20px;text-align:center}
.main{flex:1;min-width:0;display:flex;flex-direction:column}
.top{display:flex;align-items:center;gap:10px;padding:12px 20px;background:#fff;border-bottom:1px solid var(--line);position:sticky;top:0;z-index:5}
.top h1{font-size:18px;margin:0}.top .grow{flex:1}
.badge{display:inline-flex;align-items:center;gap:4px;font-size:12px;font-weight:700;padding:3px 9px;border-radius:20px;background:var(--line);color:var(--soft);white-space:nowrap}
.badge.ok{background:var(--ok-soft);color:var(--ok)}.badge.warn{background:var(--warn-soft);color:var(--warn)}.badge.bad{background:var(--bad-soft);color:var(--bad)}.badge.blue{background:var(--accent-soft);color:var(--accent)}
.page{padding:20px;max-width:980px;width:100%;margin:0 auto;flex:1}
.foot{padding:14px 20px;color:var(--soft);font-size:13px;text-align:center}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:18px;margin:0 0 14px}
.card h2{font-size:17px;margin:0 0 10px}.card h3{font-size:15px;margin:0 0 6px}
.muted{color:var(--soft)}.small{font-size:13px}.center{text-align:center}
.say{max-width:88%;width:fit-content;padding:10px 13px;border-radius:14px;margin:8px 0;overflow-wrap:anywhere;font-size:14px}.say.me{margin-left:auto;background:var(--accent);color:#fff;white-space:pre-wrap}.say.ai{background:var(--bg);border:1px solid var(--line)}
.banner{border-radius:12px;padding:10px 14px;margin:0 0 14px;font-size:14px;display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.banner.ok{background:var(--ok-soft);color:#0f6b4b}.banner.bad{background:var(--bad-soft);color:#8f2f17}.banner.warn{background:var(--warn-soft);color:#7a5210}.banner.info{background:var(--accent-soft);color:#1e4fb5}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;border:1px solid var(--line);background:#fff;border-radius:10px;padding:9px 14px;font-weight:700;cursor:pointer;color:var(--ink);min-height:42px}
.btn:hover{border-color:#c5ccd6}.btn.primary{background:var(--accent);border-color:var(--accent);color:#fff}
.btn.good{background:var(--ok);border-color:var(--ok);color:#fff}.btn.danger{color:var(--bad);border-color:#f0c4b8}
.btn.big{padding:14px 18px;font-size:17px;min-height:54px}.btn.sm{padding:5px 10px;min-height:32px;font-size:13px}.btn.icon{padding:6px 10px;min-height:36px}
.btn.arm{background:var(--bad);border-color:var(--bad);color:#fff}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}.row.end{justify-content:flex-end}.grow{flex:1}
.grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(210px,1fr))}
.grid.two{grid-template-columns:repeat(auto-fill,minmax(300px,1fr))}
.stat{display:block;background:#fff;border:1px solid var(--line);border-radius:var(--r);padding:16px;color:var(--ink)}
.stat b{display:block;font-size:34px;line-height:1.1}.stat span{color:var(--soft);font-size:14px;font-weight:600}
.stat.warn{border-color:#ecd28e;background:var(--warn-soft)}.stat.bad{border-color:#f0c4b8;background:var(--bad-soft)}
.dot{display:inline-block;width:10px;height:10px;border-radius:50%;background:#b8c0cb;flex:none}
.dot.ok{background:var(--ok)}.dot.warn{background:#e0a422}.dot.bad{background:var(--bad)}
.chips{display:flex;gap:8px;flex-wrap:wrap}
.chip{display:inline-flex;align-items:center;gap:5px;border:1px solid var(--line);background:#fff;border-radius:20px;padding:6px 12px;font-size:14px;font-weight:600;cursor:pointer;user-select:none}
.chip.static{cursor:default;background:#f1f3f6;border-color:transparent;font-size:13px;padding:3px 10px}
.pick{position:absolute;opacity:0;pointer-events:none}
.pick:checked+.chip,.chip.on{background:var(--accent);border-color:var(--accent);color:#fff}
.pick:focus-visible+.chip,.pick:focus-visible+.tile{outline:2px solid var(--accent);outline-offset:2px}
.tile{display:flex;flex-direction:column;align-items:center;gap:6px;border:2px solid var(--line);border-radius:var(--r);padding:14px 8px;cursor:pointer;background:#fff;text-align:center;font-weight:700}
.pick:checked+.tile{border-color:var(--accent);background:var(--accent-soft)}
.logo{display:inline-flex;align-items:center;justify-content:center;width:42px;height:42px;border-radius:50%;color:#fff;font-weight:800;font-size:19px;flex:none}
.logo.sm{width:30px;height:30px;font-size:14px}
.bar{height:8px;background:#edf0f4;border-radius:8px;overflow:hidden;margin:4px 0}.bar i{display:block;height:100%;background:var(--accent);border-radius:8px}
.bar.warn i{background:#e0a422}.bar.bad i{background:var(--bad)}
label.f{display:block;font-weight:700;font-size:14px;margin:12px 0 5px}
input[type=text],input[type=password],input[type=number],input[type=time],input[type=url],select,textarea{width:100%;border:1px solid #cfd6df;border-radius:10px;padding:10px 12px;background:#fff}
textarea{min-height:92px;resize:vertical}textarea.big{min-height:120px;font-size:17px}
input:focus,select:focus,textarea:focus{outline:2px solid var(--accent);outline-offset:1px;border-color:var(--accent)}
.prow{display:flex;align-items:center;gap:12px;padding:12px 0;border-top:1px solid var(--line);flex-wrap:wrap}
.prow:first-of-type{border-top:0}.prow .grow{min-width:150px}
dialog.dlg{border:0;border-radius:16px;padding:20px;width:min(520px,calc(100vw - 24px));max-height:calc(100vh - 24px);overflow:auto;box-shadow:0 20px 60px rgba(20,30,50,.3);color:var(--ink)}
dialog.dlg::backdrop{background:rgba(20,30,50,.45)}
details.card>summary{cursor:pointer}
.btn.busy{opacity:.6;pointer-events:none}
.switch{position:relative;display:inline-block;width:50px;height:28px;flex:none}
.switch button{position:absolute;inset:0;border:0;border-radius:28px;background:#c9d0da;cursor:pointer;padding:0}
.switch button::after{content:"";position:absolute;top:3px;left:3px;width:22px;height:22px;border-radius:50%;background:#fff;transition:left .15s}
.switch.on button{background:var(--ok)}.switch.on button::after{left:25px}
.steps{display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:14px}.steps .arrow{color:var(--soft)}
.item{border:1px solid var(--line);border-radius:var(--r);background:#fff;padding:14px;margin:0 0 10px}
.item.sel{border-color:var(--accent)}
.item .head{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.item .title{font-weight:800;font-size:16px;flex:1;min-width:140px;overflow-wrap:anywhere}
.body{white-space:pre-wrap;overflow-wrap:anywhere;background:#f8f9fb;border-radius:10px;padding:12px;margin:10px 0;max-height:320px;overflow:auto;font-size:15px}
.body.short{max-height:120px}
.body table{border-collapse:collapse;white-space:normal;display:block;overflow-x:auto}.body td,.body th{border:1px solid var(--line);padding:5px 8px;text-align:left}
details>summary{cursor:pointer;font-weight:700;padding:6px 0;list-style:none}details>summary::-webkit-details-marker{display:none}
details>summary::before{content:"▸ ";color:var(--soft)}details[open]>summary::before{content:"▾ "}
.help{font-size:13px;color:var(--soft);margin:4px 0 0}
.q{display:inline-flex;align-items:center;justify-content:center;width:20px;height:20px;border-radius:50%;background:#e6eaf0;color:var(--soft);font-size:12px;font-weight:800;cursor:help;border:0;position:relative}
.q:focus::after,.q:hover::after{content:attr(data-tip);position:absolute;top:26px;left:50%;transform:translateX(-50%);background:#1c2430;color:#fff;font-weight:500;font-size:13px;line-height:1.45;padding:8px 10px;border-radius:8px;width:230px;z-index:20;text-align:left;white-space:normal}
.wiz [data-step]{display:none}.wiz [data-step].show{display:block}
.wizdots{display:flex;gap:6px;margin:0 0 12px}.wizdots i{flex:1;height:5px;border-radius:5px;background:var(--line)}.wizdots i.on{background:var(--accent)}
.todo{display:flex;flex-direction:column;gap:10px}
.check{display:flex;gap:10px;align-items:flex-start;padding:8px 0}.check .mark{width:24px;height:24px;border-radius:50%;border:2px solid #c5ccd6;flex:none;display:flex;align-items:center;justify-content:center;font-size:13px;color:#fff}
.check.done .mark{background:var(--ok);border-color:var(--ok)}.check.done .mark::after{content:"✓"}
.pm{display:inline-flex;align-items:center;gap:0}.pm button{width:44px;height:44px;border:1px solid var(--line);background:#fff;font-size:22px;font-weight:700;cursor:pointer}
.pm button:first-child{border-radius:10px 0 0 10px}.pm button:last-child{border-radius:0 10px 10px 0}.pm b{min-width:64px;text-align:center;border-top:1px solid var(--line);border-bottom:1px solid var(--line);height:44px;line-height:42px;font-size:18px}
.hide{display:none!important}.inline{display:inline}
@media(max-width:760px){
 .shell{display:block}.menu{position:fixed;bottom:0;left:0;right:0;top:auto;width:auto;height:auto;flex-direction:row;padding:4px 2px calc(4px + env(safe-area-inset-bottom));border-right:0;border-top:1px solid var(--line);z-index:10;gap:0}
 .menu .brand{display:none}.menu a{flex:1;flex-direction:column;gap:1px;padding:5px 0;font-size:11px;min-width:0;position:relative;border-radius:8px}
 .menu a .ic{font-size:20px}.menu a .n{position:absolute;top:1px;right:calc(50% - 22px);margin:0;font-size:10px;padding:0 5px;min-width:16px}
 .page{padding:14px 12px 90px}.top{padding:10px 12px}.top h1{font-size:16px}.foot{padding-bottom:90px}
 .stat b{font-size:28px}.grid{grid-template-columns:repeat(2,minmax(0,1fr))}.grid.two{grid-template-columns:1fr}
 .top .wide{display:none}
}
"""

JS = r"""
(function(){
function $(s,r){return (r||document).querySelector(s)}function $$(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s))}
// 복사 버튼
document.addEventListener('click',function(ev){var b=ev.target.closest?ev.target.closest('[data-copy]'):null;if(!b)return;(function(){
  var src=b.dataset.copy, text=src.charAt(0)==='#'?($(src).value||$(src).textContent):src, old=b.textContent;
  function done(){b.textContent='복사했어요 ✓';setTimeout(function(){b.textContent=old},1500)}
  if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(text).then(done)}
  else{var t=document.createElement('textarea');t.value=text;document.body.appendChild(t);t.select();try{document.execCommand('copy');done()}catch(e){}t.remove()}
})()});
// 두 번 눌러야 지워지는 버튼
$$('[data-twice]').forEach(function(b){var armed=false,old=b.textContent;b.addEventListener('click',function(ev){
  if(armed)return;ev.preventDefault();armed=true;b.textContent=b.dataset.twice;b.classList.add('arm');
  setTimeout(function(){armed=false;b.textContent=old;b.classList.remove('arm')},3000)})});
// 누르면 보이는 것
$$('[data-show]').forEach(function(b){b.addEventListener('click',function(){$$(b.dataset.show).forEach(function(x){x.classList.toggle('hide')});
  var f=b.dataset.focus&&$(b.dataset.focus);if(f)f.focus()})});
// 칩을 누르면 입력칸에 넣기
$$('[data-fill]').forEach(function(b){b.addEventListener('click',function(){var t=$(b.dataset.fill);t.value=b.dataset.text;t.focus();t.dispatchEvent(new Event('input'))})});
// 명령: 주소가 있으면 웹 버튼을 보인다
var cmd=$('#cmdtext');if(cmd){var web=$('#webrow');function sync(){if(web)web.classList.toggle('hide',!/https:\/\/\S+/.test(cmd.value))}cmd.addEventListener('input',sync);sync()}
// 연결: [연결] 을 누르면 작은 창
$$('[data-open]').forEach(function(b){b.addEventListener('click',function(){var d=$(b.dataset.open);if(!d)return;
  if(d.showModal)d.showModal();else d.setAttribute('open','');var i=$('input[data-code]',d);if(i)i.focus()})});
$$('dialog.dlg').forEach(function(d){$$('[data-close]',d).forEach(function(x){x.addEventListener('click',function(){if(d.close)d.close();else d.removeAttribute('open')})});
  d.addEventListener('click',function(ev){if(ev.target===d&&d.close)d.close()})});
// 연결: 붙여 넣은 코드의 앞글자로 어느 회사 것인지 알아본다
var pl=$('#providers');if(pl){var pre=JSON.parse(pl.dataset.prefixes||'[]');
  function guess(v){var best=0,hit=[];pre.forEach(function(p){if(v.indexOf(p[0])===0){if(p[0].length>best){best=p[0].length;hit=[p]}else if(p[0].length===best)hit.push(p)}});return hit}
  $$('input[data-code]').forEach(function(inp){var box=$('[data-guess]',inp.form);inp.addEventListener('input',function(){
    var v=inp.value.trim(),hit=guess(v),mine=inp.dataset.code;box.classList.add('hide');box.textContent='';
    if(!hit.length||mine==='other'||hit.some(function(h){return h[1]===mine}))return;
    var h=hit[0],t=document.createElement('span');t.className='grow';t.textContent='이건 '+h[2]+' 의 연결 코드 같아요. '+h[2]+' 로 연결할까요?';
    var go=document.createElement('button');go.type='button';go.className='btn sm primary';go.textContent=h[2]+' 로 연결';
    go.addEventListener('click',function(){var to=$('#dlg-'+h[1]),me=inp.closest('dialog');if(!to)return;var ti=$('input[data-code]',to);ti.value=v;inp.value='';
      if(me&&me.close)me.close();if(to.showModal)to.showModal();else to.setAttribute('open','');ti.dispatchEvent(new Event('input'));ti.focus()});
    box.appendChild(t);box.appendChild(go);box.classList.remove('hide')})})}
// 누르면 «…하는 중» — 두 번 눌리지 않게
(function(){var w=$('[data-live]');if(!w)return;setInterval(function(){if(w.contains(document.activeElement)||document.hidden)return;fetch(w.dataset.live,{credentials:'same-origin'}).then(function(r){return r.ok?r.text():null}).then(function(t){if(t===null||t===w.dataset.last||w.contains(document.activeElement))return;w.dataset.last=t;w.innerHTML=t}).catch(function(){})},5000)})();
$$('form[data-busy]').forEach(function(f){f.addEventListener('submit',function(){var b=$('button.primary',f);if(b){b.textContent=f.dataset.busy;b.classList.add('busy')}})});
// 루틴 만들기: 템플릿을 고르면 단계가 채워진다
var rt=$('#newroutine');if(rt){$$('input[name=tmpl]',rt).forEach(function(r){r.addEventListener('change',function(){
    var d=JSON.parse(r.dataset.steps);$('#rname',rt).value=r.dataset.name==='빈 루틴'?'':r.dataset.name;
    for(var i=0;i<3;i++){var s=d[i]||['',''];$('#st'+i,rt).value=s[0];$('#sp'+i,rt).value=s[1];$('#stepbox'+i,rt).classList.toggle('hide',!d[i])}
    $('#addstep',rt).classList.toggle('hide',d.length>=3);
    var w=$('input[name=when][value='+r.dataset.when+']',rt);if(w)w.checked=true;whenSync()})});
  function whenSync(){var c=$('input[name=when]:checked',rt);$('#customwhen',rt).classList.toggle('hide',!c||c.value!=='custom')}
  $$('input[name=when]',rt).forEach(function(r){r.addEventListener('change',whenSync)});
  $('#addstep',rt).addEventListener('click',function(){for(var i=0;i<3;i++){var b=$('#stepbox'+i,rt);if(b.classList.contains('hide')){b.classList.remove('hide');if(i===2)this.classList.add('hide');return}}});whenSync()}
// 승인함: 여러 건 고르기
var rv=$('#review');if(rv){var boxes=$$('input[data-pick]',rv),many=$('#many',rv);
  function count(){var n=boxes.filter(function(b){return b.checked}).length;if(many){many.classList.toggle('hide',n<2);$('#manyn',many).textContent=n}
    boxes.forEach(function(b){b.closest('.item').classList.toggle('sel',b.checked)})}
  boxes.forEach(function(b){b.addEventListener('change',count)});count()}
// 기록: 거르는 칩
var rec=$('#records');if(rec){$$('[data-filter]',rec).forEach(function(c){c.addEventListener('click',function(){
    $$('[data-filter]',rec).forEach(function(x){x.classList.remove('on')});c.classList.add('on');var f=c.dataset.filter,v=c.dataset.value||'',n=0;
    $$('.item',rec).forEach(function(it){var ok=f==='all'||(f==='today'&&it.dataset.today==='1')||(f==='failed'&&it.dataset.status==='failed')||(f==='ai'&&it.dataset.ai===v);it.classList.toggle('hide',!ok);if(ok)n++});
    $('#noresult',rec).classList.toggle('hide',n>0)})})}
// +/- 버튼
$$('.pm').forEach(function(p){var inp=$('input',p),b=$('b',p);$$('button',p).forEach(function(btn){btn.addEventListener('click',function(){
    var v=Math.max(+p.dataset.min,Math.min(+p.dataset.max,(+inp.value||0)+(+btn.dataset.d)));inp.value=v;b.textContent=v+'편';p.closest('form').submit()})})});
})();
"""
