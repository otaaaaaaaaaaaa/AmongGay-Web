(() => {
  const page = document.body.dataset.tourPage;
  if (!page) return;
  const key = 'ag_tour_' + page + '_choice';
  const stepsByPage = {
    home: [
      { selector: '#myRoomList', title: '参加中のルーム', body: '参加しているルームはここに表示されます。「入室」からいつでも戻れます。' },
      { selector: '#createRoom', title: 'ルームを作成', body: '新しいルームを作る場所です。最大参加人数を選んで作成します。今回は説明だけなので、ボタンは押さなくて大丈夫です。' },
      { selector: '#roomCode', title: '招待されたルームに参加', body: '友達から教えてもらったルームIDを入力して参加します。招待リンクから開くこともできます。' },
      { selector: '.user-mini', title: 'ユーザー設定', body: '右上のアイコンから、表示名・プロフィール画像・ひとこと・通知設定やアカウント連携を確認できます。' },
      { selector: 'a[href="/help"]', title: '遊び方・ルール', body: 'ゲームのルールや各機能の詳しい説明はこちら。あとから見返すこともできます。' }
    ],
    room: [
      { selector: '#roomCodeTitle', title: 'ルームIDと招待', body: 'このIDを友達に共有すると同じルームに参加できます。「友達を招待」からリンクを共有することもできます。' },
      { selector: '#members', title: '参加者', body: 'このルームにいるメンバーが表示されます。メンバーのアイコンや名前を押すとプロフィールを確認できます。' },
      { selector: '#lobbyControls', title: 'ゲーム設定', body: 'ゲーム開始前にチンポスターの人数を設定します。ゲーム開始はルーム管理者が行います。' },
      { selector: '#taskSettings', title: 'ルーム専用タスク', body: '必要に応じて、このルームで使うタスクを追加・編集できます。ゲーム開始後は変更できません。' },
      { selector: '#gamePanel', title: 'ゲーム画面', body: 'ゲーム開始後は、自分の役職やタスク、利用できるゲーム操作がここに表示されます。' },
      { selector: '#eventScroll', title: 'ゲームログ', body: '会議や投票、タスクなどの出来事を確認できます。新しいログが上に表示されます。' }
    ],
    settings: [
      { selector: '#profilePanel', title: 'プロフィール', body: '表示名・アイコン画像・ひとことを変更できます。ここでの変更はAmongGay内だけに反映されます。' },
      { selector: '#linkedAccounts', title: '連携中のアカウント', body: '現在このAmongGayアカウントに連携されているログイン方法を確認できます。' },
      { selector: '#accountLinkPanel', title: 'アカウント連携', body: 'LINEやGoogleを連携すると、同じAmongGayアカウントを引き続き利用できます。ゲストの場合も、連携するとデータを引き継げます。' },
      { selector: '#notificationPanel', title: 'プッシュ通知', body: '通知を有効にしたり、受け取る通知の種類を選んだりできます。通知は端末ごとに設定してください。' }
    ]
  };
  const steps = stepsByPage[page] || [];
  const welcome = document.getElementById('tourWelcomeDialog');
  const layer = document.getElementById('tourLayer');
  const spotlight = document.getElementById('tourSpotlight');
  const card = document.getElementById('tourCard');
  const title = document.getElementById('tourTitle');
  const body = document.getElementById('tourBody');
  const count = document.getElementById('tourCount');
  const prev = document.getElementById('tourPrev');
  const next = document.getElementById('tourNext');
  let index = 0;
  let active = false;

  function openWelcome() {
    if (!welcome) return;
    if (typeof welcome.showModal === 'function') welcome.showModal();
    else welcome.hidden = false;
  }
  function closeWelcome() {
    if (!welcome) return;
    if (typeof welcome.close === 'function' && welcome.open) welcome.close();
    else welcome.hidden = true;
  }
  function visible(el) {
    if (!el) return false;
    const style = getComputedStyle(el);
    return style.display !== 'none' && style.visibility !== 'hidden' && el.getClientRects().length > 0;
  }
  function findNext(from) {
    for (let i = from; i < steps.length; i++) {
      const el = document.querySelector(steps[i].selector);
      if (visible(el)) return i;
    }
    return -1;
  }
  function findPrevious(from) {
    for (let i = from; i >= 0; i--) {
      const el = document.querySelector(steps[i].selector);
      if (visible(el)) return i;
    }
    return -1;
  }
  function finish() {
    active = false;
    document.body.classList.remove('tour-active');
    if (layer) layer.hidden = true;
    if (spotlight) spotlight.hidden = true;
  }
  function render() {
    const step = steps[index];
    if (!step) return finish();
    const target = document.querySelector(step.selector);
    if (!visible(target)) {
      const nextIndex = findNext(index + 1);
      if (nextIndex < 0) return finish();
      index = nextIndex;
      return render();
    }
    target.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' });
    window.setTimeout(() => {
      if (!active) return;
      const rect = target.getBoundingClientRect();
      const pad = 7;
      spotlight.style.top = Math.max(8, rect.top - pad) + 'px';
      spotlight.style.left = Math.max(8, rect.left - pad) + 'px';
      spotlight.style.width = Math.min(window.innerWidth - 16, rect.width + pad * 2) + 'px';
      spotlight.style.height = Math.min(window.innerHeight - 16, rect.height + pad * 2) + 'px';
      title.textContent = step.title;
      body.textContent = step.body;
      count.textContent = (index + 1) + ' / ' + steps.length;
      prev.disabled = index === 0;
      next.textContent = index === steps.length - 1 ? '説明を終了' : '次へ';
    }, 220);
  }
  function start() {
    closeWelcome();
    if (!steps.length || !layer) return;
    active = true;
    index = findNext(0);
    if (index < 0) return finish();
    layer.hidden = false;
    spotlight.hidden = false;
    document.body.classList.add('tour-active');
    render();
  }
  document.getElementById('startTour')?.addEventListener('click', start);
  document.getElementById('tourStart')?.addEventListener('click', () => {
    try { localStorage.setItem(key, 'started'); } catch (_) {}
    start();
  });
  document.getElementById('tourSkipWelcome')?.addEventListener('click', () => {
    try { localStorage.setItem(key, 'skipped'); } catch (_) {}
    closeWelcome();
  });
  prev?.addEventListener('click', () => {
    if (index > 0) {
      const previousIndex = findPrevious(index - 1);
      if (previousIndex >= 0) { index = previousIndex; render(); }
    }
  });
  next?.addEventListener('click', () => {
    if (index >= steps.length - 1) return finish();
    const nextIndex = findNext(index + 1);
    if (nextIndex < 0) return finish();
    index = nextIndex;
    render();
  });
  document.getElementById('tourClose')?.addEventListener('click', finish);
  window.addEventListener('resize', () => { if (active) render(); });
  document.addEventListener('keydown', event => { if (active && event.key === 'Escape') finish(); });
  let hasChoice = false;
  try { hasChoice = Boolean(localStorage.getItem(key)); } catch (_) {}
  if (!hasChoice) window.setTimeout(openWelcome, 450);
})();