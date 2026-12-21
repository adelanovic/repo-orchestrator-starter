'use strict';
const $ = selector => document.querySelector(selector);
const labels = {all:'All projects',attention:'Needs attention',healthy:'Healthy',other:'Waiting / unknown',
                unknown:'Unknown',waiting:'Waiting'};
const date = stamp => new Date(stamp).toLocaleString([], {month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});
let projects = {}, filter = 'all', selected;
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function badge(status) { return el('span', labels[status] || status, 'badge '+status); }
function action(active, click) {
  const b = el('button');
  b.setAttribute('aria-pressed', String(active));
  b.onclick = click;
  return b;
}
function link(text, url) {
  if (!/^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/(actions\/runs|pull)\/\d+$/.test(url))
    return el('b', text);
  const a = el('a', text);
  a.href = url;
  a.rel = 'noreferrer';
  a.target = '_blank';
  return a;
}
// Model output is untrusted. Only create known elements and literal text nodes.
function inlineReview(node, text) {
  let start = 0;
  for (const token of text.matchAll(/`([^`]+)`|\*\*([^*]+)\*\*/g)) {
    node.append(text.slice(start, token.index));
    node.append(token[1] ? el('code',token[1]) : el('strong',token[2]));
    start = token.index + token[0].length;
  }
  node.append(text.slice(start));
}

function reviewCard(review) {
  const card = el('article',null,'advice');
  const header = el('div',null,'bar');
  header.append(link('PR #'+review.number,review.url),el('small',review.model+' / '+review.sha));
  card.append(header);
  let list, paragraph;
  for (const raw of review.advice.split(/\r?\n/)) {
    let line = raw.trim();
    if (!line) {
      list = paragraph = null;
      continue;
    }
    const bullet = line.match(/^(?:[-*+]|\d+[.)])\s+(.+)/);
    if (bullet) {
      const tag = /^\d/.test(line) ? 'ol' : 'ul';
      if (list?.localName !== tag) {
        list = el(tag);
        card.append(list);
      }
      const item = el('li');
      inlineReview(item,bullet[1]);
      list.append(item);
      paragraph = null;
      continue;
    }
    list = null;
    const heading = line.match(/^#{1,6}\s+(.+)/);
    const label = line.match(/^(?:\*\*([^*]+?):\*\*|\*\*([^*]+?)\*\*:|(Verdict|Findings|Defects|Suggestions|Verification step|Blockers):)\s*(.*)$/i);
    if (heading || label) {
      const title = heading ? heading[1] : label[1] || label[2] || label[3];
      const h = el('h4');
      inlineReview(h,title);
      card.append(h);
      paragraph = null;
      line = heading ? '' : label[4];
      if (!line) continue;
    }
    if (!paragraph) {
      paragraph = el('p');
      card.append(paragraph);
    } else paragraph.append(' ');
    inlineReview(paragraph,line);
  }
  return card;
}

function details() {
  const box = $('#details');
  box.replaceChildren();
  if (!selected) return box.append(el('p','Select a repository to view its checks.'));
  const {latest,history,recurring} = projects[selected];
  const head = el('div',null,'bar');
  head.append(el('h2',selected),badge(latest.status));
  box.append(head, el('p', date(latest.time)+(latest.sha ? ' · '+latest.sha : '')));
  for (const note of latest.actions) box.append(el('div',note,'note'));
  for (const [issue,n] of Object.entries(recurring)) box.append(el('p',issue+' · '+n+' separate incidents'));
  const {automatic, reviews = []} = projects[selected];
  if (automatic) {
    box.append(el('h3','Automatic Sonnet reviews'));
    const status = !automatic.time ? 'Waiting for first check' :
      automatic.deferred ? automatic.deferred+' reviews deferred until the next UTC day' :
      automatic.failed ? 'Review check failed. Retrying on the next scan.' :
      latest.pulls === 0 ? 'No open PRs to review' :
      reviews.length + ' reviewed / ' + (latest.pulls ?? 'unknown') + ' open';
    box.append(el('p',status + (automatic.time ? ' / Last check '+date(automatic.time) : '')));
  }
  if (reviews.length) box.append(el('h3','AI review / advisory'));
  for (const review of reviews) box.append(reviewCard(review));
  box.append(el('h3','Latest checks'));
  if (!latest.checks.length) box.append(el('p','No push checks or monitored outcomes found.'));
  for (const c of latest.checks) {
    const row = el('div',null,'check'), line = el('div',null,'bar');
    line.append(link(c.name,c.url),el('small',c.state.replaceAll('_',' ')));
    row.append(line,el('p',c.group+(c.detail?' · '+c.detail:'')));
    box.append(row);
  }
  box.append(el('h3','Recent activity'));
  for (const e of history.slice(0,8)) {
    const row = el('div',null,'check'), line = el('div',null,'bar');
    line.append(link(e.kind === 'repair'?'Repair · '+e.status:labels[e.status],e.url),el('small',date(e.time)));
    row.append(line);
    if (e.issues.length) row.append(el('p',e.issues.join(', ')));
    box.append(row);
  }
}
function render() {
  const entries = Object.entries(projects);
  const matches = (key,p) => key === 'all' || (key === 'other' ?
    ['waiting','unknown'].includes(p.latest.status) : key === p.latest.status);
  $('#metrics').replaceChildren();
  for (const key of ['all','attention','healthy','other']) {
    const b = action(filter === key,()=>{filter=key;render();$('#metrics button[aria-pressed=true]').focus();});
    b.append(el('span',labels[key]),el('b',entries.filter(([,p])=>matches(key,p)).length));
    $('#metrics').append(b);
  }
  const visible = entries.filter(([name,p])=>matches(filter,p) &&
      name.toLowerCase().includes($('#search').value.toLowerCase()));
  const rank = {attention:0,waiting:1,unknown:2,healthy:3};
  visible.sort((a,b)=>rank[a[1].latest.status]-rank[b[1].latest.status]);
  if (!visible.some(([name])=>name===selected)) selected = visible[0]?.[0];
  $('#list').replaceChildren();
  if (!visible.length) $('#list').append(el('footer',entries.length?'No matching projects.':'Waiting for scan results.'));
  for (const [name,{latest,history}] of visible) {
    const b = action(name===selected,()=>{
      selected=name;render();$('#list button[aria-pressed=true]').focus({preventScroll:true});
      if (innerWidth<=980) $('#details').scrollIntoView({block:'start'});
    });
    b.className='row';
    const identity = el('div'), strip = el('span',null,'strip');
    const pr = latest.pulls == null ? '' : ' · '+latest.pulls+(latest.more?'+':'')+' open PRs';
    identity.append(el('b',name),el('small',latest.checks.length+(latest.checks.length===1?' check':' checks')+pr));
    const scans = history.filter(e=>e.kind==='scan').slice(0,18).reverse();
    strip.setAttribute('aria-label',scans.filter(e=>e.status==='attention').length+' of '+scans.length+' scans needed attention');
    for (const e of scans) {
      const bar = el('i',null,e.status);
      bar.title=date(e.time)+' · '+labels[e.status];
      strip.append(bar);
    }
    if (projects[name].automatic) {
      const auto = projects[name].automatic;
      const count = projects[name].reviews.length;
      const summary = auto.deferred ? 'Daily limit reached' : auto.failed ? 'Review error' : !auto.time ? 'Waiting for first check' :
        auto.overdue ? 'Check overdue' :
        count ? count+' reviewed' : latest.pulls ? 'Review pending' : 'Last check '+date(auto.time);
      identity.append(el('small','Sonnet / '+summary,'auto-review'));
    }
    b.append(identity,badge(latest.status),strip);
    $('#list').append(b);
  }
  details();
}
async function refresh() {
  try {
    const response = await fetch('/api/status');
    if (!response.ok) throw Error();
    const data = await response.json();
    $('#mode').textContent = data.sample?'Sample data':'Live · read only';
    $('#time').textContent = data.error?'Scan error · showing saved results':data.sample?
      'Example incidents · connect your projects to start':data.scanning?'Scanning…':
      'Scans every '+Math.round(data.interval/60)+' min';
    for (const project of Object.values(data.projects)) {
      const auto = project.automatic;
      if (auto?.time) auto.overdue = Date.now()-Date.parse(auto.time)>25*60000;
    }
    if (JSON.stringify(projects)!==JSON.stringify(data.projects) || !$('#metrics').children.length) {
      projects=data.projects;render();
    }
  } catch { $('#time').textContent='Disconnected · results may be stale'; }
}
$('#search').oninput=render;
$('#setup').onclick=()=>$('dialog').showModal();
$('#close').onclick=()=>$('dialog').close();
$('#generate').onclick=()=>{
  const config=Object.create(null);
  for (const line of $('#repos').value.trim().split(/\n/)) {
    const [repo,branch='main',...extra]=line.trim().split(/\s+/);
    if (!/^[\w-]+\/[\w.-]+$/.test(repo) || !/^[\w][\w./-]*$/.test(branch) || extra.length || config[repo]) {
      $('#message').textContent='Use a unique owner/repo and optional branch on each line.';return;
    }
    config[repo]={github:repo,branch,required_ci:[]};
  }
  const a=el('a');
  a.href=URL.createObjectURL(new Blob([JSON.stringify(config,null,2)],{type:'application/json'}));
  a.download='projects.local.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  $('#message').textContent='Configuration generated. Follow the steps below.';
};
refresh();
setInterval(refresh,15000);
