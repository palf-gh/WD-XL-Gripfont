# 渋水字 / WD-XL Gripfont / 澀水字 / 涩水字

[日本語](#日本語) · [English](#english) · [繁體中文](#繁體中文) · [简体中文](#简体中文)

![WD-XL Lubrifont JP S and WD-XL Gripfont JP S](docs/comparison.png)

## 日本語

渋水字（WD-XL Gripfont）は、[WD-XL 滑油字 / WD-XL Lubrifont](https://github.com/NightFurySL2001/WD-XL-font) の丸みや墨溜まりを取り除き、水平・垂直の輪郭を中心に再構成した実験的な派生フォントです。斜め画や45°の面取りを含みます。上段の比較は原本、下段は渋水字です。

フォントは開発途中です。一点で接する輪郭や、元の直線では説明できない斜め辺の検査候補が残っています。全字形の目視確認は完了していません。

### フォント

- JP S（日本語 JIS90）— [TTF](fonts/TTF/WD-XLGripfontJPS-Regular.ttf) · [OTF](fonts/OTF/WD-XLGripfontJPS-Regular.otf)
- JP N（日本語 JIS2004）— [TTF](fonts/TTF/WD-XLGripfontJPN-Regular.ttf) · [OTF](fonts/OTF/WD-XLGripfontJPN-Regular.otf)
- JP 83（日本語 JIS83）— [TTF](fonts/TTF/WD-XLGripfontJP83-Regular.ttf) · [OTF](fonts/OTF/WD-XLGripfontJP83-Regular.otf)
- SC（简体中文）— [TTF](fonts/TTF/WD-XLGripfontSC-Regular.ttf) · [OTF](fonts/OTF/WD-XLGripfontSC-Regular.otf)
- TC（繁體中文）— [TTF](fonts/TTF/WD-XLGripfontTC-Regular.ttf) · [OTF](fonts/OTF/WD-XLGripfontTC-Regular.otf)

５版を収めた [TTC](fonts/WD-XLGripfont.ttc) も用意しています。JP 83はJP Nの文字マップに原本の `jp83` 置換を適用した版です。JP Nと既定字形が異なるのは２文字です。各版のファミリー名は、日本語で「渋水字」、繁體中文で「澀水字」、简体中文で「涩水字」、英語で「WD-XL Gripfont」に版名を付けたものです。

### ビルド

Python 3.10以降を用意し、リポジトリのルートで実行します。

```sh
python -m pip install -r pipeline/requirements.txt
python pipeline/prepare_sources.py
python pipeline/build.py --jobs=4
python pipeline/build_variants.py
python pipeline/build_formats.py
python pipeline/check_formats.py
```

`prepare_sources.py` は上流の固定コミットからビルド入力を取得して `.upstream-cache/` に保存し、SHA-256を検証します。元フォントは配布ファイルに含めていません。`build.py` が共通のTTF輪郭を加工し、`build_variants.py` が版ごとの文字マップと名前を設定します。`build_formats.py` は、上流のAFDKO生成OTFを一時的なひな形として加工済み輪郭を組み込み、OTFとTTCを作ります。

上流のAFDKO・FontTools・gftoolsによるビルドを実行した場合、その出力にある `TTF/` と `OTF/` の親フォルダーを `GRIPFONT_UPSTREAM_DIR` 環境変数に指定できます。上流スクリプトは出力先の `fonts/` を作り直すため、**必ず別の作業コピーで実行してください**。このパイプラインは出力のグリフ順と元の輪郭・メトリクスの一致を検証します。上流の工程については [README.upstream.md](README.upstream.md) と [build_commands_mergeFonts.txt](sources/build_commands_mergeFonts.txt) を参照してください。

`python pipeline/prepare_sources.py --source-files` を実行すると、上流のビルド用スクリプトと５つの入力フォントを `.upstream-cache/upstream-build/sources/` に用意できます。その隔離したディレクトリで上流の `build_mergeFont.sh` を実行し、生成された `.upstream-cache/upstream-build/fonts/` を `GRIPFONT_UPSTREAM_DIR` に指定すると、上流の生成工程から続けて渋水字をビルドできます。上流工程にはAFDKO、FontTools、gftools等が必要です。

`pipeline/designs.py` は手設計の字形・部品、`pipeline/components.py` は部品の照合です。生成時の検査結果は `pipeline/report-full.json`、各グリフの処理記録は `pipeline/glyph-log-full.json` に出力します。比較画像は `python pipeline/make_comparison.py` で再生成できます。[制作記録](PRODUCTION_LOG.md)もご覧ください。

## English

WD-XL Gripfont is an experimental derivative of [WD-XL Lubrifont](https://github.com/NightFurySL2001/WD-XL-font). It reconstructs rounded outlines with mainly horizontal and vertical strokes, while retaining diagonal strokes and 45° chamfers. The image above shows the original on top and Gripfont below.

Download the [TTF files](fonts/TTF/), [OTF files](fonts/OTF/), or the [five-face TTC](fonts/WD-XLGripfont.ttc). JP S defaults to JIS90, JP N to JIS2004, and JP 83 applies the upstream `jp83` substitutions to the default character map. SC and TC use the upstream Simplified and Traditional Chinese character maps. The font remains a work in progress and some glyphs need further visual review.

To build, run the commands in the Japanese section above. The first script retrieves checksum-pinned upstream build inputs. Alternatively, set `GRIPFONT_UPSTREAM_DIR` to the parent of the `TTF/` and `OTF/` directories produced by an isolated upstream AFDKO, FontTools and gftools build. The pipeline transforms the shared outlines, applies each edition’s character map, inserts the outlines into the upstream CFF OTF templates, and assembles the TTC.

## 繁體中文

澀水字（WD-XL Gripfont）是 [WD-XL 滑油字](https://github.com/NightFurySL2001/WD-XL-font) 的實驗性衍生字型，以水平及垂直線條重建圓角與筆畫交接處，並保留斜畫和45°切角。上圖為原版，下圖為本字型。

可下載 [TTF](fonts/TTF/)、[OTF](fonts/OTF/) 或包含五個版本的 [TTC](fonts/WD-XLGripfont.ttc)。TC 為繁體中文版，SC 為簡體中文版；JP S、JP N、JP 83 分別以 JIS90、JIS2004、JIS83 字形為預設。字型仍在開發，部分字形需要進一步檢查。

建置時請在專案根目錄執行上方程式碼區塊的指令。輸入字型會從上游固定版本下載至不受版本控制的快取；亦可透過 `GRIPFONT_UPSTREAM_DIR` 使用自行建置的上游字型。

## 简体中文

涩水字（WD-XL Gripfont）是 [WD-XL 滑油字](https://github.com/NightFurySL2001/WD-XL-font) 的实验性衍生字体，以水平和垂直线条重建圆角与笔画交接处，并保留斜画和45°切角。上图为原版，下图为本字体。

可下载 [TTF](fonts/TTF/)、[OTF](fonts/OTF/) 或包含五个版本的 [TTC](fonts/WD-XLGripfont.ttc)。SC 为简体中文版，TC 为繁体中文版；JP S、JP N、JP 83 分别以 JIS90、JIS2004、JIS83 字形为默认。字体仍在开发，部分字形需要进一步检查。

构建时请在项目根目录执行上方代码块中的命令。输入字体会从上游固定版本下载至不受版本控制的缓存；也可通过 `GRIPFONT_UPSTREAM_DIR` 使用自行构建的上游字体。

## License / ライセンス / 授權

SIL Open Font License 1.1. See [OFL.txt](OFL.txt) for the copyright notices and full licence. Original project credits and its README are preserved in [README.upstream.md](README.upstream.md).
