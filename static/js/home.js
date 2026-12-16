const $ = (id) => document.getElementById(id);
const profileAvatar=document.querySelector('.user-avatar img[data-fallback]');
if(profileAvatar){profileAvatar.addEventListener('error',()=>{const fallback=document.createElement('span');fallback.className='avatar small avatar-fallback';fallback.textContent=profileAvatar.dataset.fallback||'？';profileAvatar.replaceWith(fallback);},{once:true});}
const notice = (message, bad=false) => { $('notice').textContent = message; $('notice').className = 'notice ' + (bad ? 'error' : ''); };
async function api(url, options={}) {
  const response = await fetch(url, {credentials:'same-origin', headers:{'Content-Type':'application/json', ...(options.headers||{})}, ...options});
  if(response.status===401){location.href='/auth/login?next='+encodeURIComponent(location.pathname+location.search);throw new Error('LINEログイン画面へ移動します。');}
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
      btn.onclick=()=>{location.href='/rooms/'+encodeURIComponent(room.room_code);};
      item.append(info,btn);list.append(item);
    }
  } catch(e){list.textContent=e.message;}
}
$('createRoom').onclick=async()=>{try{const data=await api('/api/rooms',{method:'POST',body:JSON.stringify({max_players:Number($('maxPlayers').value)})});location.href=`/rooms/${encodeURIComponent(data.room.room_code)}`;}catch(e){notice(e.message,true);}};
$('joinRoom').onclick=async()=>{
  const code=$('roomCode').value.trim().toUpperCase();
  if(!/^[A-Z0-9!?_-]{1,7}$/.test(code)){notice('ルームIDを確認してください。',true);return;}
  const path=encodeURIComponent(code);
  try{
    let result=await api(`/api/rooms/${path}/join`,{method:'POST'});
    if(result.needs_identity_confirmation){
      const same=confirm(`このルームには「${result.candidate.display_name}」という同じ表示名の参加者がいます。\n\nこの人は自分ですか？\n\n「OK」：本人確認を依頼する\n「キャンセル」：別人として参加する`);
      if(same){
        await api(`/api/rooms/${path}/identity/request`,{method:'POST',body:JSON.stringify({candidate_user_id:result.candidate.user_id})});
        notice('既存参加者に本人確認を依頼しました。承認後、もう一度ルームIDを入力して参加してください。');
        return;
      }
      result=await api(`/api/rooms/${path}/join?separate=true`,{method:'POST'});
    }
    if(result.ok)location.href=`/rooms/${path}`;
  }catch(e){notice(e.message,true);}
};
$('roomCode').addEventListener('input',e=>e.target.value=e.target.value.toUpperCase().replace(/[^A-Z0-9!?_-]/g,'').slice(0,7));
$('refreshMyRooms').onclick=loadMyRooms; loadMyRooms();

