// PDF 本来の字形を描く。ブラウザの FontFace 登録が使えない場合にも、本文の明朝体や
// 数式を OS の代替フォントで描かないよう、埋め込みフォントの輪郭を直接使う。
// https://mozilla.github.io/pdf.js/api/draft/module-pdfjsLib.html#~DocumentInitParameters
export const PDFJS_OPTS = Object.freeze({
  cMapUrl: "/static/pdfjs/cmaps/", cMapPacked: true,
  standardFontDataUrl: "/static/pdfjs/standard_fonts/",
  wasmUrl: "/static/pdfjs/wasm/",
  disableFontFace: true,
  useSystemFonts: false,
});
