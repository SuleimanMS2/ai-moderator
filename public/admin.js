// Админ-панель: общая статистика и управление стоп-словами
const { createApp } = Vue;

const CATEGORY = { insult: 'Оскорбления', spam: 'Спам, реклама', off_topic: 'Не по теме', dangerous: 'Опасное' };
const WORD_CATEGORY = { insult: 'Оскорбления', spam: 'Спам и реклама', dangerous: 'Опасный контент' };

createApp({
  data() {
    return {
      WORD_CATEGORY,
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
      const [data, words] = await Promise.all([this.adminApi('/api/admin/overview'), this.adminApi('/api/admin/words')]);
      this.data = data; this.words = words;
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
