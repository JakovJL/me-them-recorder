// Browser-only stand-in for the sharing bridge (Vite preview). It never ships:
// ``installDevApi`` is behind ``import.meta.env.DEV``.
export function attachShareDevApi(api, state, eventQueue) {
  const links = new Map();
  let job = 0;
  let timer = null;
  const meeting = (stem) => (state.meeting_history || []).find((item) => item.stem === stem);
  const folder = () => state.meetings_folder_state ||= {
    ok: true, path: 'C:\\Users\\Dev\\Me-Them Recorder\\Встречи', auto: true, waiting: 0,
    older: Math.max(0, (state.meeting_history || []).length - 1), error: null,
  };
  const publishFolder = () => {
    eventQueue.push({ kind: 'meetings_folder', payload: { ...folder() } });
    return { ...folder() };
  };

  Object.assign(api, {
    configure_share_labels: async () => ({ ok: true }),
    get_share_info: async (stem) => {
      const item = meeting(stem);
      if (!item) return { ok: false, error: { key: 'error.shareNotSaved' } };
      const seconds = Number(item.duration) || 0;
      return {
        ok: true,
        stem,
        formats: state.demo_audio_seconds ? {
          mp3: { size: seconds * 6000, ready: false },
          flac: { size: seconds * 52800, ready: false },
          wav: { size: seconds * 96000, ready: false },
        } : {},
        items: [
          ...(item.has_analysis ? [{ kind: 'summary', size: 2300 }] : []),
          { kind: 'transcript', size: 13400 },
          ...(item.has_qa ? [{ kind: 'questions', size: 1900 }] : []),
        ],
        link: links.get(stem) ?? item.link ?? '',
        folder: '',
      };
    },
    share_meeting: async (stem, kinds, format, action) => {
      const item = meeting(stem);
      const id = (job += 1);
      const words = { recording: 'запись', summary: 'резюме', transcript: 'транскрипт', questions: 'вопросы' };
      const sizes = { recording: (Number(item?.duration) || 0) * 6000, summary: 2300, transcript: 13400, questions: 1900 };
      const day = String(stem).slice(8, 18);
      const base = { id, stem, action };
      const finish = () => eventQueue.push({ kind: 'share_job', payload: {
        ...base, state: 'done', percent: 100, folder: folder().path,
        files: kinds.map((kind) => ({
          kind, name: `${day} ${item?.title || 'Встреча'} - ${words[kind]}.${kind === 'recording' ? format : 'txt'}`, size: sizes[kind],
        })),
      } });
      clearInterval(timer);
      if (!kinds.includes('recording')) {
        finish();
        return { ok: true, job: id };
      }
      let percent = 0;
      timer = setInterval(() => {
        percent += 9;
        if (percent < 100) {
          eventQueue.push({ kind: 'share_job', payload: { ...base, state: 'running', percent } });
          return;
        }
        clearInterval(timer);
        finish();
      }, 150);
      return { ok: true, job: id };
    },
    cancel_share: async () => {
      clearInterval(timer);
      eventQueue.push({ kind: 'share_job', payload: { id: job, state: 'cancelled' } });
      return { ok: true, cancelled: true };
    },
    set_meeting_link: async (stem, link) => {
      const text = String(link || '').trim();
      if (text && !/^(https?:\/\/)?[^\s/]+\.[^\s]+$/i.test(text)) return { ok: false, error: { key: 'error.linkInvalid' } };
      const value = text && !/^https?:/i.test(text) ? `https://${text}` : text;
      links.set(stem, value);
      state.meeting_history = (state.meeting_history || []).map((item) => (item.stem === stem ? { ...item, link: value } : item));
      eventQueue.push({ kind: 'meeting_history', payload: state.meeting_history });
      return { ok: true, link: value };
    },
    get_meetings_folder_state: async () => ({ ...folder() }),
    set_meetings_folder_auto: async (enabled) => {
      folder().auto = Boolean(enabled);
      return publishFolder();
    },
    add_older_meetings_to_folder: async () => {
      Object.assign(folder(), { waiting: folder().older, older: 0 });
      const step = setInterval(() => {
        folder().waiting = Math.max(0, folder().waiting - 1);
        publishFolder();
        if (!folder().waiting) clearInterval(step);
      }, 700);
      return publishFolder();
    },
    choose_meetings_folder: async () => {
      folder().path = 'D:\\Встречи';
      return publishFolder();
    },
    open_meetings_folder: async () => ({ ok: true }),
  });
}
