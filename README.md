# remap-mcp

QMK キーボードのキーマップを、AI アシスタントから読み書きするための MCP サーバーです。[Remap](https://remap-keys.app/) がブラウザでやっていること（キーの入れ替え、レイアウト図、マクロ、ライティング、スイッチのテスト、ファームの書き込み）を、Claude などの MCP クライアントから使えるようにします。

Remap と同じ VIA プロトコルでキーボードと直接話すので、ブラウザは要りません。Remap や VIA と同時に使っても、変更は互いに見えます。Remap の開発チームとは無関係の、非公式のツールです。

```
あなた: 親指の変換キーを、長押しで Ctrl になるようにして
Claude: remap_get_keymap で配置を確認 → remap_set_keys で 4,7 を LCTL_T(JP_HENK) に変更
        「BASE レイヤーの 4,7 を JP_HENK から LCTL_T(JP_HENK) に変えました」
```

## できること

| ツール | 内容 |
| --- | --- |
| `remap_list_keyboards` | つながっているキーボードと、その状態（VIA の有無、レイヤー数） |
| `remap_get_keymap` | キーマップを読む。実機のほか、保存したファイル、ファーム（.hex）、吸い出したフラッシュ（.bin）からも読める |
| `remap_set_keys` | キーを変える。その場で効き、キーボードに保存される |
| `remap_search_keycodes` | キーコード名を探す |
| `remap_render_keymap` | キー配置を画像にする（PNG / SVG） |
| `remap_save_keymap` / `remap_restore_keymap` | キーマップとマクロをファイルに保存し、あとで戻す |
| `remap_reset_keymap` | ファームの初期キーマップに戻す |
| `remap_get_layout_options` / `remap_set_layout_options` | レイアウトオプション（トラックボールの位置など） |
| `remap_get_lighting` / `remap_set_lighting` | LED の明るさ、効果、色 |
| `remap_get_macros` / `remap_set_macro` | マクロ |
| `remap_watch_keys` | 押されたスイッチを報告する（Remap の Test Matrix） |
| `remap_inspect_firmware` | ファームのファイルを調べる（VIA の有無、対象キーボード、中のキーマップ） |
| `remap_flash_firmware` | ファームを書き込み、読み戻して照合する |
| `remap_backup_firmware` | フラッシュと EEPROM を丸ごとファイルに吸い出す |

キーは `行,列`（スイッチマトリクス上の位置。例 `4,5`）で指定し、キーコードは QMK の keymap.c と同じ書き方（`KC_A`、`LT(2,KC_SPC)`、`LCTL_T(KC_ESC)`、`MO(1)`、`_______`）です。

## 対応範囲

- **キーボード**　VIA 対応ファーム（`VIA_ENABLE = yes`、QMK 0.19 以降 = VIA プロトコル 11 以上）が入った QMK キーボード。それより古いファームはキーコードの番号が違うので、読み書きを断ります
- **定義ファイル**　キーの並びは VIA のキーボード定義（JSON）から読みます。Keyball39 / 44 / 61 / ONE47 は同梱。ほかのキーボードは[定義を足せば](#キーボードを足す)使えます
- **書き込み**　Pro Micro など Caterina ブートローダーの ATmega32U4 だけ。DFU と UF2（RP2040）には未対応
- **OS**　Linux（hidraw を直接使用）。macOS と Windows は hidapi 経由のコードを入れてありますが、実機では確認していません
- **実機で確認したもの**　Keyball61（QMK 0.22.14、VIA プロトコル 12、Linux）で、キーマップの読み出し・変更・保存と復元、ライティングとマクロの読み出し。書き込み（`flash`）とフラッシュの吸い出し（`backup`）は疑似ブートローダーでのテストだけです

## 入れ方

[uv](https://docs.astral.sh/uv/) があれば、インストールせずにそのまま起動できます。

Claude Code:

```sh
claude mcp add remap -- uvx --from git+https://github.com/hjosugi/remap-mcp remap-mcp
```

Claude Desktop など、JSON で設定するクライアント:

```json
{
  "mcpServers": {
    "remap": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/hjosugi/remap-mcp", "remap-mcp"],
      "env": { "REMAP_MCP_OS_LAYOUT": "jis", "REMAP_MCP_LANGUAGE": "ja" }
    }
  }
}
```

手元に clone したものを使うなら、`uvx ...` の代わりに `uv run --project /path/to/remap-mcp remap-mcp` を指定します。

### Linux の権限

sudo なしで使うには udev ルールが要ります。QMK の [`50-qmk.rules`](https://github.com/qmk/qmk_firmware/blob/master/util/udev/50-qmk.rules) を入れるか、次の 2 行を `/etc/udev/rules.d/` に置きます（ベンダー ID は自分のキーボードのもの。`5957` は Keyball）。

```
# VIA の raw HID
KERNEL=="hidraw*", SUBSYSTEM=="hidraw", ATTRS{idVendor}=="5957", TAG+="uaccess"
# Pro Micro のブートローダー（SparkFun 版。ほかは 50-qmk.rules を参照）
SUBSYSTEMS=="usb", ATTRS{idVendor}=="1b4f", ATTRS{idProduct}=="9205", TAG+="uaccess", ENV{ID_MM_DEVICE_IGNORE}="1"
```

## 設定

無くても動きます。置く場合は、作業ディレクトリの `remap-mcp.toml`、または `~/.config/remap-mcp/config.toml` です（`REMAP_MCP_CONFIG` で別の場所も指定可）。

```toml
language = "ja"     # 画像の文字: "en" または "ja"
os_layout = "jis"   # OS のキーボードレイアウト: "us" または "jis"

[keyboards."5957:0100"]          # USB のベンダー ID:プロダクト ID
layers = ["BASE", "MOUSE", "LOWER", "RAISE", "ADJUST"]   # レイヤーの呼び名
firmware = "firmware/keyball_keyball61_jis_dev.hex"      # remap_flash_firmware の既定のファイル（この設定ファイルからの相対パス）
layout_options = { "Ball availability" = "Right" }       # キーボードに問い合わせられないとき（ファイルを読むとき）に使う

[keyboards."5957:0100".notes]    # 画像でレイヤー名の横に出す説明
1 = "ボールを動かすと自動で入り、少しすると戻る"

[keyboards."5957:0100".keycaps]  # キーキャップの刻印（キーコードから分からないもの）
"2,0" = "Fn"
```

`os_layout` は、記号キーの表示と名前を決めます。`jis` にすると `KC_LBRC` は `JP_AT`（`@`）と表示され、`JP_` で始まる名前で読み書きできます。環境変数 `REMAP_MCP_LANGUAGE` と `REMAP_MCP_OS_LAYOUT` は設定ファイルより優先されます。

### キーボードを足す

VIA のキーボード定義（[the-via/keyboards](https://github.com/the-via/keyboards) の JSON や、キーボードの配布元が出している `via.json`）をディレクトリに置き、設定ファイルで指します。

```toml
definitions = ["~/keyboards"]
```

必要なのは `name`、`vendorId`、`productId`、`matrix`、`layouts.keymap`（KLE 形式。各キーの左上の凡例が `行,列`）です。`customKeycodes` があれば、そのキーボード独自のキーコード名として使います。

## コマンドラインから

同じ操作をターミナルからも実行できます。引数なしの `remap-mcp` は MCP サーバーとして起動します。

```sh
remap-mcp keyboards                      # つながっているキーボード
remap-mcp keymap --layer 0               # キーマップを表示
remap-mcp set 0 4,7 'LCTL_T(JP_HENK)'    # キーを変える
remap-mcp image -o keymap.png            # 画像にする
remap-mcp image -o keymap.svg --from firmware/keyboard.hex   # ファームの中のキーマップを画像に
remap-mcp save backup.json               # 保存
remap-mcp restore backup.json            # 戻す
remap-mcp options 'Ball availability=Right'
remap-mcp flash firmware/keyboard.hex    # 書き込み
remap-mcp backup ~/keyboard-backup       # フラッシュと EEPROM を吸い出す
```

## 書き込みについて

- 書き込むのは USB をつないでいる側です。分割キーボードで左右の通信が変わるファームは、ケーブルをつなぎ替えて両方に書き込みます
- ブートローダーに入れるのは人の手です。コマンドやツールが待っている間に、リセットボタンを 2 回押すか、キーマップの Boot（`QK_BOOT`）キーを押します。先にブートローダーに入っていれば、そのまま使います。QMK 0.19 以降は VIA からブートローダーに切り替える命令が無いためで、それより古いファームや、キーマップでその命令を足したファームは自動で切り替わります
- 書き込み前に、ファイルが Intel HEX であること、Pro Micro に収まること、そのキーボード用であること（USB の製品名が入っていること）を確かめます
- 書き込んだあと全体を読み戻して照合します。ブートローダー自身の領域には書かないので、失敗してもリセットボタンからやり直せます
- 別のビルドのファームを入れると、キーボードに保存したキーマップはそのファームの初期値に戻ります。残したいときは先に `remap_save_keymap` で保存します

VIA なしのファームが入ったキーボードの配置を知りたいときは、`remap_backup_firmware` でフラッシュを吸い出し、`remap_get_keymap` や `remap_render_keymap` の `source` にそのファイルを渡します。

## 実機なしで試す

`REMAP_MCP_SIMULATE=keyball61` を付けると、メモリ上の疑似キーボードを相手に全部のツールが動きます。実機には触れません。

```sh
REMAP_MCP_SIMULATE=keyball61 remap-mcp keymap --layer 0
```

## 開発

```sh
uv sync
uv run pytest          # 実機には触れない。疑似キーボードと疑似ブートローダーで動く
uv run ruff check && uv run ruff format --check
uv run python scripts/gen_keycodes.py   # QMK のヘッダーからキーコード表を作り直す
```

| ファイル | 役割 |
| --- | --- |
| `server.py` | MCP のツール定義 |
| `service.py` | ツールがやる操作の本体。コマンドラインもここを呼ぶ |
| `via.py` / `hid.py` | VIA プロトコルと raw HID |
| `definition.py` | キーボード定義（VIA の JSON、KLE）の読み込み |
| `keycodes.py` | キーコードの名前、解釈、キーキャップの凡例 |
| `render.py` | SVG / PNG の描画 |
| `firmware.py` | .hex / .bin の読み込みと、中のキーマップ探し |
| `bootloader.py` | Caterina（AVR109）での書き込みと吸い出し |
| `macros.py` | マクロのテキスト表現 |
| `simulator.py` | 疑似キーボードと疑似ブートローダー |

`evaluation.xml` は、モデルがこのサーバーを使いこなせるかを測る問題集です（疑似キーボードで解けるものだけ）。

## ライセンス

GPL-3.0-or-later。

- `data/keycodes.json` は [QMK Firmware](https://github.com/qmk/qmk_firmware)（GPL-2.0-or-later）のヘッダーから生成したものです
- `data/definitions/` の Keyball の定義は [Yowkees/keyball](https://github.com/Yowkees/keyball) の `via.json` に、Keyball 独自キーコードの名前を足したものです
