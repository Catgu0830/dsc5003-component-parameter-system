// Parameter-level review: each extracted parameter is approved or rejected individually.
document.addEventListener('DOMContentLoaded', async () => {
 const $=id=>document.getElementById(id);
 const node=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
 let page=1,totalPages=1,current=null,records=[],definitions=[],specPage=1,previewUrl=null,publishedComponent=null;
 const message=(id,text,error=false)=>{$(id).textContent=text;$(id).className='form-message '+(error?'error':'success');};
 const run=fn=>async()=>{try{await fn();}catch(e){const id=current?'detailMessage':'listMessage';message(id,e.message,true);const target=$(id);if(target)target.scrollIntoView({behavior:'smooth',block:'center'});}};
 const cell=(tr,value)=>{const td=node('td');if(value instanceof Node)td.append(value);else td.textContent=value??'-';tr.append(td);return td;};
 const button=(label,fn)=>{const b=node('button',label);b.className='secondary-button';b.type='button';b.onclick=run(fn);return b;};
 const request=async(path,method='GET',body)=> (await apiRequest(path,{method,body})).data;
 const modified=()=>records.some(p=>p.dirty||(p.review_status==='pending'&&!p.include)) || (current && ['Model','Manufacturer','Category'].some(k=>{const c=current.result.components[0];const expected=k==='Category'?getCategoryDisplayName(c.category):(c[k.toLowerCase()]||'');return $('identity'+k).value!==expected;}));
 const leave=()=>!current||!modified()||window.confirm('Discard unsaved changes to this file?');
 if(!getToken()){location.href='../login.html';return;}
 async function queue(){
  const data=await request(`/api/audit/tasks?page=${page}&page_size=20`);
  totalPages=Math.max(1,Math.ceil(data.total/20));$('reviewCount').textContent=`${data.total} pending file(s)`;
  $('pendingBody').replaceChildren();
  for(const t of data.items){const tr=node('tr');[t.task_id,t.original_filename||t.source_location||'Manual entry',t.extracted_model,t.source_type,t.param_count,formatHongKongTime(t.created_time)].forEach(v=>cell(tr,v));cell(tr,button('Review File',()=>open(t.task_id)));$('pendingBody').append(tr);}
  if(!data.items.length){const tr=node('tr');cell(tr,'No files waiting for review.').colSpan=7;$('pendingBody').append(tr);}
  $('pageInfo').textContent=`Page ${page} / ${totalPages}`;$('prevPage').disabled=page<=1;$('nextPage').disabled=page>=totalPages;
 }
 async function history(){
  const data=await request('/api/audit/logs?page_size=20');$('auditLogsBody').replaceChildren();
  for(const h of data.items){
   const tr=node('tr');
   [formatHongKongTime(h.audit_time),h.task_id,h.filename,h.raw_name,h.auditor,h.action==='approve'?'Approved':'Rejected',h.comment||''].forEach(v=>cell(tr,v));
   const actions=node('td');
   if(h.component_id)actions.append(button('Edit Parameters',()=>openPublishedEdit(h.component_id)));
   tr.append(actions);$('auditLogsBody').append(tr);
  }
  if(!data.items.length){const tr=node('tr');cell(tr,'No parameter decisions yet.').colSpan=8;$('auditLogsBody').append(tr);}
 }
 function addPublishedParameterRow(parameter){
  const row=node('div');row.className='parameter-row';
  const select=node('select');select.add(new Option('Select parameter',''));for(const d of definitions)select.add(new Option(d.display_name,d.parameter_id));if(parameter.parameter_id&&!definitions.some(d=>d.parameter_id===parameter.parameter_id))select.add(new Option(parameter.name||`Parameter ${parameter.parameter_id}`,parameter.parameter_id));select.value=parameter.parameter_id||'';select.disabled=true;
  const value=node('input');const rawValue=parameter.value??parameter.value_num??parameter.value_text??'';value.value=getDisplayValue(rawValue,parameter.unit);value.placeholder='Value';
  const unit=node('input');unit.value=getUnitDisplay(rawValue,parameter.unit)||parameter.unit||'';unit.placeholder='Unit, e.g. MHz';
  row.append(select,value,unit);$('publishedParameterRows').append(row);
 }
 async function openPublishedEdit(componentId){
  publishedComponent=await request('/api/components/'+componentId);
  $('publishedEditTitle').textContent=`${publishedComponent.model||'Component'} / ${publishedComponent.manufacturer||'-'}`;
  $('publishedParameterRows').replaceChildren();for(const p of publishedComponent.parameters||[])addPublishedParameterRow(p);
  $('publishedEditMessage').textContent='';$('publishedEditMessage').className='form-message';
  $('publishedEditPanel').hidden=false;$('publishedEditPanel').scrollIntoView({behavior:'smooth'});
 }
 if($('savePublishedParameters'))$('savePublishedParameters').onclick=run(async()=>{
  if(!publishedComponent)return;
  const parameters=[...$('publishedParameterRows').querySelectorAll('.parameter-row')].map(row=>{const id=row.querySelector('select').value;const value=row.querySelector('input').value.trim();const unit=row.querySelectorAll('input')[1].value.trim();return id&&value?{parameter_id:Number(id),value,unit:unit||null}:null;}).filter(Boolean);
  await request(`/api/audit/components/${publishedComponent.component_id}/parameters`,'PUT',{parameters});
  message('publishedEditMessage','Published parameters updated.');
  await history();
 });
 if($('closePublishedEdit'))$('closePublishedEdit').onclick=()=>{publishedComponent=null;$('publishedEditPanel').hidden=true;};
 async function open(id){
  if(!leave())return;
  current=await request('/api/audit/tasks/'+id);
  const c=current.result.components[0];
  records=c.parameters.map(p=>({...p,include:p.review_status!=='rejected',dirty:false})).sort((a,b)=>(a.source?.page||0)-(b.source?.page||0)||a.extraction_param_id-b.extraction_param_id);
  $('reviewPanel').hidden=false;$('reviewTaskId').textContent=current.original_filename||`#${id}`;
  $('detailMessage').textContent='';$('sourcePreview').hidden=true;
  $('taskInfo').replaceChildren();
  for(const [label,value] of [['File',current.original_filename||'Manual entry'],['Model',c.model],['Specifications',records.length],['Extraction',current.status]]){const d=node('div');d.className='task-info-item';d.append(node('strong',label),node('span',value));$('taskInfo').append(d);}
  $('identityModel').value=c.model||'';$('identityManufacturer').value=c.manufacturer||'';$('identityCategory').value=getCategoryDisplayName(c.category)||'';
  $('specPage').replaceChildren(new Option('All pages',''));[...new Set(records.map(p=>p.source?.page).filter(Boolean))].sort((a,b)=>a-b).forEach(p=>$('specPage').add(new Option('Page '+p,p)));
  $('specSearch').value='';specPage=1;render();$('reviewPanel').scrollIntoView({behavior:'smooth'});
 }
 function filtered(){const q=$('specSearch').value.toLowerCase(),p=$('specPage').value;return records.filter(r=>(!p||String(r.source?.page)===p)&&(r.raw_name+' '+r.raw_value).toLowerCase().includes(q));}
 async function reviewRow(p,action){
  if(!current)return;
  let comment='';
  if(action==='reject'){comment=window.prompt('Reason for rejecting this parameter:','')||'';comment=comment.trim();if(!comment)return;}
  if(action==='approve'&&!String(p.raw_value||'').trim())throw Error('Parameter value is empty');
  if(action==='approve'&&!current.component_id){
   await request(`/api/audit/tasks/${current.task_id}/identity`,'PUT',{model:$('identityModel').value,manufacturer:$('identityManufacturer').value,category:$('identityCategory').value});
  }
  const result=await request(`/api/audit/params/${p.extraction_param_id}`,'POST',{action,comment,parameter_id:p.parameter_id,parameter_name:p.custom_name||null,raw_name:p.raw_name,raw_value:p.raw_value,unit:p.unit||null});
  p.review_status=result.review_status;
  if(result.component_id)current.component_id=result.component_id;
  const refreshed=await request(`/api/audit/tasks/${current.task_id}`);
  if(refreshed?.review_revision)current.review_revision=refreshed.review_revision;
  message('detailMessage',`Parameter ${action==='approve'?'approved':'rejected'}.`);
  render();await queue();await history();
 }
 async function source(p){
  const r=await fetch(API_BASE_URL+`/api/tasks/${current.task_id}/source/page/${p}`,{headers:{Authorization:'Bearer '+getToken()}});if(!r.ok)throw Error('Unable to open source page');
  if(previewUrl)URL.revokeObjectURL(previewUrl);previewUrl=URL.createObjectURL(await r.blob());$('sourceImage').src=previewUrl;$('sourcePreview').hidden=false;$('sourcePreview').scrollIntoView({behavior:'smooth'});
 }
 function render(){
  const list=filtered();$('paramBody').replaceChildren();
  for(const p of list.slice((specPage-1)*20,specPage*20)){
   const tr=node('tr'),locked=p.review_status!=='pending';
   const include=node('input');include.type='checkbox';include.checked=p.include;include.disabled=locked;include.setAttribute('aria-label','Include '+p.raw_name);include.onchange=()=>{p.include=include.checked;};cell(tr,include);cell(tr,p.raw_name);
   const value=node('textarea');value.value=p.raw_value;value.disabled=locked;value.setAttribute('aria-label','Value '+p.raw_name);value.oninput=()=>{p.raw_value=value.value;p.dirty=true;};cell(tr,value);
   const select=node('select');select.add(new Option('Keep original specification',''));for(const d of definitions)select.add(new Option(d.display_name,d.parameter_id));
   if(p.parameter_id&&!definitions.some(d=>d.parameter_id===p.parameter_id))select.add(new Option(p.name,p.parameter_id));
   select.value=p.parameter_id||'';select.disabled=locked;select.setAttribute('aria-label','Classification '+p.raw_name);
   const custom=node('input');custom.value=p.custom_name||'';custom.placeholder='Or type a new parameter name';custom.disabled=locked;custom.setAttribute('aria-label','Custom parameter name '+p.raw_name);
   custom.oninput=()=>{p.custom_name=custom.value.trim();if(p.custom_name){p.parameter_id=null;select.value='';}p.dirty=true;};
   select.onchange=()=>{if(select.value){p.parameter_id=Number(select.value);p.custom_name='';custom.value='';}else p.parameter_id=null;p.dirty=true;};
   const classification=node('div');classification.className='classification-cell';classification.appendChild(select);classification.appendChild(custom);cell(tr,classification);
   const unit=node('input');unit.value=p.unit||'';unit.disabled=locked;unit.placeholder='e.g. Hz or MHz';unit.setAttribute('aria-label','Unit '+p.raw_name);unit.oninput=()=>{p.unit=unit.value;p.dirty=true;};cell(tr,unit);
   const evidence=node('details');evidence.append(node('summary',p.source?.page?'Page '+p.source.page:'Manual source'),node('p',p.source?.snippet||p.raw_value));if(p.source?.page)evidence.append(button('View PDF page',()=>source(p.source.page)));cell(tr,evidence);
   const decision=node('div');decision.className='row-decision';
   if(locked){decision.append(node('span',p.review_status==='approved'?'Approved':'Rejected'));}
   else{
    const approve=node('button','Approve');approve.type='button';approve.className='primary-button table-action';approve.onclick=run(()=>reviewRow(p,'approve'));
    const reject=node('button','Reject');reject.type='button';reject.className='danger-button table-action';reject.onclick=run(()=>reviewRow(p,'reject'));
    decision.append(approve,reject);
   }
   cell(tr,decision);$('paramBody').append(tr);
  }
  $('specSummary').textContent=`${list.length} matching specifications (of ${records.length}). Values are preserved as text, including ranges and conditions.`;
  $('specPageInfo').textContent=`${specPage} / ${Math.max(1,Math.ceil(list.length/20))}`;$('specPrev').disabled=specPage<=1;$('specNext').disabled=specPage*20>=list.length;
 }
 $('specSearch').oninput=()=>{specPage=1;render();};$('specPage').onchange=()=>{specPage=1;render();};
 $('specPrev').onclick=()=>{specPage--;render();};$('specNext').onclick=()=>{specPage++;render();};
 $('prevPage').onclick=run(async()=>{page--;await queue();});$('nextPage').onclick=run(async()=>{page++;await queue();});
 $('closeReview').onclick=()=>{if(!leave())return;current=null;records=[];$('reviewPanel').hidden=true;};
 $('backHome').onclick=()=>{if(leave())location.href='dashboard.html';};$('refreshLogs').onclick=run(history);
 $('saveIdentity').hidden=true;
 $('downloadSource').onclick=run(async()=>{const r=await fetch(API_BASE_URL+`/api/tasks/${current.task_id}/source`,{headers:{Authorization:'Bearer '+getToken()}});if(!r.ok)throw Error('Unable to download source');const url=URL.createObjectURL(await r.blob()),a=node('a');a.href=url;a.download=current.original_filename||'source.pdf';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
 try{
  const me=await request('/api/auth/me');if(!['admin','auditor'].includes(me.role)){location.href='dashboard.html';return;}
  const [cats,params]=await Promise.all([request('/api/categories'),request('/api/parameters')]);definitions=params.items.filter(d=>!d.canonical_name.startsWith('source_'));
  $('identityCategoryList').replaceChildren();cats.items.forEach(c=>{const option=node('option');option.value=getCategoryDisplayName(c.name);option.label=getCategoryDisplayName(c.name);$('identityCategoryList').appendChild(option);});
  await queue();await history();
  const tid=new URLSearchParams(location.search).get('task');if(tid)await open(Number(tid));
 }catch(e){message('listMessage',e.message,true);}
});
