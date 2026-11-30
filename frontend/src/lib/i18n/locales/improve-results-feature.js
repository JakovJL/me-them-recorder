// Summary and answers while Improve works (TRN-007, owner decisions 0.3 and
// 0.4): they stay until the improved text lands, new ones may run on the
// previous text, and all of them reset after a successful Improve.
const feature = {
  en: {
    'improve.resultsOnOldText': 'The text is being improved. A summary or answers made now are based on the previous text and will be reset after the improvement.',
    'improve.previousTextBadge': 'Previous text',
    'notice.resultsReset': 'Text improved: the summary and answers were reset. Run them again.',
  },
  ru: {
    'improve.resultsOnOldText': 'Идёт улучшение текста. Резюме и ответы, полученные сейчас, относятся к прежнему тексту и будут сброшены после улучшения.',
    'improve.previousTextBadge': 'По прежнему тексту',
    'notice.resultsReset': 'Текст улучшен: резюме и ответы сброшены, запустите их заново.',
  },
  de: {
    'improve.resultsOnOldText': 'Der Text wird verbessert. Eine jetzt erstellte Zusammenfassung oder Antworten beziehen sich auf den bisherigen Text und werden nach der Verbesserung zurückgesetzt.',
    'improve.previousTextBadge': 'Bisheriger Text',
    'notice.resultsReset': 'Text verbessert: Zusammenfassung und Antworten wurden zurückgesetzt. Starten Sie sie erneut.',
  },
  es: {
    'improve.resultsOnOldText': 'Se está mejorando el texto. El resumen o las respuestas que se obtengan ahora se basan en el texto anterior y se restablecerán tras la mejora.',
    'improve.previousTextBadge': 'Texto anterior',
    'notice.resultsReset': 'Texto mejorado: el resumen y las respuestas se han restablecido. Vuelve a generarlos.',
  },
  fr: {
    'improve.resultsOnOldText': 'Le texte est en cours d’amélioration. Un résumé ou des réponses obtenus maintenant portent sur le texte précédent et seront réinitialisés après l’amélioration.',
    'improve.previousTextBadge': 'Texte précédent',
    'notice.resultsReset': 'Texte amélioré : le résumé et les réponses ont été réinitialisés. Relancez-les.',
  },
  pt: {
    'improve.resultsOnOldText': 'O texto está sendo melhorado. Um resumo ou respostas obtidos agora se referem ao texto anterior e serão redefinidos após a melhoria.',
    'improve.previousTextBadge': 'Texto anterior',
    'notice.resultsReset': 'Texto melhorado: o resumo e as respostas foram redefinidos. Gere-os novamente.',
  },
  zh: {
    'improve.resultsOnOldText': '正在改进文本。现在生成的摘要或回答基于之前的文本，改进完成后会被重置。',
    'improve.previousTextBadge': '基于之前的文本',
    'notice.resultsReset': '文本已改进：摘要和回答已重置，请重新生成。',
  },
  ja: {
    'improve.resultsOnOldText': 'テキストを改善しています。今作成した要約や回答は以前のテキストに基づいており、改善後にリセットされます。',
    'improve.previousTextBadge': '以前のテキスト',
    'notice.resultsReset': 'テキストを改善しました。要約と回答はリセットされたので、もう一度実行してください。',
  },
  ko: {
    'improve.resultsOnOldText': '텍스트를 개선하는 중입니다. 지금 만든 요약이나 답변은 이전 텍스트 기준이며 개선 후 초기화됩니다.',
    'improve.previousTextBadge': '이전 텍스트',
    'notice.resultsReset': '텍스트를 개선했습니다. 요약과 답변이 초기화되었으니 다시 실행하세요.',
  },
  tr: {
    'improve.resultsOnOldText': 'Metin iyileştiriliyor. Şimdi alınan özet veya yanıtlar önceki metne dayanır ve iyileştirmeden sonra sıfırlanır.',
    'improve.previousTextBadge': 'Önceki metin',
    'notice.resultsReset': 'Metin iyileştirildi: özet ve yanıtlar sıfırlandı. Yeniden çalıştırın.',
  },
  it: {
    'improve.resultsOnOldText': 'Il testo è in fase di miglioramento. Un riepilogo o risposte ottenuti ora si basano sul testo precedente e verranno azzerati dopo il miglioramento.',
    'improve.previousTextBadge': 'Testo precedente',
    'notice.resultsReset': 'Testo migliorato: riepilogo e risposte sono stati azzerati. Rigenerali.',
  },
  pl: {
    'improve.resultsOnOldText': 'Tekst jest ulepszany. Podsumowanie lub odpowiedzi uzyskane teraz dotyczą poprzedniego tekstu i zostaną zresetowane po ulepszeniu.',
    'improve.previousTextBadge': 'Poprzedni tekst',
    'notice.resultsReset': 'Tekst ulepszony: podsumowanie i odpowiedzi zresetowano. Uruchom je ponownie.',
  },
  uk: {
    'improve.resultsOnOldText': 'Текст покращується. Підсумок і відповіді, отримані зараз, стосуються попереднього тексту й будуть скинуті після покращення.',
    'improve.previousTextBadge': 'За попереднім текстом',
    'notice.resultsReset': 'Текст покращено: підсумок і відповіді скинуто, запустіть їх знову.',
  },
  id: {
    'improve.resultsOnOldText': 'Teks sedang ditingkatkan. Ringkasan atau jawaban yang dibuat sekarang berdasarkan teks sebelumnya dan akan diatur ulang setelah peningkatan.',
    'improve.previousTextBadge': 'Teks sebelumnya',
    'notice.resultsReset': 'Teks ditingkatkan: ringkasan dan jawaban diatur ulang. Jalankan lagi.',
  },
  vi: {
    'improve.resultsOnOldText': 'Văn bản đang được cải thiện. Bản tóm tắt hoặc câu trả lời tạo lúc này dựa trên văn bản cũ và sẽ bị đặt lại sau khi cải thiện.',
    'improve.previousTextBadge': 'Văn bản cũ',
    'notice.resultsReset': 'Đã cải thiện văn bản: bản tóm tắt và câu trả lời đã được đặt lại. Hãy chạy lại.',
  },
};

export function installImproveResultsFeature(locales) {
  if (!locales || typeof locales !== 'object') return locales;
  for (const [code, table] of Object.entries(feature)) {
    const target = locales[code];
    if (target && typeof target === 'object') Object.assign(target, table);
  }
  return locales;
}

export default feature;
