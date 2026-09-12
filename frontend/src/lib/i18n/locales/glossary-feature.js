// Glossary v2 strings (term/prompt-budget counters, then the hub/editor in
// F1), grouped so all 15 locale dictionaries receive the same contract in one
// reviewable block.
const feature = {
  en: {
    'glossary.counterTerms': 'Terms {{terms}}/250',
    'glossary.counterPrompt': 'Prompt {{chars}}/1024',
    'glossary.counterTruncated': 'The 1024-character prompt budget is full: some terms will not reach the model. They are still saved and applied to the transcript.',
  },
  ru: {
    'glossary.counterTerms': 'Терминов {{terms}}/250',
    'glossary.counterPrompt': 'Промпт {{chars}}/1024',
    'glossary.counterTruncated': 'Бюджет промпта (1024 символа) исчерпан: часть терминов не дойдёт до модели. Они сохраняются и применяются к тексту.',
  },
  de: {
    'glossary.counterTerms': 'Begriffe {{terms}}/250',
    'glossary.counterPrompt': 'Prompt {{chars}}/1024',
    'glossary.counterTruncated': 'Das Prompt-Budget von 1024 Zeichen ist voll: Einige Begriffe erreichen das Modell nicht. Sie bleiben gespeichert und werden auf das Transkript angewendet.',
  },
  es: {
    'glossary.counterTerms': 'Términos {{terms}}/250',
    'glossary.counterPrompt': 'Prompt {{chars}}/1024',
    'glossary.counterTruncated': 'El presupuesto de 1024 caracteres del prompt está lleno: algunos términos no llegarán al modelo. Se guardan y se aplican a la transcripción.',
  },
  fr: {
    'glossary.counterTerms': 'Termes {{terms}}/250',
    'glossary.counterPrompt': 'Invite {{chars}}/1024',
    'glossary.counterTruncated': 'Le budget de 1024 caractères de l’invite est épuisé : certains termes n’atteindront pas le modèle. Ils restent enregistrés et appliqués à la transcription.',
  },
  pt: {
    'glossary.counterTerms': 'Termos {{terms}}/250',
    'glossary.counterPrompt': 'Prompt {{chars}}/1024',
    'glossary.counterTruncated': 'O orçamento de 1024 caracteres do prompt está cheio: alguns termos não chegarão ao modelo. Eles continuam salvos e aplicados à transcrição.',
  },
  zh: {
    'glossary.counterTerms': '术语 {{terms}}/250',
    'glossary.counterPrompt': '提示词 {{chars}}/1024',
    'glossary.counterTruncated': '提示词 1024 字符预算已满：部分术语不会发送给模型；它们仍会保存并应用到转写文本。',
  },
  ja: {
    'glossary.counterTerms': '用語 {{terms}}/250',
    'glossary.counterPrompt': 'プロンプト {{chars}}/1024',
    'glossary.counterTruncated': 'プロンプトの 1024 文字の上限に達したため、一部の用語はモデルに送信されません。用語は保存され、文字起こしには適用されます。',
  },
  ko: {
    'glossary.counterTerms': '용어 {{terms}}/250',
    'glossary.counterPrompt': '프롬프트 {{chars}}/1024',
    'glossary.counterTruncated': '프롬프트 1024자 예산이 가득 차 일부 용어는 모델에 전달되지 않습니다. 용어는 저장되며 변환 텍스트에는 적용됩니다.',
  },
  tr: {
    'glossary.counterTerms': 'Terim {{terms}}/250',
    'glossary.counterPrompt': 'İstem {{chars}}/1024',
    'glossary.counterTruncated': '1024 karakterlik istem bütçesi doldu: bazı terimler modele ulaşmayacak. Yine de kaydedilir ve metne uygulanır.',
  },
  it: {
    'glossary.counterTerms': 'Termini {{terms}}/250',
    'glossary.counterPrompt': 'Prompt {{chars}}/1024',
    'glossary.counterTruncated': 'Il budget di 1024 caratteri del prompt è esaurito: alcuni termini non raggiungeranno il modello. Restano salvati e vengono applicati alla trascrizione.',
  },
  pl: {
    'glossary.counterTerms': 'Terminy {{terms}}/250',
    'glossary.counterPrompt': 'Podpowiedź {{chars}}/1024',
    'glossary.counterTruncated': 'Limit 1024 znaków podpowiedzi został wyczerpany: część terminów nie dotrze do modelu. Są nadal zapisane i stosowane do transkrypcji.',
  },
  uk: {
    'glossary.counterTerms': 'Термінів {{terms}}/250',
    'glossary.counterPrompt': 'Промпт {{chars}}/1024',
    'glossary.counterTruncated': 'Бюджет промпту (1024 символи) вичерпано: частина термінів не дійде до моделі. Вони зберігаються й застосовуються до тексту.',
  },
  id: {
    'glossary.counterTerms': 'Istilah {{terms}}/250',
    'glossary.counterPrompt': 'Prompt {{chars}}/1024',
    'glossary.counterTruncated': 'Anggaran prompt 1024 karakter penuh: sebagian istilah tidak sampai ke model. Istilah tetap disimpan dan diterapkan ke transkrip.',
  },
  vi: {
    'glossary.counterTerms': 'Thuật ngữ {{terms}}/250',
    'glossary.counterPrompt': 'Prompt {{chars}}/1024',
    'glossary.counterTruncated': 'Ngân sách 1024 ký tự của prompt đã đầy: một số thuật ngữ sẽ không tới được mô hình. Chúng vẫn được lưu và áp dụng vào bản chép lời.',
  },
};

export default feature;
