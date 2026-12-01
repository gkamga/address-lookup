'use strict';
const $ = id => document.getElementById(id);
const state = {me:null,counties:[],jobs:[],preview:null,detail:null,detailKey:'',recordsKey:'',polling:false};
const labels = {queued:'Queued',running:'In progress',paused:'Paused',interrupted:'Interrupted',completed:'Completed',partial:'Partial results',failed:'Failed',draft:'Ready to start'};
const node = (tag,text,cls) => {const el=document.createElement(tag);if(text!==undefined&&text!==null)el.textContent=String(text);if(cls)el.className=cls;return el;};
const num = value => Number(value||0).toLocaleString();
const date = value => value ? new Date(value*1000).toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'}) : '—';
const showError = (message,id='global-error') => {$(id).textContent=message;$(id).hidden=!message;};
async function api(path,options={}){
  const response=await fetch('/api'+path,{credentials:'same-origin',...options});
  if(!response.ok){let body;try{body=await response.json();}catch{body={};}const detail=body.detail;throw new Error(typeof detail==='string'?detail:response.status===401?'Please sign in again.':`The request could not be completed (${response.status}).`);}
  return response.status===204?null:response.json();
}
function badge(status){return node('span',labels[status]||status,'badge '+status);}
function button(text,fn,cls='secondary'){const b=node('button',text,'button '+cls);b.type='button';b.addEventListener('click',fn);return b;}
function download(job){const link=node('a',job.status==='completed'?'Download results CSV':`Download saved CSV (${num(job.export_count)})`,'button primary');link.href='/api/jobs/'+job.id+'/results.csv';link.download='';return link;}
function county(){const value=$('county-input').value.trim().toLowerCase();return state.counties.find(item=>item.name.toLowerCase()===value||item.key===value);}
function resetPreview(){
  const previous=state.preview;state.preview=null;$('preview').hidden=true;showError('','upload-error');
  if(previous)api('/jobs/'+previous.id,{method:'DELETE'}).catch(()=>{});
}
function renderService(){
  const worker=state.me.worker;let message='';
  if(worker.draining)message='The owner is stopping the app. Current work is being saved; new submissions are paused.';
  else if(!worker.online)message='The lookup worker is offline. Your jobs are saved and will wait until the owner starts it.';
  $('service-note').textContent=message;$('service-note').hidden=!message;
  $('start-button').disabled=worker.draining;
}
function renderPreview(preview){
  state.preview=preview;$('preview').hidden=false;
  const v=preview.validation;
  $('preview-summary').textContent=`${num(v.accepted)} names accepted · ${num(v.duplicates)} duplicates removed · ${num(v.blank)} blank rows skipped`;
  $('preview-names').replaceChildren(...preview.entries.slice(0,8).map(entry=>node('li',entry.name)));
  if(preview.entries.length>8)$('preview-names').append(node('li',`+${preview.entries.length-8} more`));
  $('preview-limit').textContent=`${preview.county_name} · Up to ${num(preview.record_limit)} property records per name. Results beyond this limit are reported in your summary.`;
  $('preview').scrollIntoView({behavior:'smooth',block:'nearest'});
}
$('county-input').addEventListener('input',()=>{resetPreview();const selected=county();$('county-note').textContent=selected?.verification_status==='needs_review'?'Some record formats in this county are still under review. Any extraction errors will be reported.':selected?'Selected: '+selected.name:'Choose a county from the available list.';});
$('csv-file').addEventListener('change',()=>{
  resetPreview();const file=$('csv-file').files[0];$('file-name').textContent=file?file.name:'Drop your CSV here';$('file-hint').textContent=file?`${num(file.size)} bytes · click to choose a different file`:'or click to choose a file';
});
for(const event of ['dragenter','dragover'])$('dropzone').addEventListener(event,e=>{e.preventDefault();$('dropzone').classList.add('drag');});
for(const event of ['dragleave','drop'])$('dropzone').addEventListener(event,()=>{$('dropzone').classList.remove('drag');});
$('dropzone').addEventListener('drop',e=>{e.preventDefault();if(e.dataTransfer.files.length){$('csv-file').files=e.dataTransfer.files;$('csv-file').dispatchEvent(new Event('change'));}});
$('upload-form').addEventListener('submit',async e=>{
  e.preventDefault();showError('','upload-error');resetPreview();const selected=county();const file=$('csv-file').files[0];
  if(!selected)return showError('Choose a county from the suggestions.','upload-error');
  if(!file)return showError('Choose a CSV file.','upload-error');
  if(!file.name.toLowerCase().endsWith('.csv'))return showError('Choose a .csv file containing an owner_name column.','upload-error');
  if(file.size>state.me.upload_max_bytes)return showError('This file exceeds the upload size limit.','upload-error');
  const data=new FormData();data.append('county',selected.key);data.append('file',file);
  $('review-button').disabled=true;$('review-button').textContent='Reviewing…';
  try{renderPreview(await api('/uploads',{method:'POST',body:data}));}catch(err){showError(err.message,'upload-error');}
  finally{$('review-button').disabled=false;$('review-button').textContent='Review file';}
});
$('start-button').addEventListener('click',async()=>{
  if(!state.preview)return;$('start-button').disabled=true;$('start-button').textContent='Adding to queue…';
  try{const job=await api('/jobs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({preview_id:state.preview.id})});state.preview=null;$('preview').hidden=true;location.hash='job/'+job.id;await refresh();}
  catch(err){showError(err.message,'upload-error');}
  finally{$('start-button').disabled=false;$('start-button').textContent='Start lookup';}
});
function renderJobs(){
  $('job-count').textContent=state.jobs.length;
  const card=node('div',null,'card table-wrap');
  if(!state.jobs.length){const empty=node('div',null,'empty');empty.append(node('h2','Your first lookup starts here'),node('p','Upload owner names to search county property records.'));const a=node('a','New lookup','button primary');a.href='#new';empty.append(a);card.append(empty);$('jobs-list').replaceChildren(card);return;}
  const table=node('table',null,'job-table');const head=node('thead');const row=node('tr');for(const title of ['Lookup','Status','Records','Created'])row.append(node('th',title));head.append(row);table.append(head);const body=node('tbody');
  for(const job of state.jobs){const tr=node('tr');const name=node('td');const link=node('a',job.county_name);link.href='#job/'+job.id;name.append(link,node('small',`${job.filename} · ${num(job.names_count)} names`));const status=node('td');status.append(badge(job.status));if(job.limited_names)status.append(node('small','Record limit applied'));tr.append(name,status,node('td',num(job.parcels_found)),node('td',date(job.created)));body.append(tr);}
  table.append(body);card.append(table);$('jobs-list').replaceChildren(card);
}
async function resume(job,b){b.disabled=true;try{await api('/jobs/'+job.id+'/resume',{method:'POST'});state.detailKey='';await refresh();}catch(err){showError(err.message);}finally{b.disabled=false;}}
function renderDetail(job){
  const content=document.createDocumentFragment();const heading=node('div',null,'detail-heading');const title=node('div');title.append(node('p','LOOKUP RESULTS','eyebrow'),node('h1',job.county_name),node('p',`${job.filename} · Created ${date(job.created)}`));const actions=node('div',null,'actions');
  if(job.download_ready)actions.append(download(job));
  if(job.can_resume){let b;b=button(['partial','failed'].includes(job.status)?'Retry unfinished work':'Resume lookup',()=>resume(job,b));actions.append(b);}
  heading.append(title,actions);content.append(heading);
  const stats=node('div',null,'card stats');for(const [label,value] of [['Names processed',`${num(job.names_done)} / ${num(job.names_count)}`],['Records collected',num(job.parcels_found)],['Matches found',num(job.matched_count)],['Parcel errors',num(job.failed_parcels)]]){const stat=node('div',null,'stat');stat.append(node('span',label),node('strong',value));stats.append(stat);}content.append(stats);
  const progress=node('section',null,'card job-status');const line=node('div',null,'status-line');line.append(badge(job.status),node('span',`Last activity ${date(job.updated)}`));progress.append(line);
  if(['queued','running'].includes(job.status)){const meter=node('progress');meter.max=Math.max(1,job.names_count);meter.value=job.names_done;meter.setAttribute('aria-label','Names processed');progress.append(meter);}
  let description={queued:`Position ${job.queue_position} in the queue. Your file is saved; you can return later.`,running:`${job.current_name||'Preparing lookup'}${job.stage?' · '+job.stage:''}`,paused:'The app stopped safely. Resume to continue from saved progress.',interrupted:'The worker was interrupted. Committed records are preserved; resume to continue.',partial:'Some searches or parcels failed. Download the validated rows or retry unfinished work.',failed:'The lookup could not finish. Review the issues below and retry.',completed:job.parcels_found?'The selected searches are complete. Your CSV is ready.':'All selected searches completed successfully with no matching properties.'}[job.status]||job.status;
  progress.append(node('p',description));content.append(progress);
  if(job.limited_names){const notice=node('div',`The ${num(job.record_limit)}-record limit applied to ${num(job.limited_names)} name(s). ${num(job.matched_count)} matches were found; ${num(job.parcels_found)} records were collected. The limit is separate from any failed searches.`,'notice warning');content.append(notice);}
  if(job.cached_names)content.append(node('p',`${num(job.cached_names)} name(s) used previously validated results within the cache period.`,'field-note'));
  if(job.error)content.append(node('div',job.error,'notice warning'));
  if(job.issues?.length){const card=node('section',null,'card');const h=node('div',null,'section-heading');h.append(node('h2','Limits and issues'));card.append(h);const list=node('ul',null,'issue-list');for(const issue of job.issues){const item=node('li');item.append(node('strong',issue.name),node('span',issue.message?' — '+issue.message:''));for(const [pid,message] of Object.entries(issue.parcels||{}))item.append(node('p',`Parcel ${pid}: ${message}`));list.append(item);}card.append(list);content.append(card);}
  const results=node('section',null,'card table-wrap');results.id='records-panel';results.tabIndex=0;results.setAttribute('aria-label','Property records; scroll horizontally for all columns');const h=node('div',null,'section-heading');h.append(node('h2','Record preview'),node('p','First 10 records · scroll sideways for all columns'));results.append(h,node('p',job.parcels_found?'Loading records…':'Records will appear here after a parcel is saved.','field-note'));content.append(results);
  const bottom=node('div',null,'detail-bottom');bottom.append(node('span','Your results are private to your account.'));
  if(['completed','partial','failed','paused','interrupted'].includes(job.status))bottom.append(button('Delete job',async()=>{if(!confirm('Permanently delete this job, its uploaded file, and results?'))return;try{await api('/jobs/'+job.id,{method:'DELETE'});location.hash='jobs';await refresh();}catch(err){showError(err.message);}},'danger'));content.append(bottom);
  $('job-detail').replaceChildren(content);state.recordsKey='';
}
function renderRecords(records){
  const panel=$('records-panel');if(!panel)return;panel.querySelectorAll('p.field-note,table').forEach(el=>el.remove());
  if(!records.length){panel.append(node('p','No property records have been collected.','field-note'));return;}
  const table=node('table',null,'job-table records-table');const head=node('thead');const header=node('tr');for(const title of ['Owner','Property address','Mailing city / state / ZIP','Subdivision'])header.append(node('th',title));head.append(header);table.append(head);const body=node('tbody');
  for(const record of records){const row=node('tr');const owner=node('td',(record.owners||[]).join('; '));if(/^https?:\/\//.test(record.source_url||'')){const a=node('a','County record');a.href=record.source_url;a.target='_blank';a.rel='noopener noreferrer';const small=node('small');small.append(a);owner.append(small);}row.append(owner,node('td',record.property_address),node('td',[record.city,record.state,record.zip_code].join(' ')),node('td',record.subdivision));body.append(row);}table.append(body);panel.append(table);
}
function route(){
  window.scrollTo(0,0);
  const hash=location.hash.slice(1)||'new';$('new-view').hidden=hash!=='new';$('jobs-view').hidden=hash!=='jobs';$('detail-view').hidden=!hash.startsWith('job/');$('nav-new').classList.toggle('active',hash==='new');$('nav-jobs').classList.toggle('active',hash!=='new');
  if(!['new','jobs'].includes(hash)&&!/^job\/[a-f0-9]{32}$/.test(hash)){location.hash='jobs';return;}
  if(hash.startsWith('job/')&&state.detail?.id!==hash.slice(4)){$('job-detail').replaceChildren(node('p','Loading lookup…','notice'));state.detailKey='';}
  refresh();
}
async function refresh(){
  if(state.polling)return;state.polling=true;
  try{
    const [me,jobs]=await Promise.all([api('/me'),api('/jobs')]);state.me=me;state.jobs=jobs;renderService();renderJobs();showError('');
    const hash=location.hash.slice(1);if(/^job\/[a-f0-9]{32}$/.test(hash)){const job=await api('/jobs/'+hash.slice(4));if(location.hash.slice(1)!==hash)return;state.detail=job;const key=JSON.stringify(job);if(key!==state.detailKey){renderDetail(job);state.detailKey=key;}const recordsKey=job.id+':'+job.parcels_found+':'+job.updated;if(recordsKey!==state.recordsKey){renderRecords(await api('/jobs/'+job.id+'/records'));state.recordsKey=recordsKey;}}
  }catch(err){showError(err instanceof TypeError?'The app is currently unreachable. Saved jobs will be available when the owner starts it again.':err.message);}
  finally{state.polling=false;}
}
async function init(){
  try{const [me,counties]=await Promise.all([api('/me'),api('/counties')]);state.me=me;state.counties=counties;$('account').textContent=me.email;$('limits-copy').textContent=`Up to ${num(me.max_names)} names per file and ${num(me.record_limit)} property records per name. Limits are shown in your results.`;$('upload-limit').textContent=`CSV files up to ${num(me.upload_max_bytes/1024)} KB`;$('county-options').replaceChildren(...counties.map(county=>{const option=node('option');option.value=county.name;return option;}));renderService();route();setInterval(refresh,3000);}catch(err){showError(err.message);$('review-button').disabled=true;}}
window.addEventListener('hashchange',route);window.addEventListener('online',refresh);init();
document.querySelector('.skip').addEventListener('click',event=>{event.preventDefault();$('main').focus();});
