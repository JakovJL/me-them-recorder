// A transcription that has sent nothing for minutes (admission stage 6): the
// Background activity entry says so and offers Cancel, which keeps the text
// the meeting had before the pass. One reviewable block for all 15 locales.
const feature = {
  en: {
    'activity.transcriptionStalled': 'Transcription has not moved for {{minutes}} min',
    'activity.transcriptionStalledHint': 'It may still be working. Wait, or cancel it: the meeting keeps the text it had before.',
  },
  ru: {
    'activity.transcriptionStalled': 'Расшифровка не продвигается {{minutes}} мин',
    'activity.transcriptionStalledHint': 'Возможно, она ещё работает. Подождите или отмените: у встречи останется прежний текст.',
  },
  de: {
    'activity.transcriptionStalled': 'Die Transkription kommt seit {{minutes}} Min. nicht voran',
    'activity.transcriptionStalledHint': 'Sie läuft möglicherweise noch. Warten Sie oder brechen Sie ab: Das Meeting behält seinen bisherigen Text.',
  },
  es: {
    'activity.transcriptionStalled': 'La transcripción no avanza desde hace {{minutes}} min',
    'activity.transcriptionStalledHint': 'Puede que siga trabajando. Espera o cancélala: la reunión conserva el texto que tenía.',
  },
  fr: {
    'activity.transcriptionStalled': 'La transcription n’avance plus depuis {{minutes}} min',
    'activity.transcriptionStalledHint': 'Elle travaille peut-être encore. Patientez ou annulez : la réunion garde le texte qu’elle avait.',
  },
  pt: {
    'activity.transcriptionStalled': 'A transcrição não avança há {{minutes}} min',
    'activity.transcriptionStalledHint': 'Ela pode ainda estar trabalhando. Aguarde ou cancele: a reunião mantém o texto que tinha.',
  },
  zh: {
    'activity.transcriptionStalled': '转录已 {{minutes}} 分钟没有进展',
    'activity.transcriptionStalledHint': '它可能仍在运行。请等待或取消：会议会保留之前的文本。',
  },
  ja: {
    'activity.transcriptionStalled': '文字起こしが {{minutes}} 分間進んでいません',
    'activity.transcriptionStalledHint': 'まだ処理中かもしれません。待つか取り消してください。会議には以前のテキストが残ります。',
  },
  ko: {
    'activity.transcriptionStalled': '전사가 {{minutes}}분째 진행되지 않습니다',
    'activity.transcriptionStalledHint': '아직 작업 중일 수 있습니다. 기다리거나 취소하세요. 회의에는 이전 텍스트가 남습니다.',
  },
  tr: {
    'activity.transcriptionStalled': 'Döküm {{minutes}} dakikadır ilerlemiyor',
    'activity.transcriptionStalledHint': 'Hâlâ çalışıyor olabilir. Bekleyin veya iptal edin: toplantı önceki metnini korur.',
  },
  it: {
    'activity.transcriptionStalled': 'La trascrizione non avanza da {{minutes}} min',
    'activity.transcriptionStalledHint': 'Potrebbe essere ancora in corso. Attendi o annullala: la riunione conserva il testo che aveva.',
  },
  pl: {
    'activity.transcriptionStalled': 'Transkrypcja nie postępuje od {{minutes}} min',
    'activity.transcriptionStalledHint': 'Może nadal działać. Poczekaj lub ją anuluj: spotkanie zachowa wcześniejszy tekst.',
  },
  uk: {
    'activity.transcriptionStalled': 'Розшифрування не просувається {{minutes}} хв',
    'activity.transcriptionStalledHint': 'Можливо, воно ще працює. Зачекайте або скасуйте: у зустрічі залишиться попередній текст.',
  },
  id: {
    'activity.transcriptionStalled': 'Transkripsi tidak berjalan selama {{minutes}} menit',
    'activity.transcriptionStalledHint': 'Mungkin masih bekerja. Tunggu atau batalkan: rapat tetap memiliki teks sebelumnya.',
  },
  vi: {
    'activity.transcriptionStalled': 'Phần chép lời không tiến triển trong {{minutes}} phút',
    'activity.transcriptionStalledHint': 'Có thể nó vẫn đang chạy. Hãy chờ hoặc hủy: cuộc họp giữ lại văn bản trước đó.',
  },
};

export function installStalledFeature(locales) {
  if (!locales || typeof locales !== 'object') return locales;
  for (const [code, table] of Object.entries(feature)) {
    const target = locales[code];
    if (target && typeof target === 'object') Object.assign(target, table);
  }
  return locales;
}

export default feature;
