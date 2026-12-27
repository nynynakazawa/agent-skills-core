# 公式デザインシステムの実数値と選び方

数値は2026年12月27日に、各社の公式ページか公式リポジトリで確かめた。改訂されることがあるので、製品に使う前に出典を開き直す。

## 主軸の選び方

| 作るもの | 主軸の候補 | 理由 |
|---|---|---|
| iPhone、iPad、Macのアプリ | Apple HIG | 標準の部品と文字サイズ設定に、そのまま合う |
| Androidアプリ、幅の違う端末に広く出すもの | Material Design 3 | 画面幅の区切りと、押せる範囲が数値で決まっている |
| Windows、Microsoft 365に並ぶ業務ツール | Fluent 2 | 4px単位の細かい余白で、部品を詰めて置ける |
| データの多い業務画面、文書サイト | IBM Carbon | 最大16カラムのグリッドと13段階の余白がある |
| 共同作業のツール、設定画面、Webアプリ全般 | Atlassian | 8pxを基準にした余白に、使いどころの説明がある |
| 表やフォームの多い管理画面、ダッシュボード | Ant Design | 24カラムで細かく割れ、React部品もそろう |

ブランドを見せるLPでも、余白、文字、押せる範囲の下敷きとして1つ選ぶ。色や書体の個性は、その上で決める。

迷ったら、使う人がふだん触っている環境に合わせる。それでも決まらないWebの画面なら、余白の表がそのまま使えるAtlassianから始める。

## 混ぜないための決まり

1. 余白、文字サイズ、角丸、グリッドは、それぞれ1つの系列に決める。
2. 主軸に値がないときだけ、ほかから借りる。借りるときは系列ごと借り、値を1つずつ拾わない。
3. 借りた系列と理由を `DESIGN.md` に書く。
4. 系列にない値が要るときは、例外とその理由を `DESIGN.md` に書く。3回同じ例外が出たら、系列のほうを見直す。

たとえばApple HIGを主軸にWebを作る場合、HIGのLayoutとTypographyのページには、Webで使う余白の段階表が見当たらない。そこで余白だけFluent 2の系列を借り、文字サイズと押せる範囲はHIGに従う、と最初に決めて書いておく。

## Apple Human Interface Guidelines

https://developer.apple.com/design/human-interface-guidelines/

- **文字（iOS、標準設定。サイズ/行送り、単位pt）**：Large Title 34/41、Title 1 28/34、Title 2 22/28、Title 3 20/25、Headline 17/22（Semibold）、Body 17/22、Callout 16/21、Subhead 15/20、Footnote 13/18、Caption 1 12/16、Caption 2 11/13
- **最小の文字**：iOSとiPadOSは11pt、macOSは10pt。標準の本文はそれぞれ17pt、13pt
- **押せる範囲**：iOSとiPadOSは標準44×44pt、最小28×28pt。macOSは標準28×28pt、最小20×20pt
- **操作部品のあいだ**：枠のある部品は周囲に約12pt、枠のない部品は約24pt
- **明暗差**：17ptまでの文字は4.5:1、18pt以上か太字は3:1
- **画面幅**：端末名ではなく、compactとregularの2種類のsize classで組み替える。セーフエリアを守る
- 出典：[Typography](https://developer.apple.com/design/human-interface-guidelines/typography)、[Accessibility](https://developer.apple.com/design/human-interface-guidelines/accessibility)、[Layout](https://developer.apple.com/design/human-interface-guidelines/layout)

## Material Design 3

https://m3.material.io

- **文字（サイズ/行送り、単位sp。Webでは16px=1remで換算）**：Display 57/64、45/52、36/44。Headline 32/40、28/36、24/32。Title 22/28、16/24、14/20。Body 16/24、14/20、12/16。Label 14/20、12/16、11/16
- **角丸**：4、8、12、16、28px、全円
- **画面幅の区切り**：600、840、1200、1600dp。この4つを境に、狭いほうからcompact、medium、expanded、large、extra-largeと呼ぶ
- **押せる範囲**：48×48dp以上、あいだを8dp以上あける
- 出典：[文字のトークン](https://github.com/material-components/material-web/blob/main/tokens/versions/v0_192/_md-sys-typescale.scss)、[角丸のトークン](https://github.com/material-components/material-web/blob/main/tokens/versions/v0_192/_md-sys-shape.scss)、[画面幅](https://developer.android.com/develop/ui/compose/layouts/adaptive/use-window-size-classes)、[押せる範囲](https://support.google.com/accessibility/android/answer/7101858)
- 文字と角丸は、公式Web実装のv0_192時点の値である。m3.material.ioの本文は自動取得できず、最新の余白トークンは確かめていない。

## Microsoft Fluent 2

https://fluent2.microsoft.design

- **余白（基準4px）**：Webのトークンは 0、2、4、6、8、10、12、16、20、24、32px。デザインの説明ページには、さらに 28、36、40、48、52、56 も載っている
- **文字（サイズ/行送り、px）**：10/14、12/16、14/20、16/22、20/28、24/32、28/36、32/40、40/52、68/92
- **角丸**：2、4、6、8、12、16、24、32、40px、全円
- **グリッド**：12カラムが一般的。カラムの間隔は基準の倍数にする
- **画面幅の区切り**：320、480、640、1024、1366、1920px
- **押せる範囲**：iOSとWebは44×44、Androidは48×48（出典に単位の記載はない）
- 出典：[Layout](https://fluent2.microsoft.design/layout)、[余白のトークン](https://github.com/microsoft/fluentui/blob/master/packages/tokens/src/global/spacings.ts)、[文字のトークン](https://github.com/microsoft/fluentui/blob/master/packages/tokens/src/global/fonts.ts)

## IBM Carbon

https://carbondesignsystem.com

- **余白（spacing-01〜13、px）**：2、4、8、12、16、24、32、40、48、64、80、96、160
- **基準**：8pxの正方形（mini unit）。区画の内側の余白は16px
- **グリッド**：幅320pxから4カラム、672pxから8カラム、1056px以上は16カラム。区切りは320、672、1056、1312、1584px
- 出典：[Spacing](https://carbondesignsystem.com/elements/spacing/overview/)、[2x Grid](https://carbondesignsystem.com/elements/2x-grid/overview/)、[公式の実装](https://github.com/carbon-design-system/carbon/blob/main/packages/layout/src/index.ts)

## Atlassian Design System

https://atlassian.design

- **余白（基準8px）**：0、2、4、6、8、12、16、20、24、32、40、48、64、80px。0〜8pxは小さな部品の中、12〜24pxは大きめでゆとりのある部品の中、32〜80pxは区画のあいだに使う
- **トークン名**：`space.100` が8px、`space.200` が16px。数字は基準に対する百分率
- **見出し（サイズ/行送り、px）**：32/36、28/32、24/28、20/24、16/20、14/20、12/16。すべてBold
- **本文**：16/24、14/20（標準）、12/16
- **グリッド**：幅1024px以上は12カラムで間隔16px、左右32px。480〜1023pxは6カラム、320〜479pxは2カラムで、どちらも間隔12px、左右16px。最大幅は標準1296px、読み物864px
- 出典：[Spacing](https://atlassian.design/foundations/spacing)、[Grid](https://atlassian.design/foundations/grid)、[Typography](https://atlassian.design/foundations/typography)

## Ant Design

https://ant.design

- **グリッド**：24カラム。レイアウトの基準は8px。画面幅が変わってもカラムの間隔は固定する
- **画面幅の区切り**：576、768、992、1200、1600、1920px
- **初期値**：文字14px、角丸6px、操作部品の高さ32px、サイズ計算の単位4px
- 出典：[Layout](https://ant.design/docs/spec/layout)、[Grid](https://ant.design/components/grid)、[初期トークン](https://github.com/ant-design/ant-design/blob/master/components/theme/themes/seed.ts)

初期値の32pxは、指で押すには小さい。スマホ向けの画面では操作部品を大きくする。

## 透明感のある画面（Liquid Glass）

https://liquidglass.onemorethink.dev/docs

これは公式のデザインシステムではない。Appleの見た目をWebで試すための、個人開発のReact部品集である（MIT、v4.0 Beta）。主軸にはせず、主軸を決めたあとの質感として使う。

Appleの公式指針（[Materials](https://developer.apple.com/design/human-interface-guidelines/materials)）が求めていることは次の3つである。

- ガラスは、タブバーやサイドバーなど、中身の上に浮く操作部品に使う。本文や一覧の背景には使わない。
- 使う数を絞る。いちばん大事な操作だけにする。
- 透明度の高いclearは、写真など見た目が豊かな背景の上に限る。

Webで作るときは、背景がどう変わっても文字の明暗差が足りることを確かめる。透明度を下げる設定が有効なときと、対応していないブラウザでは、不透明な面に切り替える。部品を入れるなら、React 19とTailwind CSS v4が前提になる。

## DESIGN.md の書式

```markdown
# <製品名>のデザイン仕様

- 主軸：<システム名>（確かめた日：<日付>）
- 選んだ理由：
- 借りた系列：<項目>を<システム名>から。理由：
- 系列にない値（例外）とその理由：

## トークン
| 名前 | 値 | 使うところ |
|---|---|---|
| color.text | #… | 本文 |
| color.action | #… | 主な操作 |

## 系列
- 余白：
- 文字（サイズ/行送り/太さ）：
- 角丸：

## グリッドと画面幅
| 幅 | カラム | 間隔 | 左右の余白 | 並べ替えるもの |
|---|---|---|---|---|

## 見せる順番
1. 最初に見せるもの：
2. 次に見せるもの：
3. 押してほしい操作：

## アクセシビリティ
- 文字と背景の明暗差：
- 押せる範囲：
- キーボード操作とフォーカス表示：
- 動きを減らす設定のとき：

## 使わない表現

## 了承の記録
- 日付：
- 絵：
- 付いた条件：
```
