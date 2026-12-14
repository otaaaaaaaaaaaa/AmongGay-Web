const $ = (id) => document.getElementById(id);
const notice = (message, bad=false) => { $('notice').textContent = message; $('notice').className = 'notice ' + (bad ? 'error' : ''); };
async function api(url, options={}) {
  const response = await fetch(url, {credentials:'same-origin', headers:{'Content-Type':'application/json', ...(options.headers||{})}, ...options});
  const data = await response.json().catch(()=>({}));
  if (!response.ok) throw new Error(data.detail || '処理に失敗しました。');
  return data;
}
async function loadMyRooms(){
  const list=$('myRoomList');
  try {
    const data=await api('/api/my-rooms');
    list.innerHTML='';
    if(!data.rooms.length){list.innerHTML='<p class="muted">参加中のルームはありません。</p>';return;}
    for(const room of data.rooms){
      const item=document.createElement('div');item.className='room-item';
      const info=document.createElement('div');
      const title=document.createElement('b');title.textContent=room.room_code;
      const meta=document.createElement('small');meta.textContent=room.member_count+'/'+room.max_players+'人 ・ '+(room.status==='running'?'ゲーム中':'参加受付中')+(room.member_role==='owner'?' ・ オーナー':'');
      info.append(title,meta);
      const btn=document.createElement('button');btn.className='button primary small';btn.textContent='入室';
      btn.onclick=()=>{location.href='/rooms/'+room.room_code;};
      item.append(info,btn);list.append(item);
    }
  } catch(e){list.textContent=e.message;}
}
async function loadRooms(){
  try {
    const data = await api('/api/rooms');
    $('roomList').innerHTML = '';
    if (!data.rooms.length) { $('roomList').innerHTML = '<p class="muted">現在参加受付中のルームはありません。</p>'; return; }
    for (const room of data.rooms) {
      const item = document.createElement('div'); item.className='room-item';
      const info=document.createElement('div');
      const title=document.createElement('b');title.textContent=room.room_code;
      const meta=document.createElement('small');meta.textContent=room.member_count+'/'+room.max_players+'人 ・ '+(room.status==='running'?'ゲーム中':'参加受付中');
      info.append(title,meta);
      const btn=document.createElement('button');btn.className='button secondary small';btn.textContent=room.status==='running'?'観戦':'参加';
      btn.onclick=async()=>{try{await api('/api/rooms/'+room.room_code+'/join',{method:'POST'});location.href='/rooms/'+room.room_code;}catch(e){notice(e.message,true);}};
      item.append(info,btn);$('roomList').append(item);
    }
  } catch(e){ $('roomList').textContent=e.message; }
}
$('createRoom').onclick=async()=>{try{const data=await api('/api/rooms',{method:'POST',body:JSON.stringify({max_players:Number($('maxPlayers').value)})});location.href=`/rooms/${data.room.room_code}`;}catch(e){notice(e.message,true);}};
$('joinRoom').onclick=async()=>{const code=$('roomCode').value.trim().toUpperCase();if(code.length!==6){notice('6桁のルームIDを入力してください。',true);return;}try{await api(`/api/rooms/${code}/join`,{method:'POST'});location.href=`/rooms/${code}`;}catch(e){notice(e.message,true);}};
$('roomCode').addEventListener('input',e=>e.target.value=e.target.value.toUpperCase().replace(/[^A-Z0-9]/g,''));
$('refreshRooms').onclick=loadRooms; $('refreshMyRooms').onclick=loadMyRooms; loadMyRooms(); loadRooms();


const notificationKeys=['game_start','game_end','meeting_start','vote_result','death','personal','room_activity','sabotage','task_complete','vote_cast'];
const notificationLabels={game_start:'ゲーム開始',game_end:'ゲーム終了',meeting_start:'会議・緊急会議開始',vote_result:'投票結果・追放',death:'死亡の公開',personal:'自分に関係する通知',room_activity:'ルーム参加・退出',sabotage:'サボタージュ発生・解除',task_complete:'タスク完了',vote_cast:'投票が行われたとき'};
const notificationStatus=(message,bad=false)=>{const node=$('notificationStatus');if(node){node.textContent=message;node.className='tiny '+(bad?'notice error':'muted');}};
const base64UrlToBytes=value=>{const padding='='.repeat((4-value.length%4)%4);const base64=(value+padding).replace(/-/g,'+').replace(/_/g,'/');const raw=atob(base64);return Uint8Array.from([...raw].map(char=>char.charCodeAt(0)));};
async function loadNotificationSettings(){
  if(!$('notificationPanel'))return;
  try{
    const [config,settings]=await Promise.all([api('/api/notifications/config'),api('/api/notifications/settings')]);
    if(!config.configured){notificationStatus('通知サーバーの設定が未完了です。');$('enableNotifications').disabled=true;return;}
    notificationKeys.forEach(key=>{const checkbox=$('notify_'+key);if(checkbox)checkbox.checked=!!settings.preferences[key];});
    if(!('serviceWorker' in navigator)||!('PushManager' in window)){notificationStatus('このブラウザはプッシュ通知に対応していません。',true);$('enableNotifications').disabled=true;return;}
    const registration=await navigator.serviceWorker.ready;
    const subscription=await registration.pushManager.getSubscription();
    $('notificationBadge').textContent=subscription?'有効':'未設定';
    notificationStatus(subscription?'この端末で通知を受け取れます。':'通知を有効にすると、この端末に通知が届きます。');
    $('disableNotifications').disabled=!subscription;
  }catch(error){notificationStatus(error.message,true);}
}
async function enableNotifications(){
  try{
    if(!('serviceWorker' in navigator)||!('PushManager' in window))throw new Error('このブラウザはプッシュ通知に対応していません。');
    if(!('Notification' in window))throw new Error('通知機能を利用できません。');
    const permission=await Notification.requestPermission();
    if(permission!=='granted')throw new Error('通知が許可されませんでした。iPhoneの設定から通知を許可してください。');
    const config=await api('/api/notifications/config');
    const registration=await navigator.serviceWorker.register('/sw.js');
    await navigator.serviceWorker.ready;
    let subscription=await registration.pushManager.getSubscription();
    if(!subscription)subscription=await registration.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:base64UrlToBytes(config.public_key)});
    await api('/api/notifications/subscribe',{method:'POST',body:JSON.stringify(subscription.toJSON())});
    $('notificationBadge').textContent='有効';
    $('disableNotifications').disabled=false;
    notificationStatus('この端末の通知を有効にしました。');
  }catch(error){notificationStatus(error.message,true);}
}
async function disableNotifications(){
  try{
    const registration=await navigator.serviceWorker.ready;
    const subscription=await registration.pushManager.getSubscription();
    if(subscription){await api('/api/notifications/unsubscribe',{method:'POST',body:JSON.stringify({endpoint:subscription.endpoint})});await subscription.unsubscribe();}
    $('notificationBadge').textContent='停止中';
    $('disableNotifications').disabled=true;
    notificationStatus('この端末の通知を停止しました。');
  }catch(error){notificationStatus(error.message,true);}
}
async function saveNotificationPreferences(){
  const preferences={};
  notificationKeys.forEach(key=>{preferences[key]=$('notify_'+key).checked;});
  try{await api('/api/notifications/settings',{method:'PUT',body:JSON.stringify({preferences})});notificationStatus('通知の受信設定を保存しました。');}
  catch(error){notificationStatus(error.message,true);}
}
async function sendTestNotification(){
  try{await api('/api/notifications/test',{method:'POST'});notificationStatus('テスト通知を送信しました。届くまで少し待ってください。');}
  catch(error){notificationStatus(error.message,true);}
}
if($('notificationPanel')){
  $('enableNotifications').onclick=enableNotifications;
  $('disableNotifications').onclick=disableNotifications;
  $('testNotification').onclick=sendTestNotification;
  notificationKeys.forEach(key=>{$('notify_'+key).addEventListener('change',saveNotificationPreferences);});
  loadNotificationSettings();
}
