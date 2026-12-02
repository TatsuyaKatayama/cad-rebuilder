import {Viewer, Display, Timer} from '/assets/js/three-cad-viewer.esm.js';
import {createPage} from '/assets/js/ocp-viewer-core/page.js';

const $ = id => document.getElementById(id);
const labels = {pending:'未確認',accepted:'採用',rejected:'除外'};
let state, scene, page, viewer, row=0, current, dirty=false, loading=false, sequence=0, ready=false;
let phase='contacts', simplifyRow=0, simplifyCurrent;
let proposal=null, proposalPreview=false;
let batchPreview=null;
let inspectFaces=false, inspectedRef=null;
let contactEditing=false;
let partConfirmation=null;
let preparingPart=null;
let caseProgress=null, refreshingProgress=false, waitingForReady=false;
let fillPreview={};
let filterPart=new URLSearchParams(location.search).get('part')||'';
let activeSetId=null, facePicking=false, gesture=null, press=null;
function syncFacePicking(){if(page)page.handleMessage({type:'ui',config:{analysisTool:inspectFaces||phase==='simplification'&&facePicking?'select':phase==='contacts'&&$('pick').value!=='off'?'select':'off',shapeFilter:'face'}});}
function editPickedFace(ref,remove){
  if((state.simplification?.protected_faces||[]).some(r=>refKey(r)===refKey(ref))){message('接合面は残す面に固定されています。',true);return;}
  if(ref[0]!==$('set-part').value){message('対象部品の面を選んでください。',true);return;}
  const option=Array.from($('set-members').options).find(o=>o.value===refKey(ref));
  if(option&&option.selected!==!remove){option.selected=!remove;markDirty();draw();}
}
const names={}, leaves={};
function message(text,error=false){$('message').textContent=text;$('message').dataset.error=error;$('contact-editor-status').textContent=contactEditing?text:'';}
async function api(path,data){
  const response=await fetch(path,data===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-B2-Token':state.token},body:JSON.stringify(data)});
  const result=await response.json();if(!response.ok)throw Error(result.error || response.statusText);return result;
}
function refKey(ref){return JSON.stringify(ref);}
function markDirty(){dirty=true;message('未保存の変更があります。保存してから候補を切り替えてください。');controls();}
function controls(){
  const accept=$('decision').value==='accepted';$('mode').disabled=!accept;$('target').disabled=!accept||$('mode').value!=='keep_gap';$('tolerance').disabled=!accept;$('save').disabled=loading||!ready||!current||proposalPreview;
  $('simplify-stage').disabled=!state?.contacts_complete||loading||!ready;
  $('contacts-stage').disabled=loading||!ready;
  $('part-filter').disabled=loading;
  $('proposal-preview').disabled=loading||phase!=='contacts';
  if(proposalPreview)for(const id of ['decision','mode','target','tolerance','notes','pick'])$(id).disabled=true;
  else {$('decision').disabled=false;$('notes').disabled=false;$('pick').disabled=phase!=='contacts';}
  $('candidate').disabled=loading;$('simplify-candidate').disabled=loading;
  $('simplify-decision').disabled=loading||!$('set-members').selectedOptions.length;
  $('simplify-notes').disabled=loading;
  $('simplify-save').disabled=loading||!state?.simplification||!$('set-members').selectedOptions.length;
  for(const id of ['set-picker','set-part','set-name','set-members','set-policy','set-policy-notes','select-faces','clear-faces'])$(id).disabled=loading;
  $('set-name').disabled=loading||['keep','omit'].includes($('simplify-decision').value);
  $('set-delete').disabled=loading||!activeSetId;
  $('approximation-panel').hidden=$('simplify-decision').value!=='simplify';
  const members=Array.from($('set-members').selectedOptions,o=>JSON.parse(o.value));
  $('set-summary').textContent=`選択中 ${members.length} 面${members.length?'：'+members.map(ref=>`${names[ref[0]]} 面${ref[1]}`).join('、'):''}`;
  const record=state?.simplification;
  $('simplify-finish').disabled=loading||!record||record.proposals.some(r=>r.decision==='pending')||dirty;
  $('simplify-start').disabled=loading||!state?.contacts_complete;
  $('batch-preview').disabled=loading||dirty||!state?.simplification;
  $('batch-part').disabled=loading||dirty;
  $('batch-apply').disabled=loading||dirty||!batchPreview||!batchPreview.plan.changed_faces;
  $('edit-contacts').disabled=loading||!ready;
  $('pick').hidden=true;$('isolate').hidden=true;
  $('approve-part').disabled=loading||!ready||!partConfirmation||partConfirmation.approved||partConfirmation.ready===false;
}
function stageStatus(){
  const text=!state.contacts_complete?'接合面レビューを全件保存すると簡略化レビューへ進めます。':state.simplification_status==='stale'?'接合面が変更されました。簡略化の削除提案を作り直してください。':state.simplification_status==='confirmed'?'接合面・簡略化レビューとも完了しています。':state.simplification?'接合面を保護して、削除提案をレビューしてください。':'接合面レビュー完了。次に簡略化の削除提案を作成してください。';
  $('stage-status').textContent=(state.draft.review_mode==='provisional_trial'?'試行用の仮判断：人の最終承認ではありません。 ':'')+text;controls();
}
function viewRefs(){return phase==='contacts'?(current?.faces||[]):Array.from($('set-members').selectedOptions,o=>JSON.parse(o.value));}
function fillList(){
  $('candidate').replaceChildren(...state.draft.reviews.map((r,i)=>{
    if(filterPart&&!r.faces.some(f=>f[0]===filterPart))return null;
    const refs=r.faces.map(f=>names[f[0]] || f[0]);const option=new Option(`${i+1} · ${labels[r.decision]} · ${refs.join(' / ')}`,i);return option;
  }).filter(Boolean));$('candidate').value=row;
  $('progress').textContent=`${state.draft.reviews.filter(r=>r.decision==='pending').length} / ${state.draft.reviews.length} 件が未確認`;
}
function textRefs(){ $('refs').textContent=current.faces.map((f,i)=>`${i+1}面目: ${names[f[0]]} · 配置 ${f[0]} · BREP面 ${f[1]}`).join('\n');$('refs').style.whiteSpace='pre-wrap'; }
function metrics(m){
  $('metrics').textContent=m?`${m.contact_type==='cylindrical'?'円筒接合':'平面接合'} · OCCT再計測\n隙間 ${m.gap_mm.toPrecision(7)} mm\n重なり ${m.overlap_mm2.toFixed(4)} mm²${m.contact_type==='cylindrical'?'\n面積は小さい半径側を基準':''}`:'重なりなし、または対応外の面ペアです。採用できません。';
}
async function measure(){const request=++sequence;$('metrics').textContent='OCCTで面ペアを計測中…';try{const result=await api('/api/measure',{faces:current.faces});if(request===sequence)metrics(result.measurement);}catch(e){if(request===sequence)message(e.message,true);}}
function draw(){
  if(!ready)return;
  const refs=viewRefs();
  const highlighted=new Set((proposalPreview||phase==='contacts'&&!contactEditing?[]:refs).map(refKey));
  const previewFaces=new Map((proposalPreview?proposal?.faces||[]:[]).map(r=>[refKey(r.face),r.suggestion]));
  const protectedFaces=new Set((state.simplification?.protected_faces||[]).map(refKey));
  const proposals=new Map((state.simplification?.proposals||[]).map(r=>[refKey(r.face),r.decision]));
  const setColors=new Map();
  const palette=['#8961c6','#b87925','#488943','#a45591','#397b92'];
  let approximationIndex=0;
  for(const group of state.simplification?.sets||[])if(group.decision==='simplify'){
    const color=palette[approximationIndex++%palette.length];
    for(const ref of group.faces)setColors.set(refKey(ref),color);
  }
  for(const group of state.simplification?.sets||[])for(const ref of group.faces)proposals.set(refKey(ref),group.decision);
  let changed=false;
  for(const [path,ref] of Object.entries(scene.face_map)){
    const key=refKey(ref);
    let color='#9eacbf';
    if(phase==='simplification'){
      if(protectedFaces.has(key))color='#16857b';
      else if(proposals.has(key))color={pending:'#e16a86',keep:'#4a85c4',simplify:'#8961c6',omit:'#d54848'}[proposals.get(key)];
      if(setColors.has(key)&&!protectedFaces.has(key))color=setColors.get(key);
    }
    if(previewFaces.has(key))color={keep:'#4a85c4',simplify:'#8961c6',omit:'#d54848'}[previewFaces.get(key)];
    if(proposalPreview&&partConfirmation?.plan.contacts.some(c=>c.decision==='accepted'&&refKey(c.adjust_face)!==key&&c.faces.some(r=>refKey(r)===key)))color='#16857b';
    if(proposalPreview&&!caseProgress&&fillPreview[ref[0]]?.includes(ref[1]))color='#e55735';
    if(highlighted.has(key)&&!protectedFaces.has(key))color='#ff8c00';
    if(leaves[path].color!==color){leaves[path].color=color;changed=true;}
  }
  if(changed){
    const camera=viewer.getCameraLocationSettings();
    scene.model.config.reset_camera='keep';
    page.handleMessage(scene.model);
    viewer.setCameraLocationSettings(camera.position,camera.quaternion,camera.target,camera.zoom,false);
  }
  syncFacePicking();
  const mode=$('isolate').value;
  const ids=contactEditing?(current?.faces||[]).map(r=>r[0]):phase==='contacts'?(filterPart?[filterPart]:null):mode==='all'?null:[$('set-part').value];
  viewer.setStates(Object.fromEntries(Object.entries(scene.face_map).map(([path,ref])=>[path,!ids||ids.includes(ref[0])?[1,1]:[0,0]])));
  clip();
}
function clip(){
  if(!ready)return;
  const bb=scene.model.data.shapes.bb;
  const sizes=['x','y','z'].map(a=>bb[a+'max']-bb[a+'min']);
  for(let i=0;i<3;i++){const normal=[0,0,0];normal[i]=-1;viewer.setClipNormal(i,normal,null,false);}
  if($('clipaxis').value!=='off'){
    const i=Number($('clipaxis').value);
    viewer.setClipSlider(i,sizes[i]*(Number($('clip').value)/100-.5),true);
  }
  viewer.setLocalClipping($('clipaxis').value!=='off');
}
function fitVisible(){
  if(!ready)return;
  const refs=viewRefs();
  const mode=$('isolate').value;
  const ids=contactEditing?(current?.faces||[]).map(r=>r[0]):phase==='contacts'?(filterPart?[filterPart]:Object.keys(scene.part_bounds)):[$('set-part').value];
  const boxes=ids.map(id=>scene.part_bounds[id]);
  const low=[0,1,2].map(i=>Math.min(...boxes.map(b=>b[i]))),high=[0,1,2].map(i=>Math.max(...boxes.map(b=>b[i+3])));
  const target=low.map((v,i)=>(v+high[i])/2),camera=viewer.getCameraLocationSettings();
  const position=camera.position.map((v,i)=>v+target[i]-camera.target[i]);
  const bb=scene.model.data.shapes.bb;
  const globalSize=Math.hypot(...['x','y','z'].map(a=>bb[a+'max']-bb[a+'min']));
  viewer.setCameraLocationSettings(position,camera.quaternion,target,.8*globalSize/Math.hypot(...low.map((v,i)=>high[i]-v)),false);
}
function loadRow(){
  if(!state.draft.reviews[row])return;
  current=structuredClone(state.draft.reviews[row]);
  $('decision').value=current.decision;$('mode').value=current.condition?.mode || 'close';
  $('target').value=current.condition?.target_gap_mm || 0;$('tolerance').value=current.condition?.tolerance_mm || 0;
  $('notes').value=state.draft.simplification_notes;$('pick').value='off';dirty=false;
  textRefs();draw();measure();controls();message('保存済みの面と判断を表示しています。');
  if(current.faces.some(ref=>scene.unrendered_faces.some(missing=>refKey(ref)===refKey(missing))))message('この候補には描画できない面があります。採用は保存できません。',true);
  if(page)page.handleMessage({type:'ui',config:{analysisTool:'off'}});
}
function selected(status){
  if(!ready||!status.selected)return;
  const refs=[];
  for(const [key,ids] of Object.entries(status.selected)){
    // Each rendered leaf is one BREP face. Accept only a Face selection on a
    // known leaf; never reinterpret the viewer's element number as a BREP ID.
    const path=key.replace(/\/faces?$/i,'');
    if(!/\/faces?$/i.test(key)||!ids.length||!scene.face_map[path])continue;
    refs.push(scene.face_map[path]);
  }
  if(refs.length!==1)return;
  if(inspectFaces){
    inspectedRef=refs[0];
    $('face-reference').textContent=`${names[inspectedRef[0]]}\n配置ID ${inspectedRef[0]} · BREP面ID ${inspectedRef[1]}`;
    $('copy-face').disabled=false;
    return;
  }
  if(phase==='simplification'&&(!facePicking||!gesture||gesture.consumed))return;
  if(proposalPreview)return;
  if(phase==='contacts'&&(!current||$('pick').value==='off'))return;
  if(phase==='simplification'){const remove=gesture.remove;gesture.consumed=true;queueMicrotask(()=>{viewer.clearSelection();editPickedFace(refs[0],remove);});return;}
  const side=Number($('pick').value),ref=refs[0];
  if(ref[0]===current.faces[1-side][0]){message('異なる部品の面を選んでください。',true);return;}
  current.faces[side]=ref;current.decision='pending';current.condition=null;$('decision').value='pending';
  $('pick').value='off';page.handleMessage({type:'ui',config:{analysisTool:'off'}});
  textRefs();draw();measure();markDirty();
}
$('part-filter').onchange=async()=>{
  if(dirty){$('part-filter').value=filterPart;message('未保存の変更を保存するか、戻してください。',true);return;}
  filterPart=$('part-filter').value;proposalPreview=false;proposal=null;
  inspectedRef=null;$('face-reference').textContent='CADの面をクリックしてください。';$('copy-face').disabled=true;
  $('proposal-preview').setAttribute('aria-pressed','false');$('proposal-info').textContent='';$('proposal-summary').hidden=true;
  const index=state.draft.reviews.findIndex(r=>!filterPart||r.faces.some(f=>f[0]===filterPart));
  row=index<0?0:index;fillList();if(index<0){current=undefined;$('metrics').textContent='この部品の接合候補はありません。';$('refs').textContent='';draw();controls();}else loadRow();fitVisible();
  syncFacePicking();
  await loadPartConfirmation();
};
async function loadPartConfirmation(){
  if(!filterPart)return;
  try{loading=true;partConfirmation=null;controls();
    partConfirmation=await api('/api/part-confirmation?part='+encodeURIComponent(filterPart));
    if(!partConfirmation.plan){
      proposal=null;proposalPreview=false;
      $('part-status').textContent='検査済みの提案を準備中です。';
      draw();
      return;
    }
    proposal=partConfirmation.proposal;
    const decisions=new Map(partConfirmation.plan.faces.map(r=>[refKey(r.face),r.decision]));
    for(const face of proposal.faces)face.suggestion=decisions.get(refKey(face.face));
    proposalPreview=true;$('proposal-preview').setAttribute('aria-pressed','true');
    const cs=partConfirmation.plan.contacts;
    const gaps=cs.filter(c=>c.decision==='accepted'&&c.condition.mode==='keep_gap');
    $('part-status').textContent=`${partConfirmation.approved_parts.length} / ${partConfirmation.total_parts} 部品を承認済み\nこの部品：${partConfirmation.approved?'承認済み':'未承認'} · 接合 ${cs.length} 件${gaps.length?'（隙間保持 '+gaps.length+' 件）':''}`;
    const dropped=cs.filter(c=>c.decision==='rejected'&&c.faces.some(([pid,id])=>fillPreview[pid]?.includes(id))).length;
    if(dropped)$('part-status').textContent+=`\n充填に伴い接合条件を ${dropped} 件解除`;
    draw();fitVisible();
    if(!caseProgress)prepareNextPart(partConfirmation);
  }catch(e){$('part-status').textContent=e.message;}finally{loading=false;controls();}
}
async function selectCasePart(part){
  if(!part)return;
  waitingForReady=false;
  $('part-filter').value=part;
  await $('part-filter').onchange();
}
async function refreshCaseProgress(){
  if(refreshingProgress)return;
  refreshingProgress=true;
  try{
    const progress=await api('/api/b2-progress');
    if(!progress)return;
    const previous=caseProgress?.parts.find(item=>item.part_id===filterPart);
    caseProgress=progress;
    $('b2-progress').hidden=false;
    const approved=progress.parts.filter(item=>item.status==='approved').length;
    const whole=progress.policy_pending?'全体方針待ち':progress.final_approved?'全体確認済み':
      progress.final_pending?'全体確認待ち':'個別確認中';
    $('b2-progress-summary').textContent=`承認済み ${approved} / ${progress.parts.length} · ${whole}`;
    const labels={preparing:'準備中',checking:'独立検査待ち',ready:'承認待ち',approved:'承認済み',revising:'修正中'};
    $('b2-progress-list').replaceChildren(...progress.parts.map(item=>{
      const button=document.createElement('button');
      button.type='button';
      button.textContent=`${names[item.part_id]} · ${item.part_id} · ${item.reapproval?'再承認待ち':labels[item.status]}`;
      button.onclick=()=>{if(!loading)selectCasePart(item.part_id);};
      return button;
    }));
    if(loading||dirty)return;
    const current=progress.parts.find(item=>item.part_id===filterPart);
    if(previous?.status==='ready'&&current?.status!=='ready'&&current?.status!=='approved'){
      if(progress.queue.length)await selectCasePart(progress.queue[0]);
      else{await loadPartConfirmation();waitingForReady=true;}
    }else if(current?.status==='ready'&&(!partConfirmation?.ready||previous?.ticket!==current.ticket)){
      await loadPartConfirmation();
    }else if((waitingForReady||partConfirmation&&!partConfirmation.plan)&&progress.queue.length){
      await selectCasePart(progress.queue[0]);
    }
  }catch(e){$('part-status').textContent=e.message;}finally{refreshingProgress=false;}
}
function nextUnapproved(confirmation){
  const ids=Object.keys(scene.part_bounds),index=ids.indexOf(confirmation.plan.part_id);
  return [...ids.slice(index+1),...ids.slice(0,index)]
    .find(id=>!confirmation.approved_parts.includes(id));
}
function prepareNextPart(confirmation){
  const part=nextUnapproved(confirmation);
  if(!part||preparingPart)return;
  preparingPart=part;
  // Warm the server cache without changing the displayed placement or approving it.
  api('/api/part-confirmation?part='+encodeURIComponent(part))
    .catch(()=>{}) // The foreground request reports preparation errors if selected.
    .finally(()=>{preparingPart=null;});
}
$('approve-part').onclick=async()=>{
  if(!partConfirmation)return;
  try{loading=true;controls();
    const receipt=await api('/api/part-confirmation/approve',{part_id:filterPart,proposal_revision:partConfirmation.proposal_revision});
    if(caseProgress)await refreshCaseProgress();
    const next=caseProgress?.queue[0]||(!caseProgress&&nextUnapproved(receipt));
    if(next){filterPart=next;$('part-filter').value=next;await $('part-filter').onchange();}
    else{await loadPartConfirmation();waitingForReady=!!caseProgress;$('part-status').textContent=receipt.approved_parts.length===receipt.total_parts?
      `全${receipt.total_parts}部品の確認が完了しました。B3は開始していません。`:'次の検査済み提案を準備中です。';}
  }catch(e){$('part-status').textContent=e.message;}finally{loading=false;controls();}
};
$('inspect-face').onclick=()=>{
  inspectFaces=!inspectFaces;$('inspect-face').setAttribute('aria-pressed',String(inspectFaces));
  $('face-inspector').hidden=!inspectFaces;syncFacePicking();
};
$('copy-face').onclick=async()=>{
  if(!inspectedRef)return;
  try{await navigator.clipboard.writeText(`${names[inspectedRef[0]]} 配置ID ${inspectedRef[0]} BREP面ID ${inspectedRef[1]}`);$('copy-face').textContent='コピー済み';}
  catch{$('copy-face').textContent='表示したIDを選択してコピー';}
};
$('edit-contacts').onclick=()=>{
  if(dirty){message('未保存の変更を保存するか戻してください。',true);return;}
  contactEditing=true;inspectFaces=false;proposalPreview=false;phase='contacts';
  $('inspect-face').setAttribute('aria-pressed','false');$('face-inspector').hidden=true;
  $('proposal-preview').setAttribute('aria-pressed','false');
  $('contact-editor-body').append($('contact-panel'));$('contact-panel').hidden=false;
  $('contact-editor').show();fillList();loadRow();fitVisible();
};
$('contact-close').onclick=()=>{
  if(dirty){message('変更を保存するか「未保存の変更を戻す」を押してください。',true);return;}
  contactEditing=false;$('pick').value='off';$('contact-pick').value='off';
  $('contact-editor').close();draw();syncFacePicking();fitVisible();
};
$('contact-editor').addEventListener('cancel',event=>{event.preventDefault();$('contact-close').click();});
$('contact-pick').onchange=()=>{$('pick').value=$('contact-pick').value;syncFacePicking();};
$('proposal-preview').onclick=async()=>{
  if(dirty){message('未保存の変更を保存するか、戻してください。',true);return;}
  try{
    loading=true;controls();
    if(!proposalPreview)proposal=await api('/api/part-proposal?part='+encodeURIComponent(filterPart));
    proposalPreview=!proposalPreview;$('proposal-preview').setAttribute('aria-pressed',String(proposalPreview));
    const counts=Object.fromEntries(['keep','simplify','omit'].map(d=>[d,proposal.faces.filter(r=>r.suggestion===d).length]));
    $('proposal-info').textContent=proposalPreview?`未承認の提案：残す（青）${counts.keep}面、簡略化して残す（紫）${counts.simplify}面、省略する（赤）${counts.omit}面。緑は未確定を含む接合候補の仮保護。まず以下の部品別案と理由を確認してください。保存・承認は変更しません。`:'';
    if(proposalPreview){$('pick').value='off';syncFacePicking();}draw();fitVisible();
  }catch(e){message(e.message,true);}finally{loading=false;controls();}
};
$('candidate').onchange=()=>{if(dirty){$('candidate').value=row;message('現在の変更を保存するか、戻してから切り替えてください。',true);return;}row=Number($('candidate').value);loadRow();};
for(const id of ['decision','mode','target','tolerance','notes'])$(id).addEventListener('input',markDirty);
$('revert').onclick=()=>loadRow();$('isolate').onchange=draw;$('clipaxis').onchange=clip;$('clip').oninput=clip;
$('pick').onchange=()=>page.handleMessage({type:'ui',config:{analysisTool:$('pick').value==='off'?'off':'select',shapeFilter:'face'}});
$('fit').onclick=fitVisible;
$('save').onclick=async()=>{
  try{loading=true;controls();const decision=$('decision').value;
    const mode=$('mode').value;
    const item={candidate_id:current.candidate_id,faces:current.faces,decision,condition:decision==='accepted'?{mode,target_gap_mm:mode==='close'?0:Number($('target').value),tolerance_mm:Number($('tolerance').value)}:null};
    state=await api('/api/save',{revision:state.revision,item,simplification_notes:$('notes').value});fillList();loadRow();stageStatus();message('接合面レビューをファイルに保存しました。');
    if(contactEditing)$('contact-pick').value='off';
  }catch(e){message(e.message,true);}finally{loading=false;controls();}
};
function loadSetForm(group=null){
  activeSetId=group?.id||null;
  const record=state.simplification, groups=(record?.sets||[]).filter(g=>!filterPart||g.faces[0][0]===filterPart);
  $('set-picker').replaceChildren(new Option('新しいセット',''),...groups.map(g=>new Option(`${names[g.faces[0][0]]} · ${g.name}`,g.id)));
  $('set-picker').value=activeSetId||'';
  $('set-part').replaceChildren(...Object.keys(scene.part_bounds).map(id=>new Option(`${names[id]} · ${id}`,id)));
  const part=group?.faces[0][0]||simplifyCurrent?.face[0]||Object.keys(scene.part_bounds)[0];
  $('set-part').value=part;
  $('set-name').value=group?.name||`${names[part]}_セット`;
  fillSetMembers(group?.faces||(simplifyCurrent?[simplifyCurrent.face]:[]));
  $('simplify-decision').value=group?.decision||simplifyCurrent?.decision||'pending';
  $('set-policy').value=group?.approximation?.policy||'unspecified';
  $('set-policy-notes').value=group?.approximation?.notes||'';
  controls();
}
function fillSetMembers(selected=[]){
  const record=state.simplification,part=$('set-part').value;
  const protectedFaces=new Set((record?.protected_faces||[]).map(refKey));
  const otherOwners=new Set((record?.sets||[]).filter(g=>g.id!==activeSetId).flatMap(g=>g.faces.map(refKey)));
  const refs=Array.from(new Map(Object.values(scene.face_map).map(ref=>[refKey(ref),ref])).values()).filter(ref=>ref[0]===part&&!protectedFaces.has(refKey(ref))).sort((a,b)=>a[1]-b[1]);
  const selectedKeys=new Set(selected.map(refKey));
  $('set-members').replaceChildren(...refs.map(ref=>{const o=new Option(`面 ${ref[1]}${otherOwners.has(refKey(ref))?'（保存時に移動）':''}`,refKey(ref));o.selected=selectedKeys.has(o.value);return o;}));
}
function loadSimplification(selectedSetId=null){
  batchPreview=null;$('batch-summary').replaceChildren();
  $('batch-part').replaceChildren(new Option('全配置（全体）',''),...Object.keys(scene.part_bounds).map(id=>new Option(`${names[id]} · ${id}`,id)));
  const record=state.simplification;
  $('simplify-start-panel').hidden=!!record;$('simplify-review-panel').hidden=!record;
  if(!record){simplifyCurrent=undefined;activeSetId=null;$('set-members').replaceChildren();draw();controls();return;}
  const scoped=record.proposals.map((r,i)=>({r,i})).filter(({r})=>!filterPart||r.face[0]===filterPart);
  if(!scoped.some(({i})=>i===simplifyRow))simplifyRow=scoped[0]?.i??0;
  const labels={pending:'未確認',keep:'残す',simplify:'簡略化して残す',omit:'省略する'};
  const chosen=(record.sets||[]).find(g=>g.id===selectedSetId);
  if(chosen){const first=record.proposals.findIndex(r=>chosen.faces.some(ref=>refKey(ref)===refKey(r.face)));if(first>=0)simplifyRow=first;}
  $('simplify-candidate').replaceChildren(...scoped.map(({r,i})=>new Option(`${r.id} · ${labels[r.decision]} · ${names[r.face[0]]} 面${r.face[1]}`,i)));
  $('simplify-candidate').value=simplifyRow;
  const pending=record.proposals.filter(r=>r.decision==='pending').length;
  $('simplify-progress').textContent=`自動提案 ${record.proposals.length} 面 / 未確認 ${pending} 面 / セット ${(record.sets||[]).length} 組 / 保護する接合面 ${record.protected_faces.length} 面${record.confirmed?' · 確定済み':''}`;
  simplifyCurrent=scoped.length?structuredClone(record.proposals[simplifyRow]):undefined;
  $('simplify-notes').value=record.notes;
  $('simplify-decision').disabled=!simplifyCurrent;
  if(simplifyCurrent){
    const m=simplifyCurrent.measurement;
    const size=m.surface_type==='planar'?`面内幅 ${m.planar_spans_mm.map(v=>v.toFixed(4)).join(' × ')} mm`:`円筒径 ${m.diameter_mm.toFixed(4)} mm / 軸方向幅 ${m.axial_span_mm.toFixed(4)} mm`;
    $('simplify-metrics').textContent=`${simplifyCurrent.reasons.join('\n')}\n${size}\n面積 ${m.area_mm2.toFixed(4)} mm²\n必要な開口・内壁は残してください。`;
    $('simplify-refs').textContent=`${names[simplifyCurrent.face[0]]} · 配置 ${simplifyCurrent.face[0]} · BREP面 ${simplifyCurrent.face[1]}`;
    $('simplify-decision').value=simplifyCurrent.decision;
  }else{
    $('simplify-metrics').textContent='削除提案はありません。すべての面を残す方針を確認して確定してください。';$('simplify-refs').textContent='';
  }
  const group=chosen||(record.sets||[]).find(g=>simplifyCurrent&&g.faces.some(ref=>refKey(ref)===refKey(simplifyCurrent.face)));
  loadSetForm(group);dirty=false;draw();controls();
  if(simplifyCurrent&&scene.unrendered_faces.some(ref=>refKey(ref)===refKey(simplifyCurrent.face)))message('描画できない面です。この画面で省略の判断は保存できません。',true);
}
function switchPhase(next){
  proposalPreview=false;$('proposal-preview').setAttribute('aria-pressed','false');
  $('proposal-info').textContent='';$('proposal-summary').hidden=true;
  if(dirty){message('未保存の変更を保存するか、戻してから工程を切り替えてください。',true);return;}
  if(next==='simplification'&&!state.contacts_complete){message('接合面レビューを先に完了してください。',true);return;}
  phase=next;$('contact-panel').hidden=phase!=='contacts';$('simplify-panel').hidden=phase!=='simplification';
  $('contacts-stage').setAttribute('aria-pressed',String(phase==='contacts'));$('simplify-stage').setAttribute('aria-pressed',String(phase==='simplification'));
  $('pick').value='off';$('pick').disabled=phase!=='contacts';$('isolate').value='pair';
  for(const option of $('isolate').options)if(['first','second'].includes(option.value))option.disabled=phase!=='contacts';
  page.handleMessage({type:'ui',config:{analysisTool:'off'}});message('');
  if(phase==='contacts')loadRow();else loadSimplification();stageStatus();fitVisible();
}
const simplifyRequest=()=>({revision:state.revision,simplification_revision:state.simplification_revision});
$('batch-part').onchange=()=>{batchPreview=null;$('batch-summary').replaceChildren();controls();};
$('batch-preview').onclick=async()=>{
  try{loading=true;controls();
    batchPreview=await api('/api/simplification/batch/preview',{...simplifyRequest(),part_id:$('batch-part').value});
    const plan=batchPreview.plan,box=$('batch-summary');box.replaceChildren();
    const heading=document.createElement('p');heading.textContent=`${plan.changed_faces}面をまとめて保存する案です。保存済み ${plan.preserved_saved_faces}面は保持。保存後の未確認 ${plan.pending_after}面。`;box.append(heading);
    for(const part of plan.parts){const line=document.createElement('p');const c=part.counts;line.textContent=`${part.part_name} · ${part.part_id}：残す ${c.keep} / 簡略化して残す ${c.simplify} / 省略 ${c.omit}面`;box.append(line);}
    const rule=document.createElement('p');rule.textContent='方針：接合面・内壁・穴・開口は保持。主要曲面は簡略化して残す案。非接合の円錐・トーラスはC/R省略候補。機能形状の場合は部品別に修正してください。';box.append(rule);
    for(const row of plan.deferred){const line=document.createElement('p');line.textContent=`要確認 ${names[row.face[0]]} 面${row.face[1]}：${row.reason}`;box.append(line);}
    message('部品別の一括提案です。内容を確認し、まとめて保存できます。');
  }catch(e){message(e.message,true);}finally{loading=false;controls();}
};
$('batch-apply').onclick=async()=>{
  if(!batchPreview||dirty)return;
  try{loading=true;controls();
    state=await api('/api/simplification/batch/apply',{...simplifyRequest(),part_id:$('batch-part').value,proposal_revision:batchPreview.proposal_revision});
    const result=state.batch_result;loadSimplification();stageStatus();
    message(`${result.changed_faces}面の提案をまとめて保存しました。未確認 ${result.pending_after}面。レビュー確定とB3開始は別操作です。`);
  }catch(e){batchPreview=null;message(e.message,true);}finally{loading=false;controls();}
};
$('contacts-stage').onclick=()=>switchPhase('contacts');$('simplify-stage').onclick=()=>switchPhase('simplification');
$('simplify-start').onclick=async()=>{
  try{loading=true;controls();state=await api('/api/simplification/start',{...simplifyRequest(),threshold_mm:Number($('threshold').value)});loadSimplification();stageStatus();message('接合面を保護して削除提案を作成しました。');}
  catch(e){message(e.message,true);}finally{loading=false;controls();}
};
$('simplify-candidate').onchange=()=>{if(dirty){$('simplify-candidate').value=simplifyRow;message('現在の簡略化判断を保存するか、戻してください。',true);return;}simplifyRow=Number($('simplify-candidate').value);loadSimplification();};
for(const id of ['simplify-decision','simplify-notes','set-name','set-policy','set-policy-notes'])$(id).addEventListener('input',markDirty);
$('set-members').onchange=()=>{markDirty();draw();};
$('select-faces').onclick=()=>{facePicking=!facePicking;$('select-faces').setAttribute('aria-pressed',String(facePicking));syncFacePicking();};
$('clear-faces').onclick=()=>{for(const option of $('set-members').options)option.selected=false;markDirty();draw();};
$('set-picker').onchange=()=>{
  if(dirty){$('set-picker').value=activeSetId||'';message('セットの変更を保存するか、戻してください。',true);return;}
  const group=(state.simplification.sets||[]).find(g=>g.id===$('set-picker').value);
  loadSetForm(group);if(group){$('simplify-metrics').textContent=`手動セット：${group.name} · ${group.faces.length}面。面の所属と近似方針を確認してください。`;$('simplify-refs').textContent=`${names[group.faces[0][0]]} · 配置 ${group.faces[0][0]}`;}draw();fitVisible();
};
$('set-part').onchange=()=>{
  const part=$('set-part').value;activeSetId=null;$('set-picker').value='';$('set-name').value=`${names[part]}_セット`;fillSetMembers();markDirty();draw();
};
$('simplify-revert').onclick=()=>{loadSimplification();message('保存済みの簡略化判断に戻しました。');};
$('simplify-save').onclick=async()=>{
  const faces=viewRefs();if(!faces.length)return;
  try{loading=true;controls();const decision=$('simplify-decision').value;
    const approximation=decision==='simplify'?{policy:$('set-policy').value,notes:$('set-policy-notes').value,detail_policy:'omit_chamfers_and_fillets'}:null;
    const group={id:activeSetId,name:$('set-name').value,faces,decision,approximation};
    state=await api('/api/simplification/set/save',{...simplifyRequest(),set:group,notes:$('simplify-notes').value});
    const saved=state.saved_set_id;loadSimplification(saved);stageStatus();message('簡略化セットを保存しました。');}
  catch(e){message(e.message,true);}finally{loading=false;controls();}
};
$('set-delete').onclick=async()=>{
  if(dirty){message('未保存の変更を戻してからセットを解除してください。',true);return;}
  try{loading=true;controls();state=await api('/api/simplification/set/delete',{...simplifyRequest(),id:activeSetId});loadSimplification();stageStatus();message('セットを解除しました。対象の自動提案を再確認してください。');}
  catch(e){message(e.message,true);}finally{loading=false;controls();}
};
$('simplify-finish').onclick=async()=>{
  try{loading=true;controls();state=await api('/api/simplification/finish',{...simplifyRequest(),notes:$('simplify-notes').value});loadSimplification();stageStatus();message('簡略化レビューを確定しました。B3への出力は専用CLIで行います。');}
  catch(e){message(e.message,true);}finally{loading=false;controls();}
};
window.addEventListener('beforeunload',event=>{if(dirty){event.preventDefault();event.returnValue='';}});
try{
  [state,scene,fillPreview]=await Promise.all([api('/api/state'),api('/api/scene'),api('/api/fill-preview')]);
  for(const node of state.nodes)names[node.id]=node.definition_name || node.name;
  function walk(node){if(node.parts)node.parts.forEach(walk);else{leaves[node.id]=node;}}
  walk(scene.model.data.shapes);
  const container=$('viewport');
  container.addEventListener('mousedown',event=>{press=event.button===0&&event.target.tagName==='CANVAS'?{x:event.clientX,y:event.clientY}:null;},true);
  container.addEventListener('mouseup',event=>{
    gesture=press&&event.button===0&&Math.hypot(event.clientX-press.x,event.clientY-press.y)<=4?{remove:event.shiftKey,consumed:false}:null;
    press=null;const currentGesture=gesture;setTimeout(()=>{if(gesture===currentGesture)gesture=null;},0);
  },true);
  class ReviewViewer extends Viewer{constructor(...args){super(...args);viewer=this;}}
  page=createPage({Viewer:ReviewViewer,Display,Timer,container,listen:false,theme:'light',getSize:()=>({width:container.clientWidth,height:container.clientHeight}),overrides:{display:{theme:'light',glass:true,tools:true,treeWidth:200,externalMeasurementBackend:false},viewer:{control:'trackball',up:'Z',tools:true,glass:true}},send:(type,status)=>{if(type==='status')selected(status);}});
  page.handleMessage(scene.model);ready=true;
  $('capture-view').onclick=async()=>{
    const {dataUrl}=await viewer.getImage('b2');
    if(!dataUrl)return;
    if(fillPreview[filterPart]||filterPart==='1/3/6'){
      await api('/api/fill-preview/capture',{part:filterPart,png:dataUrl.split(',')[1]});
      $('capture-view').textContent='PNG保存済み';
      return;
    }
    const link=document.createElement('a');
    link.href=dataUrl;link.download=`B2-${names[filterPart]||'CAD'}.png`;link.click();
  };
  $('part-filter').replaceChildren(...Object.keys(scene.part_bounds).map(id=>new Option(`${names[id]} · ${id}`,id)));
  if(!scene.part_bounds[filterPart])filterPart=Object.keys(scene.part_bounds)[0];$('part-filter').value=filterPart;
  const first=state.draft.reviews.findIndex(r=>!filterPart||r.faces.some(f=>f[0]===filterPart));if(first>=0)row=first;
  fillList();stageStatus();
  if(scene.unrendered_faces.length)$('renderwarning').textContent=`描画対象外の面 ${scene.unrendered_faces.length} 件: ${scene.unrendered_faces.map(f=>`${names[f[0]]} 面${f[1]}`).join('、')}。該当面を含む候補はこの画面では採用できません。`;
  if(state.draft.reviews.length){loadRow();fitVisible();}else{message('接合候補はありません。');$('save').disabled=true;}
  // The normal screen is a read-only, part-scoped CAD view. Decisions happen in chat.
  $('isolate').value='all';draw();fitVisible();
  await refreshCaseProgress();
  if(filterPart&&!partConfirmation)await $('part-filter').onchange();
  if(caseProgress)setInterval(refreshCaseProgress,1500);
  window.addEventListener('resize',()=>page.resize());
}catch(e){message(e.message,true);console.error(e);}
