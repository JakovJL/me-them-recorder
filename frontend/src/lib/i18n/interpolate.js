export function interpolate(template, params) {
  if (!params) return template;
  let result = template.replace(
    /\{\{#if\s+(\w+)\s*>\s*(\d+)\}\}([\s\S]*?)\{\{\/if\}\}/g,
    (_, name, num, body) => {
      const value = Number(params[name]);
      return !Number.isNaN(value) && value > Number(num) ? body : '';
    }
  );
  return result.replace(/\{\{(\w+)\}\}/g, (_, name) =>
    params[name] === undefined ? '' : String(params[name])
  );
}
