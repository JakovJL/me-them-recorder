export function interpolate(template, params) {
  if (!params) return template;
  let result = template.replace(
    /\{\{#if\s+(\w+)\s*>\s*(\d+)\}\}([\s\S]*?)\{\{\/if\}\}/g,
    (_, name, num, body) => {
      const value = Number(params[name]);
      return !Number.isNaN(value) && value > Number(num) ? body : '';
    }
  );
  // Plain truthiness block: the body renders only when the param is present
  // and non-empty — '', null, and undefined all hide it. Used for optional
  // trailing segments such as the summary footer's usage label.
  result = result.replace(
    /\{\{#if\s+(\w+)\}\}([\s\S]*?)\{\{\/if\}\}/g,
    (_, name, body) => (params[name] ? body : '')
  );
  return result.replace(/\{\{(\w+)\}\}/g, (_, name) =>
    params[name] === undefined ? '' : String(params[name])
  );
}
