async function loadLinkedAccounts(){
  const node=$('linkedAccounts');
  if(!node)return;
  const data=await api('/api/me/accounts');
  const accounts=data.accounts||{};
  node.innerHTML='';
  [['LINE',accounts.line],['Google',accounts.google]].forEach(([name,linked])=>{
    const row=document.createElement('div');
    row.className='join-row';
    const label=document.createElement('strong');label.textContent=name;
    const status=document.createElement('span');status.className='count-pill';status.textContent=linked?'連携済み':'未連携';
    row.append(label,status);node.append(row);
  });
}
async function loadProfile(){
  const data=await api('/api/me');
  const user=data.user||{};
  $('profileName').value=user.display_name||'';
  $('profileComment').value=user.profile_comment||'';
  const image=$('profilePreview'), initial=$('profileInitial');
  if(user.picture_url){image.src=user.picture_url;image.hidden=false;initial.hidden=true;}
  else{image.hidden=true;initial.hidden=false;initial.textContent=(user.display_name||'？').slice(0,1);}
}
async function saveProfile(){
  const name=$('profileName').value.trim();
  if(!name){note('表示名を入力してください。',true);return;}
  try{
    await api('/api/me/profile',{method:'PUT',body:JSON.stringify({display_name:name,profile_comment:$('profileComment').value.trim()})});
    const file=$('profileImage').files[0];
    if(file){const form=new FormData();form.append('file',file);await api('/api/me/avatar',{method:'POST',body:form});}
    note('プロフィールを保存しました。');await loadProfile();
  }catch(error){note(error.message,true);}
}
async function resetProfile(){
  if(!confirm('LINEのプロフィール画像・表示名に戻しますか？'))return;
  try{await api('/api/me/profile/reset',{method:'POST'});$('profileImage').value='';await loadProfile();note('LINEのプロフィールに戻しました。');}
  catch(error){note(error.message,true);}
}
if($('profilePanel')){
  $('saveProfile').onclick=saveProfile;
  if($('resetProfile'))$('resetProfile').onclick=resetProfile;
  loadProfile().catch(error=>note(error.message,true));
  loadLinkedAccounts().catch(()=>{const node=$('linkedAccounts');if(node)node.textContent='連携状況を読み込めませんでした。';});
}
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
    // Keep an existing browser subscription synchronized with the server-side
    // endpoint record whenever settings are opened. This repairs missing DB rows.
    if(subscription){
      await api('/api/notifications/subscribe',{method:'POST',body:JSON.stringify(subscription.toJSON())});
    }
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
