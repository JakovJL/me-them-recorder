// Light Markdown of AI interview answers. The answer prompt asks for **bold**
// key phrases and "- " bullet lines so the candidate can scan an answer while
// speaking. The text is parsed into plain data that AnswerText.svelte renders
// as text nodes — never {@html} — so model output can never inject markup.
//
// Supported: paragraphs (blank line), single line breaks, "-", "*", "•" and
// "1." / "1)" list items, **bold** and `code` spans; a leading "#" heading
// marker is dropped. A "**" still waiting for its closing pair (a streaming
// draft) bolds the rest of the line, so the text does not flash asterisks.

const LIST_ITEM = /^\s*(?:([-*•])|(\d{1,3})[.)])\s+(.*)$/;
const HEADING = /^\s{0,3}#{1,6}\s+/;
const CODE_SPAN = /`([^`\n]+)`/g;

function lines(text) {
  return String(text ?? '').replace(/\r\n?/g, '\n').split('\n');
}

// One line as [{ text, strong, code }].
export function answerSpans(text) {
  const source = String(text ?? '');
  const spans = [];
  let strong = false;
  let buffer = '';
  const flush = () => {
    if (buffer) spans.push({ text: buffer, strong, code: false });
    buffer = '';
  };
  let index = 0;
  while (index < source.length) {
    if (source.startsWith('**', index)) {
      flush();
      strong = !strong;
      index += 2;
      continue;
    }
    if (source[index] === '`') {
      const end = source.indexOf('`', index + 1);
      if (end > index + 1) {
        flush();
        // Models sometimes bold inside a code span (`shouldBe(**visible**)`).
        spans.push({ text: source.slice(index + 1, end).replace(/\*\*/g, ''), strong, code: true });
        index = end + 1;
        continue;
      }
    }
    buffer += source[index];
    index += 1;
  }
  flush();
  return spans;
}

// The answer as blocks: { type: 'paragraph', lines: [spans] } or
// { type: 'list', ordered, start, items: [spans] }.
export function answerBlocks(text) {
  const blocks = [];
  let paragraph = null;
  let list = null;
  for (const raw of lines(text)) {
    const line = raw.replace(HEADING, '');
    if (!line.trim()) {
      paragraph = null;
      list = null;
      continue;
    }
    const item = LIST_ITEM.exec(line);
    if (item) {
      const ordered = Boolean(item[2]);
      if (!list || list.ordered !== ordered) {
        list = { type: 'list', ordered, start: ordered ? Number(item[2]) : 1, items: [] };
        blocks.push(list);
      }
      list.items.push(answerSpans(item[3].trim()));
      paragraph = null;
      continue;
    }
    list = null;
    if (!paragraph) {
      paragraph = { type: 'paragraph', lines: [] };
      blocks.push(paragraph);
    }
    paragraph.lines.push(answerSpans(line.trim()));
  }
  return blocks;
}

// What the copy buttons put on the clipboard: the same text without the
// bold, code and heading markers; list markers and line breaks stay.
export function answerPlainText(text) {
  return lines(text)
    .map((line) => line.replace(HEADING, '').replace(CODE_SPAN, '$1').replace(/\*\*/g, ''))
    .join('\n');
}
