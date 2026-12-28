# ダッシュボードの既製品っぽさを直す

サイドバー、数字のカード、タブ、一覧でできた画面が「AIで作ったように見える」ときの直し方。新しく作る画面では、一枚絵を見せる前の点検に使う。既存の画面では、`impeccable` で直し始める前に読む。

この印象は、左端のずれ、ばらばらの間隔、同じ情報の繰り返しといった小さな乱れが重なって生まれる。位置と間隔から直し、面、アイコン、文字と情報の順に進める。

コードは、そのまま動く最小の例である。色と寸法は仮の値なので、プロジェクトのトークンがあればそちらの値に置き換える。

## 直す順番

前の段が終わってから次へ進む。先に色を変えると、ずれが残っていても直ったように見えるためである。段ごとに同じ画面幅でスクリーンショットを撮り、前の段と並べる。

最初に、使う値を1か所に決める。

```css
:root {
  /* 余白の系列。間隔はすべてここから選ぶ */
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-6: 24px;
  --space-8: 32px;
  --space-12: 48px;

  /* 角丸。大きい物ほど大きくする */
  --radius-panel: 20px; /* 列の面 = カード12 + 面の余白8 */
  --radius-card: 12px;
  --radius-row: 8px;
  --radius-badge: 4px;

  --icon: 20px;

  --bg: #ffffff;
  --surface: #f3f4f6;   /* サイドバーと列の面 */
  --selected: #dbe1ea;  /* 選択中の行 */
  --border: #d5d9e0;
  --text: #1c2430;      /* 項目名、見出し、金額 */
  --text-sub: #566070;  /* 件数、日付などの補足 */
}
```

### 1. 間隔を測って、系列に載せる

開発者ツールかスクリーンショットで、今の距離を測って書き出す。測る場所は次のとおり。

- サイドバーと本文の境目から、本文の左端まで
- ロゴから最初の項目、選択中の行の高さ、グループとグループの間
- 見出しの下からカード、カードからタブ、列の見出しからカード

測った値を、役割ごとに系列の値へ置き換える。関係の近い物どうしは狭く、別のまとまりとの間は広くすると、間隔だけでまとまりが伝わる。

| 場所 | 値の例 |
|---|---|
| 列の見出しと、その下のカード | 12px |
| 同じ列のカードどうし | 8px |
| 画面の見出しと、数字のカード | 24px |
| 数字のカードと、タブ | 32px |
| サイドバーのグループどうし | 24px |
| 本文の左右の余白 | 32px |

カードの高さは中身に決めさせ、下限だけを指定する。金額はカードの幅に合わせて縮め、長い名前は折り返す。桁の多い数字と長い名前を実際に入れ、文字が枠線の内側に収まることを確かめる。

```css
.stats {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 16rem), 1fr));
  gap: var(--space-4);
}
.stat {
  container-type: inline-size; /* 金額の大きさをカードの幅に合わせる */
  min-height: 120px;           /* height ではなく下限 */
  padding: var(--space-4);
  border: 1px solid var(--border);
  border-radius: var(--radius-card);
}
.stat-value {
  margin: var(--space-2) 0 var(--space-1);
  font-weight: 600;
  font-size: clamp(1.25rem, 11cqi, 1.75rem);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.card-title { overflow-wrap: anywhere; }
```

### 2. 左端を揃える

サイドバーは、縦の線を左に2本、右に1本と決めて、全部の要素をそこへ載せる。

- 左の1本目：ロゴと、選択中の行の背景
- 左の2本目：アイコンとグループ名。1本目から12px内側に置き、背景の端との間に余白を作る
- 右の1本：件数、通知の印、開閉の印

子の項目は字下げし、親のアイコンの中心から下ろした細い線でつなぐ。文字は親と同じ濃さにし、薄い文字は押せない項目を示すために取っておく。

本文は、左の余白を外枠の1か所だけで付ける。パンくず、見出し、カード、タブは余白0で置くと、左端が自然に揃う。

```css
.sidebar {
  padding: var(--space-6) var(--space-3); /* 左の1本目 */
  background: var(--surface);
}
.logo { margin-bottom: var(--space-6); }
.nav-group + .nav-group { margin-top: var(--space-6); }
.nav-label,
.nav-row { padding-inline: var(--space-3); } /* 左の2本目と、右の1本 */
.nav-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-height: 40px;
  border-radius: var(--radius-row);
  color: var(--text);
  text-decoration: none;
}
.nav-count { margin-inline-start: auto; } /* 右の1本へ寄せる */
.nav-children {
  margin-inline-start: calc(var(--space-3) + var(--icon) / 2);
  border-inline-start: 1px solid var(--border);
  padding-inline-start: var(--space-2);
}

.main { padding: var(--space-8); } /* 左の余白はここだけ */
.tabs { display: flex; gap: var(--space-6); }
.tab { padding: var(--space-2) 0; } /* 文字の左端を見出しに揃える */
```

### 3. 面と角丸で、まとまりを示す

- 列に属するカードは、薄い色の面に載せて列ごとにまとめる。カードがどの列の物かが、下のほうまで見てもわかる。
- 角丸は、列の面、カード、選択中の行、状態の札の順に小さくする。重なる角の計算は `make-interfaces-feel-better` の `surfaces.md` に従う。
- 選択中の行は、背景の濃さと文字の太さの両方で示す。
- カードの中で、本文と日付などの補足を分けるときは、細い線を1本入れる。

```css
.column {
  padding: var(--space-2);
  border-radius: var(--radius-panel);
  background: var(--surface);
}
.column-title { margin: var(--space-2) var(--space-2) var(--space-3); }
.column-cards { display: grid; gap: var(--space-2); }
.card {
  padding: var(--space-4);
  border-radius: var(--radius-card);
  background: var(--bg);
}
.card-meta {
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: 1px solid var(--border);
  color: var(--text-sub);
}
.nav-row[aria-current="page"] {
  background: var(--selected);
  font-weight: 600;
}
.badge {
  padding: 2px var(--space-2); /* 札の上下だけは文字の高さに合わせて2px */
  border-radius: var(--radius-badge);
}
```

### 4. アイコンに意味を持たせる

- 記号は、項目の中身を表す物を1つずつ割り当てる。お金の画面なら、口座は通帳、請求は書類、予算は円グラフ、というように分ける。ロゴには製品だけの印を使う。
- 1つのアイコンの組から選び、線の太さと大きさを揃える。
- 色を付けた四角いアイコンは、口座の種類のように、色で見分ける一群に使う。ほかの項目は、文字と同じ色の線のアイコンにする。

```css
.nav-row svg {
  flex: none;
  width: var(--icon);
  height: var(--icon);
  fill: none;
  stroke: currentColor;
  stroke-width: 1.75;
}
```

### 5. 文字と情報を絞る

- サイドバーのグループ名は、普通の大文字小文字と標準の字間で書き、小さくても読める濃さにする。
- 項目名は本文と同じ濃い色にする。灰色は、件数や日付などの補足に使う。
- 画面で一番大きく見せるのは、利用者が最初に知りたい数字にする。見出しはそれより控えめにする。
- 1枚のカードの主役は1つにする。増減率は比べる相手と一緒に、主役の下か隅に小さく置く。
- 一覧の先頭には、分類や名前など、利用者が探すときに使う言葉を置く。`TXN-041` のような管理番号は、問い合わせで使うなら詳細画面に載せる。
- 件数は、未処理の数のように次の行動が決まる項目に絞り、背景のない文字で出す。

```css
.nav-label {
  font-size: 0.8125rem;
  font-weight: 500;
  letter-spacing: normal;
  text-transform: none;
  color: var(--text-sub);
}
.page-title { font-size: 1.25rem; font-weight: 600; }
.nav-count,
.stat-change { font-size: 0.8125rem; color: var(--text-sub); }
```

## 数字の意味を保つ

- 増減率は「先月比 +4.2%」のように、比べる相手と組で出す。場所が足りなければ、比べる相手を近くの説明か、キーボードでも開ける補足に移す。
- 金額の内訳は数字で出す。推移や分布も見せたいときは、軸と単位を付けた図を数字の下に添える。
- 見た目を直す間は、金額、日付、状態、件数を元のデータのまま固定し、前後を同じデータで比べる。

```html
<section class="stat" aria-labelledby="expense">
  <h2 id="expense">支出</h2>
  <p class="stat-value">¥284,600</p>
  <p class="stat-change">先月比 +4.2%</p>
  <dl class="breakdown">
    <div><dt>住居</dt><dd>¥120,000</dd></div>
    <div><dt>食費</dt><dd>¥68,400</dd></div>
    <div><dt>その他</dt><dd>¥96,200</dd></div>
  </dl>
</section>
```

```css
.breakdown { margin: var(--space-3) 0 0; }
.breakdown div { display: flex; justify-content: space-between; gap: var(--space-3); }
.breakdown dd { margin: 0; font-variant-numeric: tabular-nums; }
```

## 押せる見た目と動きを一致させる

折りたたみの印を付けた項目は、開閉とキーボード操作まで作る。HTMLの `details` を使うと、どちらもブラウザの機能で動く。ページへ移動する項目はリンク、開閉する項目は `summary` と、役割を分ける。

```html
<details class="nav-group" open>
  <summary class="nav-label">資産</summary>
  <a class="nav-row" href="/accounts" aria-current="page">
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16v12H4zM4 10h16"/></svg>
    口座 <span class="nav-count">3</span>
  </a>
  <div class="nav-children">
    <a class="nav-row" href="/accounts/savings">普通預金</a>
  </div>
</details>
```

```css
summary.nav-label {
  display: flex;
  justify-content: space-between; /* 開閉の印を右の1本へ寄せる */
  align-items: center;
  min-height: 32px;
  list-style: none;
  cursor: pointer;
}
summary.nav-label::-webkit-details-marker { display: none; }
summary.nav-label::after {
  content: "";
  width: 6px;
  height: 6px;
  border: solid currentColor;
  border-width: 0 1.5px 1.5px 0;
  transform: rotate(-45deg); /* 閉じているときは右向き */
}
details[open] > summary.nav-label::after { transform: rotate(45deg); }
:is(.nav-row, summary):focus-visible { outline: 2px solid var(--text); outline-offset: 2px; }
```

## 先に案を見せて了承をもらう変更

1から4は見た目の修正なので、そのまま進める。5は画面に出す情報を変えるので、次のどれかに当たるときは、変更前後の案を見せて了承をもらってから直す。

- 数字や内訳を消す、または図に置き換える
- 項目の名前、並び、行き先を変える
- 折りたたみなど、新しい操作を足す

了承をもらったあとも、「数字の意味を保つ」と「押せる見た目と動きを一致させる」に沿って作る。

## 仕上げは、見慣れた型の上に載せる

業務の画面では、見慣れた配置のほうが使いやすい。サイドバー、タブ、表という型を保ち、上の5段で整える。

- サイドバーの面は、本文の背景から明るさを一段変えた単色にする。グラデーションは、ブランドの決まりにあるときに使う。
- アイコンはサイドバーの項目に置き、タブと見出しは文字だけで見せる。
- 空いた場所は、まとまりを分ける余白として残す。広すぎるときは、列の幅か本文の最大幅を調整する。

## 終わりの点検

- [ ] 間隔の値が、すべて余白の系列にある（状態の札の上下を除く）
- [ ] サイドバーの左端の線が2本（子の字下げと、アイコンの右の文字を除く）、右端の線が1本に収まっている
- [ ] 桁の多い数字、長い名前、0件でも、文字が枠の内側に収まる
- [ ] アイコンと意味が1対1で対応している
- [ ] グループ名と項目名が、それぞれ別の言葉で、中身と合っている
- [ ] 補足の灰色の文字も、載っている面との明暗差が4.5対1以上ある
- [ ] 増減率に比べる相手が、図に軸と単位が付いている
- [ ] 押せる見た目の物が、マウスとキーボードの両方で動く
- [ ] 金額、日付、状態、件数が、直す前と同じである
- [ ] 消した情報と、その行き先を報告に書いた
