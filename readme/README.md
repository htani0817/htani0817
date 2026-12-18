# プロフィール README の自動生成

プロフィールの README（リポジトリ直下の `README.md`）と、その画像（`assets/gen/`）は `readme/build.py` が作ります。
GitHub Actions（`.github/workflows/profile.yml`）が 6 時間ごとに動き、変化があったときだけコミットします。

**新しいリポジトリを公開しても、ここを触る必要はありません。** 次の実行でタイルが増えます。すぐ反映したいときは、Actions の「Profile README」から「Run workflow」を押します。

## 載るもの・載らないもの

- 載る：自分が持っている公開リポジトリ
- 載らない：フォーク、アーカイブ済み、`config.json` の `exclude` にあるもの、トピック `profile-hide` を付けたもの

隠したいリポジトリには、GitHub のリポジトリ画面でトピック `profile-hide` を付けるだけで済みます。

## カテゴリの決まり方

`config.json` の `categories` を上から順に見て、最初に当てはまったものに入ります。

1. 名前の先頭（`prefix`）。例：`mc-` → Minecraft、`FiveM-` → FiveM
2. トピック（`topics`）
3. 説明文に含まれる語（`keywords`）

どれにも当てはまらなければ `fallback` のカテゴリ（その他）に入ります。新しい種類のものを作り始めたら、`categories` に 1 件足します。

## タイルに出るもの

- 名前、説明文（GitHub のリポジトリの説明。`config.json` の `descriptions` で上書きできる）
- 最新リリースのタグ、主な言語、スター数（1 以上のとき）、最終更新日

説明文は GitHub 側で直すのがおすすめです（ここを触らずに済むため）。

## 手元で試す

```sh
GITHUB_TOKEN=$(gh auth token) python3 readme/build.py
```

Windows では `python3` の代わりに `py -3` を使います。

## 手で書きたい文章

`README.md` の `<!-- profile:start -->` と `<!-- profile:end -->` の間は毎回作り直されます。手で書く文章は、この目印の外（上か下）に書いてください。
