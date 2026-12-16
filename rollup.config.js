import deckyPlugin from "@decky/rollup";

const rawCssPlugin = {
  name: "gaiben-raw-css",
  transform(code, id) {
    if (id.endsWith(".css")) {
      return {
        code: `export default ${JSON.stringify(code)};`,
        map: { mappings: "" },
      };
    }
    return null;
  },
};

export default deckyPlugin({
  plugins: [rawCssPlugin],
});
