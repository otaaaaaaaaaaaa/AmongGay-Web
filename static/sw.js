const CACHE='amonggay-shell-v29';
const CORE=['/','/static/css/app.css','/static/js/home.js','/static/js/room.js','/static/js/admin.js','/static/js/tour.js'];
self.addEventListener('install',event=>event.waitUntil(caches.open(CACHE).then(cache=>cache.addAll(CORE))));
self.addEventListener('activate',event=>event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(key=>key!==CACHE).map(key=>caches.delete(key))))));
self.addEventListener('fetch',event=>{
  const url=new URL(event.request.url);
  if(event.request.method!=='GET'||url.pathname.startsWith('/api/')||url.pathname.startsWith('/auth/')||url.pathname.startsWith('/ws/')||url.pathname.startsWith('/rooms/')||url.pathname==='/home'||url.pathname==='/admin'||url.pathname==='/sw.js')return;
  if(url.origin!==location.origin)return;
  event.respondWith(fetch(event.request).then(response=>{
    if(response.ok&&(url.pathname==='/'||url.pathname.startsWith('/static/'))){const copy=response.clone();caches.open(CACHE).then(cache=>cache.put(event.request,copy));}
    return response;
  }).catch(()=>caches.match(event.request)));
});
self.addEventListener('push',event=>{
  let data={};
  try{data=event.data?event.data.json():{};}catch(_){data={body:event.data?.text()||''};}
  const title=data.title||'AmongGay';
  const options={body:data.body||'新しいお知らせがあります。',icon:'/static/icons/icon-192-2.png',badge:'/static/icons/icon-192-2.png',data:{url:data.url||'/home'},tag:data.tag||undefined};
  event.waitUntil(self.registration.showNotification(title,options));
});
self.addEventListener('notificationclick',event=>{
  event.notification.close();
  const target=new URL(event.notification.data?.url||'/home',self.location.origin).href;
  event.waitUntil(clients.matchAll({type:'window',includeUncontrolled:true}).then(windows=>{
    for(const client of windows){if(client.url.startsWith(self.location.origin)){client.navigate(target);return client.focus();}}
    return clients.openWindow(target);
  }));
});
