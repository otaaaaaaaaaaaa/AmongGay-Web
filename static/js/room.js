async function openMemberProfile(userId){
 const dialog=$('memberProfileDialog');
 if(!dialog)return;
 $('memberProfileName').textContent='読み込み中...';
 $('memberProfileComment').textContent='';
 $('memberProfileJoined').textContent='';
 $('memberProfileAvatar').hidden=true;
 $('memberProfileInitial').hidden=false;
 $('memberProfileInitial').textContent='？';
 dialog.showModal();
 try{
  const data=await api(`/api/rooms/${codePath}/members/${encodeURIComponent(userId)}/profile`);
  const profile=data.profile||{};
  $('memberProfileName').textContent=profile.display_name||'プレイヤー';
  $('memberProfileComment').textContent=profile.profile_comment||'まだコメントはありません。';
  const wins=profile.monthly_wins||{};
  $('memberProfileCrewWins').textContent=String(wins.crew||0)+'勝';
  $('memberProfileImposterWins').textContent=String(wins.imposter||0)+'勝';
  const previousWins=profile.previous_month_wins||{};
  $('memberProfilePreviousCrewWins').textContent=String(previousWins.crew||0)+'勝';
  $('memberProfilePreviousImposterWins').textContent=String(previousWins.imposter||0)+'勝';
  if(profile.joined_at)$('memberProfileJoined').textContent='このルームへの参加：'+new Date(profile.joined_at).toLocaleDateString('ja-JP');
  if(profile.picture_url){
   const image=$('memberProfileAvatar');image.src=profile.picture_url;image.hidden=false;
   image.onerror=()=>{image.hidden=true;$('memberProfileInitial').hidden=false;};
   $('memberProfileInitial').hidden=true;
  }else{
   $('memberProfileInitial').textContent=(profile.display_name||'？').slice(0,1);
   $('memberProfileInitial').hidden=false;
  }
 }catch(error){
  $('memberProfileName').textContent='プロフィールを読み込めませんでした';
  $('memberProfileComment').textContent=error.message;
 }
}
const root=document.getElementById('roomApp');
const code=root.dataset.roomCode; const myId=root.dataset.userId; const codePath=encodeURIComponent(code); const $=id=>document.getElementById(id);
let state=null, socket=null, refreshTimer=null;
const note=(m,bad=false)=>{$('notice').textContent=m;$('notice').className='notice '+(bad?'error':'');};
async function api(url,options={}){const r=await fetch(url,{credentials:'same-origin',headers:{'Content-Type':'application/json',...(options.headers||{})},...options});if(r.status===401){location.href='/auth/login?next='+encodeURIComponent(location.pathname+location.search);throw new Error('LINEログイン画面へ移動します。');}const d=await r.json().catch(()=>({}));if(!r.ok)throw new Error(d.detail||'処理に失敗しました。');return d;}
async function act(url,body={}){try{await api(url,{method:'POST',body:JSON.stringify(body)});await load();note('反映しました。');}catch(e){note(e.message,true);}}
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;}
function avatarElement(url,name){const fallback=el('span','avatar small avatar-fallback',(name||'？').slice(0,1));if(!url)return fallback;const img=el('img','avatar small');img.alt='';img.src=url;img.onerror=()=>img.replaceWith(fallback);return img;}
function render(){if(!state)return;const room=state.room,me=state.me,session=state.session,owner=room.owner_id===myId||root.dataset.admin==='1';
$('roomCodeTitle').textContent=room.room_code;
$('roomStatus').textContent=room.status==='waiting'?'参加者募集中':room.status==='running'?'ゲーム進行中':room.status==='finished'?'ゲーム終了':'ルーム終了';
$('memberCount').textContent=`${state.members.length}/${room.max_players}人`;
$('members').innerHTML='';
for(const m of state.members){
 const row=el('div','member-item');
 const profileButton=el('button','profile-avatar-button');
 profileButton.type='button';
 profileButton.setAttribute('aria-label',m.display_name+'のプロフィールを見る');
 profileButton.append(avatarElement(m.picture_url,m.display_name));
 profileButton.onclick=()=>openMemberProfile(m.user_id);
 row.append(profileButton);
 const name=el('span','',m.display_name);name.className='member-name';name.tabIndex=0;
 name.setAttribute('role','button');name.setAttribute('aria-label',m.display_name+'のプロフィールを見る');
 name.onclick=()=>openMemberProfile(m.user_id);
 name.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();openMemberProfile(m.user_id);}};
 row.append(name);
 if(m.user_id===room.owner_id)row.append(el('span','owner-tag','OWNER'));
 if(m.member_role==='spectator')row.append(el('span','owner-tag','観戦'));
 $('members').append(row);
}
for(const req of (state.identity_requests||[])){
 const row=el('div','member-item');
 row.append(el('span','', '同じ表示名の参加希望者が、あなたのアカウントか確認しています。'));
 const approve=el('button','button tiny-button primary','自分だと承認');
 approve.onclick=async()=>{try{await api(`/api/rooms/${codePath}/identity/respond/${req.id}`,{method:'POST',body:JSON.stringify({approved:true})});await load();note('このルーム内でのアカウント紐付けを承認しました。');}catch(e){note(e.message,true);}};
 const reject=el('button','button tiny-button secondary','別人');
 reject.onclick=async()=>{try{await api(`/api/rooms/${codePath}/identity/respond/${req.id}`,{method:'POST',body:JSON.stringify({approved:false})});await load();note('別人として処理しました。');}catch(e){note(e.message,true);}};
 row.append(approve,reject);$('members').append(row);
}
$('lobbyControls').classList.toggle('hidden',room.status!=='waiting'||!owner);
$('taskSettings').classList.toggle('hidden',room.status!=='waiting'||!owner);
const roomTasks=state.room_tasks||[];
$('taskSettingCount').textContent=roomTasks.filter(t=>t.enabled).length+'件有効';
$('roomTaskList').innerHTML='';
for(const task of roomTasks){
 const row=el('div','task-item');
 const label=el('label','task-setting-label');
 const toggle=el('input','task-toggle');toggle.type='checkbox';toggle.checked=!!task.enabled;
 toggle.onchange=async()=>{try{await api(`/api/rooms/${codePath}/tasks/${task.id}`,{method:'PATCH',body:JSON.stringify({enabled:toggle.checked})});await load();note('タスク設定を更新しました。');}catch(e){toggle.checked=!toggle.checked;note(e.message,true);}};
 label.append(toggle,el('span','',task.name));
 const del=el('button','button tiny-button danger','削除');
 del.onclick=async()=>{if(!confirm('「'+task.name+'」を削除しますか？'))return;try{await api(`/api/rooms/${codePath}/tasks/${task.id}`,{method:'DELETE'});await load();note('タスクを削除しました。');}catch(e){note(e.message,true);}};
 row.append(label,del);$('roomTaskList').append(row);
}
const activeTasks=roomTasks.filter(t=>t.enabled).length;
$('taskSettingHint').textContent=activeTasks<3?'ゲーム開始には有効なタスクがあと'+(3-activeTasks)+'種類必要です。':'ゲーム開始できます。';
$('gamePanel').classList.toggle('hidden',!session||session.status==='waiting');
$('endGame').classList.toggle('hidden',!owner||!session||session.status!=='running');
$('closeRoom').classList.toggle('hidden',!owner||room.status==='closed'||(session&&session.status==='running'));
if(session){$('phasePill').textContent=session.status==='finished'?'終了':session.meeting_end_at?'会議中':'進行中';$('roleCard').innerHTML='';if(me){$('roleCard').append(el('div','role-label','あなたの役職'));$('roleCard').append(el('div','role-name',me.role==='imposter'?'チンポスター':(!me.alive?'アナルー（中古）':'アナルー')));if(me.role==='imposter'&&me.imposter_teammates?.length)$('roleCard').append(el('p','muted','仲間：'+me.imposter_teammates.join('、')));if(!me.alive)$('roleCard').append(el('p','dead-label','あなたは脱落しています'));}else if(state.spectator){$('roleCard').append(el('div','role-label','観戦モード'));$('roleCard').append(el('div','role-name','観戦者'));$('roleCard').append(el('p','muted','試合には参加せず、進行状況を確認できます。'));}else{$('roleCard').append(el('div','role-label','ルーム参加記録あり'));$('roleCard').append(el('div','role-name','参加者'));$('roleCard').append(el('p','muted','ルーム参加記録は確認できましたが、この試合の参加データがありません。安全に復元できる状態になるまで、観戦者には変更しません。'));}
const total=session.total_tasks||0,done=session.completed_tasks||0;$('taskProgress').textContent=`全体タスク ${done}/${total}`;
$('taskList').innerHTML='';if(me?.tasks?.length){$('taskList').append(el('h3','','あなたのタスク'));for(const t of me.tasks){const row=el('div','task-item');row.append(el('span','',`${t.number}. ${t.name}`));const btn=el('button','button tiny-button '+(t.completed?'done':'secondary'),t.completed?'完了':'完了にする');btn.disabled=t.completed||session.status!=='running'||!!session.meeting_end_at||(me.role==='imposter'&&!me.alive);btn.onclick=()=>act(`/api/rooms/${codePath}/tasks/${t.number}/complete`);row.append(btn);$('taskList').append(row);}}
$('gameActions').innerHTML='';if(session.status==='running'&&me){if(!session.meeting_end_at&&me.alive){const meeting=el('button','button secondary','会議を開始');meeting.onclick=()=>act(`/api/rooms/${codePath}/meeting`);$('gameActions').append(meeting);}if(session.meeting_end_at&&me.alive){$('gameActions').append(el('h3','action-heading','投票先'));for(const p of state.players.filter(p=>p.alive&&p.user_id!==myId)){const b=el('button','button secondary',p.display_name);b.disabled=!!me.vote;b.onclick=()=>act(`/api/rooms/${codePath}/vote`,{target_user_id:p.user_id});$('gameActions').append(b);}}
if(!session.meeting_end_at&&me.role==='imposter'&&me.alive){$('gameActions').append(el('h3','action-heading','対象を選択'));for(const p of (state.kill_targets||[])){const b=el('button','button danger',`脱落させる：${p.display_name}`);b.disabled=!!session.kill_notify_at;b.onclick=()=>{if(confirm(`${p.display_name}を脱落させますか？`))act(`/api/rooms/${codePath}/kill`,{target_user_id:p.user_id});};$('gameActions').append(b);}const sab=el('button','button danger','サボタージュを開始');sab.onclick=()=>{const text=prompt('サボタージュの内容を入力');if(text)act(`/api/rooms/${codePath}/sabotage`,{text});};sab.disabled=!!session.sabotage_end_at||!!session.kill_notify_at;$('gameActions').append(sab);}
if(session.sabotage_end_at&&me.alive){const resolve=el('button','button primary','サボタージュに対処');resolve.onclick=()=>act(`/api/rooms/${codePath}/sabotage/resolve`);$('gameActions').append(resolve);}}
$('sabotageBox').classList.toggle('hidden',!session.sabotage_end_at);$('sabotageBox').textContent=session.sabotage_end_at?`サボタージュ発生：${session.sabotage_text||''}（制限時間あり）`:'';
if(session.kill_notify_at){const t=new Date(session.kill_notify_at);$('taskProgress').textContent+=` ・脱落通知予定 ${t.toLocaleTimeString('ja-JP',{hour:'2-digit',minute:'2-digit'})}`;}
}
$('events').innerHTML='';const orderedEvents=[...(state.events||[])].sort((a,b)=>(Date.parse(b.created_at||'')||0)-(Date.parse(a.created_at||'')||0));for(const e of orderedEvents){const item=el('div','event-item');item.append(el('p','',e.message));if(e.created_at)item.append(el('small','',new Date(e.created_at).toLocaleString('ja-JP')));$('events').append(item);}if(!orderedEvents.length)$('events').append(el('p','muted','まだログはありません。'));
}
async function load(){try{state=await api(`/api/rooms/${codePath}/state`);render();}catch(e){note(e.message,true);}}
$('addRoomTask').onclick=async()=>{const input=$('newRoomTask');const name=input.value.trim();if(!name){note('タスク名を入力してください。',true);return;}try{await api(`/api/rooms/${codePath}/tasks`,{method:'POST',body:JSON.stringify({name})});input.value='';await load();note('タスクを追加しました。');}catch(e){note(e.message,true);}};
$('newRoomTask').addEventListener('keydown',e=>{if(e.key==='Enter')$('addRoomTask').click();});
$('startGame').onclick=async()=>{const n=Number($('imposterCount').value);if(!confirm(`${n}人のチンポスターでゲームを開始しますか？`))return;await act(`/api/rooms/${codePath}/start`,{imposter_count:n});};
$('endGame').onclick=async()=>{if(confirm('ゲームを終了しますか？'))await act(`/api/rooms/${codePath}/end`);};
$('closeRoom').onclick=async()=>{if(!confirm('このルームを解散しますか？\n解散後は参加者がこのルームを利用できなくなります。'))return;try{await api(`/api/rooms/${codePath}/close`,{method:'POST'});location.href='/home';}catch(e){note(e.message,true);}};
$('leaveRoom').onclick=async()=>{if(!confirm('ルームから退出しますか？'))return;try{await api(`/api/rooms/${codePath}/leave`,{method:'POST'});location.href='/home';}catch(e){note(e.message,true);}};
$('copyInvite').onclick=async()=>{const url=location.origin+'/invite/'+encodeURIComponent(code);try{if(navigator.share){await navigator.share({title:'AmongGayのルーム招待',text:'ルーム '+code+' に招待されています！',url});}else{await navigator.clipboard.writeText(url);note('招待リンクをコピーしました。LINEなどで共有してください。');}}catch(e){if(e.name!=='AbortError')note('招待リンクを共有できませんでした。',true);}};$('copyCode').onclick=async()=>{try{await navigator.clipboard.writeText(code);note('ルームIDをコピーしました。');}catch(e){note('コピーできませんでした。',true);}};
$('refreshState').onclick=load;
function connect(){try{const proto=location.protocol==='https:'?'wss':'ws';socket=new WebSocket(`${proto}://${location.host}/ws/${codePath}`);socket.onmessage=()=>load();socket.onclose=()=>{};}catch(e){}}
$('closeMemberProfile').onclick=()=> $('memberProfileDialog').close();
$('memberProfileDialog').addEventListener('click',event=>{if(event.target===$('memberProfileDialog'))$('memberProfileDialog').close();});
load();connect();refreshTimer=setInterval(load,5000);
