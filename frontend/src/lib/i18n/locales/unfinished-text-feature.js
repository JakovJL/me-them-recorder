// A text whose end is not recognized yet (BUG-122): a fast Interview or Ghost
// Stop while recognition was behind. The end is added in the background; if
// that was cancelled or failed, the page says so until Improve. One reviewable
// block for all 15 locales.
const feature = {
  en: {
    'activity.deferredQueuedTail': 'The end is added in the background: “{{name}}”',
    'history.deferredHintTail': 'Recognition fell behind this recording; the end of its text is added on its own.',
    'transcript.tailPendingTitle': 'The end of the conversation is still being recognized',
    'transcript.tailPendingDesc': 'Recognition fell behind the recording. The rest of the text is added on its own; a summary waits for it.',
    'transcript.tailMissingTitle': 'The text has no end of the conversation',
    'transcript.tailMissingDesc': 'Recognition fell behind the recording and did not finish. The sound is saved: press “{{improve}}” to recognize all of it.',
  },
  ru: {
    'activity.deferredQueuedTail': 'Конец допишется в фоне: «{{name}}»',
    'history.deferredHintTail': 'Распознавание отстало от записи; конец текста допишется сам.',
    'transcript.tailPendingTitle': 'Конец разговора ещё распознаётся',
    'transcript.tailPendingDesc': 'Распознавание отстало от записи. Остаток текста допишется сам, резюме его подождёт.',
    'transcript.tailMissingTitle': 'В тексте нет конца разговора',
    'transcript.tailMissingDesc': 'Распознавание отстало от записи и не закончилось. Звук сохранён: нажмите «{{improve}}», чтобы распознать его целиком.',
  },
  de: {
    'activity.deferredQueuedTail': 'Das Ende wird im Hintergrund ergänzt: „{{name}}“',
    'history.deferredHintTail': 'Die Erkennung blieb hinter dieser Aufnahme zurück; das Ende des Textes wird von selbst ergänzt.',
    'transcript.tailPendingTitle': 'Das Ende des Gesprächs wird noch erkannt',
    'transcript.tailPendingDesc': 'Die Erkennung blieb hinter der Aufnahme zurück. Der Rest des Textes wird von selbst ergänzt; eine Zusammenfassung wartet darauf.',
    'transcript.tailMissingTitle': 'Im Text fehlt das Ende des Gesprächs',
    'transcript.tailMissingDesc': 'Die Erkennung blieb hinter der Aufnahme zurück und wurde nicht fertig. Der Ton ist gespeichert: Drücken Sie „{{improve}}“, um alles zu erkennen.',
  },
  es: {
    'activity.deferredQueuedTail': 'El final se añade en segundo plano: «{{name}}»',
    'history.deferredHintTail': 'El reconocimiento se quedó atrás en esta grabación; el final del texto se añade solo.',
    'transcript.tailPendingTitle': 'El final de la conversación aún se está reconociendo',
    'transcript.tailPendingDesc': 'El reconocimiento se quedó atrás respecto a la grabación. El resto del texto se añade solo; el resumen lo espera.',
    'transcript.tailMissingTitle': 'Al texto le falta el final de la conversación',
    'transcript.tailMissingDesc': 'El reconocimiento se quedó atrás y no terminó. El sonido está guardado: pulsa «{{improve}}» para reconocerlo entero.',
  },
  fr: {
    'activity.deferredQueuedTail': 'La fin est ajoutée en arrière-plan : « {{name}} »',
    'history.deferredHintTail': 'La reconnaissance a pris du retard sur cet enregistrement ; la fin du texte s’ajoute d’elle-même.',
    'transcript.tailPendingTitle': 'La fin de la conversation est encore en cours de reconnaissance',
    'transcript.tailPendingDesc': 'La reconnaissance a pris du retard sur l’enregistrement. Le reste du texte s’ajoute de lui-même ; un résumé l’attend.',
    'transcript.tailMissingTitle': 'Il manque la fin de la conversation dans le texte',
    'transcript.tailMissingDesc': 'La reconnaissance a pris du retard et ne s’est pas terminée. Le son est enregistré : appuyez sur « {{improve}} » pour tout reconnaître.',
  },
  pt: {
    'activity.deferredQueuedTail': 'O final é adicionado em segundo plano: “{{name}}”',
    'history.deferredHintTail': 'O reconhecimento ficou para trás nesta gravação; o final do texto é adicionado sozinho.',
    'transcript.tailPendingTitle': 'O final da conversa ainda está sendo reconhecido',
    'transcript.tailPendingDesc': 'O reconhecimento ficou para trás em relação à gravação. O resto do texto é adicionado sozinho; o resumo espera por ele.',
    'transcript.tailMissingTitle': 'Falta o final da conversa no texto',
    'transcript.tailMissingDesc': 'O reconhecimento ficou para trás e não terminou. O som está salvo: pressione “{{improve}}” para reconhecer tudo.',
  },
  zh: {
    'activity.deferredQueuedTail': '结尾将在后台补上：“{{name}}”',
    'history.deferredHintTail': '识别没有跟上这段录音；文本的结尾会自动补上。',
    'transcript.tailPendingTitle': '对话的结尾仍在识别中',
    'transcript.tailPendingDesc': '识别没有跟上录音。其余文本会自动补上，摘要会等它完成。',
    'transcript.tailMissingTitle': '文本缺少对话的结尾',
    'transcript.tailMissingDesc': '识别没有跟上录音，也没有完成。声音已保存：点击“{{improve}}”可重新识别全部内容。',
  },
  ja: {
    'activity.deferredQueuedTail': '終わりの部分をバックグラウンドで追加します：「{{name}}」',
    'history.deferredHintTail': 'この録音では認識が遅れました。テキストの終わりは自動で追加されます。',
    'transcript.tailPendingTitle': '会話の終わりをまだ認識しています',
    'transcript.tailPendingDesc': '認識が録音に追いつきませんでした。残りのテキストは自動で追加され、要約はそれを待ちます。',
    'transcript.tailMissingTitle': 'テキストに会話の終わりがありません',
    'transcript.tailMissingDesc': '認識が録音に追いつかず、完了しませんでした。音声は保存されています。「{{improve}}」を押すと全体を認識します。',
  },
  ko: {
    'activity.deferredQueuedTail': '끝부분을 백그라운드에서 추가합니다: “{{name}}”',
    'history.deferredHintTail': '이 녹음에서 인식이 뒤처졌습니다. 텍스트의 끝부분은 자동으로 추가됩니다.',
    'transcript.tailPendingTitle': '대화의 끝부분을 아직 인식하는 중입니다',
    'transcript.tailPendingDesc': '인식이 녹음보다 뒤처졌습니다. 나머지 텍스트는 자동으로 추가되며 요약은 이를 기다립니다.',
    'transcript.tailMissingTitle': '텍스트에 대화의 끝부분이 없습니다',
    'transcript.tailMissingDesc': '인식이 녹음보다 뒤처져 끝나지 않았습니다. 소리는 저장되어 있습니다. “{{improve}}”을(를) 누르면 전체를 인식합니다.',
  },
  tr: {
    'activity.deferredQueuedTail': 'Sonu arka planda ekleniyor: “{{name}}”',
    'history.deferredHintTail': 'Tanıma bu kaydın gerisinde kaldı; metnin sonu kendiliğinden eklenir.',
    'transcript.tailPendingTitle': 'Konuşmanın sonu hâlâ tanınıyor',
    'transcript.tailPendingDesc': 'Tanıma kaydın gerisinde kaldı. Metnin kalanı kendiliğinden eklenir; özet onu bekler.',
    'transcript.tailMissingTitle': 'Metinde konuşmanın sonu yok',
    'transcript.tailMissingDesc': 'Tanıma kaydın gerisinde kaldı ve tamamlanmadı. Ses kayıtlı: tamamını tanımak için “{{improve}}” düğmesine basın.',
  },
  it: {
    'activity.deferredQueuedTail': 'La fine viene aggiunta in background: “{{name}}”',
    'history.deferredHintTail': 'Il riconoscimento è rimasto indietro rispetto a questa registrazione; la fine del testo si aggiunge da sola.',
    'transcript.tailPendingTitle': 'La fine della conversazione è ancora in fase di riconoscimento',
    'transcript.tailPendingDesc': 'Il riconoscimento è rimasto indietro rispetto alla registrazione. Il resto del testo si aggiunge da solo; il riassunto lo aspetta.',
    'transcript.tailMissingTitle': 'Nel testo manca la fine della conversazione',
    'transcript.tailMissingDesc': 'Il riconoscimento è rimasto indietro e non è terminato. L’audio è salvato: premi “{{improve}}” per riconoscerlo tutto.',
  },
  pl: {
    'activity.deferredQueuedTail': 'Koniec zostanie dopisany w tle: „{{name}}”',
    'history.deferredHintTail': 'Rozpoznawanie nie nadążyło za tym nagraniem; koniec tekstu dopisze się sam.',
    'transcript.tailPendingTitle': 'Koniec rozmowy jest jeszcze rozpoznawany',
    'transcript.tailPendingDesc': 'Rozpoznawanie nie nadążyło za nagraniem. Reszta tekstu dopisze się sama, a podsumowanie na nią zaczeka.',
    'transcript.tailMissingTitle': 'W tekście brakuje końca rozmowy',
    'transcript.tailMissingDesc': 'Rozpoznawanie nie nadążyło za nagraniem i nie zostało ukończone. Dźwięk jest zapisany: naciśnij „{{improve}}”, aby rozpoznać całość.',
  },
  uk: {
    'activity.deferredQueuedTail': 'Кінець допишеться у фоні: «{{name}}»',
    'history.deferredHintTail': 'Розпізнавання відстало від запису; кінець тексту допишеться сам.',
    'transcript.tailPendingTitle': 'Кінець розмови ще розпізнається',
    'transcript.tailPendingDesc': 'Розпізнавання відстало від запису. Решта тексту допишеться сама, підсумок її зачекає.',
    'transcript.tailMissingTitle': 'У тексті немає кінця розмови',
    'transcript.tailMissingDesc': 'Розпізнавання відстало від запису й не завершилося. Звук збережено: натисніть «{{improve}}», щоб розпізнати його повністю.',
  },
  id: {
    'activity.deferredQueuedTail': 'Bagian akhir ditambahkan di latar belakang: “{{name}}”',
    'history.deferredHintTail': 'Pengenalan tertinggal dari rekaman ini; bagian akhir teks ditambahkan sendiri.',
    'transcript.tailPendingTitle': 'Akhir percakapan masih dikenali',
    'transcript.tailPendingDesc': 'Pengenalan tertinggal dari rekaman. Sisa teks ditambahkan sendiri; ringkasan menunggunya.',
    'transcript.tailMissingTitle': 'Teks tidak memuat akhir percakapan',
    'transcript.tailMissingDesc': 'Pengenalan tertinggal dari rekaman dan tidak selesai. Suaranya tersimpan: tekan “{{improve}}” untuk mengenali semuanya.',
  },
  vi: {
    'activity.deferredQueuedTail': 'Phần cuối được thêm ở chế độ nền: “{{name}}”',
    'history.deferredHintTail': 'Việc nhận dạng bị chậm so với bản ghi này; phần cuối của văn bản sẽ tự được thêm vào.',
    'transcript.tailPendingTitle': 'Phần cuối cuộc trò chuyện vẫn đang được nhận dạng',
    'transcript.tailPendingDesc': 'Việc nhận dạng bị chậm so với bản ghi. Phần còn lại của văn bản sẽ tự được thêm vào; bản tóm tắt sẽ chờ phần đó.',
    'transcript.tailMissingTitle': 'Văn bản thiếu phần cuối cuộc trò chuyện',
    'transcript.tailMissingDesc': 'Việc nhận dạng bị chậm so với bản ghi và chưa hoàn tất. Âm thanh đã được lưu: nhấn “{{improve}}” để nhận dạng toàn bộ.',
  },
};

export function installUnfinishedTextFeature(locales) {
  if (!locales || typeof locales !== 'object') return locales;
  for (const [code, table] of Object.entries(feature)) {
    const target = locales[code];
    if (target && typeof target === 'object') Object.assign(target, table);
  }
  return locales;
}

export default feature;
