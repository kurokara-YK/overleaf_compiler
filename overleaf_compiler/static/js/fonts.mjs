// 原稿の本文フォント。選択は主文書に保存し、コンパイル後の PDF に反映する。
import { $, api, post, modal, escapeHtml, showToast, fail, tab } from './util.mjs';
import { saveAll, pullOuter } from './editor.mjs';
import { recompile } from './compile.mjs';

export async function chooseFonts() {
  if (!tab.p) { showToast('原稿を開いてからフォントを選んでください'); return; }
  try {
    await saveAll();
    const r = await api('/api/fonts');
    const choices = (items, selected) => items.map(f => `<option value="${escapeHtml(f.id)}" ${f.id === selected ? 'selected' : ''} ${f.available === false ? 'disabled' : ''}>${escapeHtml(f.label)}${f.available === false ? '（未インストール）' : ''}${f.local ? '（このPC）' : ''}${f.project ? '（原稿フォルダ）' : ''}</option>`).join('');
    const html = `<p>本文の書体を変更して、出力 PDF に反映します。</p>
      <label for="fontJapanese">和文本文</label>
      <select id="fontJapanese" style="display:block;width:100%;margin:6px 0 16px">${choices(r.japanese, r.selected.japanese)}</select>
      <label for="fontLatin">欧文本文</label>
      <select id="fontLatin" style="display:block;width:100%;margin:6px 0 16px">${choices(r.latin, r.selected.latin)}</select>
      <p>細い明朝体は「原ノ味明朝 Light」などから選べます。I-OTF明朝Pro L（イワタ）は市販のフォントで TeX Live には入っていません。お持ちの場合は ~/.local/share/fonts に入れるか原稿フォルダに置くと選べるようになります。</p>
      <p class="kbd">「このPC」のフォントを選ぶと、原稿フォルダにフォントファイルを複製します（Overleaf へ渡す zip にも入り、向こうでも同じ字で組めます）。フォントの使用許諾が再配布を認めているか確かめてから使ってください。「原稿の指定のまま」に戻すと、この機能で追加した設定を外します（複製したファイルは残ります）。数式のフォントはこの画面では変えません。</p>
      <details><summary>現在の PDF のフォント（コンパイル済み）</summary><pre style="white-space:pre-wrap">${escapeHtml(r.pdf_fonts.join('\n') || 'まだ確認できません')}</pre></details>`;
    let selected;
    // modal はボタンを押すと閉じる。入力値は閉じる直前の DOM から読む。
    const promise = modal('本文フォント', html, [{label:'キャンセル', value:null}, {label:'適用してコンパイル', value:'apply', cls:'primary'}]);
    const read = () => { selected = { japanese: $('fontJapanese').value, latin: $('fontLatin').value }; };
    read(); $('fontJapanese').onchange = read; $('fontLatin').onchange = read;
    if (await promise !== 'apply') return;
    const result = await post('/api/fonts', { ...selected, mtime:r.mtime });
    if (result.conflict) throw new Error('原稿が変更されています。フォント設定を開き直してください');
    await pullOuter({[result.path]:result.mtime});
    await recompile();
    showToast('本文フォントを保存しました。コンパイル結果は PDF とログで確認できます。', 'ok', 5000);
  } catch(e) { fail(e); }
}
