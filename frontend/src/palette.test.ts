const ALLOWED = [
  "#FAF6F0", "#FFFDF9", "#2E231D", "#6F5F55", "#E5DACE", "#8C7A6E", "#A8431F",
  "#F6E3D8", "#F9DFA0", "#7A4E00", "#FBF0D6", "#9B1C3B", "#FBE9EC",
];

const files = import.meta.glob<string>("./**/*.css", { query: "?raw", import: "default", eager: true });

test("허용한 색만 사용", () => {
  const css = Object.values(files).join("\n");
  const colors = css.match(/#[0-9a-f]{3,8}\b/gi) ?? [];
  expect(new Set(colors.map((c) => c.toUpperCase()))).toEqual(new Set(ALLOWED));
  expect(css).not.toMatch(/rgba?\(|hsla?\(|blue|green/i);
});
