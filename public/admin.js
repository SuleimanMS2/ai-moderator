// Админ-панель: общая статистика и управление стоп-словами
const { createApp } = Vue;

const CATEGORY = { insult: 'Оскорбления', spam: 'Спам, реклама', off_topic: 'Не по теме', dangerous: 'Опасное' };
const DECISION = { allow: 'Показано', hide: 'Скрыто', escalate: 'Модератору' };
const SOURCE = { demo: 'демо', panel: 'написал сам', api: 'через API', zoom: 'из Zoom' };

// Коротко о браузере: «Chrome · Windows», «curl»
function browser(ua) {
  if (!ua) return 'Неизвестно';
  const b = /Edg\//.test(ua) ? 'Edge' : /YaBrowser/.test(ua) ? 'Яндекс' : /OPR\//.test(ua) ? 'Opera'
    : /Chrome\//.test(ua) ? 'Chrome' : /Firefox\//.test(ua) ? 'Firefox' : /Safari\//.test(ua) ? 'Safari'
    : /curl/i.test(ua) ? 'curl' : /python/i.test(ua) ? 'Python' : /postman/i.test(ua) ? 'Postman' : ua.split(/[ /]/)[0];
  const os = /Windows/.test(ua) ? 'Windows' : /Android/.test(ua) ? 'Android' : /iPhone|iPad/.test(ua) ? 'iOS'
    : /Mac OS/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : '';
  return os ? `${b} · ${os}` : b;
}

const WORD_CATEGORY = { insult: 'Оскорбления', spam: 'Спам и реклама', dangerous: 'Опасный контент' };

createApp({
  data() {
    return {
      WORD_CATEGORY, DECISION, SOURCE,
      visitors: [], selected: null, detail: null,
      token: sessionStorage.adminToken || '', data: null, words: [], error: '', toast: '',
      newWord: { word: '', category: 'insult' }, timer: null,
    };
  },
  computed: {
    maxHour() { return Math.max(1, ...this.data.hourly); },
    categories() {
      return Object.entries(CATEGORY).map(([key, label]) => ({ key, label, count: this.data.by_category[key] || 0 }));
    },
    maxCategory() { return Math.max(1, ...this.categories.map((c) => c.count)); },
    agreement() {
      const { agree, disagree } = this.data.review_agreement;
      return agree + disagree ? Math.round((agree / (agree + disagree)) * 100) + '%' : '—';
    },
  },
  mounted() { if (this.token) this.login(); },
  methods: {
    adminApi(path, opts = {}) { return api(path, { ...opts, headers: { 'X-Admin-Token': this.token } }); },
    say(text) { this.toast = text; setTimeout(() => (this.toast = ''), 2500); },
    browser,
    dt(iso) { return new Date(iso).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }); },
    async openVisitor(v) {
      this.selected = v.id;
      this.detail = await this.adminApi(`/api/admin/visitors/${encodeURIComponent(v.id)}`);
    },
    hourLabel(i) { const ago = 23 - i; return ago === 0 ? 'последний час' : `${ago} ч назад`; },

    async login() {
      try {
        await this.load();
        sessionStorage.adminToken = this.token;
        this.error = '';
        this.timer = setInterval(() => this.load().catch(() => {}), 10000);
      } catch (e) {
        this.error = e.message;
        sessionStorage.removeItem('adminToken');
      }
    },
    logout() {
      clearInterval(this.timer);
      sessionStorage.removeItem('adminToken');
      this.token = ''; this.data = null;
    },
    async load() {
      const [data, words, visitors] = await Promise.all([
        this.adminApi('/api/admin/overview'), this.adminApi('/api/admin/words'), this.adminApi('/api/admin/visitors'),
      ]);
      this.data = data; this.words = words; this.visitors = visitors;
    },
    async addWord() {
      try {
        const w = await this.adminApi('/api/admin/words', { method: 'POST', body: this.newWord });
        this.words.push(w);
        this.newWord.word = '';
        this.say('Слово добавлено');
      } catch (e) { this.say(e.message); }
    },
    async removeWord(w) {
      try {
        await this.adminApi(`/api/admin/words/${w.id}`, { method: 'DELETE' });
        this.words = this.words.filter((x) => x.id !== w.id);
      } catch (e) { this.say(e.message); }
    },
  },
}).mount('#app');
