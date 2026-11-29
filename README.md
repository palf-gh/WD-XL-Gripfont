# 渋水字 / WD-XL Gripfont

渋水字（WD-XL Gripfont）は、[WD-XL 滑油字 / WD-XL Lubrifont](https://github.com/NightFurySL2001/WD-XL-font) を基に、丸みや墨溜まりを取り除いたフォントの実験的な派生版です。水平・垂直を基本とし、元の斜め画と右下の45°の面取りを尊重しながら輪郭を再構成しています。

## 字形の比較

上段がフォーク元のWD-XL Lubrifont JPS、下段がWD-XL Gripfont JIS90です。

![WD-XL Lubrifont JPSとWD-XL Gripfont JIS90の字形比較](docs/comparison.png)

## フォント

- 日本語版は [JIS83](fonts/TTF/WD-XLGripfontJIS83-Regular.ttf)、[JIS90](fonts/TTF/WD-XLGripfontJIS90-Regular.ttf)、[JIS2004](fonts/TTF/WD-XLGripfontJIS2004-Regular.ttf) の字形をそれぞれ標準で表示します。
- 中国語版は [简体中文（SC）](fonts/TTF/WD-XLGripfontSC-Regular.ttf) と [繁體中文（TC）](fonts/TTF/WD-XLGripfontTC-Regular.ttf) です。
- フォントファミリー名は、日本語で `渋水字`、繁體中文で `澀水字`、简体中文で `涩水字`、英語で `WD-XL Gripfont` です。各版の名前に字形を表す接尾辞が付きます。
- このリポジトリには上流のフォントと制作資料も含まれます。上流のREADMEは [README.upstream.md](README.upstream.md) に保存しています。

現在は開発途中です。字形には未調整の箇所があり、原本由来の線と区別できない斜め辺や、輪郭が一点で接する箇所が残っています。生成時の詳細は `pipeline/report-full.json` に記録されます。

## ビルド

Python 3.10以降を用意し、リポジトリのルートで次を実行します。

```sh
python -m pip install -r pipeline/requirements.txt
python pipeline/build.py --jobs=4
python pipeline/build_variants.py
```

上流の `fonts/TTF/WD-XLLubrifontJPS-Regular.ttf` から共通の輪郭を生成し、`pipeline/candidate.ttf` に保存します。次に `build_variants.py` が上流の各版の文字マップとOpenType機能を使い、５種類のTTFを `fonts/TTF/` に作ります。JIS83版は日本語版の `jp83` 置換を既定の文字マップに反映します。`--jobs` で並列処理数を調整できます。検証結果とグリフ別の処理記録は、それぞれ `pipeline/report-full.json` と `pipeline/glyph-log-full.json` に出力します。これらの生成ファイルはGitの管理対象外です。

文字を指定した試作もできます。

```sh
python pipeline/build.py --only=穰禽機
```

この場合は `pipeline/candidate-only.ttf` に出力します。手設計の字形と共通部品は `pipeline/designs.py`、部品の照合は `pipeline/components.py` にあります。作業の経緯は [PRODUCTION_LOG.md](PRODUCTION_LOG.md) を参照してください。

READMEの比較画像は `python pipeline/make_comparison.py` で再生成できます。

## ライセンスとクレジット

フォントは [SIL Open Font License 1.1](OFL.txt) の下で提供します。著作権表示とライセンス全文は [OFL.txt](OFL.txt) に記載しています。原本の制作者の皆さま、および原本が利用するZCOOL QingKe HuangYouの制作者の皆さまに感謝します。原本とそのクレジットは [WD-XL-font](https://github.com/NightFurySL2001/WD-XL-font) を参照してください。
