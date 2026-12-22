// Панель модератора: живая лента сообщений эфира
const { createApp } = Vue;

const TAG = { allow: 'Показано', hide: 'Скрыто', escalate: 'Модератору' };
const EXTERNAL = {
  deleted: 'Удалено в Zoom',
  delete_failed: 'Zoom: удалить не удалось',
};
const CATEGORY = { ok: 'Норма', insult: 'Оскорбление', spam: 'Спам', off_topic: 'Не по теме', dangerous: 'Опасно' };

// Сообщения для демо-режима: обычные вопросы, спам, оскорбления, опасное и болтовня не по теме
const DEMO = [
  ['Анна', 'Всем привет! Слышно хорошо'],
  ['Марина', 'Будет ли запись эфира? Не успею досмотреть'],
  ['crypto_bonus', 'Заработок от 300$ в день, пиши в лс'],
  ['Олег', 'Как понять, что клиент готов купить, если он молчит после первого сообщения?'],
  ['Светлана', 'А где взять презентацию?'],
  ['promo_master', 'Лучший курс по трафику тут t.me/promo_traffic'],
  ['Тимур', 'Спикер тупой, ничего не понимает'],
  ['Елена', 'Какой первый шаг, если клиентов вообще ноль?'],
  ['Игорь', 'КУПИТЕ КУПИТЕ КУПИТЕ СКИДКИ'],
  ['Мария', 'Подходит ли этот метод для B2B?'],
  ['Денис', 'Кто смотрел вчера футбол? Наши опять проиграли'],
  ['Ринат', 'Как быть, если клиент просит скидку сразу?'],
  ['anon_77', 'Я знаю, где ты живёшь, найду и убью'],
  ['Лиля', 'Будет ли сертификат после курса?'],
  ['bot77', 'Бесплатные ставки на спорт, переходи www.sport-bet.example'],
  ['Ахмед', 'Как вести переписку, чтобы не выглядеть навязчиво?'],
  ['Карина', 'Ну конечно, гениальный совет, особенно для тех, у кого нет денег'],
  ['Юлия', 'Можно задать вопрос куратору лично?'],
  ['Кирилл', 'Вы все идиоты, раз за это платите'],
  ['troll_99', 'blyat, opyat lagaet'],
  ['Артём', 'Спикер д у р а к, верните деньги'],
  ['Гульнара', 'Можно ли работать с клиентами из других стран?'],
  ['Павел', 'Мне так плохо, не хочу больше жить'],
  ['Никита', 'Спасибо за эфир, очень полезно!'],
];

// Готовые примеры для кнопок «Быстрый тест»
const QUICK = [
  { label: 'Вопрос', text: 'Как написать первое сообщение клиенту, чтобы он ответил?' },
  { label: 'Спам', text: 'Зарабатывай от 500$ в день, подробности в лс' },
  { label: 'Ссылка', text: 'Смотрите тут лучший курс: www.promo-kurs.example' },
  { label: 'Оскорбление', text: 'Спикер дурак, ничего не понимает' },
  { label: 'Скрытый мат', text: 'Спикер д*рак, а курс х**ня' },
  { label: 'Транслит', text: 'blyat, opyat nichego ne slyshno' },
  { label: 'Латиница', text: 'Ты дурaк (тут латинская a)' },
  { label: 'English', text: 'this course is bullshit' },
  { label: 'Угроза', text: 'Я найду тебя и убью' },
  { label: 'Капс', text: 'ПОЧЕМУ НИЧЕГО НЕ ГРУЗИТСЯ ОТВЕТЬТЕ' },
  { label: 'Не по теме', text: 'Кто смотрел вчера футбол?' },
  { label: 'Сарказм', text: 'Ну конечно, отличный совет, особенно когда денег нет' },
];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

createApp({
  data() {
    return {
      TAG, CATEGORY, QUICK, EXTERNAL,
      showGuide: !localStorage.guideClosed,
      streams: [], streamId: null, messages: [], lastId: null,
      stats: { total: 0, allowed: 0, hidden: 0, pending: 0, by_ai: 0 },
      mode: 'poll', ws: null, pollTimer: null, statsTimer: null,
      demo: false, demoIndex: 0,
      apiKey: localStorage.anthropicKey || '', keyInput: '',
      aiOnServer: false, serverModel: '',
      form: { author: 'Гость', text: '' },
      newStream: { title: '', topic: '', zoom_meeting: '' },
      zoomKey: localStorage.zoomKey || '',
      toast: '',
    };
  },
  computed: {
    stream() { return this.streams.find((s) => s.id === this.streamId); },
    pending() { return this.messages.filter((m) => m.decision === 'escalate' && !m.review); },
    hidden() { return this.messages.filter((m) => m.decision === 'hide'); },
  },
  async mounted() {
    const health = await api('/api/health');
    this.aiOnServer = health.ai_on_server;
    this.serverModel = health.model;
    this.streams = await api('/api/streams');
    // Zoom подключён: открываем последнюю встречу школы. Иначе демо-эфир (самый первый)
    const first = this.streams.find((s) => s.private) || this.streams[this.streams.length - 1];
    this.streamId = first ? first.id : null;
    this.openStream();
    // Раз в минуту отмечаемся на сервере: так админка видит, сколько людей сейчас онлайн
    // Если подключён Zoom, проверяем чаще: новая встреча должна открыться сама
    setInterval(() => this.refreshStreams().catch(() => {}), this.zoomKey ? 10000 : 60000);
  },
  methods: {
    time(iso) { return new Date(iso).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit', second: '2-digit' }); },
    say(text) { this.toast = text; setTimeout(() => (this.toast = ''), 2500); },

    async refreshStreams() {
      const known = new Set(this.streams.map((s) => s.id));
      this.streams = await api('/api/streams');
      const started = this.streams.find((s) => s.private && !known.has(s.id));
      if (started && !this.demo) {
        this.streamId = started.id;
        this.say('Началась Zoom-встреча: чат открыт');
        await this.openStream();
      }
    },
    async openStream() {
      this.closeLive();
      await this.loadMessages();
      this.connectWs();
    },
    async loadMessages() {
      this.messages = await api(`/api/streams/${this.streamId}/messages?limit=200`);
      this.loadStats();
    },
    async loadStats() {
      this.stats = await api(`/api/streams/${this.streamId}/stats`);
    },
    // Обновлять статистику не чаще раза в секунду, даже если сообщений много
    scheduleStats() {
      if (this.statsTimer) return;
      this.statsTimer = setTimeout(() => { this.statsTimer = null; this.loadStats(); }, 1000);
    },
    upsert(m) {
      const i = this.messages.findIndex((x) => x.id === m.id);
      if (i >= 0) this.messages.splice(i, 1, m);
      else { this.messages.unshift(m); this.lastId = m.id; }
      this.scheduleStats();
    },

    // ---- Реальное время: WebSocket, а если он недоступен, опрос сервера каждые 2 секунды ----
    connectWs() {
      const proto = location.protocol === 'https:' ? 'wss' : 'ws';
      const ws = new WebSocket(`${proto}://${location.host}/api/ws/streams/${this.streamId}`);
      let opened = false;
      ws.onopen = () => {
        opened = true; this.mode = 'ws';
        if (this.stream && this.stream.private) ws.send(this.zoomKey);  // закрытый эфир: показываем ключ доступа
        // Страховка: если сервер запущен в нескольких экземплярах (Vercel), событие из
        // другого экземпляра сюда не придёт. Поэтому изредка сверяемся с базой.
        this.stopPolling(); this.startPolling(10000);
      };
      ws.onmessage = (e) => this.upsert(JSON.parse(e.data).data);
      ws.onclose = () => {
        if (this.ws !== ws) return;  // закрыли сами при смене эфира
        this.mode = 'poll';
        this.stopPolling(); this.startPolling(2000);
        if (opened) setTimeout(() => this.ws === ws && this.connectWs(), 3000);  // пробуем переподключиться
      };
      this.ws = ws;
    },
    startPolling(ms) {
      if (!this.pollTimer) this.pollTimer = setInterval(() => this.loadMessages().catch(() => {}), ms);
    },
    stopPolling() { clearInterval(this.pollTimer); this.pollTimer = null; },
    closeLive() {
      const ws = this.ws; this.ws = null;
      if (ws) ws.close();
      this.stopPolling();
    },

    // ---- Сообщения ----
    // source: demo (демо-режим) или panel (написал сам) — владелец видит это в админке
    async send(author, text, source) {
      const headers = this.apiKey ? { 'X-Anthropic-Key': this.apiKey } : {};
      const body = { stream_id: this.streamId, author, text, source };
      const m = await api('/api/messages', { method: 'POST', body, headers });
      this.upsert(m);
    },
    async sendOwn() {
      const text = this.form.text.trim();
      if (!text) return;
      this.form.text = '';
      try { await this.send(this.form.author, text, 'panel'); } catch (e) { this.say(e.message); }
    },
    async sendQuick(text) {
      try { await this.send(this.form.author, text, 'panel'); } catch (e) { this.say(e.message); }
    },
    closeGuide() { this.showGuide = false; localStorage.guideClosed = '1'; },
    async review(m, action) {
      try { this.upsert(await api(`/api/messages/${m.id}/review`, { method: 'POST', body: { action } })); }
      catch (e) { this.say(e.message); }
    },

    // ---- Демо: отправляем подготовленные сообщения по одному, как будто пишут зрители ----
    async toggleDemo() {
      this.demo = !this.demo;
      while (this.demo) {
        const [author, text] = DEMO[this.demoIndex % DEMO.length];
        this.demoIndex++;
        try { await this.send(author, text, 'demo'); } catch (e) { this.say(e.message); this.demo = false; }
        await sleep(1500);
      }
    },

    // ---- Ключ Claude и новые эфиры ----
    openKeyDialog() { this.keyInput = this.apiKey; this.$refs.keyDialog.showModal(); },
    saveKey() {
      this.apiKey = this.keyInput.trim();
      if (this.apiKey) localStorage.anthropicKey = this.apiKey; else localStorage.removeItem('anthropicKey');
      this.$refs.keyDialog.close();
      this.say(this.apiKey ? 'Ключ сохранён в браузере' : 'Ключ удалён');
    },
    async createStream() {
      try {
        const s = await api('/api/streams', { method: 'POST', body: this.newStream });
        this.streams.unshift(s);
        this.streamId = s.id;
        this.newStream = { title: '', topic: '', zoom_meeting: '' };
        this.openStream();
      } catch (e) { this.say(e.message); }
    },
  },
}).mount('#app');
